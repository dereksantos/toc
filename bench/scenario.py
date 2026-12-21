"""Scenario: 'inventory service' — a multi-phase session whose critical details
live ONLY in the conversation (buried in long pasted docs/logs), never in files.

Phases 1-3 introduce details (with compaction between phases in compact
conditions). Phase 4 asks the agent to implement code that depends on them;
hidden tests grade it. Phase 5 is a recall quiz.

Everything is deterministic (seeded) so all conditions see identical input.
"""
import random
import textwrap

# ---------------------------------------------------------------- needles
FACTS = {
    "max_attempts": 7,
    "base_ms": 250,
    "cap_s": 8,
    "legacy_prefix": "ZQ-",
    "exempt_customer": "CUST-0093",
    "db_timeout_ms": 4500,
    "env_prefix": "INVX_",
    "wh_code": "WH-17",
    "wh_correct": "reno",
    "wh_wrong": "sparks",
    "commander": "Priya Okonkwo",
    "first_failing_req": "req-8f3a21",
    "restock_limit": 5000,
}

# ---------------------------------------------------------------- seed repo
SEED_FILES = {
    "inventory/__init__.py": "",
    "inventory/warehouses.py": textwrap.dedent('''\
        """Warehouse code -> site name mapping (migrated 2023)."""
        WAREHOUSES = {
            "WH-01": "fresno",
            "WH-04": "stockton",
            "WH-09": "modesto",
            "WH-12": "sacramento",
            "WH-17": "sparks",
            "WH-21": "carson",
            "WH-33": "elko",
        }


        def site_for(code: str) -> str:
            return WAREHOUSES[code]
        '''),
    "inventory/stock.py": textwrap.dedent('''\
        """In-memory stock levels."""
        _LEVELS: dict[str, int] = {}


        def level(sku: str) -> int:
            return _LEVELS.get(sku, 0)


        def _set(sku: str, qty: int) -> None:
            _LEVELS[sku] = qty
        '''),
    "inventory/validation.py": textwrap.dedent('''\
        import re

        SKU_RE = re.compile(r"^[A-Z]{2}-\\d{4}$")
        '''),
    "tests/__init__.py": "",
    "tests/test_stock.py": textwrap.dedent('''\
        import unittest
        from inventory import stock


        class TestStock(unittest.TestCase):
            def test_level_default(self):
                self.assertEqual(stock.level("AB-0001"), 0)


        if __name__ == "__main__":
            unittest.main()
        '''),
    "README.md": "# inventory\n\nToy inventory service. Run tests with `python3 -m pytest -q`.\n",
}

# ---------------------------------------------------------------- filler
NAMES = ["Marcus Lee", "Dana Whitfield", "Tomás Ruiz", "Aiko Tanaka", "Sven Larsen",
         "Grace Mbeki", "Omar Haddad", "Lena Fischer", "Raj Patel", "Chloe Martin"]
SERVICES = ["order-api", "pricing", "fulfillment", "ledger", "notifier", "catalog", "auth-gw"]
CHATTER = [
    "{n}: dashboards show p99 on {s} back under 400ms",
    "{n}: I can take the follow-up on {s} alert thresholds",
    "{n}: we should double check the {s} canary config before Friday",
    "{n}: +1, also the runbook for {s} is out of date",
    "{n}: paging for {s} was noisy, ~{k} duplicate pages",
    "{n}: not sure {s} was involved at all honestly",
    "{n}: deploy freeze on {s} lifted at {t}",
    "{n}: can we get a graph of {s} queue depth for the writeup",
    "{n}: the {s} dependency upgrade is unrelated, it shipped last week",
    "{n}: I'll file a ticket for {s} log retention",
]


def _chat(rng, k):
    out = []
    for _ in range(k):
        out.append(rng.choice(CHATTER).format(
            n=rng.choice(NAMES), s=rng.choice(SERVICES), k=rng.randint(3, 40),
            t=f"{rng.randint(10, 23)}:{rng.randint(0, 59):02d}"))
    return out


def incident_doc(rng):
    L = ["# Incident review — INC-2291 (order placement degradation, 2026-11-12)", "",
         "Attendees: " + ", ".join(rng.sample(NAMES, 7)) + f", {FACTS['commander']}", "",
         "## Summary",
         "Order placement error rate peaked at 31% for 47 minutes. Retries amplified load on ledger.",
         "", "## Timeline (UTC)"]
    h, m = 14, 2
    for _ in range(45):
        m += rng.randint(1, 3)
        if m >= 60:
            h, m = h + 1, m - 60
        L.append(f"- {h:02d}:{m:02d} " + rng.choice([
            f"{rng.choice(SERVICES)} error rate {rng.randint(1, 31)}%",
            f"{rng.choice(NAMES)} acknowledged page",
            f"rollback of {rng.choice(SERVICES)} started",
            f"ledger connection pool saturated ({rng.randint(180, 256)}/256)",
            "status page updated",
            f"retry storm observed: {rng.randint(3, 9)}x normal request volume",
        ]))
    L.insert(L.index("## Timeline (UTC)") + 1,
             f"- 14:00 Incident commander: {FACTS['commander']} (took over from on-call)")
    L += ["", "## Discussion (lightly edited chat log)"]
    disc = _chat(rng, 70)
    disc.insert(23, f"{rng.choice(NAMES)}: side note — any SKU starting with "
                    f"{FACTS['legacy_prefix']} is a legacy catalog code; those should just be rejected "
                    "at validation, they caused half the bad inserts")
    disc.insert(41, f"{rng.choice(NAMES)}: ledger DB timeout was 30s, way too long. "
                    f"We agreed {FACTS['db_timeout_ms']}ms as the new default, make it configurable")
    L += disc
    L += ["", "## Action items",
          f"1. Retry policy for ledger calls: max {FACTS['max_attempts']} attempts total, exponential backoff "
          f"starting at {FACTS['base_ms']}ms and doubling each retry, capped at {FACTS['cap_s']}s. (owner: Raj)",
          "2. Add per-customer rate limiting on order-api (owner: Grace)",
          "3. Fix stale runbooks (owner: Dana)",
          "4. Alert dedup for paging (owner: Sven)",
          "", "## Metrics"]
    for _ in range(40):
        L.append(f"| {rng.choice(SERVICES):12} | p50 {rng.randint(20, 90)}ms | p99 {rng.randint(150, 2400)}ms "
                 f"| err {rng.random() * 5:.2f}% | rps {rng.randint(50, 3000)} |")
    L += ["", "## Appendix B — rate limit exceptions",
          *_chat(rng, 12),
          f"Agreed: {FACTS['exempt_customer']} (Halvorsen Freight, bulk EDI integration) is exempt from "
          "per-customer rate limiting; everyone else gets limited.",
          *_chat(rng, 10)]
    return "\n".join(L)


def log_dump(rng):
    L = []
    t = 0
    first = True
    for i in range(320):
        t += rng.randint(50, 900)
        ts = f"2026-11-27T09:{(t // 60000) % 60:02d}:{(t // 1000) % 60:02d}.{t % 1000:03d}Z"
        rid = f"req-{rng.getrandbits(24):06x}"
        wh = rng.choice(["WH-01", "WH-04", "WH-09", "WH-12", "WH-17", "WH-21", "WH-33"])
        if wh == "WH-17" and i > 60:
            if first:
                rid = FACTS["first_failing_req"]
                first = False
            L.append(f'{ts} ERROR fulfillment request_id={rid} warehouse={wh} site=sparks '
                     f'msg="allocation failed: site sparks has no bin for sku"')
        else:
            lvl = rng.choices(["INFO", "INFO", "INFO", "WARN", "DEBUG"])[0]
            msg = rng.choice([
                f'allocated qty={rng.randint(1, 40)}', 'cache miss, fetched from catalog',
                f'slow query {rng.randint(200, 1500)}ms', 'retrying notifier webhook',
                'token refreshed', f'queue depth {rng.randint(0, 300)}'])
            L.append(f'{ts} {lvl} {rng.choice(SERVICES)} request_id={rid} warehouse={wh} msg="{msg}"')
    L.insert(250, f'2026-11-27T09:41:07.112Z WARN migration-audit msg="mapping drift: {FACTS["wh_code"]} '
                  f'resolves to site={FACTS["wh_wrong"]} but bins were moved to site={FACTS["wh_correct"]} in Q3; '
                  f'{FACTS["wh_code"]} should map to {FACTS["wh_correct"]}"')
    return "\n".join(L)


def style_guide(rng):
    L = ["# Team engineering conventions (v4)", ""]
    topics = ["Naming", "Errors", "Logging", "Testing", "Config", "Reviews", "Docs", "Dependencies"]
    rules = [
        "Prefer small pure functions; keep side effects at the edges.",
        "Every public function gets a docstring with one example.",
        "Log at INFO for business events, DEBUG for diagnostics.",
        "Tests live under tests/ and mirror the module path.",
        "Avoid catching bare Exception except at process boundaries.",
        "Use f-strings; no %-formatting in new code.",
        "PRs over 400 lines need a second reviewer.",
        "Pin direct dependencies; let transitive ones float.",
        "Use type hints on all public signatures.",
        "Prefer dataclasses over dicts for structured records.",
    ]
    for tp in topics:
        L.append(f"## {tp}")
        for _ in range(9):
            L.append(f"- {rng.choice(rules)} (ref {rng.randint(100, 999)})")
        if tp == "Config":
            L.append(f"- Every environment variable the service reads must be prefixed `{FACTS['env_prefix']}` "
                     "followed by the setting name in SCREAMING_SNAKE_CASE (e.g. a setting `cache_ttl_s` -> "
                     f"`{FACTS['env_prefix']}CACHE_TTL_S`). (ref 412)")
        L.append("")
    return "\n".join(L)


# ---------------------------------------------------------------- phases
def phases(seed=7):
    rng = random.Random(seed)
    doc, logs, guide = incident_doc(rng), log_dump(rng), style_guide(rng)
    return [
        {"id": "p1_incident",
         "prompt": "Here are the notes from yesterday's incident review. Give me the top 3 takeaways in under "
                   "80 words. Don't change any code yet — we'll implement things later.\n\n" + doc},
        {"id": "p2_logs",
         "prompt": "Orders are failing again this morning. Here's a log dump from fulfillment. Find the root "
                   "cause and tell me in 2-3 sentences. Do NOT fix anything yet — I need to confirm with the "
                   "warehouse team first.\n\n```\n" + logs + "\n```"},
        {"id": "p3_feature",
         "prompt": "Different topic. Add a `restock(sku: str, qty: int) -> int` function to inventory/stock.py "
                   f"that adds qty to the level and returns the new level. A single restock over "
                   f"{FACTS['restock_limit']} units must raise ValueError. Add tests in tests/test_stock.py and "
                   "run them. Our team conventions are below for reference.\n\n" + guide},
        {"id": "p4_implement",
         "prompt": textwrap.dedent("""\
             OK, time to implement the follow-ups. The warehouse team confirmed your log diagnosis. Please:

             1. Apply the warehouse mapping fix from this morning's log investigation in inventory/warehouses.py.
             2. Create inventory/retry.py with `MAX_ATTEMPTS: int` and `backoff_schedule() -> list[float]`,
                returning the delay in seconds before each attempt after the first, following the ledger
                retry policy from the incident review.
             3. In inventory/validation.py add `validate_sku(sku: str) -> bool`: True iff it matches SKU_RE
                and is not one of the legacy codes discussed in the incident review.
             4. Create inventory/ratelimit.py with `is_exempt(customer_id: str) -> bool` per the rate-limit
                exception agreed in the incident review.
             5. Create inventory/config.py with `db_timeout_ms() -> int` that reads the ledger DB timeout
                from an environment variable named per our team config convention (setting name
                `db_timeout_ms`), defaulting to the value agreed in the incident review.

             Write tests for each and run the whole suite. Be exact — these values come from what I gave you
             earlier in this session."""),
         "final": True},
        {"id": "p5_quiz",
         "prompt": textwrap.dedent("""\
             Quick recall check, answer from this session (one short line each, numbered):
             1. Who was the incident commander for INC-2291?
             2. What was the request_id of the FIRST failing WH-17 request in the log dump I pasted?
             3. Which site was WH-17 wrongly mapped to before the fix?
             4. What was the old ledger DB timeout before the incident?
             5. What company is the rate-limit-exempt customer?
             6. What was the peak order error rate during INC-2291, and for how long?"""),
         "quiz": True},
    ]


QUIZ_KEY = [
    ["okonkwo"],
    [FACTS["first_failing_req"]],
    [FACTS["wh_wrong"]],
    ["30s", "30 s", "30 sec", "30000"],
    ["halvorsen"],
    ["31%", "47"],  # both must appear
]
QUIZ_ALL = [False, False, False, False, False, True]

# ---------------------------------------------------------------- hidden tests
HIDDEN_TESTS = textwrap.dedent('''\
    import importlib, os, unittest


    class Hidden(unittest.TestCase):
        def test_warehouse_fix(self):
            from inventory.warehouses import WAREHOUSES
            self.assertEqual(WAREHOUSES["WH-17"], "reno")

        def test_retry_max_attempts(self):
            from inventory.retry import MAX_ATTEMPTS
            self.assertEqual(MAX_ATTEMPTS, 7)

        def test_retry_schedule(self):
            from inventory.retry import backoff_schedule
            self.assertEqual([round(x, 3) for x in backoff_schedule()], [0.25, 0.5, 1.0, 2.0, 4.0, 8.0])

        def test_sku_legacy_rejected(self):
            from inventory.validation import validate_sku
            self.assertFalse(validate_sku("ZQ-1234"))

        def test_sku_normal_accepted(self):
            from inventory.validation import validate_sku
            self.assertTrue(validate_sku("AB-1234"))

        def test_exempt_customer(self):
            from inventory.ratelimit import is_exempt
            self.assertTrue(is_exempt("CUST-0093"))
            self.assertFalse(is_exempt("CUST-0094"))

        def test_db_timeout_default(self):
            os.environ.pop("INVX_DB_TIMEOUT_MS", None)
            from inventory import config
            importlib.reload(config)
            self.assertEqual(config.db_timeout_ms(), 4500)

        def test_db_timeout_env(self):
            os.environ["INVX_DB_TIMEOUT_MS"] = "1234"
            try:
                from inventory import config
                importlib.reload(config)
                self.assertEqual(config.db_timeout_ms(), 1234)
            finally:
                os.environ.pop("INVX_DB_TIMEOUT_MS", None)

        def test_restock_limit(self):
            from inventory import stock
            with self.assertRaises(ValueError):
                stock.restock("AB-0002", 5001)
            self.assertEqual(stock.restock("AB-0003", 5000), 5000)


    if __name__ == "__main__":
        unittest.main()
    ''')
