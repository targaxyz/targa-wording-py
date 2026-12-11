"""Every input in parity.json.gz gives exactly the findings the Rust crate
gives, with the model and without it, and the same scores.

parity.json.gz holds the texts of the Rust crate's corpora, texts of
targa-testdata, seeded random mixtures and disguises, odd and long inputs,
and sets of profile fields, each with the Rust crate's output (serde JSON:
spans in UTF-8 bytes). It is written by a small Rust program that calls
targa-wording 0.1.0 from crates.io.
"""

import gzip
import json

import targa_wording as tw
from conftest import HERE


def cases():
    with gzip.open(HERE / "parity.json.gz", "rt", encoding="utf-8") as f:
        return json.load(f)


def run(case):
    rules = tw.Options(model=False)
    if "text" in case:
        text = case["text"]
        return {
            "model": [f.to_dict() for f in tw.find(text)],
            "rules": [f.to_dict() for f in tw.find_with(text, rules)],
            "score": [list(s) for s in tw.score(text)],
        }
    fields = [tuple(f) for f in case["fields"]]
    return {
        "model": [f.to_dict() for f in tw.find_fields(fields)],
        "rules": [f.to_dict() for f in tw.find_fields(fields, rules)],
    }


def test_same_findings_as_rust():
    all_cases = cases()
    assert len(all_cases) > 10_000
    assert sum("fields" in c for c in all_cases) >= 400
    assert sum(bool(c["model"]) for c in all_cases) > 3_000
    bad = []
    for case in all_cases:
        got = run(case)
        want = {k: case[k] for k in got}
        if got != want:
            bad.append((case.get("text", case.get("fields")), want, got))
    report = "\n".join(f"{t!r}\n  rust:   {w}\n  python: {g}" for t, w, g in bad[:10])
    assert not bad, f"{len(bad)} of {len(all_cases)} differ:\n{report}"
