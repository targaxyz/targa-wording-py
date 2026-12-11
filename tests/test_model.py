"""The bundled model reproduces the reference vectors of the Rust crate
(tests/model_vectors.json, copied unchanged): the integer head scores of 200
inputs and the feature buckets of the first ones, bit for bit."""

import json

import pytest

import targa_wording as tw
from conftest import HERE
from targa_wording import _model, training


def vectors():
    return json.loads((HERE / "model_vectors.json").read_text(encoding="utf-8"))


def parts(vector):
    return [(f[0], f[1]) for f in vector["fields"]]


def test_reference_vectors():
    v = vectors()
    model = _model.bundled_bytes()
    bits = training.bundled_bits()
    assert bits == 17
    assert len(v["vectors"]) == 200
    with_features = 0
    for vector in v["vectors"]:
        scores = training.scores(model, parts(vector))
        assert [name for name, _ in scores] == v["heads"]
        assert [s for _, s in scores] == vector["scores"], vector["fields"]
        if "features" in vector:
            with_features += 1
            assert training.features(parts(vector), bits) == vector["features"]
    assert with_features >= 10


def test_bundled_checksum():
    data = _model.bundled_bytes()
    assert len(data) > 1_000_000
    assert f"{_model.checksum(data[:-4]):08x}" == vectors()["checksum"]
    assert int.from_bytes(data[-4:], "little") == _model.checksum(data[:-4])


def test_a_broken_model_is_refused():
    data = bytearray(_model.bundled_bytes())
    data[100] ^= 1
    with pytest.raises(ValueError):
        _model.parse(bytes(data))
    with pytest.raises(ValueError):
        _model.parse(b"")
    with pytest.raises(ValueError):
        training.scores(b"TWM1", [(None, "hi")])


def test_model_reason_and_switch():
    text = "I'm a widowed engineer on an offshore rig, I feel we are meant to be. Rarely here, text me on WhatsApp"
    with_model = tw.find_with(text, tw.Options())
    assert with_model and all(f.has_reason("model_score") for f in with_model)
    without = tw.find_with(text, tw.Options(model=False))
    assert all(not f.has_reason("model_score") for f in without)


def test_find_with_model_matches_the_bundled_one():
    text = "Guaranteed 4% daily, DM me on telegram"
    assert training.find_with_model(_model.bundled_bytes(), [(None, text)]) == tw.find(text)
