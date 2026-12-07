#!/usr/bin/env python3
"""Domain 3 analyses (roadmap M8, ADR-0026), from the fetched data and the
extraction caches, without a database (same pure functions as the
derivers):

  e4          decision point E4 / plan measurement 3: findings counted by
              papers ("citations") vs. by lineages vs. by independent
              author groups; are findings that later lose a paper to a
              retraction flagged earlier when lineages are counted?
  extractors  weakness 2: agreement of two extractors on the works both
              have extracted (targets, roles, resulting findings)

Usage:
  python testbed/science/analysis.py e4 [--subset random|all] [--out testbed/results/science-e4.json]
  python testbed/science/analysis.py extractors --a haiku --b sonnet [--out F]
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

import derive as sd  # noqa: E402
import extract  # noqa: E402
import load  # noqa: E402


SUBSETS = {"random": ("seeds", "citers", "controls"),
           "all": ("seeds", "citers", "controls", "lab_works", "control_lab_works")}


def works_and_retractions(subset="all"):
    d = extract.data()
    sel = json.loads((HERE / "selection.json").read_text())
    keep = set().union(*(sel.get(k, []) for k in SUBSETS[subset]))
    works = {w["id"]: w for w in load.read_jsonl(d / "works.jsonl")
             if w.get("publication_date") and w["id"] in keep}
    retracted = {}
    for o in load.retraction_observations(list(works.values()), load.read_jsonl(d / "retractions.jsonl")):
        retracted[o["payload"]["entity"]] = o["observed_at"][:10]
    return works, retracted


def extractions(name):
    cache = extract.load_cache(name)
    return {r["id"]: r["extraction"] for k, r in cache.items()
            if r.get("extraction") is not None}


def findings_at(day, works, retracted, ext):
    """{symbol: (Result value, [work ids])} from works published by `day`
    and not retracted by then."""
    papers = defaultdict(list)
    for wid, w in works.items():
        if w["publication_date"] > day or (wid in retracted and retracted[wid] <= day):
            continue
        e = ext.get(wid)
        if e is None or not w.get("abstract"):  # not extracted (yet)
            continue
        for t in sd.expand_targets(e["targets"]):
            if t["role"] in sd.ROLES:
                papers[t["symbol"]].append({"id": wid, "work": wid, "role": t["role"],
                                            "lineage": load.lineage(w), "authors": w.get("authors") or []})
    out = {}
    for sym, ps in papers.items():
        r = sd.compute_finding(sd.target("finding.target", sym), ps)
        if r is not None:
            out[sym] = r.value
    return out


def e4(args):
    works, retracted = works_and_retractions(args.subset)
    ext = extractions(sd.EXTRACTOR)
    # 1. final state: downgrades when counting lineages / author groups instead of papers
    final = findings_at(load.WINDOW_END[:10], works, retracted, ext)
    by_papers = {s for s, v in final.items() if v["papers"] >= 2}
    by_lineages = {s for s, v in final.items() if v["lineages"] >= 2}
    by_groups = {s for s, v in final.items() if v["author_groups"] >= 2}
    # 2. per retraction: state the day before; which findings lose a supporting paper
    events = []
    for wid, day in sorted(retracted.items(), key=lambda x: x[1]):
        prev_day = (day[:8] + "01") if day[8:] != "01" else day  # month start of the retraction
        before = findings_at(_day_before(day), works, retracted, ext)
        after = findings_at(day, works, retracted, ext)
        for sym, v in before.items():
            if wid not in v["works"]:
                continue
            a = after.get(sym)
            events.append({"work": wid, "day": day, "month": prev_day[:7], "symbol": sym,
                           "papers_before": v["papers"], "lineages_before": v["lineages"],
                           "groups_before": v["author_groups"],
                           "papers_after": a["papers"] if a else 0, "lineages_after": a["lineages"] if a else 0,
                           "role_flipped": bool(a) and a["role"] != v["role"]})

    def share(xs, pred):
        xs = list(xs)
        return {"n": len(xs), "k": sum(1 for x in xs if pred(x)),
                "share": round(sum(1 for x in xs if pred(x)) / len(xs), 3) if xs else None}

    # 3. findings that will lose a paper to a later retraction, at the final pre-retraction
    #    state: does "fewer than 2 lineages although at least 2 papers" (echo) predict it?
    hit = {(e["symbol"]) for e in events}
    supported_by_papers = [e for e in events if e["papers_before"] >= 2]
    flagged_early = [e for e in supported_by_papers if e["lineages_before"] < 2]
    flagged_groups = [e for e in supported_by_papers if e["groups_before"] < 2]
    echo_final = {s for s in by_papers if final[s]["lineages"] < 2}
    # 4. 2x2 on the state as if nothing were retracted: does "at least two papers but one
    #    lineage" (echo) mark findings that contain a paper retracted at some point?
    ever = findings_at(load.WINDOW_END[:10], works, {}, ext)
    table = {"echo_hit": 0, "echo_clean": 0, "independent_hit": 0, "independent_clean": 0}
    table_groups = dict.fromkeys(table, 0)
    for sym, v in ever.items():
        if v["papers"] < 2:
            continue
        hit_ = any(w in retracted for w in v["works"])
        suffix = "hit" if hit_ else "clean"
        table[("echo_" if v["lineages"] < 2 else "independent_") + suffix] += 1
        table_groups[("echo_" if v["author_groups"] < 2 else "independent_") + suffix] += 1

    def risk(t):
        e, i = t["echo_hit"] + t["echo_clean"], t["independent_hit"] + t["independent_clean"]
        re_, ri = (t["echo_hit"] / e if e else None), (t["independent_hit"] / i if i else None)
        return {**t, "risk_echo": round(re_, 3) if re_ is not None else None,
                "risk_independent": round(ri, 3) if ri is not None else None}

    out = {
        "subset": args.subset,
        "works": len(works), "retracted": len(retracted), "extracted": len(ext),
        "ever_by_lineages": risk(table), "ever_by_author_groups": risk(table_groups),
        "final": {"findings": len(final), "papers>=2": len(by_papers), "lineages>=2": len(by_lineages),
                  "author_groups>=2": len(by_groups),
                  "downgraded_by_lineages": len(by_papers - by_lineages),
                  "downgraded_by_author_groups": len(by_papers - by_groups),
                  "groups_below_lineages": sum(1 for s in by_lineages if final[s]["author_groups"] < 2)},
        "retraction_events": len(events),
        "events_findings": len(hit),
        "events_supported_by_papers_before": len(supported_by_papers),
        "flagged_before_retraction_by_lineages": share(supported_by_papers, lambda e: e["lineages_before"] < 2),
        "flagged_before_retraction_by_author_groups": share(supported_by_papers, lambda e: e["groups_before"] < 2),
        "lost_support_by_papers": share(events, lambda e: e["papers_before"] >= 2 > e["papers_after"]),
        "lost_support_by_lineages": share(events, lambda e: e["lineages_before"] >= 2 > e["lineages_after"]),
        "role_flipped": sum(e["role_flipped"] for e in events),
        "echo_findings_final": len(echo_final),
        "flagged_early_examples": flagged_early[:10],
        "flagged_groups_n": len(flagged_groups),
        "events": events,
    }
    _emit(out, args.out)


def _day_before(day):
    from datetime import date, timedelta
    return (date.fromisoformat(day) - timedelta(days=1)).isoformat()


def extractors(args):
    works, _ = works_and_retractions()
    a, b = extractions(args.a), extractions(args.b)
    both = sorted(set(a) & set(b))
    sym_a = {w: {t["symbol"]: t["role"] for t in sd.expand_targets(a[w]["targets"])} for w in both}
    sym_b = {w: {t["symbol"]: t["role"] for t in sd.expand_targets(b[w]["targets"])} for w in both}
    jacc, role_same, role_shared, exact = [], 0, 0, 0
    for w in both:
        sa = {s for s, r in sym_a[w].items() if r in sd.ROLES}
        sb = {s for s, r in sym_b[w].items() if r in sd.ROLES}
        if sa or sb:
            jacc.append(len(sa & sb) / len(sa | sb))
        exact += sa == sb
        for s in set(sym_a[w]) & set(sym_b[w]):
            role_shared += 1
            role_same += sym_a[w][s] == sym_b[w][s]
    # findings on the shared works with either extractor, deviation = would be contested
    fa = findings_at(load.WINDOW_END[:10], {w: works[w] for w in both}, {}, {w: a[w] for w in both})
    fb = findings_at(load.WINDOW_END[:10], {w: works[w] for w in both}, {}, {w: b[w] for w in both})
    common = set(fa) & set(fb)
    out = {"works_both": len(both),
           "symbol_sets_identical": exact,
           "jaccard_mean": round(sum(jacc) / len(jacc), 3) if jacc else None,
           "roles_shared_symbols": role_shared, "roles_agree": role_same,
           "findings_a": len(fa), "findings_b": len(fb), "findings_common": len(common),
           "findings_same_role": sum(1 for s in common if fa[s]["role"] == fb[s]["role"]),
           "study_type_agree": sum(a[w]["study_type"] == b[w]["study_type"] for w in both),
           "system_agree": sum(a[w]["system"] == b[w]["system"] for w in both)}
    _emit(out, args.out)


def _emit(out, path):
    text = json.dumps(out, indent=1, default=str)
    if path:
        Path(path).write_text(text + "\n")
    summary = {k: v for k, v in out.items() if k not in ("events", "flagged_early_examples")}
    print(json.dumps(summary, indent=1, default=str))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("e4")
    e.add_argument("--subset", choices=sorted(SUBSETS), default="all")
    e.add_argument("--out")
    x = sub.add_parser("extractors")
    x.add_argument("--a", default="haiku")
    x.add_argument("--b", default="sonnet")
    x.add_argument("--out")
    args = ap.parse_args(argv)
    return e4(args) if args.cmd == "e4" else extractors(args)


if __name__ == "__main__":
    raise SystemExit(main())
