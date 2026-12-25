#!/usr/bin/env python3
"""Benchmark the toc plugin: does a session TOC preserve detail across compaction?

Conditions:
  nocompact    no compaction, no toc               (upper bound)
  compact      /compact after phases 1-3, no toc   (baseline)
  compact_toc  /compact after phases 1-3, toc on   (treatment)
  toc          no compaction, toc on               (overhead check)

Usage:
  python3 bench/run.py --model haiku --reps 1                 # pilot
  python3 bench/run.py --model sonnet --reps 3 --jobs 4
  python3 bench/run.py --summarize bench/runs/<stamp>
"""
import argparse
import concurrent.futures as cf
import glob
import json
import os
import pathlib
import statistics
import subprocess
import sys
import time
import uuid

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import scenario  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parent.parent
CONDITIONS = {
    "nocompact": dict(compact=False, toc=False),
    "compact": dict(compact=True, toc=False),
    "compact_toc": dict(compact=True, toc=True),
    "toc": dict(compact=False, toc=True),
}
ALLOWED = ["Read", "Edit", "Write", "Glob", "Grep", "Bash(python3 *)", "Bash(python *)",
           "Bash(pytest *)", "Bash(ls *)", "Bash(cat *)"]


def claude(ws, args, prompt, model, sid, resume, toc, log):
    cmd = ["claude", "-p", "--model", model, "--output-format", "json",
           "--setting-sources", "project", "--strict-mcp-config",
           "--permission-mode", "dontAsk", "--allowedTools=" + ",".join(ALLOWED),
           "--max-budget-usd", str(args.turn_budget)]
    if toc:
        cmd += ["--plugin-dir", str(ROOT / "plugin" / args.plugin)]
    cmd += ["--resume", sid] if resume else ["--session-id", sid]
    env = {k: v for k, v in os.environ.items() if k != "ANTHROPIC_API_KEY"}
    t0 = time.time()
    p = subprocess.run(cmd, input=prompt, cwd=ws, env=env, capture_output=True, text=True,
                       timeout=args.turn_timeout)
    try:
        out = json.loads(p.stdout)
    except ValueError:
        out = {"is_error": True, "result": (p.stdout + p.stderr)[-2000:]}
    out["_wall_s"] = round(time.time() - t0, 1)
    log.write(json.dumps({"prompt_head": prompt[:120], **out}) + "\n")
    log.flush()
    return out


def transcript_stats(sid):
    hits = glob.glob(os.path.expanduser(f"~/.claude/projects/*/{sid}.jsonl"))
    s = {"toc_add": 0, "toc_get": 0, "toc_grep": 0, "toc_list": 0, "transcript_peek": 0, "tool_calls": 0}
    if not hits:
        return s
    for line in open(hits[0]):
        try:
            r = json.loads(line)
        except ValueError:
            continue
        for b in (r.get("message") or {}).get("content") or []:
            if isinstance(b, dict) and b.get("type") == "tool_use":
                s["tool_calls"] += 1
                inp = json.dumps(b.get("input", {}))
                for k in ("add", "get", "grep", "list"):
                    if f"toc.py\\\" {k}" in inp or f"toc.py {k}" in inp:
                        s[f"toc_{k}"] += 1
                if ".claude/projects" in inp and "toc.py" not in inp:
                    s["transcript_peek"] += 1  # agent reading raw transcripts itself
    s["transcript"] = hits[0]
    return s


HIDDEN_RUNNER = """
import json, sys, unittest
sys.path.insert(0, '.')
suite = unittest.defaultTestLoader.loadTestsFromName('zz_hidden_test')
res = {}
class R(unittest.TextTestResult):
    def addSuccess(self, t): res[t._testMethodName] = True
    def addFailure(self, t, e): res[t._testMethodName] = False
    def addError(self, t, e): res[t._testMethodName] = False
unittest.TextTestRunner(resultclass=R, stream=open('/dev/null', 'w')).run(suite)
print(json.dumps(res))
"""


def grade_tests(ws):
    (ws / "zz_hidden_test.py").write_text(scenario.HIDDEN_TESTS)
    p = subprocess.run([sys.executable, "-I", "-c", HIDDEN_RUNNER], cwd=ws,
                       capture_output=True, text=True, timeout=120)
    # -I drops cwd from sys.path; the runner re-adds '.' explicitly
    try:
        res = json.loads(p.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        res = {}
    (ws / "zz_hidden_test.py").unlink()
    return res


def grade_quiz(answer):
    a = (answer or "").lower()
    out = []
    for keys, need_all in zip(scenario.QUIZ_KEY, scenario.QUIZ_ALL):
        ks = [k.lower() for k in keys]
        out.append(all(k in a for k in ks) if need_all else any(k in a for k in ks))
    return out


def one_run(args, outdir, cond, rep):
    cfg = CONDITIONS[cond]
    ws = outdir / f"{cond}-{rep}" / "ws"
    ws.mkdir(parents=True)
    for rel, body in scenario.SEED_FILES.items():
        f = ws / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(body)
    sid = str(uuid.uuid4())
    log = open(ws.parent / "turns.jsonl", "w")
    turns, quiz_answer, started = [], "", False
    for ph in scenario.phases(args.seed):
        out = claude(ws, args, ph["prompt"], args.model, sid, started, cfg["toc"], log)
        started = True
        turns.append(out)
        if ph.get("quiz"):
            quiz_answer = out.get("result", "")
        if cfg["compact"] and ph["id"] in ("p1_incident", "p2_logs", "p3_feature"):
            turns.append(claude(ws, args, "/compact", args.model, sid, True, cfg["toc"], log))
    log.close()
    tests = grade_tests(ws)
    quiz = grade_quiz(quiz_answer)
    ts = transcript_stats(sid)
    rec = {
        "condition": cond, "rep": rep, "model": args.model, "plugin": args.plugin, "session_id": sid,
        "tests_passed": sum(tests.values()), "tests_total": len(scenario.HIDDEN_TESTS.split("def test_")) - 1,
        "tests": tests, "quiz_score": sum(quiz), "quiz_total": len(quiz), "quiz": quiz,
        "quiz_answer": quiz_answer,
        "cost_usd": round(sum(t.get("total_cost_usd") or 0 for t in turns), 4),
        "output_tokens": sum((t.get("usage") or {}).get("output_tokens", 0) for t in turns),
        "wall_s": round(sum(t.get("_wall_s", 0) for t in turns), 1),
        "errors": sum(1 for t in turns if t.get("is_error")),
        **{k: v for k, v in ts.items() if k != "transcript"},
    }
    (ws.parent / "result.json").write_text(json.dumps(rec, indent=1))
    print(f"[done] {cond}-{rep}: tests {rec['tests_passed']}/{rec['tests_total']} "
          f"quiz {rec['quiz_score']}/{rec['quiz_total']} ${rec['cost_usd']} "
          f"toc add/get/grep {rec['toc_add']}/{rec['toc_get']}/{rec['toc_grep']}", flush=True)
    return rec


def summarize(outdir):
    recs = [json.loads(p.read_text()) for p in sorted(pathlib.Path(outdir).glob("*/result.json"))]
    if not recs:
        print("no results"); return
    def ms(xs):
        return f"{statistics.mean(xs):.2f}" + (f" ±{statistics.stdev(xs):.2f}" if len(xs) > 1 else "")
    print(f"\n{'condition':12} {'n':>2}  {'tests':>12} {'quiz':>12} {'cost $':>12} "
          f"{'toc add':>8} {'toc get+grep':>12}")
    order = [c for c in CONDITIONS if any(r["condition"] == c for r in recs)]
    for c in order:
        rs = [r for r in recs if r["condition"] == c]
        print(f"{c:12} {len(rs):>2}  {ms([r['tests_passed'] for r in rs]):>12} "
              f"{ms([r['quiz_score'] for r in rs]):>12} {ms([r['cost_usd'] for r in rs]):>12} "
              f"{ms([r['toc_add'] for r in rs]):>8} {ms([r['toc_get'] + r['toc_grep'] for r in rs]):>12}")
    print(f"\n(tests out of {recs[0]['tests_total']}, quiz out of {recs[0]['quiz_total']})")
    tnames = sorted({k for r in recs for k in r["tests"]})
    print("\nper-test pass rate:")
    for t in tnames:
        row = "  ".join(f"{c}={sum(r['tests'].get(t, False) for r in recs if r['condition'] == c)}"
                        f"/{sum(1 for r in recs if r['condition'] == c)}" for c in order)
        print(f"  {t:26} {row}")
    peeks = sum(r.get("transcript_peek", 0) for r in recs)
    if peeks:
        print(f"\nnote: {peeks} tool calls read raw transcripts outside toc (possible confound)")
    if any(r["errors"] for r in recs):
        print("note: some turns errored; see */turns.jsonl")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="sonnet")
    ap.add_argument("--reps", type=int, default=1)
    ap.add_argument("--plugin", choices=["toc", "toc-v2"], default="toc-v2", help="plugin version (toc is v1)")
    ap.add_argument("--jobs", type=int, default=3)
    ap.add_argument("--conditions", default="nocompact,compact,compact_toc")
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--turn-budget", type=float, default=3.0)
    ap.add_argument("--turn-timeout", type=int, default=1200)
    ap.add_argument("--out", default=str(ROOT / "bench" / "runs"))
    ap.add_argument("--summarize")
    args = ap.parse_args()
    if args.summarize:
        return summarize(args.summarize)
    outdir = pathlib.Path(args.out) / f"{time.strftime('%Y%m%d-%H%M%S')}-{args.model}"
    outdir.mkdir(parents=True)
    jobs = [(c, r) for r in range(args.reps) for c in args.conditions.split(",")]
    print(f"running {len(jobs)} sessions -> {outdir}", flush=True)
    with cf.ThreadPoolExecutor(args.jobs) as ex:
        futs = [ex.submit(one_run, args, outdir, c, r) for c, r in jobs]
        for f in cf.as_completed(futs):
            try:
                f.result()
            except Exception as e:  # keep other runs going
                print(f"[run failed] {e!r}", flush=True)
    summarize(outdir)


if __name__ == "__main__":
    main()
