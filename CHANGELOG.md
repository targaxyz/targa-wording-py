# Changelog

All notable changes to this package. Versions follow [semantic versioning](https://semver.org).

## 0.1.0 (unreleased)

- targa-wording 0.1.0, a port of the Rust crate targa-wording 0.1.0: `find()`, `find_with()` and `find_fields()` return the wording of scams and abuse as `targa_finding.Finding` objects, one per category that fires, in ten categories (investment, job, romance, giveaway, marketplace, impersonation, phishing, adult, account_sale, extortion) and five languages
- 46 signal families and about 26,600 terms, read on unmasked text; warnings, quotes, negations and honest-text guards hold findings at `LOW`
- The trained model `model-v1.bin` (11 heads, 2^17 buckets, integer scores), bundled and checked by its FNV-1a checksum when read; `Options(model=False)` gives the rules alone
- `score()`, `signals()`, `lexicon_sizes()`, `CATEGORIES`, `MAX_TEXT`, `UNICODE_VERSION`
- The Rust crate's rule files, model, reference vectors and corpora: the same model scores on its 200 reference vectors and the same findings on 12,407 inputs, checked by `tests/test_model.py` and `tests/test_parity.py`
