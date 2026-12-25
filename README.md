# toc: a table of contents for Claude Code that survives compaction

toc is a Claude Code plugin. As you work, Claude logs a one-line entry for each chunk of work. Each
entry points at the original messages, which Claude Code keeps on disk after compaction and after the
session ends. When Claude later needs an exact detail, it looks up the original wording instead of
relying on a summary.

The current version is **v2**, in `plugin/toc-v2/`. It tells Claude to search the original messages
before answering, and it ranks search results by section. Version 1, in `plugin/toc/`, is kept because
the evaluation's earlier development runs used it.

## Install

You need [Claude Code](https://code.claude.com/docs) and Python 3 (`python3` on your PATH). There are
no other dependencies.

```bash
git clone https://github.com/dereksantos/toc.git
cd /path/to/your/project
claude --plugin-dir /path/to/toc/plugin/toc-v2 \
  "--allowedTools=Bash(python3 /path/to/toc/plugin/toc-v2/bin/toc.py *)"
```

Use the full path to the folder, with no spaces in it. `--plugin-dir` loads the plugin for that session only,
so pass it each time you want toc on.

**Don't skip `--allowedTools`.** It lets Claude run toc's script without asking. Without it, Claude Code asks you
to approve each toc command. In unattended runs (`claude -p`) the commands are refused, so nothing useful is
logged or found.

### Add `.toc/` to your `.gitignore`

toc creates a `.toc/` folder in the project you run it in. It holds section titles, one-line summaries
and the paths of your local session transcripts, so keep it out of Git:

```bash
echo '.toc/' >> .gitignore
```

To remove toc's data from a project, delete its `.toc/` folder. Your Claude Code transcripts are not
affected.

## How it works

```
plugin/toc-v2/
  .claude-plugin/plugin.json
  hooks/hooks.json        SessionStart: record the transcript path, give Claude the instructions and the contents
                          PreCompact:   log anything not yet logged as a section
  bin/toc.py              add | list | get | grep
  skills/toc/SKILL.md
```

Claude runs these itself. You can also run them from your project folder:

| Command | What it does |
|---|---|
| `toc.py list` | Shows the table of contents |
| `toc.py get <N>` | Prints the original messages of section N (`tail` for anything not yet logged) |
| `toc.py grep <regex>` or `grep <term> <term> ...` | Searches the original messages and ranks sections by matches |
| `toc.py add "<title>" "<gist>"` | Logs the section that just finished |

Set `TOC_READONLY=1` to allow lookups only. If Claude Code deletes an old transcript, the sections that
point to it can no longer be retrieved.

## Results

[PROTOCOL.md](PROTOCOL.md) fixed the evaluation before any test run. It compares stock Claude Code, with
its built-in memory on, against the same setup plus toc v2, on 200 LongMemEval_S questions. The model was
Claude Haiku 5.5 (Claude Code 2.1.333). Claude Sonnet 5.5 graded each answer three times.

| Accuracy | Stock | Stock + toc v2 | Difference (95% CI) | Full history in the prompt | No memory |
|---|---|---|---|---|---|
| **Prompted:** told to save what it will need | 61.3% | 77.8% | **+16.5 points** (10.0 to 23.2) | 74.5% | 7.5% |
| **Unprompted:** conversations replayed with no mention of memory | 26.2% | 61.5% | **+35.3 points** (27.2 to 43.5) | 89.0% | 9.0% |

Both differences have p = 0.0001, below the thresholds set in the protocol.

**A judge from another company agrees.** GPT-4o (`gpt-4o-2024-08-06`) re-graded the same saved answers, three
times each. This was the secondary check planned in the protocol; the Claude grades above remain the primary
result.

| Accuracy, graded by GPT-4o | Stock | Stock + toc v2 | Difference (95% CI) | Judges disagreed on |
|---|---|---|---|---|
| **Prompted** | 66.3% | 80.5% | **+14.2 points** (7.7 to 20.8) | 44 of 798 answers (5.5%) |
| **Unprompted** | 27.7% | 61.8% | **+34.2 points** (26.0 to 42.0) | 20 of 798 answers (2.5%) |

Both differences have p = 0.0001. When the judges disagreed, GPT-4o was usually the more lenient one. The
disagreement counts cover all four conditions.

Read these with the following in mind:

- **Failed runs count as wrong.** One question per condition failed in each arm.
- **Some runs looked outside their own workspace.** The audit flagged 5 stock and 7 toc questions in the
  prompted arm, and 105 stock and 20 toc questions in the unprompted arm. In the unprompted arm, stock
  often searched Claude Code's shared transcript folder. With flagged runs removed, the differences are
  +17.0 points (188 questions) and +45.1 points (88 questions), or +15.1 and +43.2 when graded by GPT-4o.
- **Full history still wins when Claude isn't told to remember,** by 27.5 points over toc.
- **toc used more:** about 5% more notional API cost than stock in the prompted arm, and 34% more in the
  unprompted arm.
- **No person has checked the grades.** Both judges are AI models.
- **The secondary LoCoMo test has not been run.**
- **An early LoCoMo run showed no clear gain.** On the two development conversations (302 questions, prompted
  arm), toc v2 scored 81.5% and stock 80.2%. That is too few conversations to conclude anything either way.
- This is one model, one run per question, and one benchmark of conversations, not coding work.

## Reproduce the evaluation

This uses a lot of model calls: about 9,500 Claude Code sessions per memory condition, per arm. It runs on
your Claude Code login, not an API key.

### Get the datasets

They are not included here. Download them into `data/`; the harness checks their SHA-256 and refuses to
run on a different file.

```bash
mkdir -p data
# LongMemEval_S, cleaned (277 MB, MIT)
curl -L -o data/longmemeval_s_cleaned.json \
  https://huggingface.co/datasets/xiaowu0162/longmemeval-cleaned/resolve/98d7416c24c778c2fee6e6f3006e7a073259d48f/longmemeval_s_cleaned.json
# LoCoMo (CC BY-NC 4.0: non-commercial use only)
curl -L -o data/locomo10.json \
  https://raw.githubusercontent.com/snap-research/locomo/3eb6f2c/data/locomo10.json
```

### Run it

```bash
npm ci --prefix tools/claude-code      # the pinned Claude Code version

python3 -m harness run --exp my-run --bench longmemeval --split test --subset test200 \
  --arm prompted --conditions floor,fullctx,stock,toc@v2
python3 -m harness report --exp my-run
python3 -m harness report --exp my-run --drop-flagged   # leave out runs flagged by the audit
python3 -m harness audit  --exp my-run

# optional: re-grade the saved answers with GPT-4o through OpenRouter (reads the key from OAI_COMPAT_API_KEY)
python3 -m harness xjudge --exp my-run --runs 3 \
  --judge "oai-compat:openai/gpt-4o-2024-08-06@https://openrouter.ai/api/v1"
```

Results are saved in `~/toc-bench/<name>/`, so an interrupted run picks up where it stopped. Workspaces go
in `~/ccws/`. For a small trial, use `--split dev --max-episodes 1`.

## Compaction benchmark

`bench/` is a smaller, separate test of a coding session. It uses v2 unless you pass `--plugin toc` (v1). It runs a scripted five-phase session on a
toy repo, where key details appear only in long pasted documents and logs. Phase 4 asks for code that
depends on them, graded by 9 hidden tests. Phase 5 is a six-question recall quiz.

| Condition | Compaction | toc |
|---|---|---|
| `nocompact` | none (upper bound) | off |
| `compact` | `/compact` after phases 1–3 | off |
| `compact_toc` | `/compact` after phases 1–3 | on |
| `toc` | none (overhead check) | on |

```bash
python3 bench/run.py --model haiku --reps 1
python3 bench/run.py --summarize bench/runs/<stamp>
```

Results on 2026-12-25 with v2, Claude Haiku 5.5 and three runs per condition:

| Condition | Coding tests (of 9) | Recall quiz (of 6) | Notional cost per run |
|---|---|---|---|
| `nocompact` | 9, 9, 9 | 6, 6, 6 | $0.06 |
| `compact` | 9, 9, 9 | 3, 6, 6 | $0.14 |
| `compact_toc` | 9, 9, 9 | 6, 6, 6 | $0.15 |

**This does not show that toc helps with coding.** Every run passed every coding test, so the test is too easy to
tell the conditions apart, and the quiz difference comes from a single run. Claude also read its own saved
transcripts without toc, mostly in the `compact` runs. The test has one made-up scenario, compacts at fixed points
and grades the quiz by keyword.

## Tests

```bash
python3 -m unittest discover tests     # both plugin versions, no model calls
```

## Licence

[MIT](LICENSE). The judge prompts from LongMemEval (MIT) and Mem0 (Apache-2.0) keep their own licences; see
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
