---
name: toc
description: Session table of contents that survives compaction. Use when the user asks what was covered earlier, when you need exact details (numbers, names, decisions, pasted content) from before a compaction, or when the user asks to log/show/retrieve sections.
---

# toc — table of contents for this session

TOC mode keeps an index of the conversation. Each entry points at a span of the
on-disk session transcript, so the full original messages of any section can be
replayed after compaction — the compact summary no longer has to carry every detail.

The script lives at `${CLAUDE_PLUGIN_ROOT}/bin/toc.py` (the exact command is in the
TOC-mode context injected at session start).

## Log
After each distinct chunk of work or substantial user-provided information:

    python3 <toc.py> add "<short title>" "<one-line gist with key identifiers/numbers>"

## Retrieve
When you need specifics from an earlier section that you don't have verbatim:

    python3 <toc.py> list            # table of contents
    python3 <toc.py> get <N>         # original messages of section N
    python3 <toc.py> grep <regex>    # search all logged sections

Fetch rather than guess. The summary after compaction is lossy; the transcript is not.
