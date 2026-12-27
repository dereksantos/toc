#!/usr/bin/env python3
"""toc — a table of contents over Claude Code sessions that survives compaction
and spans sessions.

Each entry records a span [start, line) of a session transcript (JSONL), which
Claude Code keeps on disk after compaction and after the session ends.
`toc get N` replays the original messages of section N, so detail dropped by a
compact summary — or living in an earlier session — can be retrieved on demand.

Commands:
  toc.py add "<title>" "<gist>"   log the section that just finished
  toc.py list                     print the table of contents
  toc.py get <N|tail> [--max C]   print the original messages of a section
  toc.py grep <regex>             search all logged sections, report hits by §
  toc.py hook                     SessionStart hook (reads hook JSON on stdin)
  toc.py precompact               PreCompact hook (auto-logs unlogged tail)

Env:
  TOC_READONLY=1   retrieval only: hooks don't write state, `add` is refused
"""
import json
import os
import pathlib
import re
import sys

SELF = pathlib.Path(__file__).resolve()
CMD = f"python3 {SELF}"  # unquoted so permission rules like Bash(python3 <path> get *) match
READONLY = os.environ.get("TOC_READONLY") == "1"


# ---------- state ----------

def find_dir(start=None):
    p = pathlib.Path(start or os.getcwd()).resolve()
    for d in [p, *p.parents]:
        if (d / ".toc").is_dir():
            return d / ".toc"
    return None


def load(d):
    f = d / "index.json"
    idx = json.loads(f.read_text()) if f.exists() else {}
    idx.setdefault("version", 2)
    idx.setdefault("cursor", {"transcript": None})
    idx.setdefault("entries", [])
    return idx


def save(d, idx):
    tmp = d / "index.json.tmp"
    tmp.write_text(json.dumps(idx, indent=1))
    tmp.replace(d / "index.json")
    (d / "TOC.md").write_text(render_toc(idx))


def render_toc(idx):
    if not idx["entries"]:
        return "(no sections logged yet)\n"
    return "".join(f"§{e['n']} {e['title']} — {e['gist']}\n" for e in idx["entries"])


def line_count(path):
    try:
        with open(path, "rb") as f:
            return sum(1 for _ in f)
    except OSError:
        return 0


def need_state():
    d = find_dir()
    if not d:
        sys.exit("toc: no .toc directory found (is TOC mode on in this project?)")
    return d, load(d)


# ---------- transcript rendering ----------

def _clip(s, n):
    s = str(s)
    return s if len(s) <= n else s[:n] + f" …[+{len(s) - n} chars]"


def _records(path, start, end):
    try:
        f = open(path)
    except (OSError, TypeError):
        return
    with f:
        for i, line in enumerate(f):
            if i < start:
                continue
            if end is not None and i >= end:
                break
            try:
                yield json.loads(line)
            except ValueError:
                continue


def render_records(path, start, end, max_chars):
    out = []
    for r in _records(path, start, end):
        if r.get("type") not in ("user", "assistant") or r.get("isCompactSummary") or r.get("isMeta"):
            continue
        role = r["type"].upper()
        content = (r.get("message") or {}).get("content")
        if isinstance(content, str):
            if "<command-name>" in content or "<local-command" in content:
                continue
            out.append(f"[{role}] {content}")
            continue
        for b in content or []:
            t = b.get("type")
            if t == "text":
                out.append(f"[{role}] {b['text']}")
            elif t == "tool_use":
                inp = b.get("input", {})
                if "toc.py" in json.dumps(inp):
                    continue  # don't replay toc bookkeeping
                out.append(f"[TOOL CALL {b.get('name')}] {_clip(json.dumps(inp), 800)}")
            elif t == "tool_result":
                c = b.get("content")
                if isinstance(c, list):
                    c = "\n".join(x.get("text", "") for x in c if isinstance(x, dict))
                if "toc.py" in str(c)[:200] or str(c).startswith("logged §"):
                    continue
                out.append(f"[TOOL RESULT] {_clip(c, 2000)}")
    return _clip("\n".join(out), max_chars)


def has_user_prompt(path, start, end):
    """True if a real (non-meta, non-command) user prompt exists in [start, end)."""
    for r in _records(path, start, end):
        c = (r.get("message") or {}).get("content")
        if (r.get("type") == "user" and isinstance(c, str) and not r.get("isMeta")
                and not r.get("isCompactSummary") and "<command-" not in c and "<local-command" not in c):
            return True
    return False


def next_start(idx, tp):
    """Sections are contiguous within a transcript; a new transcript starts at 0."""
    for e in reversed(idx["entries"]):
        if e.get("transcript") == tp:
            return e["line"]
    return 0


# ---------- commands ----------

def cmd_add(title, gist, auto=False):
    if READONLY:
        sys.exit("toc: read-only mode, not logging")
    d, idx = need_state()
    tp = idx["cursor"].get("transcript")
    start = next_start(idx, tp)
    end = line_count(tp) if tp else 0
    if auto and not has_user_prompt(tp, start, end):
        return None
    n = len(idx["entries"]) + 1
    idx["entries"].append({"n": n, "title": title, "gist": gist, "transcript": tp,
                           "start": start, "line": end})
    save(d, idx)
    return n


def cmd_get(n, max_chars):
    d, idx = need_state()
    if n == "tail":
        tp = idx["cursor"].get("transcript")
        print(render_records(tp, next_start(idx, tp), None, max_chars) or "(nothing unlogged)")
        return
    e = next((e for e in idx["entries"] if e["n"] == int(n)), None)
    if not e:
        sys.exit(f"toc: no section §{n}")
    print(render_records(e["transcript"], e["start"], e["line"], max_chars) or "(section is empty)")


def cmd_grep(pattern):
    d, idx = need_state()
    rx = re.compile(pattern, re.I)
    hits = 0
    for e in idx["entries"]:
        text = render_records(e["transcript"], e["start"], e["line"], 10**9)
        for ln in text.splitlines():
            if rx.search(ln):
                print(f"§{e['n']}: {_clip(ln.strip(), 300)}")
                hits += 1
                if hits >= 40:
                    print("… (more hits; narrow the pattern or `get` the section)")
                    return
    if not hits:
        print("no matches in logged sections")


LOG_RULE = f"""1. LOG: whenever you finish a distinct chunk of work, or the user gives you a substantial chunk of information (a pasted doc/log/transcript, a decision, a constraint), log it as one Bash call:
   {CMD} add "<short title>" "<one-line gist: key identifiers, names, numbers, dates, decisions>"
   Roughly one entry per user request (more if a request spans topics). Do it before your final reply of the turn. Don't mention it to the user unless asked.
"""
RETRIEVE_RULE = f"""RETRIEVE: the table of contents below indexes earlier conversation, in this session and in previous sessions. Summaries and memory notes are lossy; the indexed originals are not. Before answering or acting on anything from an earlier section whose exact specifics (names, numbers, dates, wording, rationale) you do not have verbatim in context, fetch the original:
   {CMD} get <N>        # full original messages of section N
   {CMD} grep <regex>   # search all indexed sections
   {CMD} list           # show the table of contents
   Prefer fetching over guessing."""


def protocol(idx):
    head = "TOC MODE IS ON. You keep a table of contents of the conversation so detail survives compaction and carries across sessions.\n\n"
    body = head + ("" if READONLY else LOG_RULE) + ("" if READONLY else "2. ") + RETRIEVE_RULE
    if idx["entries"]:
        body += "\n\nTABLE OF CONTENTS (full original detail retrievable with `get <N>`):\n" + render_toc(idx)
    return body


def cmd_hook():
    try:
        data = json.load(sys.stdin)
    except ValueError:
        data = {}
    cwd = pathlib.Path(data.get("cwd") or os.getcwd())
    d = find_dir(cwd)
    if not d:
        if READONLY:
            return
        d = cwd / ".toc"
        d.mkdir(exist_ok=True)
    idx = load(d)
    if not READONLY and data.get("transcript_path"):
        idx["cursor"]["transcript"] = data["transcript_path"]
        save(d, idx)
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "SessionStart",
                                             "additionalContext": protocol(idx)}}))


def cmd_precompact():
    if READONLY:
        return
    try:
        data = json.load(sys.stdin)
    except ValueError:
        data = {}
    os.chdir(data.get("cwd") or os.getcwd())
    if find_dir():
        d, idx = need_state()
        if data.get("transcript_path"):
            idx["cursor"]["transcript"] = data["transcript_path"]
            save(d, idx)
        cmd_add("(auto) unlogged activity before compaction", "not summarized; `get` it if relevant", auto=True)


def main(argv):
    if not argv:
        sys.exit(__doc__)
    c, rest = argv[0], argv[1:]
    if c == "add":
        if len(rest) < 2:
            sys.exit('usage: toc.py add "<title>" "<gist>"')
        print(f"logged §{cmd_add(rest[0], ' '.join(rest[1:]))}")
    elif c == "list":
        print(render_toc(need_state()[1]), end="")
    elif c == "get":
        mx = 12000
        if "--max" in rest:
            i = rest.index("--max"); mx = int(rest[i + 1]); rest = rest[:i] + rest[i + 2:]
        cmd_get(rest[0] if rest else "tail", mx)
    elif c == "grep":
        cmd_grep(" ".join(rest))
    elif c == "hook":
        cmd_hook()
    elif c == "precompact":
        cmd_precompact()
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
