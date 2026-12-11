"""Tools for checking the model against the Rust crate and for training (the
reference vectors in ``tests/model_vectors.json`` use them). Not part of the
stable API.

``parts`` is a list of ``(field name or None, text)`` pairs, as in
:func:`targa_wording.find_fields`.
"""

from __future__ import annotations

from collections.abc import Sequence

from targa_finding import Finding

from . import Options, _model, _model_features, _read, _run, _Scored

Parts = Sequence[tuple["str | None", str]]


def bundled_bits() -> int | None:
    """The hash bits of the bundled model."""
    model = _model.bundled()
    return None if model is None else model.bits


def features(parts: Parts, bits: int) -> list[int]:
    """The active feature buckets of some parts, for ``bits`` hash bits."""
    return _model_features([_read(f, t) for f, t in parts], bits)


_last: tuple[bytes, _model.Model] | None = None


def _parse(model_file: bytes) -> _model.Model:
    """Reads a model file, keeping the last one read."""
    global _last
    data = bytes(model_file)
    if _last is None or _last[0] != data:
        _last = (data, _model.parse(data))
    return _last[1]


def scores(model_file: bytes, parts: Parts) -> list[tuple[str, int]]:
    """The head names and integer scores a model file gives some parts.
    Raises ``ValueError`` for a broken model file."""
    model = _parse(model_file)
    scored = _Scored([_read(f, t) for f, t in parts], model)
    return [(h.name, s) for h, s in zip(model.heads, scored.scores)]


def find_with_model(model_file: bytes, parts: Parts, options: Options | None = None) -> list[Finding]:
    """The findings with a model file other than the bundled one."""
    return _run(list(parts), options or Options(), _parse(model_file))
