"""The trained scorer: a linear model over hashed features, with int8 weights,
one head for "scam" and one per category.

Everything up to the head scores is integer arithmetic, done as
``data/MODEL.md`` describes, so the scores are those of the Rust crate bit for
bit:

1. Words: each text unmasked and cut into words as for the rules; ASCII digits
   become ``0``; at most :data:`MAX_WORDS` words over all fields, in order.
2. Features, each hashed with FNV-1a 32 over a tag byte and then UTF-8 bytes:
   1 every run of 1 to 4 characters of ``" " + words joined by " " + " "``,
   2 every word, 3 every two neighbouring words joined by one space, 4 the
   name of every rule family found outside quotation marks, 5 inside them.
3. Bucket: ``((h >> bits) ^ h) & (2**bits - 1)``; each distinct bucket once.
4. Head score: ``bias + sum of the int8 weights of the active buckets``.
"""

from __future__ import annotations

import math
import struct
from collections.abc import Iterable
from dataclasses import dataclass
from functools import lru_cache
from importlib.resources import files

FNV_OFFSET = 0x811C9DC5
FNV_PRIME = 0x01000193
_MASK32 = 0xFFFFFFFF

#: Words read per input, over all fields.
MAX_WORDS = 1024

#: Longest character n-gram.
MAX_GRAM = 4

MAGIC = b"TWM1"

class ModelError(ValueError):
    """A model file is broken, or of another kind."""


def _fnv_feed(h: int, data: bytes) -> int:
    for b in data:
        h = ((h ^ b) * FNV_PRIME) & _MASK32
    return h


def fnv(tag: int, data: bytes) -> int:
    """FNV-1a 32 over one tag byte, then ``data``."""
    return _fnv_feed(((FNV_OFFSET ^ tag) * FNV_PRIME) & _MASK32, data)


def checksum(data: bytes) -> int:
    """FNV-1a 32 of a whole byte string, with no tag: the model checksum."""
    return _fnv_feed(FNV_OFFSET, data)


_DIGITS = str.maketrans("0123456789", "0000000000")


def model_word(word: str) -> str:
    """A word as the model reads it: ASCII digits become ``0``."""
    return word.translate(_DIGITS)


# Feature hashes by tag and text, before bucketing. Bounded.
_CACHE: dict[tuple[int, str], int] = {}
_CACHE_MAX = 400_000


def _hash(tag: int, text: str) -> int:
    key = (tag, text)
    h = _CACHE.get(key)
    if h is None:
        if len(_CACHE) >= _CACHE_MAX:
            _CACHE.clear()
        h = _CACHE[key] = fnv(tag, text.encode("utf-8", "surrogatepass"))
    return h


def features(words: list[str], families: Iterable[tuple[str, bool]], bits: int) -> list[int]:
    """The active buckets of an input: its words (already in model form) and
    the rule families found, each with whether it was quoted. Sorted, each
    once."""
    mask = (1 << bits) - 1
    hashes: set[int] = set()
    add = hashes.add
    line = " " + "".join(w + " " for w in words)
    n = len(line)
    for start in range(n):
        for size in range(1, MAX_GRAM + 1):
            if start + size > n:
                break
            add(_hash(1, line[start : start + size]))
    last = len(words) - 1
    for i, word in enumerate(words):
        add(_hash(2, word))
        if i < last:
            add(_hash(3, word + " " + words[i + 1]))
    for family, inside in families:
        add(_hash(5 if inside else 4, family))
    return sorted({((h >> bits) ^ h) & mask for h in hashes})


@dataclass(frozen=True)
class Head:
    """One head of the model."""

    name: str
    #: Multiplies an integer score into a logit.
    scale: float
    bias: int
    #: At or above: confident enough to raise ``Low`` to ``Medium``.
    raise_: int
    #: At or above: confident enough to raise ``Medium`` to ``High``.
    high: int
    #: Below: confident the text is honest (scam head only).
    demote: int


class Model:
    """A parsed model."""

    def __init__(self, bits: int, heads: list[Head], weights: bytes) -> None:
        self.bits = bits
        self.heads = heads
        size = 1 << bits
        view = memoryview(weights).cast("b")
        self._rows = [view[k * size : (k + 1) * size] for k in range(len(heads))]
        self._index = {h.name: i for i, h in reversed(list(enumerate(heads)))}

    def scores(self, active: list[int]) -> list[int]:
        """The score of every head, in order."""
        out = []
        for head, row in zip(self.heads, self._rows):
            out.append(head.bias + sum(map(row.__getitem__, active)))
        return out

    def head(self, name: str) -> int | None:
        return self._index.get(name)


def parse(data: bytes, *, verify: bool = True) -> Model:
    """Reads a model file (layout in ``data/MODEL.md``), checking its magic,
    version, sizes and checksum. Raises :class:`ModelError`."""
    data = bytes(data)
    if len(data) < 8:
        raise ModelError("model file too short")
    body, expected = data[:-4], struct.unpack("<I", data[-4:])[0]
    if verify and checksum(body) != expected:
        raise ModelError("model checksum does not match")
    at = 0

    def take(n: int) -> bytes:
        nonlocal at
        if at + n > len(body):
            raise ModelError("model file too short")
        out = body[at : at + n]
        at += n
        return out

    if take(4) != MAGIC:
        raise ModelError("not a model file")
    version = take(1)[0]
    if version != 1:
        raise ModelError(f"model version {version} not supported")
    bits = take(1)[0]
    if not 8 <= bits <= 20:
        raise ModelError(f"hash bits {bits} out of range")
    n_heads = take(1)[0]
    if struct.unpack("<I", take(4))[0] != FNV_OFFSET:
        raise ModelError("model hashed with another seed")
    heads = []
    for _ in range(n_heads):
        size = take(1)[0]
        try:
            name = take(size).decode("utf-8")
        except UnicodeDecodeError:
            raise ModelError("head name is not UTF-8") from None
        (scale,) = struct.unpack("<f", take(4))
        if not math.isfinite(scale) or scale <= 0.0:
            raise ModelError(f"head {name}: bad scale")
        bias, raise_, high, demote = struct.unpack("<4i", take(16))
        heads.append(Head(name, scale, bias, raise_, high, demote))
    weights = take(n_heads * (1 << bits))
    if at != len(body):
        raise ModelError("trailing bytes in model file")
    return Model(bits, heads, weights)


def bundled_bytes() -> bytes:
    return files("targa_wording").joinpath("data", "model-v1.bin").read_bytes()


@lru_cache(maxsize=1)
def bundled() -> Model | None:
    """The bundled model, read once; ``None`` only if the file is broken."""
    try:
        return parse(bundled_bytes())
    except ModelError:
        return None


def probability(head: Head, score: int) -> float:
    """The probability a head gives, rounded to two decimals (half away from
    zero, as Rust rounds)."""
    logit = float(score) * head.scale
    try:
        p = 1.0 / (1.0 + math.exp(-logit))
    except OverflowError:
        p = 0.0
    y = p * 100.0
    whole = math.floor(y)
    if y - whole >= 0.5:
        whole += 1
    return whole / 100.0
