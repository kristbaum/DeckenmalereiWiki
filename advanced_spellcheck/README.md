# Advanced Spellcheck — finding trivial and complex errors in the CbDD texts

Automated proofreading of the *Corpus der barocken Deckenmalerei in Deutschland* (CbDD)
texts in [`sources/entities.json`](../sources/entities.json). Every article is sent
through the [OpenRouter](https://openrouter.ai) API and the findings are written into
CSV files shaped like the manually maintained `Korrekturmeldungen_Datenbank.csv`, so
both can be merged into one editorial sheet.

The script produces **review candidates, not corrections**. It never touches the
database, and it never fills the `Quelle` column: a model citing literature for a
Baroque ceiling is guessing.

## Usage

```bash
echo 'OPENROUTER_API_KEY=sk-or-...' > ../.env        # or export it

uv run python advanced_spellcheck/spellcheck.py --build-glossary   # once, then prune
uv run python advanced_spellcheck/spellcheck.py --task simple --test --dry-run
uv run python advanced_spellcheck/spellcheck.py --task simple --test
uv run python advanced_spellcheck/spellcheck.py --task simple
uv run python advanced_spellcheck/spellcheck.py --task complex
```

| Option | Effect |
| ------ | ------ |
| `--task simple\|complex\|both` | which pass to run (default `simple`) |
| `--test` | seeded random sample, written to a separate per-model CSV |
| `--test-size N` / `--seed N` | sample size (default 10) and seed (default 42) |
| `--min-sections N` | only sample articles with N+ sections (default 4 for `complex`, 1 for `simple`) |
| `--label TAG` | tag a test run, to compare two settings of the same model |
| `--dry-run` | build every prompt, print request count and live-priced cost, send nothing |
| `--model ID` | override the model |
| `--limit N` | process only the first N articles |
| `--workers N` | articles in flight in parallel (default 8) |
| `--token-budget N` | text tokens per request (default 6000; ×3 for `complex`) |
| `--no-glossary` | send no glossary |
| `--show-prompts` / `--no-show-prompts` | print prompts and raw answers (on by default under `--test`) |
| `--build-glossary` | rebuild `glossary.txt` from the corpus |

`--test` runs are isolated: findings go to `Korrekturmeldungen_Datenbank_llm_*_test_{model}[_{label}].csv`
with their own progress file, so a pilot never lands in the editorial sheet and never
causes the real run to skip articles. Under `--test` every prompt and every untouched
answer is printed (one worker, so output does not interleave) — that is how a pilot is
judged.

## Layout

`spellcheck.py` is only the command line; the pipeline is the `checker` package.

| Module | Holds |
| ------ | ----- |
| [`config.py`](checker/config.py) | paths, default models, prices, constants |
| [`corpus.py`](checker/corpus.py) | HTML → plain text, quotation masking, `Article`/`Section`, sampling |
| [`chunking.py`](checker/chunking.py) | packing sections into requests of a bounded size |
| [`glossary.py`](checker/glossary.py) | deriving and loading the domain vocabulary |
| [`prompts.py`](checker/prompts.py) | system prompts, user prompt, relevant-term selection |
| [`client.py`](checker/client.py) | credentials, requests, retries, pricing, response parsing |
| [`validation.py`](checker/validation.py) | checking findings against the text that was sent |
| [`output.py`](checker/output.py) | deduplicated, crash-safe CSV and resume bookkeeping |
| [`run.py`](checker/run.py) | driving a pass, cost estimate, reporting |

## The two passes

**`simple`** — spelling, typos, punctuation, German typography, leftover markup,
inconsistent spelling of a name within one article. `temperature = 0`, no reasoning.
Output: `Korrekturmeldungen_Datenbank_llm_einfach.csv`.

**`complex`** — unclear sentences, internal contradictions, references to figures or
ground plans that are not present, unexplained abbreviations, style. Gets a 3× token
budget so whole articles fit in one request; contradictions are only visible across
sections. Output: `Korrekturmeldungen_Datenbank_llm_complex.csv`.

Each pass is told explicitly that the other one's territory is out of scope.

## Model

**`google/gemma-4-31b-it` for both passes** ($0.09 / $0.34 per M tokens), overridable
with `--model`.

Chosen by pilot on 15 articles, same seed, hand-checked — not by reputation:

| Model | Findings | Precision | Cost / 15 articles |
| ----- | -------- | --------- | ------------------ |
| **`google/gemma-4-31b-it`** | 45 | **~70–75 %** | $0.01 |
| `mistralai/mistral-small-3.2-24b-instruct` | 41 | ~30 % | $0.01 |
| `openai/gpt-oss-120b` | 8 | ~50 %, poor recall | $0.03 |
| `qwen/qwen3-30b-a3b-instruct-2507` | 1 | unusable | $0.00 |

Gemma finds errors the others miss (`Erfingerfeld`→`Eringerfeld`, `belgeiten`→`begleiten`,
`Hof-und Gartenseite`→`Hof- und`, `trägt ein rote`→`ein rotes`) and produced none of the
trailing-punctuation noise that made up a third of Mistral's output. The reasoning model
failed in the way that matters most here: `gpt-oss-120b` confidently "corrected" real
art-historical vocabulary — `Mauresken`→`Mauern`, `geohrten`→`geölten` — at three times
the price.

### Cost of a full run

Measured with `--dry-run`, which builds every prompt for real (all 1 366 articles,
glossary included) rather than approximating:

| Pass | Requests | Prompt tokens | Assumed output | Cost |
| ---- | -------- | ------------- | -------------- | ---- |
| `simple` | 2 148 | ~8.6 M | 9 % of prompt | **~$1.04** |
| `complex` | 1 526 | ~8.0 M | 150 % of prompt | **~$4.80** |
| both | 3 674 | ~16.6 M | | **~$5.84** |

The two passes differ by a factor of five for one reason: reasoning. The simple pass
answers with about 9 % of the prompt in tokens; the complex pass runs at
`--reasoning medium` and Gemma 4 returned 13 400 tokens on an 8 800-token prompt — it
writes more than it reads, and output costs nearly four times input. `--reasoning low`
is the lever if that matters; `--dry-run` reprices it before you commit.

Inference is still not the real constraint — editorial review time is.

## How the known problems are handled

Precision on the first pilot was ~19 %. It is now ~80 %, and only the last of these
steps was a model change.

**Findings are checked against the text that was sent.** The model is given the text, so
every claim it makes is verifiable. A finding is discarded when the quoted passage does
not occur in the text (hallucination — the first pilot reported a typo `ehmalige` that
appears nowhere in the corpus), when the suggestion is identical to the quote (a
"correction" that changes nothing, with an invented justification — 10 of the first 26
findings), when the only difference is a trailing full stop (sections are split on block
elements, so captions and dates legitimately end without one), when the quote contains a
URL, or when it contains a `[ZITAT]` placeholder. Comparison tolerates re-rendered
quotation marks and dashes, so sound findings survive.

**Historical orthography and inscriptions.** Quoted passages longer than 40 characters
and every `<blockquote>` become a `[ZITAT]` placeholder before the text is sent, so the
model cannot flag them at all. Short quoted terms stay visible — those are ordinary
vocabulary.

**Input that is not prose.** URLs, HTML entities, footnote definitions, inline `[n]`
markers, `Bereits publiziert in:` citations (389 sections) and `Literatur`/`Quellen`
sections are stripped. Left in, models proofread them: the first pilot reported a query
string and a bibliography entry as spelling errors.

**Art-historical vocabulary.** `--build-glossary` counts capitalised words across the
corpus and keeps those a German wordlist (`/usr/share/dict/ngerman`, or `--dictionary`)
does not know — which yields exactly the terms models report as typos (*Supraporte*,
*Scheinarchitektur*, *Plafond*, *Bacchus*, *Südflügel*). The result lands in
`glossary.txt` for hand-pruning. Only the terms that actually occur in a chunk are sent:
477 of 1 366 articles are an intro and nothing else, so sending all 300 would mean a
prompt several times larger than the text being checked.

**Duplicates.** Findings are hashed on the quoted passage plus the suggestion; each
distinct finding gets one row, repeats fold into `Betroffene Artikel` and `Weitere
Fundstellen`. The hash sits in `Fund-ID`, so a later run recognises findings already in
the sheet.

**Locating a finding.** Quotes are deliberately minimal (`uns` → `und`), which is precise
but unlocatable, so each row carries a `Kontext:` snippet cut from the text that was
sent. Deterministic, no model involvement.

**Interruptions.** A distinct finding is appended to the CSV the moment it arrives;
duplicate counts are filled in by one atomic rewrite at the end. Processed article ids go
to `.progress/{task}.txt`, kept separate from the CSV because a clean article writes no
row. Re-running the same command resumes. Requests are retried five times with
exponential backoff honouring `Retry-After`; a model that rejects `response_format` is
retried without it; an article that still fails is logged and skipped.

**Determinism.** `temperature = 0`, pinned model versions, fixed sample seed.

## Output columns

The nine columns of `Korrekturmeldungen_Datenbank.csv`, filled with the run date,
`Bauwerk`, a section-deep link (`https://www.deckenmalerei.eu/{TEXT.ID}#{TEXT_PART.ID}`),
the finding as *Zitat / Vorschlag / Begründung / Kontext*, and `Status = offen`. Editor
columns stay empty. Four are appended: `Kategorie`, `Betroffene Artikel`,
`Weitere Fundstellen`, `Fund-ID`.

The model is asked for strict JSON and the CSV is written here — German prose is full of
commas, quotes and newlines, so asking a model for CSV does not survive contact with the
corpus.

## Open points

- **The complex pass has no valid model comparison yet.** Two trials were run, but
  `--min-sections` was introduced between them, so they saw different articles: Gemma 4
  got five articles of which four were intro-only (5 findings over 8.8 k prompt tokens),
  `gpt-oss-120b` got five substantial ones (24 findings over 45 k). Per token the two
  rates are indistinguishable — 0.57 vs 0.53 findings per 1 000 tokens — so nothing can
  be concluded about which model is better here. The default is Gemma 4 for consistency
  with the simple pass, not because it won.

  Both produced plausible work. Gemma found a fresco dated `1769/75` contradicting the
  `1776–1778` dating stated elsewhere in the same article, and `alles Wahrscheinlichkeit`
  → `mit aller Wahrscheinlichkeit`. gpt-oss found "Der Künstler ist unbekannt" in an
  article that names artists, and "drei Räume" where only two are listed — exactly the
  class of error this pass exists for.

  To settle it, run both over the same sample now that sampling is fixed:

  ```bash
  for M in google/gemma-4-31b-it openai/gpt-oss-120b; do
    uv run python advanced_spellcheck/spellcheck.py --task complex --test \
      --test-size 10 --model "$M" --label cmp --no-show-prompts
  done
  ```
- Glossary matching is literal, so inflected forms slip through: `Putten` is in the
  glossary but `Putti` was still reported. Adding both forms, or stemming, would help.
- The remaining ~20 % of simple-pass noise is judgement calls (`das Schloss`→`das Schloß`,
  `vorhandenen Bau`→`Bauwerk`), not fabrications.
