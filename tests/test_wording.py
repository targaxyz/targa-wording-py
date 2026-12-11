"""What the package reports (the Rust crate's doc examples and API, in
Python)."""

import pytest

import targa_wording as tw
from targa_unmask import unmask
from targa_wording import CATEGORIES, Confidence, Kind, Options, _matcher, _rules


def test_example():
    text = "My mentor turned $500 into $9,400 in three weeks. Guaranteed 4% daily, DM me on telegram"
    found = tw.find(text)
    assert found[0].label == "investment"
    assert found[0].kind is Kind.WORDING
    assert found[0].confidence is Confidence.HIGH
    assert found[0].has_reason("signal_guarantee")
    assert found[0].has_reason("signal_offplatform")
    assert found[0].reasons[0].code == "wording_investment"
    assert found[0].span.slice(text)

    assert tw.find("Скинь пожалуйста код из смс, он пришел тебе по ошибке")[0].label == "impersonation"
    assert tw.find("Ganhe R$ 300 por dia curtindo vídeos pelo celular, chama no zap")[0].label == "job"
    assert tw.find("转1个eth立返2个，限前100名")[0].label == "giveaway"

    found = tw.find('PSA: nobody will "double your crypto", it\'s a scam. Never send to a giveaway address.')
    assert all(f.confidence is Confidence.LOW for f in found)

    assert tw.find("Our fixed deposit pays 4.1% a year, no guarantees on the fund.") == []


def test_options():
    text = "Easy part-time job: like videos from your phone, $150 a day paid daily, text our HR on WhatsApp"
    options = Options(min_confidence=Confidence.MEDIUM, categories=["job"])
    assert options.categories == ("job",)
    found = tw.find_with(text, options)
    assert [f.label for f in found] == ["job"]
    assert tw.find_with(text, Options(categories="romance")) == []
    assert all(f.confidence >= Confidence.MEDIUM for f in tw.find_with(text, Options(min_confidence="medium")))
    assert tw.find_with(text) == tw.find(text)


def test_fields_count_together():
    headline = "US Army officer on a peacekeeping mission, widower"
    bio = "I rarely come here, text me on hangouts"
    fields = {"display_name": "James", "headline": headline, "bio": bio}
    found = tw.find_fields(fields)
    romance = next(f for f in found if f.label == "romance")
    assert romance.field in ("headline", "bio")
    text = fields[romance.field]
    assert romance.span.slice(text)
    assert tw.find_fields(list(fields.items())) == found
    assert tw.find_fields([]) == []


def test_score_and_signals():
    scores = tw.score("Guaranteed 4% daily profit, DM me on telegram")
    assert scores[0][0] == "investment" and scores[0][1] >= 8
    assert scores == sorted(scores, key=lambda cs: (-cs[1], cs[0]))
    assert tw.score("") == []
    names = [name for name, _ in tw.signals()]
    assert "guarantee" in names and "warning" not in names and "currency" not in names
    assert all(detail for _, detail in tw.signals())


def test_lexicon_sizes():
    assert dict(tw.lexicon_sizes()) == {
        "common": 305,
        "en": 8120,
        "es": 5158,
        "pt": 4644,
        "ru": 4386,
        "zh": 4009,
    }


def test_constants():
    rules = _matcher.get().rules
    assert CATEGORIES == tuple(c.name for c in rules.categories)
    assert tw.MAX_TEXT == 32 * 1024
    assert tw.UNICODE_VERSION == "17.0.0"
    assert tw.__version__ == "0.1.0"


def test_plain_words_need_no_unmasking():
    """The rule loader skips unmasking for runs of ASCII lower-case letters:
    unmasking leaves every such word of the bundled rules as it is."""
    options = _matcher.unmask_options()
    words = set()
    rules = _rules.load(_rules.bundled_texts(), lambda w: (words.add(w), w)[1])
    assert rules.categories
    plain = [w for w in words if _matcher._PLAIN.fullmatch(w)]
    assert len(plain) > 5_000
    assert all(unmask(w, options) == w for w in plain)


def test_wrong_types():
    with pytest.raises(TypeError):
        tw.find_with("text", {"model": False})  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        Options(min_confidence="certain")  # type: ignore[arg-type]
