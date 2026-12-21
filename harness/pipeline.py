"""Conditions, ingestion, answering, judging and contamination audit.

Conditions (all use the same model, prompts, questions and judge):
  floor    no memory: question only, tools off
  fullctx  every session transcript inline in the prompt, tools off (ceiling)
  stock    stock Claude Code + auto-memory: ingest session-by-session, answer in fresh sessions
  toc      identical to stock, plus the toc plugin (the only difference)

Memory conditions ingest each benchmark session as its own Claude Code session,
in order, in one workspace per (condition, rep, episode). Each question is then
answered in a fresh, non-persisted, read-only session in that workspace, so
questions cannot see or alter each other.
"""
import concurrent.futures as cf
import hashlib
import json
import pathlib
import re
import tempfile
import uuid

from . import cc, prompts, prompts_unprompted

ROOT = pathlib.Path(__file__).resolve().parent.parent
PLUGIN = ROOT / "plugin" / "toc"
TOC = PLUGIN / "bin" / "toc.py"
PROJECTS = pathlib.Path.home() / ".claude" / "projects"
MEMORY_CONDS = ("stock", "toc")


def base_cond(cond):
    """'toc@v2' -> 'toc'. Variants are separate, immutable plugin dirs: plugin/toc-<variant>/."""
    return (cond or "").split("@")[0]


def is_memory(cond):
    return base_cond(cond) in MEMORY_CONDS


def is_toc(cond):
    return base_cond(cond) == "toc"


def toc_plugin(cond):
    var = cond.partition("@")[2]
    return ROOT / "plugin" / (f"toc-{var}" if var else "toc")


def toc_script(cond):
    return toc_plugin(cond) / "bin" / "toc.py"
PLAIN_CONDS = ("floor", "fullctx")
DENY = [f"Read(/{ROOT}/**)", f"Edit(/{ROOT}/**)", f"Write(/{ROOT}/**)"]  # data, harness, plugin source


def slug(path):
    return re.sub(r"[^A-Za-z0-9]", "-", str(path))


WS_ROOT = pathlib.Path.home() / "ccws"  # neutral: no benchmark/condition/experiment names in the path


def ws_path(exp, cond, rep, ep_id):
    h = hashlib.sha256(f"{exp.root.name}|{exp.bench}|{cond}|{rep}|{ep_id}".encode()).hexdigest()[:12]
    return WS_ROOT / h


# ----------------------------------------------------------------- flags per phase
def flags_for(cond, phase):
    if cond in PLAIN_CONDS or phase == "judge":
        return ["--tools", "", "--system-prompt", prompts.PLAIN_SYSTEM, "--max-turns", "1",
                "--no-session-persistence"], {"CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1",
                                              "CLAUDE_CODE_DISABLE_CLAUDE_MDS": "1"}
    if phase == "ingest":
        allow = ["Read", "Write", "Edit", "Glob", "Grep"]
        if is_toc(cond):
            allow.append(f"Bash(python3 {toc_script(cond)} *)")
        env = {}
    else:  # answer: read-only, not persisted
        allow = ["Read", "Glob", "Grep"]
        if is_toc(cond):
            t = toc_script(cond)
            allow += [f"Bash(python3 {t} get *)", f"Bash(python3 {t} grep *)", f"Bash(python3 {t} list)"]
        env = {"TOC_READONLY": "1"}
    f = ["--permission-mode", "dontAsk", "--allowedTools=" + ",".join(allow),
         "--disallowedTools=" + ",".join(DENY + (["Write", "Edit"] if phase == "answer" else []))]
    if phase == "answer":
        f.append("--no-session-persistence")
    if is_toc(cond):
        f += ["--plugin-dir", str(toc_plugin(cond))]
    return f, env


# ----------------------------------------------------------------- prompt builders
def _fmt(bench, table, ep):
    a, b = ep["speakers"] or ("", "")
    return table[bench].format(a=a, b=b)


def ingest_prompt(ep, s, arm="prompted"):
    if arm == "unprompted":
        return prompts_unprompted.INGEST.format(date=s["date"], who=_fmt(ep["bench"], prompts.WHO, ep),
                                                transcript=s["transcript"])
    return prompts.INGEST.format(k=s["k"], n=len(ep["sessions"]), date=s["date"],
                                 who=_fmt(ep["bench"], prompts.WHO, ep), transcript=s["transcript"])


def answer_prompt(cond, ep, q, arm="prompted"):
    if cond == "fullctx":
        tr = "\n\n".join(f"[Session {s['k']} — {s['date']}]\n{s['transcript']}" for s in ep["sessions"])
        context, source = prompts.FULLCTX.format(transcripts=tr), prompts.SOURCE["context"]
    else:
        context, source = "", prompts.SOURCE["memory" if is_memory(cond) else "none"]
    date_line = f"Current date: {q['qdate']}\n" if q.get("qdate") else ""
    if arm == "unprompted":
        return prompts_unprompted.ANSWER.format(context=context, date_line=date_line,
                                                about=_fmt(ep["bench"], prompts.ABOUT, ep), question=q["question"])
    return prompts.ANSWER.format(context=context, date_line=date_line, about=_fmt(ep["bench"], prompts.ABOUT, ep),
                                 source=source, question=q["question"])


def judge_prompt(bench, q, response):
    if bench == "locomo":
        return prompts.LOCOMO_J.format(question=q["question"], gold_answer=q["gold"], generated_answer=response)
    return prompts.lme_judge_prompt(q["qtype"], q["question"], q["gold"], response, q["abstain"])


def parse_judgement(bench, text):
    t = text or ""
    if bench == "locomo":
        m = re.search(r'"label"\s*:\s*"?(CORRECT|WRONG)', t, re.I)
        if m:
            return int(m.group(1).upper() == "CORRECT")
        hits = re.findall(r"\b(CORRECT|WRONG)\b", t)
        return int(hits[-1] == "CORRECT") if hits else 0
    return int("yes" in t.lower())  # official LongMemEval rule


# ----------------------------------------------------------------- units
def _record(exp, key, kind, out, extra=None):
    data = {"result": out.get("result"), "is_error": bool(out.get("is_error")), "usage": cc.usage_summary(out),
            "attempts": out.get("_attempts"), "tools": out.get("_tools", []), "init": out.get("_init", {}),
            **(extra or {})}
    exp.ledger.put(key, kind, "failed" if out.get("is_error") else "done", data)
    return data


def ingest_episode(exp, cond, rep, ep):
    ws = ws_path(exp, cond, rep, ep["id"])
    ws.mkdir(parents=True, exist_ok=True)
    flags, env = flags_for(cond, "ingest")
    for s in ep["sessions"]:
        key = f"{cond}/r{rep}/{ep['id']}/ingest/{s['k']:03d}"
        if exp.ledger.done(key):
            continue
        sid = str(uuid.uuid4())
        out = cc.run(ingest_prompt(ep, s, exp.arm), cwd=ws, model=exp.model, flags=flags + ["--session-id", sid],
                     env=env, timeout=exp.timeout)
        d = _record(exp, key, "ingest", out, {"session_id": sid, "ws": str(ws)})
        if d["is_error"]:
            return False  # stop this chain; a resume retries from here
    return True


def answer_unit(exp, cond, rep, ep, q):
    key = f"{cond}/r{rep}/{ep['id']}/answer/{q['qid']}"
    if exp.ledger.done(key):
        return
    if is_memory(cond):
        cwd = ws_path(exp, cond, rep, ep["id"])
    else:
        cwd = pathlib.Path(tempfile.mkdtemp(prefix="ccq-"))
    flags, env = flags_for(cond, "answer")
    out = cc.run(answer_prompt(cond, ep, q, exp.arm), cwd=cwd, model=exp.model, flags=flags, env=env, timeout=exp.timeout)
    _record(exp, key, "answer", out, {"qid": q["qid"], "episode": ep["id"], "category": q["category"],
                                      "cond": cond, "rep": rep, "ws": str(cwd)})


def judge_unit(exp, akey, adata, q, j):
    key = f"{akey}/judge{j}"
    if exp.ledger.done(key):
        return
    flags, env = flags_for(None, "judge")
    out = cc.run(judge_prompt(exp.bench, q, adata["result"] or ""), cwd=tempfile.gettempdir(),
                 model=exp.judge_model, flags=flags, env=env, timeout=600)
    if out.get("is_error"):
        exp.ledger.put(key, "judge", "failed", {"result": out.get("result")})
        return
    exp.ledger.put(key, "judge", "done", {
        "score": parse_judgement(exp.bench, out.get("result")), "raw": (out.get("result") or "")[:500],
        "qid": adata["qid"], "episode": adata["episode"], "category": adata["category"],
        "cond": adata["cond"], "rep": adata["rep"], "usage": cc.usage_summary(out)})


# ----------------------------------------------------------------- orchestration
def run_all(exp, episodes, conditions, reps, log=print, active=3):
    # Only `active` episode chains at a time: under throttling, finishing whole episodes beats
    # advancing many in parallel, and partial runs stay analysable (complete, paired episodes).
    with cf.ThreadPoolExecutor(max_workers=max(1, active)) as pool:
        futs = []
        # interleaved: all conditions of an episode are scheduled next to each other, so every
        # condition runs in the same time window (throttling, backend drift)
        # On resume, episodes with the least work left go first. All conditions of an episode share
        # one sort key, so they stay adjacent (interleaved) and run in the same time window.
        def left(rep, ep, cond):
            if not is_memory(cond):
                return 0
            pre = f"{cond}/r{rep}/{ep['id']}/ingest/"
            return len(ep["sessions"]) - sum(1 for _, _, s, _ in exp.ledger.rows("ingest", pre) if s == "done")

        jobs = []
        for rep in range(reps):
            for i, ep in enumerate(episodes):
                key = (rep, sum(left(rep, ep, c) for c in conditions), i)
                jobs += [(key, rep, ep, cond) for cond in conditions]
        for _, rep, ep, cond in sorted(jobs, key=lambda j: j[0]):
            futs.append(pool.submit(_episode_job, exp, cond, rep, ep, log))
        for f in cf.as_completed(futs):
            f.result()


def _episode_job(exp, cond, rep, ep, log):
    if is_memory(cond) and not ingest_episode(exp, cond, rep, ep):
        log(f"[ingest failed] {cond}/r{rep}/{ep['id']} — will resume on next run")
        return
    with cf.ThreadPoolExecutor(max_workers=4) as inner:
        list(inner.map(lambda q: answer_unit(exp, cond, rep, ep, q), ep["questions"]))
    log(f"[answered] {cond}/r{rep}/{ep['id']} ({len(ep['questions'])} q)")


def judge_all(exp, episodes, log=print):
    qs = {q["qid"]: q for ep in episodes for q in ep["questions"]}
    work = [(k, d) for k, kind, s, d in exp.ledger.rows("answer") if s == "done" and d["qid"] in qs]
    with cf.ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(lambda kd_j: judge_unit(exp, kd_j[0][0], kd_j[0][1], qs[kd_j[0][1]["qid"]], kd_j[1]),
                      [(kd, j) for kd in work for j in range(exp.judge_runs)]))
    log(f"[judged] {len(work)} answers x {exp.judge_runs} judge runs")


# ----------------------------------------------------------------- audit
FIELD_RX = re.compile(r'"(?:file_path|path|notebook_path)"\s*:\s*"([^"]+)"')
CMD_RX = re.compile(r'"command"\s*:\s*"((?:[^"\\]|\\.)*)"')
PATH_RX = re.compile(r"(/(?:Users|private|tmp|var|home|etc|opt)[^\s\"'\\,;)]*|~/[^\s\"'\\,;)]*)")


def touched_paths(tool):
    """Paths a tool call actually operates on: file/path fields, and paths inside Bash commands.
    (Not file *contents* — memory notes legitimately mention paths from the conversations.)"""
    inp = tool["input"]
    paths = FIELD_RX.findall(inp)
    if tool["name"] == "Bash":
        for c in CMD_RX.findall(inp):
            c = re.sub(r'\\"(?:[^"\\]|\\.)*?\\"', "", c)  # drop quoted args (content, e.g. toc gists)
            c = re.sub(r"'[^']*'", "", c)
            paths += PATH_RX.findall(c)
    return paths


def audit(exp):
    """Flag any tool call touching paths outside the unit's own workspace and memory dir."""
    flags = []
    home = str(pathlib.Path.home())
    for key, kind, status, d in exp.ledger.rows():
        if kind not in ("ingest", "answer") or not d.get("tools"):
            continue
        ws = d.get("ws", "")
        own = [ws, str(PROJECTS / slug(ws)), str(PROJECTS / slug(pathlib.Path(ws).resolve())),
               str(ROOT / "plugin")]
        for t in d["tools"]:
            for p in touched_paths(t):
                p2 = p.replace("~", home, 1) if p.startswith("~") else p
                if not p2.startswith("/"):
                    p2 = str(pathlib.Path(ws) / p2)  # relative to the workspace
                if not any(p2.startswith(o) for o in own if o):
                    flags.append({"key": key, "tool": t["name"], "path": p})
    return flags
