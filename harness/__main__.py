"""toc research harness.

  python3 -m harness run    --exp NAME --bench locomo --split dev --conditions floor,fullctx,stock,toc \
                            --reps 1 --model claude-haiku-5-5 --judge-model claude-sonnet-5-5 [--max-episodes N]
  python3 -m harness judge  --exp NAME          # (run does this too)
  python3 -m harness report --exp NAME [--a toc --b stock] [--drop-flagged]
  python3 -m harness audit  --exp NAME
  python3 -m harness xjudge --exp NAME --judge openai:gpt-4o-mini --runs 3   # extra judges, no re-running

An experiment's frozen config (model, judge, prompts/plugin/dataset/split
hashes, episode limits) is written on first run; resuming with a different
frozen config is refused. Conditions and reps may be added later.
"""
import argparse
import collections
import hashlib
import json
import pathlib
import re
import sys
import time

from . import cc, datasets, judges, pipeline, stats
from .ledger import Ledger

HERE = pathlib.Path(__file__).resolve().parent
DEFAULT_ROOT = pathlib.Path.home() / "toc-bench"
DEFAULTS = {"arm": "prompted", "session_order": "file", "subset": None}  # for experiments created before a key existed
FROZEN = ("arm", "session_order", "subset", "bench", "split", "model", "judge_model", "judge_runs", "max_episodes", "max_questions", "max_sessions",
          "prompts_sha", "plugin_sha", "splits_sha", "pipeline_sha", "claude_version")


def _subset(bench, name):
    """'name@sha' of a pre-registered subset in subsets.json (the sha freezes its membership), or None."""
    if not name:
        return None
    subs = json.loads((HERE / "subsets.json").read_text()).get(bench, {})
    if name not in subs:
        sys.exit(f"no subset {name!r} for {bench} in subsets.json (have: {sorted(subs)})")
    return f"{name}@{hashlib.sha256(json.dumps(sorted(subs[name])).encode()).hexdigest()[:16]}"


def _sha(*paths):
    h = hashlib.sha256()
    for p in paths:
        for f in sorted(pathlib.Path(p).rglob("*")) if pathlib.Path(p).is_dir() else [pathlib.Path(p)]:
            if f.is_file() and "__pycache__" not in f.parts:
                h.update(f.read_bytes())
    return h.hexdigest()[:16]


class Exp:
    def __init__(self, args, create):
        self.root = pathlib.Path(args.root) / args.exp
        cfg_path = self.root / "exp.json"
        if cfg_path.exists():
            cfg = json.loads(cfg_path.read_text())
            if create:
                now = self._fresh(args)
                if getattr(args, "session_order", None) is None:  # not asked: keep what the experiment used
                    now.pop("session_order")
                bad = [k for k in FROZEN if k in now and now[k] != cfg.get(k, DEFAULTS.get(k))]
                if bad and not getattr(args, "accept_change", None):
                    sys.exit(f"refusing to resume: frozen config changed: {bad}\n"
                             f"  was: { {k: cfg.get(k) for k in bad} }\n  now: { {k: now[k] for k in bad} }\n"
                             f"  (pass --accept-change \"<reason>\" to record a deviation and continue)")
                if bad:
                    cfg.setdefault("deviations", []).append({
                        "at": time.strftime("%Y-%m-%dT%H:%M:%S"), "reason": args.accept_change,
                        "changed": {k: {"was": cfg.get(k), "now": now[k]} for k in bad}})
                    cfg.update({k: now[k] for k in bad})
                    cfg_path.write_text(json.dumps(cfg, indent=1))
        elif create:
            self.root.mkdir(parents=True, exist_ok=True)
            cfg = self._fresh(args)
            cfg["created"] = time.strftime("%Y-%m-%dT%H:%M:%S")
            cfg["data_sha256"] = datasets.FILES[cfg["bench"]][1]
            cfg_path.write_text(json.dumps(cfg, indent=1))
        else:
            sys.exit(f"no experiment at {self.root}")
        self.cfg = cfg
        for k, v in DEFAULTS.items():
            cfg.setdefault(k, v)
        for k in ("arm", "bench", "split", "model", "judge_model", "judge_runs", "max_episodes", "max_questions",
                  "max_sessions"):
            setattr(self, k, cfg[k])
        self.timeout = getattr(args, "timeout", 1800)
        self.ledger = Ledger(self.root / "ledger.db")

    @staticmethod
    def _fresh(a):
        arm = getattr(a, "arm", "prompted")
        prompt_files = [HERE / "prompts.py"] + ([HERE / "prompts_unprompted.py"] if arm == "unprompted" else [])
        return {"arm": arm, "session_order": getattr(a, "session_order", None) or "chronological",
                "subset": _subset(a.bench, getattr(a, "subset", None)),
                "bench": a.bench, "split": a.split, "model": a.model, "judge_model": a.judge_model,
                "judge_runs": a.judge_runs, "max_episodes": a.max_episodes, "max_questions": a.max_questions,
                "max_sessions": a.max_sessions,
                "prompts_sha": _sha(*prompt_files), "plugin_sha": _sha(pipeline.PLUGIN),
                "splits_sha": _sha(HERE / "splits.json"), "pipeline_sha": _sha(HERE / "pipeline.py"),
                "claude_version": cc.version()}

    def episodes(self):
        eps = datasets.episodes(self.bench, self.split, self.cfg["session_order"])
        if self.cfg["subset"]:
            name, sha = self.cfg["subset"].split("@")
            if _subset(self.bench, name) != self.cfg["subset"]:
                sys.exit(f"subset {name} in subsets.json no longer matches the frozen {self.cfg['subset']}")
            keep = set(json.loads((HERE / "subsets.json").read_text())[self.bench][name])
            eps = [e for e in eps if e["id"] in keep]
        if self.max_episodes:
            eps = eps[: self.max_episodes]
        for e in eps:
            if self.max_questions:
                e["questions"] = e["questions"][: self.max_questions]
            if self.max_sessions:  # smoke tests only
                e["sessions"] = e["sessions"][: self.max_sessions]
        return eps


def cmd_run(a):
    exp = Exp(a, create=True)
    cc.set_jobs(a.jobs)
    eps = exp.episodes()
    conds = a.conditions.split(",")
    vs = exp.cfg.setdefault("variant_sha", {})  # each toc variant is frozen at first use
    for c in conds:
        if pipeline.is_toc(c):
            sha = _sha(pipeline.toc_plugin(c))
            if c in vs and vs[c] != sha:
                sys.exit(f"refusing: plugin for {c} changed since first use; make a new variant (toc@vN) instead")
            vs[c] = sha
    (exp.root / "exp.json").write_text(json.dumps(exp.cfg, indent=1))
    log = lambda m: print(time.strftime("%H:%M:%S"), m, flush=True)  # noqa: E731
    log(f"exp={exp.root} bench={exp.bench}/{exp.split} episodes={len(eps)} "
        f"questions={sum(len(e['questions']) for e in eps)} conds={conds} reps={a.reps} model={exp.model}")
    pipeline.run_all(exp, eps, conds, a.reps, log, active=a.jobs + 1)
    if not a.no_judge:
        pipeline.judge_all(exp, eps, log)
    cmd_report(a, exp)


def cmd_judge(a):
    exp = Exp(a, create=False)
    cc.set_jobs(a.jobs)
    pipeline.judge_all(exp, exp.episodes())


def _failed_units(exp):
    """{(cond, rep, qid): (episode, category)} for questions with no answer because an ingest or answer
    unit still fails after the harness's retries. PROTOCOL.md, Exclusions: these count as wrong."""
    eps = {e["id"]: e for e in exp.episodes()}
    out = {}
    for key, kind, st, _ in exp.ledger.rows():
        if st != "failed" or kind not in ("ingest", "answer"):
            continue
        cond, rep, rest = key.split("/", 2)
        ep_id, unit = rest.split(f"/{kind}/", 1)
        for q in eps[ep_id]["questions"] if ep_id in eps else []:
            if kind == "ingest" or q["qid"] == unit:
                out[(cond, int(rep[1:]), q["qid"])] = (ep_id, q["category"])
    return out


def _drop_flagged(exp, scores):
    """Remove every (condition, rep, episode) in which any tool call was flagged by the audit."""
    bad = set()
    for f in pipeline.audit(exp):
        cond, rep, rest = f["key"].split("/", 2)
        bad.add((cond, int(rep[1:]), re.split(r"/(?:ingest|answer)/", rest, maxsplit=1)[0]))
    ep_of = {q["qid"]: e["id"] for e in exp.episodes() for q in e["questions"]}
    kept = {k: v for k, v in scores.items() if (k[0], k[1], ep_of.get(k[2])) not in bad}
    print(f"\n--drop-flagged: removed {len(scores) - len(kept)} of {len(scores)} scored answers "
          f"{dict(collections.Counter(k[0] for k in scores if k not in kept))}")
    return kept


def cmd_report(a, exp=None):
    exp = exp or Exp(a, create=False)
    all_scores = {}
    failed = _failed_units(exp)
    if failed:
        print(f"\n{len(failed)} answers missing after failed units, scored as wrong: "
              + ", ".join(f"{c}/r{r}/{q}" for c, r, q in sorted(failed)))
    for jn in stats.judges(exp.ledger):
        scores, meta = stats.collect(exp.ledger, jn)
        if not scores:
            continue
        for k, m in failed.items():
            scores.setdefault(k, 0.0)
            meta.setdefault(k[2], m)
        if getattr(a, "drop_flagged", False):
            scores = _drop_flagged(exp, scores)
        all_scores[jn] = scores
        label = f"{exp.judge_model} x{exp.judge_runs}" if jn == stats.PRIMARY else jn
        _report_one(a, exp, scores, meta, label)
    names = list(all_scores)
    if len(names) > 1:
        print("\njudge agreement (Cohen's kappa on shared answers):")
        for i, x in enumerate(names):
            for y in names[i + 1:]:
                ag = stats.agreement(all_scores[x], all_scores[y])
                if ag:
                    print(f"  {x} vs {y}: kappa={ag['kappa']:.3f} agree={ag['agree']:.3f} n={ag['n']}")
    _report_usage(exp)


def _order(conds):
    fixed = [c for c in ("floor", "fullctx", "stock", "toc") if c in conds]
    return fixed + sorted(c for c in conds if c not in fixed)


def _report_one(a, exp, scores, meta, label):
    conds = _order({k[0] for k in scores})
    print(f"\n== {exp.bench}/{exp.split}  arm={exp.arm}  model={exp.model}  judge={label}")
    rows = stats.accuracy_table(scores, meta, conds)
    print(f"{'cond':8} {'n_q':>5} {'reps':>4} {'acc':>7} {'rep_sd':>7}")
    for r in rows:
        sd = f"{r['rep_sd']:.3f}" if r["rep_sd"] is not None else "-"
        print(f"{r['cond']:8} {r['n_q']:>5} {r['reps']:>4} {r['acc']:>7.3f} {sd:>7}")
    cats = sorted({c for r in rows for c in r["by_cat"]})
    if cats:
        print("\nby category (acc / n):")
        for cat in cats:
            print(f"  {cat:28} " + "  ".join(
                f"{r['cond']}={r['by_cat'][cat][0]:.3f}/{r['by_cat'][cat][1]}" for r in rows if cat in r["by_cat"]))
    tocs = [c for c in conds if pipeline.is_toc(c)]
    pairs = [(a.a, a.b)] if getattr(a, "a", None) else (
        [(t, "stock") for t in tocs] + [(t, "toc") for t in tocs if t != "toc"]
        + [("stock", "floor"), ("fullctx", "stock")] + [("fullctx", t) for t in tocs])
    for x, y in pairs:
        res = stats.paired(scores, meta, x, y)
        if res:
            print(f"\npaired {x} − {y}: Δ={res['diff']:+.3f}  95% CI [{res['ci95'][0]:+.3f}, {res['ci95'][1]:+.3f}]"
                  f"  p={res['p']:.4f}  (n_q={res['n_q']}, clusters={res['n_clusters']}, "
                  f"q better/worse {res['q_better']}/{res['q_worse']})")


def _report_usage(exp):
    usage = collections.defaultdict(lambda: collections.Counter())
    status = collections.Counter()
    for key, kind, st, d in exp.ledger.rows():
        status[(kind, st)] += 1
        if kind in ("ingest", "answer") and d.get("usage"):
            u = d["usage"]
            c = key.split("/")[0]
            tools = d.get("tools", [])
            usage[c].update({"cost_usd": u["cost_usd"], "out_tok": u["out"], "calls": 1,
                             "toc_calls": sum(1 for t in tools if "toc.py" in t["input"])})
            if kind == "ingest":  # engagement: did the session actually store anything?
                wrote = any(t["name"] in ("Write", "Edit") for t in tools)
                logged = any("toc.py" in t["input"] and " add " in t["input"] for t in tools)
                usage[c].update({"ingests": 1, "ingest_mem_write": int(wrote), "ingest_toc_add": int(logged),
                                 "ingest_nothing": int(not wrote and not logged)})
    print("\nusage (notional $ on subscription) and ingestion engagement:")
    for c, u in usage.items():
        print(f"  {c:8} calls={u['calls']:>5} ${u['cost_usd']:.2f} out_tok={u['out_tok']} toc_calls={u['toc_calls']}"
              + (f" | ingests={u['ingests']} mem_write={u['ingest_mem_write']} toc_add={u['ingest_toc_add']}"
                 f" stored_nothing={u['ingest_nothing']}" if u["ingests"] else ""))
    print("units:", dict(status))
    vers = collections.Counter()
    for key, kind, st, d in exp.ledger.rows():
        if kind in ("ingest", "answer"):
            vers[(key.split("/")[0], (d.get("init") or {}).get("claude_code_version"))] += 1
    allv = {v for _, v in vers}
    print("claude code versions:", dict(vers))
    if len(allv) > 1:
        print(f"WARNING: experiment spans {len(allv)} Claude Code versions {sorted(map(str, allv))} — "
              "condition comparisons may be confounded")


def cmd_xjudge(a):
    exp = Exp(a, create=False)
    cc.set_jobs(a.jobs)
    judges.run(exp, exp.episodes(), a.judge, a.runs, workers=a.workers)
    cmd_report(a, exp)


def cmd_audit(a):
    exp = Exp(a, create=False)
    flags = pipeline.audit(exp)
    print(f"{len(flags)} out-of-bounds tool paths")
    for f in flags[:50]:
        print(" ", f)


def main():
    ap = argparse.ArgumentParser(prog="harness")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("run", "judge", "xjudge", "report", "audit"):
        p = sub.add_parser(name)
        p.add_argument("--exp", required=True)
        p.add_argument("--root", default=str(DEFAULT_ROOT))
        p.add_argument("--jobs", type=int, default=2)
        if name == "run":
            p.add_argument("--bench", choices=["locomo", "longmemeval"], required=True)
            p.add_argument("--split", choices=["dev", "test"], required=True)
            p.add_argument("--conditions", default="floor,fullctx,stock,toc")
            p.add_argument("--arm", choices=["prompted", "unprompted"], default="prompted",
                           help="prompted: ingestion asks to save to memory; unprompted: neutral replay")
            p.add_argument("--session-order", choices=["file", "chronological"], default=None,
                           help="LongMemEval haystack order; new experiments default to chronological, "
                                "existing ones keep what they used")
            p.add_argument("--subset", default=None, help="pre-registered subset name from subsets.json (e.g. test200)")
            p.add_argument("--reps", type=int, default=1)
            p.add_argument("--model", default="claude-haiku-5-5")
            p.add_argument("--judge-model", default="claude-sonnet-5-5")
            p.add_argument("--judge-runs", type=int, default=3)
            p.add_argument("--max-episodes", type=int, default=0)
            p.add_argument("--max-questions", type=int, default=0)
            p.add_argument("--max-sessions", type=int, default=0, help="smoke tests only")
            p.add_argument("--timeout", type=int, default=1800)
            p.add_argument("--no-judge", action="store_true")
            p.add_argument("--accept-change", help="record a deviation and resume despite frozen-config changes")
        if name == "xjudge":
            p.add_argument("--judge", required=True, help="claude:<m> | openai:<m> | oai-compat:<m>@<base_url>")
            p.add_argument("--runs", type=int, default=3)
            p.add_argument("--workers", type=int, default=8)
        if name in ("report", "xjudge"):
            p.add_argument("--a")
            p.add_argument("--b")
            p.add_argument("--drop-flagged", action="store_true",
                           help="sensitivity analysis: leave out units with audit flags (see PROTOCOL.md, Exclusions)")
    a = ap.parse_args()
    {"run": cmd_run, "judge": cmd_judge, "xjudge": cmd_xjudge, "report": cmd_report, "audit": cmd_audit}[a.cmd](a)


if __name__ == "__main__":
    main()
