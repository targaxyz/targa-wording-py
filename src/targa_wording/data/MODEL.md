# Model card: model-v1

`data/model-v1.bin` is a small linear model that targa-wording combines with
its rules. It is a review aid: it moves a finding up or down one level. It
does not decide on its own, and a finding is not a verdict.

## What it is

- **Kind.** Logistic regression, one-vs-rest. There are 11 heads: `scam`,
  plus one for each of the ten categories.
- **Inputs.** Hashed features of the same unmasked words the rules read,
  plus the rule families found in the text.
- **Size.** 2^17 buckets × 11 heads of int8 weights, with a per-head scale:
  1,442,128 bytes.
- **Speed.** Scoring is one pass over the text and a sum of small integers
  per head. Its allocations grow with the input (at most 1,024 words are
  read), never with the vocabulary.
- **Switch.** `Options::model(false)` gives the rules alone, as in
  earlier versions.

## How a score is computed (for ports)

Everything up to the head scores is integer arithmetic. A port that follows
these steps gets the same scores bit for bit. `tests/model_vectors.json`
holds 200 inputs with their expected scores, and the first 20 also list
their feature buckets.

1. **Words.** Each field is cut to 32 KiB, unmasked (targa-unmask, thorough
   options) and split into words as the rules do:
   - lower case, accents and disguises undone;
   - traditional Chinese folded to simplified;
   - one Chinese character per word.

   ASCII digits become `0`. The words of all fields are taken in order, at
   most 1,024 in all.
2. **Features.** Each feature is hashed with FNV-1a 32. The seed is the
   standard offset basis `0x811C9DC5`, with prime `0x01000193`. The hash
   runs over one tag byte, then the UTF-8 bytes of the feature:

   | Tag | Feature |
   |---|---|
   | 1 | Every run of 1 to 4 characters (Unicode scalars) of `" " + words joined by " " + " "` |
   | 2 | Every word |
   | 3 | Every two neighbouring words, joined by one space |
   | 4 | The name of every rule family found outside quotation marks |
   | 5 | The name of every rule family found inside them |

3. **Bucket.** The bucket is `((h >> bits) ^ h) & (2^bits − 1)`, with
   `bits` = 17. Each distinct bucket counts once.
4. **Head score.** `bias + Σ weight[head][bucket]` over the active buckets,
   as a signed 32-bit integer (int8 weights).
5. **Decisions** compare head scores with integer thresholds stored in the
   file, so no floating point is involved.
6. **Probability.** The `model_score` reason shows the probability
   `1 / (1 + exp(−score × scale))`, in 64-bit floating point and rounded to
   two decimals. It takes the smaller of the scam head and the category
   head. It is for people to read and is never used to decide.

## How it is combined with the rules

The rule is the same for each category:

- **Raise Low to Medium.** The model can raise a `Low` finding, or a
  category that found nothing, to `Medium`. This needs all of:
  - the scam head at or above its `raise` threshold (probability 0.85);
  - the category head at or above its own (0.50);
  - at least one signal family of that category found outside quotation
    marks.

  The model never invents wording that no rule saw. Persona-only romance
  profiles become reachable this way.
- **Raise Medium to High.** Both heads must reach their `high` thresholds
  (0.95 and 0.80).
- **Lower Medium to Low.** This happens when the scam head is below its
  `demote` threshold (0.50), except on inputs of eight words or fewer, which
  are too short to judge.
- **Left as the rules made them.** Text that warns against scams, and quoted
  wording.
- **Rules alone still reach every level.** Guards still subtract before any
  of this.

## File layout (version 1, little endian)

| Field | Bytes |
|---|---|
| Magic `TWM1` | 4 |
| Version (1), hash bits, number of heads | 1 + 1 + 1 |
| Hash seed (`0x811C9DC5`) | 4 |
| Per head: name length, name (UTF-8), scale (f32), bias, raise, high, demote (i32 each) | 1 + n + 4 + 16 |
| Weights, head after head, 2^bits int8 each | heads × 2^bits |
| FNV-1a 32 checksum of everything before it (no tag byte) | 4 |

The crate refuses a file with another magic, version or seed, a bad size,
or a checksum that does not match.

## Training

- **Script.** `tools/train.py`, with Python 3.12 and the pinned versions in
  `tools/requirements.txt` (numpy, scipy).
- **Method.** L2-penalised logistic regression (penalty 3.0), with balanced
  class weights for each head, fitted by L-BFGS. It starts from zero, with
  at most 300 iterations. Examples are sorted by source and id, and nothing
  is random. The same data gives the same bytes; this was checked by
  training twice.
- **Quantisation.** Weights are rounded to int8 with
  `scale = max |w| / 127`. Features come from `examples/model_tool.rs`, so
  Python never re-implements the tokenizer.

```
python3 tools/dataset.py data.jsonl DIR...
python3 tools/train.py train data.jsonl data/model-v1.bin
python3 tools/vectors.py
```

## Data

All of the data is written by hand for testing and training. It is
fictional and synthetic: made-up people and brands, placeholder phone
numbers, example domains, and demo handles.

| Source | Messages, scam / honest | Profiles, scam / honest |
|---|---|---|
| A training corpus from one writer, five languages, weighted toward romance and account sales (about 10% of its Chinese is traditional) | 5,000 / 5,000 | 1,500 / 1,500 |
| `tests/build/` (the rules' building corpus) | 405 / 452 | 95 / 48 |
| `tests/setaside/` | 160 / 180 | 40 / 20 |
| `tests/profiles/` (from targa-testdata) | – | 400 / 407 |
| `tests/honest/` (honest lines of targa-testdata: prices, numbers, links) | 0 / 1,012 | – |
| A second writer's set (v2), five languages | 600 / 600 | 300 / 300 |
| A third writer's set (v3), five languages | 600 / 600 | 300 / 300 |
| **Total: 19,819** | 6,765 / 7,844 | 2,635 / 2,575 |

- **Languages:** English 6,168, Chinese 3,430, Russian 3,423, Spanish 3,399,
  Portuguese 3,399.
- **Labels:** scam or honest, and for scams one of the ten categories.
- **Wallets:** wallet addresses in the data have valid checksums.

## Measured

Figures are wording at `Medium` or more, with the rules alone shown as
"rules → model".

### Five folds, grouped by source

The checking data is everything but v3: 18,019 texts. A source file is
never split across training and checking, with one exception. Files of
more than 1,000 texts (the training corpus) are cut into five groups by a
CRC-32 of the id, so that no fold lacks a whole kind of text. These folds
chose the settings: 2^17 buckets, penalty 3.0, and the thresholds above.

| | Scam at medium+ | Honest at medium+ |
|---|---|---|
| Messages | 41.7% → 64.5% | 3.0% → 2.8% |
| Profiles | 44.8% → 70.4% | 3.0% → 1.8% |

The training corpus is harder than the other sets: the rules alone find
only 42% of its scam messages.

- **By language, messages (scam / honest):**
  - en 66.6% / 2.1%
  - es 64.5% / 2.4%
  - pt 63.0% / 3.7%
  - ru 63.0% / 3.3%
  - zh 64.0% / 3.1%
- **By category, messages:**
  - phishing 79%, giveaway 78%, account_sale 74%, job 72%
  - extortion 62%, impersonation 63%, adult 61%, marketplace 64%
  - investment 57%, romance 39%

### Unseen writer

Trained on everything but v3, checked once on v3 with the final settings.

| | Scam at medium+ | Honest at medium+ |
|---|---|---|
| Messages | 59.2% → 82.5% | 2.5% → 2.8% |
| Profiles | 63.7% → 81.0% | 2.3% → 0.3% |

- **By language, messages (scam / honest):**
  - en 84.5% / 2.5%
  - es 88.0% / 2.0%
  - pt 81.0% / 2.0%
  - ru 75.0% / 4.0%
  - zh 82.0% / 4.0%
- **By category, messages:**
  - account_sale 50/60, adult 56/60, extortion 45/60, giveaway 57/60
  - impersonation 49/60, investment 50/60, job 50/60
  - marketplace 44/60, phishing 56/60, romance 38/60
- **Through the targa bundle:**
  - Messages: wording or a payment detail at medium or more for 86.0% of
    scam messages and 2.8% of honest ones.
  - Profiles: risk medium or more for 81.0% of scam profiles and 0.3% of
    honest ones.
- **Without the training corpus** (the first model, trained on 6,819
  texts): messages 72.5% / 2.0%, profiles 73.3% / 2.0%. Through the bundle,
  scam messages 75.8%, and scam profile risk 75.3% / 4.0% honest.

### The shipped model

It is trained on all the data above, v3 included, so the corpora in
`tests/` are training data. Their rates in `cargo test` show fit, not
accuracy.

## Limits and intended use

- **Few writers.** The model has seen 19,819 examples from four writers. It
  learns their style as well as the scams'. On text unlike its training data
  it helps less, and the unseen-writer check shows by how much.
- **It can be wrong both ways.** It lowers some honest alarms and raises some
  honest texts. Use `Medium` to send something for review and `High` to
  warn. Do not ban on a finding alone.
- **No personal data.** It was not trained on real user messages and does
  not learn from use.
