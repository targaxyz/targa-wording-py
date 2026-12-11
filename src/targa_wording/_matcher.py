"""Finds the terms of the lexicon in unmasked text.

Terms are indexed by the first three letters of their first word (or by the
kind of number, or the family, they start with), so each word of the text is
compared with the few terms that can start there, and each comparison reads a
bounded number of words: a gap skips at most ``GAP`` words and a ``<family>``
reads one term of a family whose terms hold no ``<...>``. Matching takes two
passes (plain terms, then terms that refer to families) and the time grows in
step with the length of the text. Nothing backtracks beyond a gap.
"""

from __future__ import annotations

import re
from functools import lru_cache

from targa_unmask import Options as UnmaskOptions
from targa_unmask import unmask

from . import _rules
from ._rules import GAP, GAP_PIECE, GUARD, HELPER, MONEY, MULT, NUMBER, PERCENT, PREFIX, REF, SIGNAL, WARNING, WORD
from ._token import Token, is_alphanumeric, is_han, is_whitespace

#: How many words before a term are searched for a negation.
NEGATION_REACH = 3

#: How far back, in words, a word like "never" is looked for.
SENTENCE_REACH = 24

#: Words that deny the rest of their sentence.
NEVER = frozenset(["never", "nunca", "jamás", "jamas", "jamais", "никогда", "nem", "ni", "ни", "nor", "neither", "nada"])

_ROLE_GUARD = GUARD


def unmask_options() -> UnmaskOptions:
    """The form rule words and text are compared in."""
    return UnmaskOptions.thorough()


def _strong_negation(tokens: list[Token], i: int) -> bool:
    text = tokens[i].text
    if text in NEVER:
        return True
    nxt = tokens[i + 1].text if i + 1 < len(tokens) else None
    if text in ("从", "绝", "决") and nxt == "不":
        return True
    return text == "不" and nxt in ("会", "要", "收")


def _key_of(piece: tuple[int, object]) -> str:
    kind, arg = piece
    if kind == WORD or kind == PREFIX:
        return str(arg)[:3]
    if kind == NUMBER:
        return "#n"
    if kind == MONEY:
        return "#$"
    if kind == PERCENT:
        return "#%"
    if kind == MULT:
        return "#x"
    if kind == GAP_PIECE:
        return "#~"
    return f"@{arg}"


def _keys_of_token(token: Token) -> list[str]:
    if token.number:
        keys = ["#n"]
        if token.money:
            keys.append("#$")
        if token.percent:
            keys.append("#%")
        if token.mult:
            keys.append("#x")
        return keys
    return [token.text[:3]]


class Hit:
    """One term found, as a code-point range of the unmasked text."""

    __slots__ = ("family", "start", "end", "weak")

    def __init__(self, family: int, start: int, end: int, weak: bool) -> None:
        self.family = family
        self.start = start
        self.end = end
        #: One common word (or one or two Chinese characters) of a loose
        #: family: weaker evidence than a phrase.
        self.weak = weak

    def key(self) -> tuple[int, int, int, bool]:
        return (self.family, self.start, self.end, self.weak)


def _match_at(
    pieces: tuple, k: int, tokens: list[Token], negations: frozenset, table: list, at: int, start: int
) -> int | None:
    """Where the term ends if pieces[k:] match at ``at``: the shortest match.
    A term stays inside one sentence, and a gap never skips a negation."""
    n = len(tokens)
    while True:
        if k == len(pieces):
            return at
        kind, arg = pieces[k]
        if kind == GAP_PIECE:
            for skip in range(GAP + 1):
                if at + skip > n:
                    break
                if skip > 0:
                    t = tokens[at + skip - 1]
                    if t.after_break or t.text in negations:
                        break
                end = _match_at(pieces, k + 1, tokens, negations, table, at + skip, start)
                if end is not None:
                    return end
            return None
        if at >= n:
            return None
        token = tokens[at]
        if at > start and token.after_break:
            return None
        if kind == REF:
            ends = sorted({e for f, e in table[at] if f == arg})
            for e in ends:
                end = _match_at(pieces, k + 1, tokens, negations, table, e, start)
                if end is not None:
                    return end
            return None
        if kind == WORD:
            ok = not token.number and token.text == arg
        elif kind == PREFIX:
            ok = not token.number and token.text.startswith(arg)  # type: ignore[arg-type]
        elif kind == NUMBER:
            ok = token.number
        elif kind == MONEY:
            ok = token.number and token.money
        elif kind == PERCENT:
            ok = token.number and token.percent
        elif kind == MULT:
            ok = token.number and token.mult
        else:
            ok = False
        if not ok:
            return None
        k += 1
        at += 1


class Matcher:
    """The rules, indexed."""

    def __init__(self, rules: _rules.Rules) -> None:
        self.rules = rules
        self.plain: dict[str, list[int]] = {}
        self.composite: dict[str, list[int]] = {}
        for i, term in enumerate(rules.terms):
            if term.pieces:
                index = self.composite if term.composite else self.plain
                index.setdefault(_key_of(term.pieces[0]), []).append(i)
        self.negations = frozenset(rules.negations)
        self.link = rules.family("link")
        self.reassurance = rules.family("reassurance")
        self.currency = rules.family("currency")
        self._roles = [f.role for f in rules.families]
        self._loose = [f.loose for f in rules.families]

    def _negated(self, tokens: list[Token], at: int) -> bool:
        """Is the word at ``at`` denied by a negation just before it, in the
        same clause? A plain negation reaches three words back; a word like
        "never" denies the rest of its sentence."""
        i = at
        steps = 0
        in_clause = True
        while i > 0 and not tokens[i].after_break:
            if tokens[i].after_pause:
                in_clause = False
            i -= 1
            steps += 1
            if in_clause and steps <= NEGATION_REACH and tokens[i].text in self.negations:
                return True
            if _strong_negation(tokens, i):
                return True
            if steps > SENTENCE_REACH:
                break
        return False

    def _denied_warning(self, tokens: list[Token], at: int) -> bool:
        """Is the warning word at ``at`` denied right before it: "not a
        scam"? Only the two words before count."""
        for back in (1, 2):
            if at >= back and not tokens[at + 1 - back].after_pause and tokens[at - back].text in self.negations:
                return True
        return False

    def _first_pass(self, tokens: list[Token], only: int | None) -> list[list[tuple[int, int]]]:
        empty: list = []
        terms = self.rules.terms
        table: list[list[tuple[int, int]]] = [[] for _ in tokens]
        negations = self.negations
        plain = self.plain
        for at, token in enumerate(tokens):
            for key in _keys_of_token(token):
                candidates = plain.get(key)
                if not candidates:
                    continue
                row = table[at]
                for i in candidates:
                    term = terms[i]
                    if only is not None and only != term.family:
                        continue
                    end = _match_at(term.pieces, 0, tokens, negations, empty, at, at)
                    if end is not None and (term.family, end) not in row:
                        row.append((term.family, end))
        return table

    def hits(self, tokens: list[Token]) -> list[Hit]:
        """Every term in ``tokens`` that counts. Marks numbers next to a
        currency word as money first."""
        n = len(tokens)
        if self.currency is not None:
            table = self._first_pass(tokens, self.currency)
            for at, found in enumerate(table):
                for _, end in found:
                    if at > 0 and tokens[at - 1].number and not tokens[at].after_pause:
                        tokens[at - 1].money = True
                    if end < n and tokens[end].number and not tokens[end].after_pause:
                        tokens[end].money = True
        table = self._first_pass(tokens, None)
        found: list[tuple[int, int, int]] = []
        for at, row in enumerate(table):
            for family, end in row:
                found.append((family, at, end))
        terms = self.rules.terms
        negations = self.negations
        composite = self.composite
        for at, token in enumerate(tokens):
            keys = _keys_of_token(token)
            keys.extend(f"@{f}" for f, _ in table[at])
            for key in sorted(set(keys)):
                candidates = composite.get(key)
                if not candidates:
                    continue
                for i in candidates:
                    term = terms[i]
                    end = _match_at(term.pieces, 0, tokens, negations, table, at, at)
                    if end is not None:
                        found.append((term.family, at, end))
        negated: dict[int, bool] = {}
        hits: list[Hit] = []
        seen: set = set()
        roles = self._roles
        loose = self._loose
        for family, first, end in found:
            role = roles[family]
            if role == HELPER:
                continue
            if role == SIGNAL:
                denied = negated.get(first)
                if denied is None:
                    denied = negated[first] = self._negated(tokens, first)
            elif role == WARNING:
                denied = self._denied_warning(tokens, first)
            else:
                denied = False
            if denied:
                if role == SIGNAL:
                    continue
                if role == WARNING:
                    # "Not a scam, I promise" is not a warning but a
                    # reassurance, which scams use.
                    if self.reassurance is None:
                        continue
                    family = self.reassurance
            single = end - first == 1 or (
                end - first <= 2
                and all(len(t.text) == 1 and is_han(t.text) for t in tokens[first:end])
            )
            hit = Hit(family, tokens[first].start, tokens[end - 1].end, single and loose[family])
            key = hit.key()
            if key not in seen:
                seen.add(key)
                hits.append(hit)
        return hits


def normalizer():
    """Turns a word of a rule into the form text is matched in: unmasked
    exactly as the text is. A plain run of ASCII lower-case letters comes out
    of unmasking as it went in, so it is not unmasked (a test checks this
    for every word of the bundled rules); the rest is unmasked once each."""
    options = unmask_options()
    seen: dict[str, str] = {}

    def normalize(word: str) -> str:
        out = seen.get(word)
        if out is None:
            out = seen[word] = word if _PLAIN.fullmatch(word) else unmask(word, options)
        return out

    return normalize


_PLAIN = re.compile("[a-z]+")


@lru_cache(maxsize=1)
def get() -> Matcher:
    """The bundled rules, read once."""
    return Matcher(_rules.load(_rules.bundled_texts(), normalizer()))


# Domain endings that make "word.ending" a web address.
TLDS = frozenset(
    """com net org io co me ly cc xyz top info biz site online app link click live shop store vip club pro cn ru su
    uk us br es pt de fr tk ml ga cf gq icu buzz cyou rest work win bid loan page dev gl gd to ws in id ph vn mx ar
    cl pe ua kz by eu tv fm ai gg sh so network finance exchange money cash support help services example test
    invalid tech space website world today news best life fun plus""".split()
)

_ASCII_WS = frozenset(" \t\n\x0c\r")


def _host(c: str) -> bool:
    return ("a" <= c <= "z") or ("A" <= c <= "Z") or ("0" <= c <= "9") or c == "-" or c == "_"


def _rest(c: str) -> bool:
    return not (c in _ASCII_WS or c >= "\x80" or c == '"' or c == "'" or c == "<" or c == ">")


def _at_sign_before(text: str, i: int) -> bool:
    j = i - 1
    while j >= 0 and text[j] not in _ASCII_WS:
        if text[j] == "@":
            return True
        j -= 1
    return False


def links(text: str) -> list[tuple[int, int]]:
    """The web addresses in unmasked text: "http://", "https://", "www." and
    "name.ending" with a known ending, as code-point ranges. Linear."""
    out: list[tuple[int, int]] = []
    n = len(text)
    i = 0
    while i < n:
        c = text[i]
        starts_word = i == 0 or (not _host(text[i - 1]) and text[i - 1] != ".")
        if starts_word and _host(c):
            end = i
            last_dot = None
            while end < n and (_host(text[end]) or (text[end] == "." and end + 1 < n and _host(text[end + 1]))):
                if text[end] == ".":
                    last_dot = end
                end += 1
            word = text[i:end]
            scheme = text.startswith("http://", i) or text.startswith("https://", i)
            dotted = (last_dot is not None and last_dot > i + 1 and text[last_dot + 1 : end] in TLDS) or word.startswith(
                "www."
            )
            # An email address or a member access in code is not a link.
            email = (i > 0 and text[i - 1] == "@") or (end < n and text[end] == "@")
            call = end < n and text[end] == "("
            if (scheme or (dotted and not _at_sign_before(text, i))) and not (email or call):
                stop = end
                while stop < n and _rest(text[stop]):
                    stop += 1
                # Leave trailing punctuation out.
                while stop > end and text[stop - 1] in ".,)!?:;":
                    stop -= 1
                out.append((i, stop))
                i = max(stop, i + 1)
                continue
            i = max(end, i + 1)
        else:
            i += 1
    return out


_OPENERS = {
    "“": "”",
    "„": "“",
    "\xab": "\xbb",
    "「": "」",
    "『": "』",
    "‘": "’",
}


def quoted(text: str) -> list[tuple[int, int]]:
    """The code-point ranges of ``text`` that stand between quotation marks:
    “…”, «…», „…“, 「…」, 『…』, ‘…’, and "…" or '…' when the mark opens and
    closes a stretch of words (not an apostrophe inside a word). At most 300
    UTF-8 bytes each; an unclosed quote quotes nothing."""
    limit = 300
    out: list[tuple[int, int]] = []
    opened: tuple[int, int, str] | None = None  # code point, byte, closing mark
    prev: str | None = None
    n = len(text)
    byte = 0
    for at in range(n):
        c = text[at]
        nxt = text[at + 1] if at + 1 < n else None
        if opened is not None:
            frm, frm_byte, close = opened
            if c == close:
                if c in "\"'’":
                    symmetric = not (prev is not None and is_whitespace(prev)) and not (
                        nxt is not None and is_alphanumeric(nxt)
                    )
                else:
                    symmetric = True
            else:
                symmetric = False
            if symmetric:
                out.append((frm, at))
                opened = None
            elif byte - frm_byte > limit:
                opened = None
        cp = ord(c)
        size = 1 if cp < 0x80 else 2 if cp < 0x800 else 3 if cp < 0x10000 else 4
        if opened is None:
            close = _OPENERS.get(c)
            if close is None and (c == '"' or c == "'"):
                if not (prev is not None and is_alphanumeric(prev)) and nxt is not None and not is_whitespace(nxt):
                    close = c
            if close is not None:
                opened = (at + 1, byte + size, close)
        byte += size
        prev = c
    return out
