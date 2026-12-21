"""Headless Claude Code runner: hermetic flags, retries/backoff for subscription
rate limits, usage capture."""
import json
import os
import pathlib
import re
import subprocess
import threading
import time
import uuid

LIMIT_RX = re.compile(r"rate.?limit|usage limit|hit your limit|overloaded|529|429|too many requests|"
                      r"temporarily unavailable|timed? ?out|ECONNRESET|socket hang up", re.I)
AUTH_RX = re.compile(r"Failed to authenticate|OAuth session expired|not logged in|please run /login|invalid api key", re.I)
QUOTA_RX = re.compile(r"hit your (\d+-hour |weekly |daily )?limit|usage limit|limit · resets", re.I)


class Gate:
    """Global concurrency limit + shared pause when the subscription is throttled."""

    def __init__(self, jobs):
        self.sem = threading.BoundedSemaphore(jobs)
        self.lock = threading.Lock()
        self.paused_until = 0.0

    def pause(self, seconds):
        with self.lock:
            self.paused_until = max(self.paused_until, time.time() + seconds)

    def wait(self):
        while True:
            with self.lock:
                left = self.paused_until - time.time()
            if left <= 0:
                return
            time.sleep(min(left, 30))


GATE = Gate(2)

_PINNED = pathlib.Path(__file__).resolve().parent.parent / "tools" / "claude-code" / "node_modules" / ".bin" / "claude"
# A pinned Claude Code build, so every condition of an experiment runs the same version.
CLAUDE_BIN = os.environ.get("TOC_BENCH_CLAUDE") or (str(_PINNED) if _PINNED.exists() else "claude")


def set_jobs(n):
    global GATE
    GATE = Gate(n)


def base_env(extra=None):
    env = {k: v for k, v in os.environ.items() if k != "ANTHROPIC_API_KEY"}  # bill the subscription
    env["DISABLE_AUTOUPDATER"] = "1"
    env.update(extra or {})
    return env


def run(prompt, *, cwd, model, flags=(), env=None, timeout=1800, max_attempts=10, log=None):
    """Run one `claude -p` call. Returns dict with result/usage/cost/is_error/attempts."""
    delay = 60
    attempt = 0
    failures = 0  # only non-throttle failures count toward max_attempts
    flags = list(flags)
    while True:
        attempt += 1
        if attempt > 1 and "--session-id" in flags:  # a failed attempt may have created the session
            flags[flags.index("--session-id") + 1] = str(uuid.uuid4())
        # stream-json so tool calls are visible even with --no-session-persistence (needed for the audit)
        cmd = [CLAUDE_BIN, "-p", "--model", model, "--output-format", "stream-json", "--verbose",
               "--setting-sources", "project", "--strict-mcp-config", *flags]
        GATE.wait()
        with GATE.sem:
            t0 = time.time()
            try:
                p = subprocess.run(cmd, input=prompt, cwd=cwd, env=base_env(env), capture_output=True,
                                   text=True, timeout=timeout)
                raw, err = p.stdout, p.stderr
            except subprocess.TimeoutExpired:
                raw, err = "", "timed out"
            wall = time.time() - t0
        out = parse_stream(raw)
        if out is None:
            out = {"is_error": True, "result": (raw + "\n" + err)[-3000:], "_tools": []}
        out["_wall_s"] = round(wall, 1)
        out["_attempts"] = attempt
        if log:
            log({"attempt": attempt, "is_error": out.get("is_error"), "head": str(out.get("result"))[:300],
                 "wall_s": out["_wall_s"]})
        text = f"{out.get('result', '')} {err}"
        if not out.get("is_error"):
            return out
        if AUTH_RX.search(text):
            # login expired: wait for it to refresh / for the user to log in again; never fail the unit
            print(time.strftime("%H:%M:%S"), "AUTH ERROR — waiting; run `claude /login` if this persists",
                  flush=True)
            GATE.pause(600)
            continue
        if QUOTA_RX.search(text):
            # subscription usage window exhausted: wait for the reset, never count as a failure
            GATE.pause(900)
            continue
        if LIMIT_RX.search(text):
            GATE.pause(delay)  # everyone backs off together
            delay = min(delay * 2, 1800)
            continue
        failures += 1
        if failures >= min(3, max_attempts):  # non-throttle error: give up after 3
            return out
        time.sleep(10)


def parse_stream(raw):
    """Return the final `result` event, with every tool call attached as _tools."""
    result, tools, init = None, [], {}
    for line in raw.splitlines():
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        t = ev.get("type")
        if t == "result":
            result = ev
        elif t == "system" and ev.get("subtype") == "init":
            init = {k: ev.get(k) for k in ("model", "tools", "plugins", "mcp_servers", "claude_code_version")}
        elif t == "assistant":
            for b in (ev.get("message") or {}).get("content") or []:
                if isinstance(b, dict) and b.get("type") == "tool_use":
                    tools.append({"name": b.get("name"), "input": json.dumps(b.get("input"))[:2000]})
    if result is None:
        return None
    result["_tools"] = tools
    result["_init"] = init
    return result


def usage_summary(out):
    u = out.get("usage") or {}
    return {"cost_usd": out.get("total_cost_usd") or 0.0,
            "in": u.get("input_tokens", 0), "cache_read": u.get("cache_read_input_tokens", 0),
            "cache_write": u.get("cache_creation_input_tokens", 0), "out": u.get("output_tokens", 0),
            "turns": out.get("num_turns", 0), "wall_s": out.get("_wall_s", 0),
            "models": sorted((out.get("modelUsage") or {}).keys())}


def version():
    try:
        return subprocess.run([CLAUDE_BIN, "--version"], capture_output=True, text=True, timeout=30).stdout.strip()
    except Exception as e:  # noqa: BLE001
        return f"unknown ({e})"
