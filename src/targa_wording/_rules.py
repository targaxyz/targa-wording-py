"""Reads and checks the rule files under ``data/``: the signal families, the
categories that weigh them, and one lexicon per language. The same files and
the same checks as the Rust crate."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from importlib.resources import files

from ._token import is_han, split_whitespace, tokens

SIGNAL, HELPER, WARNING, GUARD = "signal", "helper", "warning", "guard"

# Pieces of a term: (kind, argument).
WORD, PREFIX, NUMBER, MONEY, PERCENT, MULT, GAP_PIECE, REF = range(8)

#: The most words a ``~`` skips.
GAP = 3

#: The shortest stem a ``stem*`` word may have, in characters.
MIN_STEM = 4

_SLOTS = {"{n}": (NUMBER, None), "{$}": (MONEY, None), "{%}": (PERCENT, None), "{x}": (MULT, None)}


class RuleError(ValueError):
    """A rule file is broken."""


@dataclass
class Family:
    name: str
    role: str
    detail: str
    loose: bool


@dataclass
class Category:
    name: str
    detail: str
    anchors: list[int]
    weights: dict[int, int]
    bonuses: list[tuple[list[int], int]]
    needs: list[int]
    thresholds: tuple[int, int, int]

    def weight(self, family: int) -> int:
        return self.weights.get(family, 0)


@dataclass
class Term:
    pieces: tuple[tuple[int, object], ...]
    family: int
    composite: bool


@dataclass
class Rules:
    families: list[Family] = field(default_factory=list)
    categories: list[Category] = field(default_factory=list)
    terms: list[Term] = field(default_factory=list)
    negations: list[str] = field(default_factory=list)
    languages: list[str] = field(default_factory=list)
    counts: list[tuple[str, int]] = field(default_factory=list)
    _by_name: dict[str, int] = field(default_factory=dict)

    def family(self, name: str) -> int | None:
        return self._by_name.get(name)


def _number(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if float(value) != int(value) or abs(value) >= 1000:
        return None
    return int(value)


def _version(doc: dict) -> None:
    v = doc.get("version")
    if isinstance(v, bool) or v != 1:
        raise RuleError('"version" must be 1')


def _strings(doc: dict, key: str) -> list[str]:
    value = doc.get(key)
    if value is None:
        return []
    if not isinstance(value, list) or not all(isinstance(s, str) for s in value):
        raise RuleError(f'"{key}" must be a list of strings')
    return value


def _snake(name: str) -> bool:
    return bool(name) and all("a" <= c <= "z" or c == "_" for c in name)


def _read_families(rules: Rules, doc: dict) -> None:
    _version(doc)
    for name, value in (doc.get("families") or {}).items():
        if not _snake(name):
            raise RuleError(f'"{name}" must be lower case with underscores')
        role = value.get("role")
        if role not in (SIGNAL, HELPER, WARNING, GUARD):
            raise RuleError(f'"{name}" needs a role: signal, helper, warning or guard')
        detail = value.get("detail")
        if not isinstance(detail, str):
            raise RuleError(f'"{name}" needs a "detail" sentence')
        rules._by_name.setdefault(name, len(rules.families))
        rules.families.append(Family(name, role, detail, value.get("loose") is True))
    if not rules.families:
        raise RuleError("no families")


def _family_list(rules: Rules, value: object, what: str) -> list[int]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise RuleError(f"{what} must be a list of family names")
    out = []
    for item in value:
        if not isinstance(item, str):
            raise RuleError(f"{what} must hold only strings")
        f = rules.family(item)
        if f is None:
            raise RuleError(f'{what}: no family "{item}"')
        out.append(f)
    return out


def _read_categories(rules: Rules, doc: dict) -> None:
    _version(doc)
    for name, value in (doc.get("categories") or {}).items():
        if not _snake(name):
            raise RuleError(f'"{name}" must be lower case with underscores')
        detail = value.get("detail")
        if not isinstance(detail, str):
            raise RuleError(f'"{name}" needs a "detail" sentence')
        anchors = _family_list(rules, value.get("anchors"), f'"{name}"."anchors"')
        if not anchors:
            raise RuleError(f'"{name}" needs at least one anchor')
        weights: dict[int, int] = {}
        for family, weight in (value.get("weights") or {}).items():
            f = rules.family(family)
            if f is None:
                raise RuleError(f'"{name}"."weights": no family "{family}"')
            w = _number(weight)
            if w is None:
                raise RuleError(f'"{name}"."weights"."{family}" must be a whole number')
            role = rules.families[f].role
            if role in (HELPER, WARNING):
                raise RuleError(f'"{name}": "{family}" is a {role} and has no weight')
            if (role == GUARD) != (w < 0):
                raise RuleError(f'"{name}"."weights"."{family}": guards weigh below zero, signals above')
            weights.setdefault(f, w)
        for a in anchors:
            if weights.get(a, 0) <= 0:
                raise RuleError(f'"{name}": the anchor "{rules.families[a].name}" needs a weight')
        needs = _family_list(rules, value.get("needs"), f'"{name}"."needs"')
        bonuses = []
        for item in value.get("bonuses") or []:
            every = _family_list(rules, item.get("all"), f'"{name}"."bonuses"')
            points = _number(item.get("points"))
            if points is None:
                raise RuleError(f'"{name}"."bonuses" needs "points"')
            if len(every) < 2:
                raise RuleError(f'"{name}"."bonuses": a bonus needs two families or more')
            bonuses.append((every, points))
        thresholds = []
        for level in ("low", "medium", "high"):
            t = _number((value.get("thresholds") or {}).get(level))
            if t is None:
                raise RuleError(f'"{name}"."thresholds"."{level}" is missing')
            thresholds.append(t)
        low, medium, high = thresholds
        if not (0 < low <= medium <= high):
            raise RuleError(f'"{name}": thresholds must rise: 0 < low <= medium <= high')
        rules.categories.append(Category(name, detail, anchors, weights, bonuses, needs, (low, medium, high)))
    if not rules.categories:
        raise RuleError("no categories")


def pattern(rules: Rules, term: str, normalize: Callable[[str], str]) -> tuple[tuple[int, object], ...]:
    """Reads one term: words separated by spaces, ``stem*``, ``{n}``, ``{$}``,
    ``{%}``, ``{x}``, ``~`` and ``<family>``."""
    pieces: list[tuple[int, object]] = []
    for word in split_whitespace(term):
        if word == "~":
            pieces.append((GAP_PIECE, None))
            continue
        if len(word) >= 2 and word[0] == "<" and word[-1] == ">":
            name = word[1:-1]
            f = rules.family(name)
            if f is None:
                raise RuleError(f"no family <{name}>")
            pieces.append((REF, f))
            continue
        prefix = word.endswith("*")
        if prefix:
            word = word[:-1]
        rest = word
        parts: list[tuple[str, tuple[int, object] | None]] = []
        while "{" in rest:
            opened = rest.index("{")
            slot = _SLOTS.get(rest[opened : opened + 3])
            if slot is None:
                raise RuleError(f'"{rest}" holds an unknown {{...}}')
            parts.append((rest[:opened], slot))
            rest = rest[opened + 3 :]
        parts.append((rest, None))
        last_part = len(parts) - 1
        for i, (text, slot) in enumerate(parts):
            if any(c in text for c in "{}*~<>"):
                raise RuleError(f'"{text}" holds a stray mark')
            found = tokens(normalize(text))
            for j, token in enumerate(found):
                if token.number:
                    raise RuleError("write numbers as {n}")
                if prefix and i == last_part and j + 1 == len(found):
                    if len(token.text) < MIN_STEM or any(is_han(c) for c in token.text):
                        raise RuleError(f'the stem "{token.text}" is shorter than {MIN_STEM} letters')
                    pieces.append((PREFIX, token.text))
                else:
                    pieces.append((WORD, token.text))
            if prefix and i == last_part and not found:
                raise RuleError("a * must follow a word")
            if slot is not None:
                pieces.append(slot)
    if not pieces:
        raise RuleError("the term is empty")
    if pieces[0][0] == GAP_PIECE or pieces[-1][0] == GAP_PIECE:
        raise RuleError("a term cannot start or end with ~")
    if any(a[0] == GAP_PIECE and b[0] == GAP_PIECE for a, b in zip(pieces, pieces[1:])):
        raise RuleError("two ~ in a row")
    if len(pieces) == 1 and pieces[0][0] == WORD and any(is_han(c) for c in str(pieces[0][1])):
        raise RuleError("a Chinese term needs two characters or more")
    return tuple(pieces)


def _language(rules: Rules, file: str, doc: dict, normalize: Callable[[str], str]) -> None:
    _version(doc)
    language = doc.get("language")
    if not isinstance(language, str):
        raise RuleError('"language" is missing')
    if f"lexicon/{language}.json" != file:
        raise RuleError(f'"language" is "{language}" but the file is {file}')
    rules.languages.append(language)
    for word in _strings(doc, "negations"):
        found = tokens(normalize(word))
        if len(found) != 1 or found[0].number:
            raise RuleError(f'negation "{word}" must be one word')
        rules.negations.append(found[0].text)
    count = 0
    for name, items in (doc.get("terms") or {}).items():
        family = rules.family(name)
        if family is None:
            raise RuleError(f'"terms"."{name}" is not in families.json')
        if not isinstance(items, list):
            raise RuleError(f'"terms"."{name}" must be a list of terms')
        for item in items:
            if not isinstance(item, str):
                raise RuleError(f'"terms"."{name}" must hold only strings')
            try:
                pieces = pattern(rules, item, normalize)
            except RuleError as e:
                raise RuleError(f'"{name}" term "{item}": {e}') from None
            composite = any(p[0] == REF for p in pieces)
            rules.terms.append(Term(pieces, family, composite))
            count += 1
    rules.counts.append((language, count))


def load(texts: dict[str, str], normalize: Callable[[str], str]) -> Rules:
    """Reads the rule files (name relative to ``data/``, and contents)."""
    rules = Rules()

    def doc(name: str) -> dict:
        if name not in texts:
            raise RuleError(f"{name} is missing")
        return json.loads(texts[name])

    try:
        _read_families(rules, doc("families.json"))
    except RuleError as e:
        raise RuleError(f"families.json: {e}") from None
    try:
        _read_categories(rules, doc("categories.json"))
    except RuleError as e:
        raise RuleError(f"categories.json: {e}") from None
    for name in sorted(n for n in texts if n.startswith("lexicon/")):
        try:
            _language(rules, name, json.loads(texts[name]), normalize)
        except RuleError as e:
            raise RuleError(f"{name}: {e}") from None
    if not rules.languages:
        raise RuleError("no lexicon files")
    # A family that <...> refers to must hold only plain terms, so that
    # matching takes two passes and never recurses.
    composite_families = {t.family for t in rules.terms if t.composite}
    for term in rules.terms:
        for kind, arg in term.pieces:
            if kind == REF and arg in composite_families:
                raise RuleError(
                    f'a term of "{rules.families[term.family].name}" refers to '
                    f"<{rules.families[arg].name}>, which itself has terms with <...>"  # type: ignore[index]
                )
    # The same term twice in a family (accented and plain spellings fold
    # together) is kept once.
    seen: set = set()
    kept = []
    for t in rules.terms:
        key = (t.family, t.pieces)
        if key not in seen:
            seen.add(key)
            kept.append(t)
    rules.terms = kept
    rules.negations = sorted(set(rules.negations))
    return rules


def bundled_texts() -> dict[str, str]:
    """The rule files shipped in the package."""
    data = files("targa_wording").joinpath("data")
    out = {}
    for name in ("families.json", "categories.json"):
        out[name] = data.joinpath(name).read_text(encoding="utf-8")
    for entry in data.joinpath("lexicon").iterdir():
        if entry.name.endswith(".json"):
            out[f"lexicon/{entry.name}"] = entry.read_text(encoding="utf-8")
    return out
