"""Find the wording of scams and abuse in messages and profile texts, in
English, Spanish, Portuguese, Russian and Chinese.

The package does not look for whole scam sentences. It looks for short terms
that belong to signal families (a promised return, a sum per day, a request
for a code, a claim to be the bank, a move to a messenger, haste,
secrecy...), and a category fires when enough of its families fire together.
A small trained model, bundled with the rules, then moves a finding up or
down one level.

A port of the Rust crate targa-wording: the same rule files, the same model
file and the same findings for the same text.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Union

from targa_finding import Confidence, Finding, Kind, Reason, Span
from targa_unmask import Unmasked, unmask_mapped

from . import _matcher, _model
from ._matcher import Hit, links, quoted
from ._rules import GUARD, SIGNAL, WARNING
from ._token import tokens
from ._token import unicode_version as _unicode_version

__all__ = [
    "CATEGORIES",
    "Confidence",
    "Finding",
    "Kind",
    "MAX_TEXT",
    "Options",
    "Reason",
    "Span",
    "UNICODE_VERSION",
    "find",
    "find_fields",
    "find_with",
    "lexicon_sizes",
    "score",
    "signals",
]

__version__ = "0.1.0"

#: The categories, as they appear in a finding's ``label`` and in its reason
#: code ``wording_<category>``.
CATEGORIES: tuple[str, ...] = (
    "investment",
    "job",
    "romance",
    "giveaway",
    "marketplace",
    "impersonation",
    "phishing",
    "adult",
    "account_sale",
    "extortion",
)

#: An input of at most this many words (a display name, a headline) is made
#: of little but its wording: an anchor found in it adds a point.
SHORT = 8

#: The longest text read, in UTF-8 bytes; the rest is not checked. Each part
#: given to :func:`find_fields` has this limit.
MAX_TEXT = 32 * 1024

#: The version of the Unicode data the word splitter uses (that of the Rust
#: crate's compiler, bundled so that every Python version agrees).
UNICODE_VERSION = _unicode_version()

_RANK = {Confidence.LOW: 0, Confidence.MEDIUM: 1, Confidence.HIGH: 2}


@dataclass(frozen=True)
class Options:
    """What to report.

    ``min_confidence`` leaves out findings below it (``LOW`` by default);
    ``categories`` reports only these (empty, the default, reports all);
    ``model`` combines the rules with the trained model (on by default; off,
    the findings are those of the rules alone).
    """

    min_confidence: Confidence = Confidence.LOW
    categories: tuple[str, ...] = ()
    model: bool = True

    def __post_init__(self) -> None:
        if not isinstance(self.min_confidence, Confidence):
            object.__setattr__(self, "min_confidence", Confidence(self.min_confidence))
        if isinstance(self.categories, str):
            object.__setattr__(self, "categories", (self.categories,))
        elif not isinstance(self.categories, tuple):
            object.__setattr__(self, "categories", tuple(self.categories))


def _cut(text: str, limit: int) -> str:
    """The longest prefix of ``text`` of at most ``limit`` UTF-8 bytes that
    ends on a character boundary."""
    if len(text) * 4 <= limit:
        return text
    data = text.encode("utf-8", "surrogatepass")
    if len(data) <= limit:
        return text
    end = limit
    while end > 0 and (data[end] & 0xC0) == 0x80:
        end -= 1
    return data[:end].decode("utf-8", "surrogatepass")


class _Part:
    """One text, read."""

    __slots__ = ("field", "short", "unmasked", "words", "hits")

    def __init__(self, field: str | None, short: bool, unmasked: Unmasked, words: list[str], hits: list) -> None:
        self.field = field
        #: True for a text of at most SHORT words: a name, a title.
        self.short = short
        self.unmasked = unmasked
        #: The words as the model reads them.
        self.words = words
        #: Hits, and whether each stands in quotation marks.
        self.hits: list[tuple[Hit, bool]] = hits


def _read(field: str | None, text: str) -> _Part:
    matcher = _matcher.get()
    unmasked = unmask_mapped(_cut(text, MAX_TEXT), _matcher.unmask_options())
    words = tokens(unmasked.text)
    hits = matcher.hits(words)
    if matcher.link is not None:
        hits.extend(Hit(matcher.link, start, end, False) for start, end in links(unmasked.text))
    short = len(words) <= SHORT
    model_words = [_model.model_word(t.text) for t in words[: _model.MAX_WORDS]]
    quotes = quoted(unmasked.text)
    marked = [(h, any(a <= h.start and h.end <= b for a, b in quotes)) for h in hits]
    return _Part(field, short, unmasked, model_words, marked)


def _model_features(parts: list[_Part], bits: int) -> list[int]:
    families = _matcher.get().rules.families
    words: list[str] = []
    for p in parts:
        words.extend(p.words)
    del words[_model.MAX_WORDS :]
    named = [(families[h.family].name, inside) for p in parts for h, inside in p.hits]
    return _model.features(words, named, bits)


class _Scored:
    """The model's head scores for some parts."""

    __slots__ = ("model", "scores", "few_words")

    def __init__(self, parts: list[_Part], model: _model.Model) -> None:
        self.model = model
        self.scores = model.scores(_model_features(parts, model.bits))
        #: At most SHORT words in all: too short for the model to lower a
        #: finding.
        self.few_words = sum(len(p.words) for p in parts) <= SHORT


class _Fired:
    """The families that fired, and those that fired at least twice in places
    that do not overlap."""

    __slots__ = ("once", "twice", "short", "strong")

    def __init__(self, hits: Iterable[tuple[Hit, bool]]) -> None:
        self.once: set[int] = set()
        self.twice: set[int] = set()
        #: Families found in a short text.
        self.short: set[int] = set()
        #: Families found as a phrase at least once, not only as single words.
        self.strong: set[int] = set()
        ranges = []
        for h, short in hits:
            ranges.append((h.family, h.start, h.end))
            if short:
                self.short.add(h.family)
            if not h.weak:
                self.strong.add(h.family)
        ranges.sort()
        last: tuple[int, int] | None = None  # family, end
        for family, start, end in ranges:
            if last is not None and last[0] == family:
                if start >= last[1]:
                    self.twice.add(family)
                    last = (family, end)
            else:
                self.once.add(family)
                last = (family, end)


def _category_score(category, fired: _Fired) -> int | None:
    once = fired.once
    if not any(a in once for a in category.anchors):
        return None
    # A family found only as single common words weighs a point less.
    total = 0
    for f in once:
        w = category.weight(f)
        total += w - 1 if w >= 2 and f not in fired.strong else w
    # An anchor seen twice, in different words, adds a point.
    total += sum(1 for a in category.anchors if a in fired.twice)
    # So does an anchor that makes up most of a short text.
    if any(a in fired.short for a in category.anchors):
        total += 1
    for every, points in category.bonuses:
        if all(f in once for f in every):
            total += points
    return total


def _level(category, total: int) -> Confidence | None:
    low, medium, high = category.thresholds
    if total >= high:
        return Confidence.HIGH
    if total >= medium:
        return Confidence.MEDIUM
    if total >= low:
        return Confidence.LOW
    return None


class _Outcome:
    """What one category came to over all parts."""

    __slots__ = ("category", "score", "confidence", "held", "families", "quoted_hits", "model_p")

    def __init__(self, category, score, confidence, held, families, quoted_hits, model_p) -> None:
        self.category: int = category
        self.score: int = score
        self.confidence: Confidence = confidence
        #: "quoted" or "warning_context" when the finding is held at LOW.
        self.held: str | None = held
        #: The families that count for this category.
        self.families: set[int] = families
        #: Hits that are not in quotation marks only (or all, when quoted).
        self.quoted_hits: bool = quoted_hits
        #: The model's probability for this category, when the model ran.
        self.model_p: float | None = model_p


def _outcomes(parts: list[_Part], scored: _Scored | None) -> tuple[list[_Outcome], list[tuple[int, int]]]:
    rules = _matcher.get().rules
    # Positions in different parts never overlap: shift them apart. The
    # short-text point goes only to an input that is short as a whole.
    whole_short = all(p.short for p in parts) and sum(1 for p in parts if p.hits) <= 1
    shifted: list[tuple[Hit, bool]] = []
    every: list[tuple[Hit, bool]] = []
    offset = 0
    for part in parts:
        for hit, inside in part.hits:
            moved = Hit(hit.family, hit.start + offset, hit.end + offset, hit.weak)
            every.append((moved, whole_short))
            if not inside:
                shifted.append((moved, whole_short))
        offset += len(part.unmasked.text) + 1
    warned = any(rules.families[h.family].role == WARNING for h, _ in every)
    fired_all = _Fired(every)
    fired_open = _Fired(shifted)
    out: list[_Outcome] = []
    scores: list[tuple[int, int]] = []
    for index, category in enumerate(rules.categories):
        open_score = _category_score(category, fired_open)
        if open_score is not None:
            scores.append((index, open_score))

        def positive(fired: set[int], category=category) -> set[int]:
            return {f for f in fired if category.weight(f) > 0}

        needed = not category.needs or any(f in fired_open.once for f in category.needs)
        level = _level(category, open_score) if open_score is not None else None
        if level is not None:
            confidence = level if needed else Confidence.LOW
            held = None
            if warned:
                confidence, held = Confidence.LOW, "warning_context"
            out.append(_Outcome(index, open_score, confidence, held, positive(fired_open.once), False, None))
        else:
            all_score = _category_score(category, fired_all)
            if all_score is not None and _level(category, all_score) is not None:
                out.append(_Outcome(index, all_score, Confidence.LOW, "quoted", positive(fired_all.once), True, None))
        if scored is not None:
            _combine(out, scored, index, category.name, open_score, positive(fired_open.once), warned)
    return out, scores


def _combine(out, scored: _Scored, index, name, open_score, signals_found, warned) -> None:
    """Combines the rules' outcome for one category with the model: it raises
    LOW (or nothing) to MEDIUM when both the scam head and the category head
    reach their ``raise`` thresholds and a signal family of the category fired
    outside quotation marks; MEDIUM to HIGH when both reach ``high``; it lowers
    MEDIUM to LOW when the scam head is below ``demote``, except on an input
    of at most eight words. A quoted finding or a text that warns is left as
    the rules made it."""
    model = scored.model
    scam, head = model.head("scam"), model.head(name)
    if scam is None or head is None:
        return
    s, c = scored.scores[scam], scored.scores[head]
    scam_head, cat_head = model.heads[scam], model.heads[head]
    p = min(_model.probability(cat_head, c), _model.probability(scam_head, s))
    existing = next((o for o in out if o.category == index), None)
    if warned:
        if existing is not None:
            existing.model_p = p
        return
    raised = s >= scam_head.raise_ and c >= cat_head.raise_
    high = s >= scam_head.high and c >= cat_head.high
    demote = s < scam_head.demote and not scored.few_words
    if existing is not None:
        existing.model_p = p
        if existing.held is None:
            if existing.confidence == Confidence.LOW and raised:
                existing.confidence = Confidence.MEDIUM
            elif existing.confidence == Confidence.MEDIUM and high:
                existing.confidence = Confidence.HIGH
            elif existing.confidence == Confidence.MEDIUM and demote and not raised:
                existing.confidence = Confidence.LOW
    elif raised and signals_found:
        out.append(
            _Outcome(
                index,
                open_score if open_score is not None else 0,
                Confidence.MEDIUM,
                None,
                signals_found,
                False,
                p,
            )
        )


def _finding(parts: list[_Part], outcome: _Outcome) -> Finding:
    rules = _matcher.get().rules
    category = rules.categories[outcome.category]

    def counted(part: _Part) -> list[Hit]:
        hits = [
            h
            for h, inside in part.hits
            if h.family in outcome.families and (outcome.quoted_hits or not inside)
        ]
        hits.sort(key=lambda h: (h.start, h.end))
        return hits

    counted_parts = [counted(p) for p in parts]
    # The part where this category's terms weigh most holds the span.
    best = None
    best_weight = None
    for i, hits in enumerate(counted_parts):
        weight = sum(category.weight(f) for f in {h.family for h in hits})
        if best_weight is None or weight > best_weight:
            best, best_weight = i, weight
    value: list[str] = []
    for part, hits in zip(parts, counted_parts):
        for hit in hits:
            text = part.unmasked.text[hit.start : hit.end]
            if len(value) < 8 and text not in value:
                value.append(text)
    reasons = [Reason(f"wording_{category.name}", category.detail)]
    span = None
    field = None
    if best is not None:
        part = parts[best]
        hits = counted_parts[best]
        if hits:
            span = part.unmasked.original_span(min(h.start for h in hits), max(h.end for h in hits))
        field = part.field
    families = sorted(outcome.families, key=lambda f: (-category.weight(f), rules.families[f].name))
    for f in families:
        family = rules.families[f]
        reasons.append(Reason(f"signal_{family.name}", family.detail))
    if outcome.held == "quoted":
        reasons.append(Reason("quoted", "The wording stands in quotation marks: it is quoted, not used."))
    elif outcome.held is not None:
        reasons.append(
            Reason("warning_context", "The text warns against scams, so the wording is likely quoted, not used.")
        )
    if outcome.model_p is not None:
        reasons.append(
            Reason(
                "model_score",
                f"The trained model gives this text a {outcome.model_p:.2f} probability of being this kind of scam.",
            )
        )
    return Finding(
        kind=Kind.WORDING,
        label=category.name,
        value=", ".join(value),
        span=span,
        field=field,
        confidence=outcome.confidence,
        reasons=tuple(reasons),
    )


def _run(parts: list[tuple[str | None, str]], options: Options, model: _model.Model | None) -> list[Finding]:
    read = [_read(field, text) for field, text in parts]
    scored = _Scored(read, model) if model is not None else None
    outcomes, _ = _outcomes(read, scored)
    rules = _matcher.get().rules
    lowest = _RANK[options.min_confidence]
    wanted = set(options.categories)
    outcomes = [
        o
        for o in outcomes
        if _RANK[o.confidence] >= lowest and (not wanted or rules.categories[o.category].name in wanted)
    ]
    outcomes.sort(key=lambda o: (-_RANK[o.confidence], -o.score, o.category))
    return [_finding(read, o) for o in outcomes]


def _options(options: Options | None) -> Options:
    if options is None:
        return Options()
    if not isinstance(options, Options):
        raise TypeError(f"options must be targa_wording.Options, not {type(options).__name__}")
    return options


def find(text: str) -> list[Finding]:
    """The scam and abuse wording in ``text``, with the default options: one
    finding per category that fires, strongest first.

    Each finding has ``kind`` ``Kind.WORDING``, ``label`` set to the category,
    ``value`` set to the terms that counted (in plain, unmasked form, at most
    eight, joined by ", "), a span from the first to the last of those terms
    in ``text``, and reasons: ``wording_<category>``, then ``signal_<family>``
    for each family that counted, strongest first, then ``quoted`` or
    ``warning_context`` when the finding is held at ``LOW``, then
    ``model_score`` when the model ran.

    Reads at most :data:`MAX_TEXT` bytes. Linear in the length of the text.
    """
    return find_with(text, None)


def find_with(text: str, options: Options | None = None) -> list[Finding]:
    """:func:`find`, with :class:`Options`."""
    opts = _options(options)
    return _run([(None, text)], opts, _model.bundled() if opts.model else None)


Fields = Union[Mapping[str, str], Iterable[tuple[str, str]]]


def find_fields(fields: Fields, options: Options | None = None) -> list[Finding]:
    """The wording of several texts that belong together, such as the fields
    of a profile: a mapping of field name to text, or ``(field name, text)``
    pairs. Families that fire in different fields count together, so a
    persona in the headline and a request in the bio make one romance
    finding. Each finding has ``field`` set to the part where its terms weigh
    most, and its span counts in that part."""
    opts = _options(options)
    pairs = list(fields.items()) if isinstance(fields, Mapping) else [(f, t) for f, t in fields]
    return _run([(f, t) for f, t in pairs], opts, _model.bundled() if opts.model else None)


def score(text: str) -> list[tuple[str, int]]:
    """The score of every category whose anchors fire in ``text``, highest
    first: the sum of the weights of the families that fire, outside
    quotation marks, plus bonuses. Compare it with the thresholds in the
    README. A warning against scams does not change the score (it holds the
    finding at ``LOW``)."""
    rules = _matcher.get().rules
    _, scores = _outcomes([_read(None, text)], None)
    scores.sort(key=lambda cs: (-cs[1], cs[0]))
    return [(rules.categories[c].name, s) for c, s in scores]


def signals() -> list[tuple[str, str]]:
    """The signal families, as they appear in reason codes
    ``signal_<family>``, with the sentence each reason carries. Helper,
    warning and guard families are left out: they never appear as a signal."""
    rules = _matcher.get().rules
    return [(f.name, f.detail) for f in rules.families if f.role == SIGNAL]


def lexicon_sizes() -> list[tuple[str, int]]:
    """The terms of the bundled lexicon for each language file (``common``
    holds those shared by every language)."""
    return list(_matcher.get().rules.counts)


def _explain(text: str) -> list[tuple[str, str]]:
    """The families found in ``text`` and the words behind each: for debugging
    rules. Not part of the stable API."""
    rules = _matcher.get().rules
    part = _read(None, text)
    return [
        (rules.families[h.family].name, part.unmasked.text[h.start : h.end] + (" (quoted)" if inside else ""))
        for h, inside in part.hits
    ]


_ = GUARD  # the roles are listed in _rules
