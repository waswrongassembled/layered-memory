#!/usr/bin/env python3
"""Fetch English labels for the entities shown in the visualization.

Writes testbed/labels.json ({QID: label}). Uses the polite, cached client
from fetch.py (User-Agent with LM_CONTACT, rate limit). Only labels in one
language are requested (data minimisation).

Usage: LM_CONTACT=... python testbed/fetch_labels.py
"""

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import fetch  # noqa: E402


def main():
    path = HERE / "labels.json"
    previous = json.loads(path.read_text(encoding="utf-8"))
    qids = sorted(previous)
    client = fetch.Client()
    labels = {}
    for i in range(0, len(qids), 50):
        batch = qids[i:i + 50]
        data = client.get_json(fetch.API, {"action": "wbgetentities", "ids": "|".join(batch),
                                           "props": "labels", "languages": "en", "format": "json",
                                           "formatversion": "2"})
        for qid, ent in data.get("entities", {}).items():
            lab = (ent.get("labels") or {}).get("en")
            if lab:
                labels[qid] = lab["value"]
    missing = [q for q in qids if q not in labels]
    for q in missing:  # e.g. Q585 (Oslo) had no "en" label on 01.12.2026
        labels[q] = previous[q]
    if missing:
        print(f"no English label, kept previous: {[(q, previous[q]) for q in missing]}")
    path.write_text(json.dumps(dict(sorted(labels.items())), ensure_ascii=False, indent=0) + "\n",
                    encoding="utf-8")
    print(f"{len(labels)} labels → {path}")


if __name__ == "__main__":
    main()
