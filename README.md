# toc — a table of contents for Claude Code sessions that survives compaction

When TOC mode is on, Claude logs a one-line entry per chunk of work
(`toc.py add "title" "gist"`). Each entry stores a line offset into the session
transcript JSONL, which Claude Code keeps on disk after compaction. After a
compaction the TOC is re-injected, and `toc.py get N` / `toc.py grep RE`
replays the *original* messages of any earlier section. The compact summary no
longer has to carry every detail, so compacting more often costs less.

```
plugin/toc/
  .claude-plugin/plugin.json
  hooks/hooks.json        SessionStart: record transcript path, inject protocol (+TOC after compact)
                          PreCompact:   auto-log any unlogged tail as a section
  bin/toc.py              add | list | get N|tail | grep RE
  skills/toc/SKILL.md
```

Try it: `claude --plugin-dir ./plugin/toc`

## Benchmark

`bench/` runs a scripted 5-phase session against a toy repo. The critical details
are given **only in conversation**, buried in long pasted docs and logs: retry
policy, a legacy SKU prefix, a rate-limit exemption, a DB timeout, an env-var
naming convention and a warehouse mapping bug. Phase 4 asks for code that
depends on them, graded by 9 hidden tests. Phase 5 is a 6-question recall quiz.

| condition     | compaction                | toc |
|---------------|---------------------------|-----|
| `nocompact`   | none (upper bound)        | off |
| `compact`     | `/compact` after phases 1–3 | off |
| `compact_toc` | `/compact` after phases 1–3 | on  |
| `toc`         | none (overhead check)     | on  |

```
python3 bench/run.py --model haiku --reps 1            # pilot
python3 bench/run.py --model sonnet --reps 5 --jobs 4 --conditions nocompact,compact,compact_toc,toc
python3 bench/run.py --summarize bench/runs/<stamp>
```

Runs are isolated with `--setting-sources project --strict-mcp-config`, and
tools are allowlisted (`dontAsk` mode). Each run's turns, result and workspace
are kept under `bench/runs/`.

Known limitations: one synthetic scenario; compaction is forced at fixed points
rather than triggered by the context limit; keyword-graded quiz.
