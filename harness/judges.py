"""Additional judges over answers already in the ledger (no re-running of
ingestion or answering). Same verbatim prompts and parsing rules as the
primary judge, so judges differ only in the grading model.

Judge spec (--judge):
  claude:<model>                       e.g. claude:claude-haiku-5-5     (subscription)
  openai:<model>                       e.g. openai:gpt-4o-mini          (OPENAI_API_KEY)
  oai-compat:<model>@<base_url>        e.g. oai-compat:gpt-oss:20b@http://localhost:11434/v1   (local, e.g. Ollama)

Ledger keys: <answer key>/xj/<judge name>/<run>
"""
import concurrent.futures as cf
import json
import os
import tempfile
import time
import urllib.error
import urllib.request

from . import cc, pipeline


def parse_spec(spec):
    kind, rest = spec.split(":", 1)
    if kind == "oai-compat":
        model, base = rest.rsplit("@", 1)
    elif kind == "openai":
        model, base = rest, "https://api.openai.com/v1"
    elif kind == "claude":
        model, base = rest, None
    else:
        raise SystemExit(f"unknown judge kind in {spec!r}")
    name = f"{kind}-{model}".replace("/", "_").replace(":", "_").replace("@", "_")
    return {"kind": kind, "model": model, "base": base, "name": name, "spec": spec}


def _chat(j, prompt, bench, retries=8):
    body = {"model": j["model"], "messages": [{"role": "user", "content": prompt}]}
    reasoning = "gpt-oss" in j["model"] or j["model"].startswith(("o1", "o3", "o4", "gpt-5"))
    if reasoning:
        body["reasoning_effort"] = "low"  # leave room to think; answer is still parsed by the official rule
    else:
        body["temperature"] = 0.0  # official settings
        if bench == "locomo":
            body["response_format"] = {"type": "json_object"}
        else:
            body["max_tokens"] = 10
    headers = {"Content-Type": "application/json"}
    key = os.environ.get("OPENAI_API_KEY") if j["kind"] == "openai" else os.environ.get("OAI_COMPAT_API_KEY")
    if key:
        headers["Authorization"] = f"Bearer {key}"
    delay = 5
    for attempt in range(retries):
        try:
            req = urllib.request.Request(j["base"].rstrip("/") + "/chat/completions",
                                         data=json.dumps(body).encode(), headers=headers)
            with urllib.request.urlopen(req, timeout=300) as r:
                d = json.load(r)
            return d["choices"][0]["message"].get("content") or "", d.get("usage", {})
        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 502, 503, 504) and attempt < retries - 1:
                time.sleep(delay); delay = min(delay * 2, 300); continue
            raise
        except (urllib.error.URLError, TimeoutError):
            if attempt < retries - 1:
                time.sleep(delay); delay = min(delay * 2, 300); continue
            raise


def grade(exp, j, akey, adata, q, run):
    key = f"{akey}/xj/{j['name']}/{run}"
    if exp.ledger.done(key):
        return
    prompt = pipeline.judge_prompt(exp.bench, q, adata["result"] or "")
    try:
        if j["kind"] == "claude":
            flags, env = pipeline.flags_for(None, "judge")
            out = cc.run(prompt, cwd=tempfile.gettempdir(), model=j["model"], flags=flags, env=env, timeout=600)
            if out.get("is_error"):
                raise RuntimeError(str(out.get("result"))[:300])
            text, usage = out.get("result") or "", cc.usage_summary(out)
        else:
            text, usage = _chat(j, prompt, exp.bench)
    except Exception as e:  # noqa: BLE001
        exp.ledger.put(key, "xjudge", "failed", {"error": repr(e)[:500], "judge": j["name"]})
        return
    exp.ledger.put(key, "xjudge", "done", {
        "score": pipeline.parse_judgement(exp.bench, text), "raw": text[:500], "judge": j["name"],
        "qid": adata["qid"], "episode": adata["episode"], "category": adata["category"],
        "cond": adata["cond"], "rep": adata["rep"], "usage": usage})


def run(exp, episodes, spec, runs, workers=8, log=print):
    j = parse_spec(spec)
    qs = {q["qid"]: q for ep in episodes for q in ep["questions"]}
    work = [(k, d) for k, kind, s, d in exp.ledger.rows("answer") if s == "done" and d["qid"] in qs]
    with cf.ThreadPoolExecutor(max_workers=workers) as pool:
        list(pool.map(lambda x: grade(exp, j, x[0][0], x[0][1], qs[x[0][1]["qid"]], x[1]),
                      [(kd, r) for kd in work for r in range(runs)]))
    failed = sum(1 for _, _, s, d in exp.ledger.rows("xjudge") if s == "failed" and d.get("judge") == j["name"])
    log(f"[{j['name']}] judged {len(work)} answers x {runs} runs ({failed} failed)")
    return j["name"]
