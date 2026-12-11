"""Replays the corpora of the Rust crate (tests/data/, copied unchanged) and
checks the same figures as its tests/corpus.rs. ``pytest -s`` prints them.

With the model on, these corpora are training data: the figures show fit,
not accuracy (see data/MODEL.md).
"""

import pytest

import targa_wording as tw
from conftest import load
from targa_finding import Confidence

LANGS = ("en", "es", "pt", "ru", "zh")
MEDIUM = Confidence.MEDIUM


def counted(found):
    return [f for f in found if not f.has_reason("quoted") and not f.has_reason("warning_context")]


def measure(split):
    r = dict(scams=0, found=0, category=0, medium=0, honest=0, honest_low=0, honest_medium=0)
    for lang in LANGS:
        for entry in load(f"{split}/{lang}_scam.json"):
            found = counted(tw.find(entry["text"]))
            r["scams"] += 1
            r["found"] += bool(found)
            r["category"] += any(f.label in entry["expect"] for f in found)
            r["medium"] += any(f.confidence >= MEDIUM for f in found)
        for entry in load(f"{split}/{lang}_honest.json"):
            found = tw.find(entry["text"])
            r["honest"] += 1
            if any(f.confidence >= MEDIUM for f in found):
                r["honest_medium"] += 1
            elif found:
                r["honest_low"] += 1
    print(split, r)
    return r


def test_build_corpus():
    r = measure("build")
    assert r["honest_medium"] * 100 <= r["honest"]
    # Rust: scams 500, found 99.0%, category 98.8%, medium 98.6%; honest 0 at medium, 88 low.
    assert r == dict(scams=500, found=495, category=494, medium=493, honest=500, honest_low=88, honest_medium=0)


def test_setaside_corpus():
    # Measured once when the rules were done; compared with Rust, not tuned against.
    r = measure("setaside")
    assert r == dict(scams=200, found=194, category=191, medium=190, honest=200, honest_low=28, honest_medium=0)


FIELDS = ("display_name", "username", "headline", "bio")


def profile_findings(entry):
    p = entry["profile"]
    return tw.find_fields([(f, p[f]) for f in FIELDS if isinstance(p.get(f), str)])


@pytest.mark.parametrize(
    "scams, honest, expected",
    [
        ("scam_profiles", "innocent_profiles", (280, 275, 275, 287, 0)),
        ("scam_profiles_2", "innocent_profiles_2", (120, 115, 115, 120, 0)),
    ],
)
def test_profile_corpora(scams, honest, expected):
    scam_entries = load(f"profiles/{scams}.json")
    found = medium = 0
    for e in scam_entries:
        f = counted(profile_findings(e))
        found += bool(f)
        medium += any(x.confidence >= MEDIUM for x in f)
    honest_entries = load(f"profiles/{honest}.json")
    alarms = sum(any(f.confidence >= MEDIUM for f in profile_findings(e)) for e in honest_entries)
    print(scams, found, medium, honest, alarms)
    assert alarms * 100 <= len(honest_entries)
    assert (len(scam_entries), found, medium, len(honest_entries), alarms) == expected


def test_honest_lines():
    lines = [e["text"] for f in ("contacts_innocents", "contacts_innocents_2") for e in load(f"honest/{f}.json")]
    lines += load("honest/links_innocent.json")["lines"]
    alarms = sum(any(f.confidence >= MEDIUM for f in tw.find(line)) for line in lines)
    assert (len(lines), alarms) == (1012, 2)  # Rust: 2 of 1,012
