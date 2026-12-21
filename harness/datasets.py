"""Benchmark loaders -> a uniform Episode structure, plus frozen dev/test splits.

Episode = {
  "id": str, "bench": "locomo"|"longmemeval",
  "speakers": (a, b) | None,
  "sessions": [{"k": 1.., "date": str, "transcript": str}],
  "questions": [{"qid", "question", "gold", "category", "qdate", "abstain", "qtype"}],
}
LoCoMo: one episode per conversation (10), categories 1-4 only (1,540 Qs).
  Category ints per the dataset's own code: 1 multi-hop, 2 temporal,
  3 open-domain, 4 single-hop (5 adversarial: excluded by convention).
LongMemEval_S (cleaned): one episode per question (500). Session IDs are never
  exposed (evidence IDs start with "answer_", which would leak the gold).
  The file's haystack order is NOT chronological for 211/500 instances (41/98
  dev). session_order="chronological" (the default for experiments created
  after 2026-12-04) sorts sessions by date (stable) and renumbers k;
  "file" keeps the file order (experiments created before then). LoCoMo
  sessions are already chronological in all 10 conversations.
"""
import hashlib
import json
import pathlib
import random
from datetime import datetime

DATA = pathlib.Path(__file__).resolve().parent.parent / "data"
FILES = {
    "locomo": ("locomo10.json", "79fa87e90f04081343b8c8debecb80a9a6842b76a7aa537dc9fdf651ea698ff4"),
    "longmemeval": ("longmemeval_s_cleaned.json", "d6f21ea9d60a0d56f34a05b609c79c88a451d2ae03597821ea3d5a9678c3a442"),
}
LOCOMO_CATS = {1: "multi-hop", 2: "temporal", 3: "open-domain", 4: "single-hop"}
SPLIT_SEED = 20261129
SPLITS_FILE = pathlib.Path(__file__).resolve().parent / "splits.json"


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _load(bench, verify=True):
    name, digest = FILES[bench]
    p = DATA / name
    if verify and sha256(p) != digest:
        raise SystemExit(f"{p}: sha256 mismatch — refusing to run on a modified dataset")
    return json.loads(p.read_text())


def _locomo_turn(t):
    s = f"{t['speaker']}: {t.get('text', '')}"
    if t.get("blip_caption"):
        s += f" [shares an image: {t['blip_caption']}]"
    return s


def load_locomo(verify=True):
    eps = []
    for conv in _load("locomo", verify):
        c = conv["conversation"]
        a, b = c["speaker_a"], c["speaker_b"]
        ks = sorted(int(k.split("_")[1]) for k in c if k.startswith("session_") and not k.endswith("date_time"))
        sessions = [{"k": i + 1, "date": c[f"session_{k}_date_time"],
                     "transcript": "\n".join(_locomo_turn(t) for t in c[f"session_{k}"])}
                    for i, k in enumerate(ks) if c.get(f"session_{k}")]
        qs = []
        for j, q in enumerate(conv["qa"]):
            if q["category"] not in LOCOMO_CATS:
                continue
            qs.append({"qid": f"{conv['sample_id']}/q{j}", "question": q["question"], "gold": str(q["answer"]),
                       "category": LOCOMO_CATS[q["category"]], "qtype": LOCOMO_CATS[q["category"]],
                       "qdate": None, "abstain": False})
        eps.append({"id": conv["sample_id"], "bench": "locomo", "speakers": (a, b),
                    "sessions": sessions, "questions": qs})
    return eps


def lme_date(s):
    """'2023/05/20 (Sat) 02:21' -> datetime."""
    day, rest = s.split(" (", 1)
    return datetime.strptime(f"{day} {rest.split(') ', 1)[1]}", "%Y/%m/%d %H:%M")


def load_longmemeval(verify=True, session_order="file"):
    if session_order not in ("file", "chronological"):
        raise ValueError(f"session_order={session_order!r}")
    eps = []
    for inst in _load("longmemeval", verify):
        pairs = list(zip(inst["haystack_dates"], inst["haystack_sessions"]))
        if session_order == "chronological":
            pairs.sort(key=lambda p: lme_date(p[0]))  # stable: same-time sessions keep file order
        sessions = []
        for i, (date, sess) in enumerate(pairs):
            tr = "\n".join(f"{'User' if t['role'] == 'user' else 'Assistant'}: {t['content']}" for t in sess)
            sessions.append({"k": i + 1, "date": date, "transcript": tr})
        abstain = inst["question_id"].endswith("_abs")
        eps.append({"id": inst["question_id"], "bench": "longmemeval", "speakers": None, "sessions": sessions,
                    "questions": [{"qid": inst["question_id"], "question": inst["question"],
                                   "gold": str(inst["answer"]), "qtype": inst["question_type"],
                                   "category": inst["question_type"] + ("/abs" if abstain else ""),
                                   "qdate": inst["question_date"], "abstain": abstain}]})
    return eps


LOADERS = {"locomo": load_locomo, "longmemeval": load_longmemeval}


def make_splits():
    """Deterministic dev/test split. Generated once, committed, never regenerated."""
    rng = random.Random(SPLIT_SEED)
    lo = sorted(e["id"] for e in load_locomo())
    lo_dev = sorted(rng.sample(lo, 2))
    strata = {}
    for e in load_longmemeval():
        strata.setdefault(e["questions"][0]["category"], []).append(e["id"])
    lme_dev = []
    for cat in sorted(strata):  # stratified 20% dev
        ids = sorted(strata[cat])
        lme_dev += rng.sample(ids, max(1, round(len(ids) * 0.2)))
    return {"seed": SPLIT_SEED,
            "locomo": {"dev": lo_dev, "test": [i for i in lo if i not in lo_dev]},
            "longmemeval": {"dev": sorted(lme_dev),
                            "test": sorted(e for c in strata.values() for e in c if e not in lme_dev)}}


def episodes(bench, split, session_order="file"):
    splits = json.loads(SPLITS_FILE.read_text())
    keep = set(splits[bench][split]) if split != "all" else None
    eps = LOADERS[bench](session_order=session_order) if bench == "longmemeval" else LOADERS[bench]()
    return [e for e in eps if keep is None or e["id"] in keep]


if __name__ == "__main__":
    if SPLITS_FILE.exists():
        raise SystemExit(f"{SPLITS_FILE} already exists; splits are frozen")
    s = make_splits()
    SPLITS_FILE.write_text(json.dumps(s, indent=1))
    for b in ("locomo", "longmemeval"):
        print(b, {k: len(v) for k, v in s[b].items()})
