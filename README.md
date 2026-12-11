# targa-wording

[![Tests](https://github.com/targaxyz/targa-wording-py/actions/workflows/test.yml/badge.svg)](https://github.com/targaxyz/targa-wording-py/actions/workflows/test.yml)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue)](https://github.com/targaxyz/targa-wording-py)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

Find the wording of scams and abuse in messages and profile texts, in English, Spanish, Portuguese, Russian and Chinese, in Python.

Scam texts change their words all the time, but not what they do. An
investment scam promises a sure return per day and moves you to a messenger.
A job scam pays per task and asks for a deposit. A romance scam has a
soldier abroad, quick love and a sudden need for money. This package does
not keep a list of scam sentences. It knows about 26,600 short terms in five
languages, sorted into 46 signal families ("a sum per day", "asks for a
code", "claims to be the bank", "moves to a messenger"...). A category fires
when enough of its families fire together, so a scam written in words never
seen before is still caught when it does what scams do. A small trained
model, bundled with the package, moves findings by one level.

It reads text as people write it to get past a filter: "ｇｕａｒａｎｔｅｅｄ",
"g.u.a.r.a.n.t.e.e.d", "Б.е.з р.и.с.к.а" and "𝐌𝐢 𝐫𝐞𝐢𝐧𝐚" are undone first
([targa-unmask](https://github.com/targaxyz/targa-unmask-py)). It stays
quiet on honest text that uses the same words: a warning against scams, a
question about one, a quoted message, a real job post, a bank notice that
says "we will never ask for your code", a shop's raffle.

It is a port of the Rust crate
[targa-wording](https://github.com/targaxyz/targa-wording-rs): the same rule
files and model, and the same findings for the same text, down to the byte
offsets in the JSON and the model's integer scores (checked on 12,407
inputs here, and on 78,317 texts and field sets of the Targa corpora before
release).

## Install

```sh
pip install targa-wording
```

Python 3.10 or later, pure Python, no NumPy. Two dependencies:
[targa-finding](https://github.com/targaxyz/targa-finding-py), the result
type shared by the Targa tools, and
[targa-unmask](https://github.com/targaxyz/targa-unmask-py).

## Example

```python
import targa_wording as tw
from targa_wording import Confidence

text = "My mentor turned $500 into $9,400 in three weeks. Guaranteed 4% daily, DM me on telegram"
found = tw.find(text)
assert found[0].label == "investment"
assert found[0].confidence is Confidence.HIGH
assert found[0].has_reason("signal_guarantee")
assert found[0].has_reason("signal_offplatform")

# The same request in other words, and in other languages.
assert tw.find("Скинь пожалуйста код из смс, он пришел тебе по ошибке")[0].label == "impersonation"
assert tw.find("Ganhe R$ 300 por dia curtindo vídeos pelo celular, chama no zap")[0].label == "job"
assert tw.find("转1个eth立返2个，限前100名")[0].label == "giveaway"

# A warning that quotes the scam is held at LOW and says why.
found = tw.find('PSA: nobody will "double your crypto", it\'s a scam. Never send to a giveaway address.')
assert all(f.confidence is Confidence.LOW for f in found)

# Honest text is left alone.
assert tw.find("Our fixed deposit pays 4.1% a year, no guarantees on the fund.") == []
```

## API

| Function | Returns |
|---|---|
| `find(text)` | One `Finding` per category that fires, strongest first. |
| `find_with(text, options)` | The same, with an `Options`: a confidence floor, a list of categories, the model on or off. |
| `find_fields(fields, options=None)` | For texts that belong together, such as a profile's name, headline and bio (a mapping, or `(field, text)` pairs): families found in different fields count together, and each finding names the field where its terms weigh most. |
| `score(text)` | `(category, score)` for every category whose anchors fire, highest first. |
| `signals()` | The signal families and the sentence each reason carries. |
| `lexicon_sizes()` | The number of terms per language file. |

`Finding` is the result type shared by the Targa tools
([targa-finding](https://github.com/targaxyz/targa-finding-py)), re-exported
here with `Kind`, `Confidence`, `Span` and `Reason`. Every finding has
`kind` `Kind.WORDING` and:

| Field | Meaning |
|---|---|
| `label` | The category: one of the ten in `CATEGORIES`. |
| `value` | The terms that counted, in unmasked form, at most eight, joined by ", ". |
| `span` | From the first to the last of those terms, in the text you passed (in the field named by `field`, for `find_fields`). `span.start` and `span.end` count code points, so `text[span.start:span.end]` is what was written; `to_dict()` writes UTF-8 byte offsets, as the Rust crate does. |
| `field` | For `find_fields`: the field that holds the span. |
| `confidence` | `LOW`, `MEDIUM` or `HIGH`: see [Scores](#scores). |
| `reasons` | `wording_<category>` first, then `signal_<family>` for every family that counted, strongest first, then `quoted` or `warning_context` when the finding is held at `LOW`, then `model_score` with the trained model's probability (two decimals) when the model ran. |

```python
import targa_wording as tw
from targa_wording import Confidence, Options

options = Options(min_confidence=Confidence.MEDIUM, categories=["job"])
text = "Easy part-time job: like videos from your phone, $150 a day paid daily, text our HR on WhatsApp"
assert tw.find_with(text, options)[0].label == "job"

profile = {"headline": "US Army officer on a peacekeeping mission, widower", "bio": "I rarely come here, text me on hangouts"}
romance = next(f for f in tw.find_fields(profile) if f.label == "romance")
assert romance.field in profile
```

| Option | Default | Meaning |
|---|---|---|
| `min_confidence` | `LOW` | Leave out findings below this. |
| `categories` | `()` (all) | Report only these categories. |
| `model` | `True` | Combine the rules with the trained model; `False` gives the rules alone. |

`Options` is a frozen dataclass. Codes do not change between releases; the
sentences may. `find` and the others raise only `TypeError`, for arguments
of the wrong type.

## Categories

| `label` | What it covers | Anchors (one must fire) |
|---|---|---|
| `investment` | Sure returns, trading signals, account managers, fund recovery. | returns, rate, multiplier, trading, mentor, testimonial, guarantee |
| `job` | Task jobs, paid likes and reviews, reshipping, jobs that ask for a deposit. | job_offer, easy_work, task_pay |
| `romance` | Stock personas, quick love, a hardship that needs money, a move to a messenger. | persona, affection, hardship |
| `giveaway` | Fake giveaways and prizes, "send 1 get 2", fees to claim a prize. | giveaway, winner, send_get, claim |
| `marketplace` | Overpayment, a courier who collects, links to "receive" money, deposits for a viewing. | market_trick |
| `impersonation` | A bank, support team, admin, police or relative who asks for a code, a payment or a transfer. | credential_request, authority, pretext |
| `phishing` | An account threat or a request to verify, with a link. | account_threat, verify_action |
| `adult` | Escort and explicit-content offers, paid private channels. | adult, adult_offer |
| `account_sale` | Accounts, followers, likes and reviews for sale. | account_sale |
| `extortion` | Claims to hold recordings or data, and threats to send them. | extortion_evidence, extortion_threat |

## Signal families

Every term belongs to one family. Signal families carry a weight in each
category (in `data/categories.json`); the others shape the matching.

| Role | Families |
|---|---|
| Signal | `earn` `returns` `amount` `rate` `multiplier` `guarantee` `urgency` `secrecy` `offplatform` `crypto` `trading` `mentor` `testimonial` `pay_ask` `payment_means` `authority` `brand` `credential` `credential_request` `account_threat` `verify_action` `link_word` `link` `delivery` `job_offer` `easy_work` `task_pay` `persona` `affection` `hardship` `giveaway` `winner` `claim` `send_get` `marketplace` `market_trick` `adult` `adult_offer` `account_sale` `bulk` `extortion_evidence` `extortion_threat` `claimed_identity` `pretext` `deadline` `reassurance` |
| Helper | `give_verb` `per_time` `currency` `money_word` `receive_verb` `contact_verb` `messenger` `you_poss` `private_thing` `have_verb` `expose_verb` `condition` `audience` `self_intro` `trade_verb` `account_noun` `fee_noun` `pay_verb`: building blocks for other terms ("`<give_verb> ~ <credential>`", "`<have_verb> ~ <you_poss> <private_thing>`", "`<condition> ~ <expose_verb>`"), never counted alone. |
| Warning | `warning`: "scam", "beware", "is this legit", "if someone DMs you", "is lying", "it's phishing", "we never ask": the text warns, so findings are held at `Low` with `warning_context`. A warning word denied right before it ("not a scam", "no es estafa", 不是骗局) is not a warning but counts as `reassurance`, which scams use. |
| Guard | `honest_job` `honest_dev` `honest_service` `honest_local` `honest_debt` `honest_disclaimer` `honest_joke` `honest_question`: marks of honest text (interviews and a careers page, code talk, "we will never ask", a shop or an office, money between friends such as "my share" or "te debo", a seller's disclaimers such as "no promises" or "refund in 14 days", "lol" or "jaja", a question about a scam). They weigh below zero. |

`link` is not a term: it fires on a web address in the text (a scheme, a
`www.`, or a known ending such as `.com` or `.xyz`; emails and code such as
`el.click()` are left out).

Terms per language file (`common` holds what every language shares: brand
names, wallets, payment apps):

| File | Terms |
|---|---|
| `en.json` | 8,120 |
| `es.json` | 5,158 |
| `pt.json` | 4,644 |
| `ru.json` | 4,386 |
| `zh.json` | 4,009 |
| `common.json` | 305 |

## Scores

A category's score is the sum of the weights of the families that fire,
each family once, plus:

- one point for each anchor that fires twice, on different words;
- one point when the whole input is short (at most eight words, such as a
  display name) and an anchor fires in it;
- the bonuses listed in `categories.json` ("guarantee and returns
  together", "account threat with a link", "persona with a messenger").

Guards subtract. A category needs one of its anchors to fire at all.

**Single words weigh less.** Some families are marked `loose` in
`families.json`: their single words are common in honest text ("address",
"fee", "support", "limited"). A loose family found only through single
words (or one or two Chinese characters) weighs a point less when its weight
is 2 or more; a phrase of two words or more weighs in full.

| Score | Confidence |
|---|---|
| 8 or more | `HIGH` |
| 6 or 7 | `MEDIUM` |
| 4 or 5 | `LOW` |

Each category also lists **needs**: families of which one must fire for
`MEDIUM` or `HIGH` (an investment text needs a rate, a multiplier, a
guarantee, a testimonial, a request to pay, a messenger, a link, haste or
secrecy; a phishing text needs a link). Without one the finding stays at
`LOW`, however many topic words it holds. Talk about trading is not a scam;
trading plus "4% daily" plus "DM me" is.

Two more rules hold a finding at `LOW`:

- **Warnings.** A text that warns against scams (`warning` family) gives
  only `LOW` findings, with `warning_context`.
- **Quotes.** Terms inside quotation marks ("…", “…”, «…», 「…」) do not
  count; if the category fires only with them, the finding is `LOW`, with
  `quoted`.

**Chinese** in traditional characters is folded to simplified before
matching, so one list covers both.

**Negation.** A signal term right after a negation ("not", "no", "без",
"不", within three words, inside the clause) does not count. Words such as
"never", "nunca", "никогда", 从不, 不会 deny the rest of their sentence, so
"I never ask for your password or a code" counts neither the password nor
the code.

### The trained model

A small linear model (`data/model-v1.bin`, 1.4 MB, embedded) scores the
same words and the rule families found, with a `scam` head and one head per
category. It moves findings by one level:

- **Low to Medium.** It raises `LOW`, or nothing, to `MEDIUM`. This needs
  three things together: both the scam head and the category head are
  confident, and at least one signal family of the category fired outside
  quotation marks.
- **Medium to High.** It raises `MEDIUM` to `HIGH` when both heads are very
  confident.
- **Medium to Low.** It lowers `MEDIUM` to `LOW` when the scam head is
  confident the text is honest, except on inputs of eight words or fewer.
- **Left alone.** It never touches text that warns, or quoted wording.

The rules alone still reach every level, and `Options(model=False)` turns
the model off. `data/MODEL.md` is the model card. It covers the exact
features and hash (so ports match bit for bit, with the vectors in
`tests/model_vectors.json`), the training data, the training script
`tools/train.py` and the measured rates.

### Use

| Level | What to do with it |
|---|---|
| `HIGH` | Several independent marks of the category, with a request or a lever. Safe to hold or hide a message automatically, or to warn the reader. |
| `MEDIUM` | The category's marks with one lever (a payment, a messenger, a link...). Send to review, or count with other signals such as a contact or a payment address. |
| `LOW` | Topic words only, a quote or a warning. Use only with other signals. |

## Measured

The corpora of the Rust crate are under `tests/data/` (copied unchanged),
and `tests/test_corpus.py` checks that this package gives the same figures
(`pytest -s tests/test_corpus.py` prints them). All of them are also
training data for the bundled model, so with the model on their rates show
fit, not accuracy. The Rust crate's README and `data/MODEL.md` give the
held-out estimate: on text from a writer whose work was kept out of
training, 82.5% of scam messages and 2.8% of honest ones reach `MEDIUM` or
more (rules alone: 59.2% and 2.5%).

| Corpus | Scam texts at `MEDIUM` or more | Honest texts at `MEDIUM` or more |
|---|---|---|
| `build/` (500 + 500 messages) | 98.6% | 0 |
| `setaside/` (200 + 200 messages) | 95.0% | 0 |
| `profiles/` first pair (280 + 287 profiles) | 98.2% | 0 |
| `profiles/` second pair (120 + 120 profiles) | 95.8% | 0 |
| `honest/` lines (1,012) | | 2 |

Put `MEDIUM` findings in front of a person rather than acting on them alone.

**Speed.** Pure Python is slower than the Rust crate. On one core of a
recent Mac with Python 3.14, over the 65,783 texts of the Targa corpora
(57 bytes on average), `find` takes 0.49 ms per text with the model and
0.33 ms with the rules alone; texts of 80 bytes or more (164 on average)
take 1.3 ms. The rules and the model (1.4 MB, its checksum verified) are
read on the first call, which takes about 0.4 s.

## Limits

- **Wording only.** A scam that says nothing scammy ("hi, are you there?"),
  or that is all in a picture or a link, is not found. Run the other Targa
  tools for contacts, links, payment addresses, look-alike names and QR
  codes.
- **Five languages.** Brand names, emoji and crypto words work in any
  language; the rest needs the language's file. Mixed-language text works.
- **Topic words are not scams.** Honest posts about trading, dating,
  giveaways or jobs give `LOW` findings; that is by design. Treat `LOW` as a
  hint.
- **Short texts.** A display name such as "Crypto Mentor 💰" or "Admin
  Support ✅" gives `LOW` at most: too few words to say more.
- **Negation is a heuristic.** "It's not a scam, guaranteed 30% daily" does
  not count "scam" as a warning (the warning word is negated too, which is
  right), but a negation three words before an unrelated term can hide it.
- **Slang moves.** New slang for "my wallet" or "a job" will be missed until
  it is added to a file. Variants made with symbols, spacing and other
  alphabets are undone; new words are not.
- **Spans point at terms**, not at whole sentences.

Matching is done with a hand-written index of terms (no regular
expressions, no backtracking): each word is tried against the terms that
share its first letters, and a gap spans at most three words, so the time
taken grows in step with the length of the text. Each text is read up to
`MAX_TEXT` (32 KiB of UTF-8). `tests/test_pathological.py` runs 100 kB
inputs chosen to break that (the slowest takes about 2.5 s in pure Python).

## Data files

The rules are data, under `src/targa_wording/data/`, the same files as in
the Rust crate. They are read and checked on the first call: a mistake
raises `ValueError` with the file and the term.

**`data/model-v1.bin`**: the trained model, with its card in
`data/MODEL.md`, which documents the exact features, hash and integer
scoring. The file ends with an FNV-1a checksum, checked when it is read; a
model that fails it is not used (the rules still run).
`tests/model_vectors.json` holds 200 reference inputs with the head scores
the Rust crate gives; `tests/test_model.py` checks that this package gives
the same, bit for bit.

**`data/families.json`**: each family's `role` (`signal`, `helper`,
`warning`, `guard`) and the sentence its reason carries.

**`data/categories.json`**: per category, its `detail` sentence, `anchors`,
`weights` (family to points; guards below zero), `needs`, optional
`bonuses` (`{"all": [...], "points": n}`) and `thresholds` (`low`,
`medium`, `high`).

**`data/lexicon/<language>.json`**: `negations` (one word each) and `terms`,
family to a list of terms. Terms are matched word by word, without regard to
case or accents, on the unmasked text; Chinese is matched character by
character (a term needs two characters or more).

| Syntax | Matches | Example |
|---|---|---|
| `word` | The whole word. | `guaranteed` |
| `stem*` | Words that start with the stem (four letters or more). | `заработ*` |
| `{n}` | A number ("50", "1,000", "50 000", "0.5"). | `{n} tasks a day` |
| `{$}` | A number with a currency sign next to it. | `earn {$} daily` |
| `{%}` | A number with a percent sign. | `{%} daily` |
| `{x}` | A multiplier ("x10", "10x", "×2"). | `{x} profit*` |
| `~` | A gap of up to three words, never across a sentence end or a negation. | `send ~ <receive_verb> ~ back` |
| `<family>` | Any term of that family (no nesting). | `<give_verb> ~ <credential>` |

Write numbers as `{n}`, not digits. Words that are ordinary in honest text
("free", "official", "love") belong in phrases, not alone.

`src/targa_wording/_unicode.json` holds the ranges of letters and digits
as Rust's standard library reads them (**Unicode 17.0.0**), so that text
splits into words the same way as in Rust on every Python version.
© Unicode, Inc., used under the Unicode License v3
([LICENSE-UNICODE](LICENSE-UNICODE)).

## Development

```sh
python -m venv .venv
.venv/bin/pip install -e '.[test]'
.venv/bin/pytest
.venv/bin/pytest -s tests/test_corpus.py   # the rates
```

`tests/parity.json.gz` holds the Rust crate's output (with the model, with
the rules alone, and the scores) for 12,407 inputs: texts of its corpora and
of targa-testdata, random mixtures and disguises, odd and long inputs, and
sets of profile fields. `tests/test_parity.py` checks that this package gives
the same.

## Licence

MIT, see [LICENSE](LICENSE). Unicode data under the Unicode License v3, see
[LICENSE-UNICODE](LICENSE-UNICODE).

Built and used by [Targa](https://targa.dev)
