"""Inputs built to make a careless matcher slow (the Rust crate's
tests/pathological.rs). A text is read up to MAX_TEXT bytes, and every word
is tried only against the terms that share its first letters, so each takes
well under the limit in pure Python."""

import time

import targa_wording as tw

SIZE = 100_000
LIMIT = 10.0  # seconds; leaves room for a slow machine

PIECES = [
    "a", "a ", "1", "1 ", "1x ", "x1 ", "$1 ", "1% ", "1,000 ", "1 000 ", ".", ". ", ",", "\n", '"', "« ",
    "“", "a.com ", "www.", "https://", "一", "不", "😀", "❤️ ", "​", "１",
    "send ", "send me ", "guaranteed ", "profit ", "not ", "never ", "scam ", "investment ", "double your ",
    "code ", "verify your account ", "gana ", "inversión ", "pix ", "ganhe ", "заработок ", "не ", "код ",
    "收益", "转账", "加微信", "稳赚", "send 1 get 2 ", "earn $100 daily ",
]


def fill(piece, size=SIZE):
    return piece * (size // len(piece) + 1)


def test_long_inputs_finish_fast():
    slowest = 0.0
    for piece in PIECES:
        text = fill(piece)
        start = time.perf_counter()
        found = tw.find(text)
        tw.score(text)
        took = time.perf_counter() - start
        slowest = max(slowest, took)
        assert took < LIMIT, (piece, took)
        assert len(found) <= len(tw.CATEGORIES)
        for f in found:
            assert f.span is not None and f.span.slice(text) is not None
            assert f.span.byte_end <= tw.MAX_TEXT + 4
    print(f"slowest {slowest:.2f} s")


def test_many_fields_finish_fast():
    text = fill("guaranteed profit, send me $100 ", 4_000)
    start = time.perf_counter()
    found = tw.find_fields([("bio", text)] * 40)
    assert time.perf_counter() - start < LIMIT * 4
    assert len(found) <= len(tw.CATEGORIES)


def test_one_long_token_of_each_kind():
    for c in "a1一.@я１٣é$%x":
        start = time.perf_counter()
        tw.find(c * SIZE)
        assert time.perf_counter() - start < LIMIT, c


def test_odd_text():
    for text in ["", " ", "\x00", "\ud800", "a\ud800b guaranteed profit", "﻿" * 10, "\U0010ffff"]:
        tw.find(text)
        tw.score(text)
