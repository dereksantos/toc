# toc

**Claude Code remembers more of what you told it.** Same 200 questions, with and without toc:

| | Claude Code | With toc | Gain |
|---|---|---|---|
| **Not told to remember** | 26.2% | **61.5%** | **+35.3 points** |
| **Told to remember** | 61.3% | **77.8%** | **+16.5 points** |

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/results-dark.svg">
  <img src="docs/results-light.svg" alt="Questions about past conversations answered correctly. Told to remember: Claude Code 61.3%, with toc 77.8%, whole history in the prompt 74.5%. Not told to remember: Claude Code 26.2%, with toc 61.5%, whole history in the prompt 89.0%.">
</picture>

<sub>Claude Haiku 5.5 on LongMemEval, a public memory test. Graded by Claude; GPT-4o re-graded it and found similar
gains (+34 and +14). [All numbers and limits](docs/EVALUATION.md) · [Test plan, fixed beforehand](PROTOCOL.md)</sub>

## What it does

Long conversations get squeezed into summaries, and details get lost. toc keeps a running list of what you covered,
with each line linked to the original messages:

```
§1 Retry policy — ledger calls: 7 attempts, 250ms base delay, 8s cap
§2 Warehouse bug — WH-17 mapped to sparks, should be reno
§3 Rate limits — CUST-0093 is exempt
```

When Claude needs a detail, even in a new session, it finds the section and reads what was actually said.

## Install

You need [Claude Code](https://code.claude.com/docs) and Python 3 (`python3` on your PATH). There are
no other dependencies.

```bash
git clone https://github.com/dereksantos/toc.git
cd /path/to/your/project
claude --plugin-dir /path/to/toc/plugin/toc \
  "--allowedTools=Bash(python3 /path/to/toc/plugin/toc/bin/toc.py *)"
```

- Use full paths with no spaces in them.
- Run it this way each time you want toc on. It loads for that session only.
- Keep the `--allowedTools` part. Without it, Claude asks you to approve every toc command, and unattended runs
  (`claude -p`) can't use toc at all.

Then just work as usual. Claude logs and looks things up by itself.

### Add `.toc/` to your `.gitignore`

toc creates a `.toc/` folder in the project you run it in. It holds section titles, one-line summaries
and the paths of your local session transcripts, so keep it out of Git:

```bash
echo '.toc/' >> .gitignore
```

To remove toc's data from a project, delete its `.toc/` folder. Your Claude Code transcripts are not
affected.

## Look things up yourself

Claude does this on its own, but you can too. From your project folder, run
`python3 /path/to/toc/plugin/toc/bin/toc.py` with one of these:

| Command | What it does |
|---|---|
| `list` | Shows the list |
| `get 3` | Shows the original messages from section 3 |
| `grep retry timeout` | Finds sections with any of these words, best matches first |

If Claude Code deletes an old transcript, toc can no longer show its messages.

## Good to know

- **Tested on conversations, not coding.** Our coding test was too easy to show a difference.
- **One model, one set of questions.** A small early try on a second set showed no clear gain.
- **The test wasn't perfectly sealed.** Some runs, mostly without toc, looked at files they shouldn't have. The gains
  hold without them.
- **It uses more:** about 5% more by API price when Claude was told to remember, and 34% more when it wasn't.

[Evaluation details](docs/EVALUATION.md) · [Earlier versions](history/README.md) · Run the tests:
`python3 -m unittest discover tests`

## Licence

[MIT](LICENSE). The judge prompts from LongMemEval (MIT) and Mem0 (Apache-2.0) keep their own licences; see
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
