# Pre-registered evaluation protocol — toc vs. stock Claude Code memory

Status: **FROZEN 2026-12-20**, before any `test`-split run. The hashes are under *Frozen
configuration* below. Any later change must be logged under *Deviations*.

## Question
Does adding the `toc` plugin to stock Claude Code (auto-memory on) improve
long-term conversational memory, measured on standard benchmarks?

## Arms
Every experiment runs in exactly one arm. The arm is frozen in `exp.json`.

| arm | ingestion prompt | answer prompt | rationale |
|---|---|---|---|
| **unprompted** | Neutral replay: "Here's a conversation … from {date}" + transcript. No mention of memory or future questions. (`prompts_unprompted.py`) | "Question about {…}: {question}" | Mirrors real use, and LongMemEval's own online evaluation of commercial assistants (sessions replayed as ordinary conversation). |
| **prompted** | Asks the agent to save what it will need to its memory, and says questions will follow. (`prompts.py`) | Asks it to use its memory and answer briefly | Stock at its best: rules out "the control simply never saved anything". |

Both arms use the same text for every condition. In the toc condition, toc's own hook instructions
are part of the treatment.

**Disclosure:** this arm was added on 2026-12-02, after dev runs of the prompted arm only. No
unprompted-arm results existed at that time. One earlier smoke test, with an un-coached wording on
3 sessions, saw stock store nothing; that observation motivated this arm.

## Hypotheses
Tested on the test split.
- **H1a (primary): unprompted arm, LongMemEval_S** (`test200` subset, see *Data*): `toc` > `stock`.
- **H1b (primary): prompted arm, LongMemEval_S** (`test200`): `toc` > `stock`.
- H1a and H1b form one family, tested with Holm–Bonferroni at α = 0.05.
- **H2 (secondary): the same comparisons on LoCoMo** (full test split, categories 1–4). Tested only for
  arms whose H1 is significant.
- Everything else is exploratory: per-category results, cost/latency, `fullctx` and `floor` comparisons.

**Why LongMemEval is primary (changed 2026-12-04, before any test run).** The draft made LoCoMo
primary. LoCoMo's test split has only 8 conversations, and a conversation is the unit of analysis,
because all of its questions share one memory store. The sign-flip test then has only 2⁸ = 256
patterns. If toc loses any two conversations, however narrowly, p ≥ 8/256 = 0.031, which is above
Holm's first threshold of 0.025. H1 would need toc to win 7 or 8 of 8. LongMemEval questions are
independent episodes, so each is its own cluster.

**Power (planning estimate from dev data).** The SD of per-question `toc − stock` differences was
0.54 on dev. That figure is rough: it comes from only 29 questions. With n = 200 at α = 0.025
(two-sided normal approximation):

| true gain | n = 200 | n = 402 |
|---|---|---|
| 5 points | about 18% | about 35% |
| 10 points | about 65% | about 93% |
| 15 points | about 95% | about 100% |

Using all 402 test questions would roughly double the cost: about 19k ingested sessions per
condition per arm.

## Conditions
All conditions use the same model, prompts, questions and judge.

| id | memory | how it answers |
|---|---|---|
| `floor` | none | question only, tools off |
| `fullctx` | none | every session transcript inline, tools off (reference ceiling) |
| `stock` | stock Claude Code auto-memory (+ whatever it does natively, e.g. reading its own transcripts) | fresh read-only session in the episode workspace |
| `toc` | `stock` **plus** the toc plugin — the only difference | same |

**Ingestion (stock, toc):** each benchmark session becomes its own Claude Code session, fed in
chronological order with its date. The ingestion text depends on the arm (see *Arms*) and is
identical across conditions.

**Answering:** one fresh, non-persisted session per question. Write/Edit are denied, toc runs
read-only, so questions cannot influence one another. See `ANSWER`.

**Version pinning:**
- Claude Code runs from a pinned local install (`tools/claude-code`, currently 2.1.333) with
  `DISABLE_AUTOUPDATER=1`.
- The version is part of the frozen config. Every unit records the version it ran on, and the
  report warns if an experiment spans more than one version.
- The model is pinned by exact ID.

**Scheduling:**
- Conditions are interleaved per episode, so they run in the same time window. This covers
  throttling and any backend drift.

**Isolation:**
- Flags: `--setting-sources project --strict-mcp-config --permission-mode dontAsk` with allowlisted tools.
- Reads and writes of this repository (datasets, harness) are denied.
- Each workspace lives outside the repo and has its own auto-memory directory.
- Every tool call is logged. `harness audit` flags any path outside the unit's own workspace and memory directory.

## Data
| benchmark | file | sha256 | scored set |
|---|---|---|---|
| LoCoMo | `locomo10.json` | `79fa87e90f04081343b8c8debecb80a9a6842b76a7aa537dc9fdf651ea698ff4` | 1,540 Qs, categories 1–4 (5 = adversarial, excluded by convention) |
| LongMemEval_S cleaned | `longmemeval_s_cleaned.json` (HF rev `98d7416c24c7`) | `d6f21ea9d60a0d56f34a05b609c79c88a451d2ae03597821ea3d5a9678c3a442` | 500 Qs incl. 30 abstention |

LoCoMo category numbering follows the dataset's own code: 1 multi-hop, 2 temporal,
3 open-domain, 4 single-hop. (Mem0's paper labels these differently.)

**Splits** are frozen in `harness/splits.json` (seed 20261129):
- LoCoMo: 2 conversations dev / 8 test (302 / 1,238 Qs).
- LongMemEval: stratified 98 dev / 402 test.

**Primary LongMemEval subset:** `test200` in `harness/subsets.json` (seed 20261204, created 2026-12-04).
- 200 of the 402 test questions.
- Stratified by category, including `/abs`, with largest-remainder allocation.
- 9,533 haystack sessions.
- Selected with `--subset test200`. Its membership hash is frozen in `exp.json` as `subset`.
- The other 202 test questions are not used for confirmatory tests.

**Session order:** sessions are ingested in date order.
- The cleaned LongMemEval_S file lists haystack sessions out of date order for 211 of 500 instances
  (41 of 98 dev).
- Experiments created on or after 2026-12-04 sort each haystack by date (a stable sort) and number
  sessions in that order.
- `session_order` is frozen in `exp.json`. Experiments created earlier, including `dev-lme`, keep
  file order (`session_order: file`).
- All LoCoMo conversations are already in date order.

**All toc development happens on dev. Test is run once per pre-registered configuration.**

## Judges
Official prompts, verbatim, in `harness/prompts.py`:
- **LoCoMo:** the Mem0 `ACCURACY_PROMPT` (J).
- **LongMemEval:** `get_anscheck_prompt` per question type, scored with the official `'yes' in response` rule.

Primary judge: **`claude-sonnet-5-5`, 3 runs per answer**, scores averaged (the same judge as dev).
It is in the same model family as the model under test. A re-judge of the saved answers by a
non-Anthropic model (`harness xjudge`, e.g. `gpt-4o-2024-08-06`) is planned as a secondary
robustness check, and does not replace the primary result.

## Analysis
- **Primary endpoint:** paired difference in accuracy, `toc − stock`, on the test split.
  - Each question's score is averaged over judge runs, then over reps.
  - The 95% CI comes from a cluster bootstrap with 10,000 resamples. The cluster is the LoCoMo
    conversation or the LongMemEval question.
  - The p-value is a two-sided cluster sign-flip randomization test.
  - H1a and H1b: Holm–Bonferroni, family-wise α = 0.05.
  - H2 per arm: only if that arm's H1 is significant (fixed sequence).
- **Reps:** each rep is a full replication of a memory condition, ingestion plus answering.
  - **LongMemEval `test200` (primary): R = 1.** This sample has power from its 200 independent
    questions; reps would add little and multiply the cost.
  - **LoCoMo (secondary): R = 3.** It is cheap, about 2.6k ingested sessions in total.
  - Rep-to-rep SD is reported from LoCoMo.
- **Reported alongside:**
  - per-category accuracy;
  - rep-to-rep SD;
  - `fullctx` and `floor`;
  - notional cost and tokens;
  - for LoCoMo, accuracy re-scored against the community audit's corrected gold answers (secondary).

## Exclusions
- A unit that still fails after the harness's retries counts as **wrong**. It is not dropped.
- Any run with audit flags is reported, and the analysis is repeated with the flagged units removed.

## Frozen configuration (2026-12-20)
- **Treatment:** `toc@v2` (`plugin/toc-v2/`). Wherever this protocol says `toc`, the test run uses `toc@v2`.
- **Model under test:** `claude-haiku-5-5`. **Claude Code:** 2.1.333 (Claude Code).
- **Conditions:** `floor`, `fullctx`, `stock`, `toc@v2`; R = 1; `test200`; chronological order.
- **Order of runs:** the prompted arm (H1b, experiment `test200-prompted`) runs first. The unprompted
  arm (H1a) follows as a separate experiment. Until H1a is complete, H1b is called significant only
  at p < 0.025, the stricter Holm threshold.
- **No early stopping:** all 200 questions are run. Partial results are not used to stop, extend or
  change the experiment.

| artifact | sha256 (first 16 hex) |
|---|---|
| prompts.py (prompted arm) | `54918c092dcfe0b0` |
| prompts.py + prompts_unprompted.py (unprompted arm) | `134cfe5bba1ffdbf` |
| pipeline.py | `82202454e4a041e4` |
| splits.json | `4a0ed8ef5b1caded` |
| subset | `test200@bd9a401156db58a0` |
| treatment plugin/toc-v2 | `9028d127d6c3c7c2` |
| plugin/toc (v1, not run) | `3a12b5af43ec938f` |
| stats.py | `a893cbf00339f1b3` |

## Frozen artifacts
`harness run` records in each experiment's `exp.json`:
- the hashes of `prompts.py`, `pipeline.py`, `splits.json` and the plugin;
- the membership hash of the subset in use;
- `session_order`;
- the model ID, judge, Claude Code version and dataset hashes.
Resuming with any of these changed is refused.

## Plugin variants
Each toc version is an immutable directory, `plugin/toc-<vN>/`, run as condition `toc@vN`.
The plugin is fingerprinted at first use, and changing a variant after that is refused. The
pre-registered test run names exactly one variant as the treatment. Other variants, and any
ablations, are exploratory.

**Planned ablation (exploratory):** `stock+nudge`. This is stock with v2's "verify before
answering" instruction but without the toc index. It tests whether any v2 gain comes from the
index itself or only from the instruction.

## Deviations
Dev experiments record deviations in their `exp.json` (`deviations`).

Added 2026-12-25, after both test runs finished. Nothing above this section was changed after the freeze.
- **Scoring of failed units.** The harness's report first left out questions with no answer because a unit
  had failed, instead of counting them as wrong (see *Exclusions*). This affected one question per memory
  condition in each arm. `harness report` now follows the protocol. The change to `toc − stock` was at most
  0.2 points in either arm.
- **Isolation.** The audit flagged tool calls outside the unit's own workspace: 5 `stock` and 7 `toc@v2`
  questions in the prompted arm, 105 and 20 in the unprompted arm. Reads outside the workspace were
  logged but not blocked. `harness report --drop-flagged` gives the repeated analysis without them.
- **Judge prompt.** The Mem0 `ACCURACY_PROMPT` copy has trailing spaces removed from four lines. The wording
  is unchanged, and it is not used for LongMemEval.
- **Non-Anthropic re-judge:** run on 2026-12-25 with `gpt-4o-2024-08-06` through OpenRouter, 3 runs per answer,
  on every saved answer from both test runs. The number of runs was not fixed in advance. Results are in
  `docs/EVALUATION.md`.
- **Not yet run:** H2 (LoCoMo) and the `stock+nudge` ablation.
- **Plugin folders renamed (2026-12-26).** `toc@v2` became the current plugin, `plugin/toc/`, with one comment
  line changed. The exact frozen copies are now `history/toc-v2/` (treatment) and `history/toc-v1/` (then
  `plugin/toc/`). The hashes above still match them.
- **Repository history.** Before publication, the commit that froze this protocol was rewritten to leave out
  private research notes and a machine name in a code comment. The protocol text and every file listed under
  *Frozen configuration* are unchanged, which the hashes there confirm.
