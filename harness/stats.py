"""Scoring and paired significance tests.

Per answer: score = mean over judge runs (each 0/1).
Per (condition, question): mean over reps.
Accuracy per condition: mean over questions; rep-to-rep SD reported separately.
Paired A-vs-B: per-question differences, resampled by CLUSTER (LoCoMo: the
conversation; LongMemEval: the question), because questions about the same
conversation share one memory and are not independent.
  - 95% CI: cluster bootstrap (10,000 resamples)
  - p-value: two-sided cluster sign-flip randomization test (10,000 draws)
"""
import collections
import random
import statistics


PRIMARY = "primary"


def judges(ledger):
    names = {d.get("judge") for _, _, s, d in ledger.rows("xjudge") if s == "done"}
    return [PRIMARY] + sorted(n for n in names if n)


def collect(ledger, judge=PRIMARY):
    """-> {(cond, rep, qid): score}, {qid: (episode, category)}"""
    runs = collections.defaultdict(list)
    meta = {}
    rows = ledger.rows("judge") if judge == PRIMARY else ledger.rows("xjudge")
    for key, kind, status, d in rows:
        if status != "done" or (judge != PRIMARY and d.get("judge") != judge):
            continue
        runs[(d["cond"], d["rep"], d["qid"])].append(d["score"])
        meta[d["qid"]] = (d["episode"], d["category"])
    return {k: sum(v) / len(v) for k, v in runs.items()}, meta


def per_question(scores, cond):
    acc = collections.defaultdict(list)
    for (c, rep, qid), s in scores.items():
        if c == cond:
            acc[qid].append(s)
    return {q: sum(v) / len(v) for q, v in acc.items()}


def accuracy_table(scores, meta, conds):
    rows = []
    for c in conds:
        pq = per_question(scores, c)
        if not pq:
            continue
        reps = collections.defaultdict(list)
        for (cc_, rep, qid), s in scores.items():
            if cc_ == c:
                reps[rep].append(s)
        rep_acc = [sum(v) / len(v) for v in reps.values()]
        cats = collections.defaultdict(list)
        for q, s in pq.items():
            cats[meta[q][1]].append(s)
        rows.append({"cond": c, "n_q": len(pq), "reps": len(rep_acc),
                     "acc": sum(pq.values()) / len(pq),
                     "rep_sd": statistics.stdev(rep_acc) if len(rep_acc) > 1 else None,
                     "by_cat": {k: (sum(v) / len(v), len(v)) for k, v in sorted(cats.items())}})
    return rows


def agreement(s1, s2):
    """Cohen's kappa between two judges over shared (cond, rep, qid) answers, binarized at 0.5."""
    keys = sorted(set(s1) & set(s2))
    if not keys:
        return None
    x = [s1[k] >= 0.5 for k in keys]
    y = [s2[k] >= 0.5 for k in keys]
    n = len(keys)
    po = sum(a == b for a, b in zip(x, y)) / n
    px, py = sum(x) / n, sum(y) / n
    pe = px * py + (1 - px) * (1 - py)
    return {"n": n, "agree": po, "kappa": (po - pe) / (1 - pe) if pe < 1 else 1.0}


def paired(scores, meta, a, b, n_boot=10000, seed=0):
    pa, pb = per_question(scores, a), per_question(scores, b)
    common = sorted(set(pa) & set(pb))
    if not common:
        return None
    clusters = collections.defaultdict(list)
    for q in common:
        clusters[meta[q][0]].append(pa[q] - pb[q])
    keys = sorted(clusters)
    sums = [sum(clusters[k]) for k in keys]
    ns = [len(clusters[k]) for k in keys]
    N = sum(ns)
    diff = sum(sums) / N
    rng = random.Random(seed)
    boots = []
    for _ in range(n_boot):
        idx = [rng.randrange(len(keys)) for _ in keys]
        boots.append(sum(sums[i] for i in idx) / sum(ns[i] for i in idx))
    boots.sort()
    lo, hi = boots[int(0.025 * n_boot)], boots[int(0.975 * n_boot) - 1]
    extreme = 0
    for _ in range(n_boot):
        s = sum(x if rng.random() < 0.5 else -x for x in sums) / N
        extreme += abs(s) >= abs(diff) - 1e-12
    wins = sum(1 for q in common if pa[q] > pb[q])
    losses = sum(1 for q in common if pa[q] < pb[q])
    return {"a": a, "b": b, "n_q": N, "n_clusters": len(keys), "diff": diff, "ci95": (lo, hi),
            "p": (extreme + 1) / (n_boot + 1), "q_better": wins, "q_worse": losses}
