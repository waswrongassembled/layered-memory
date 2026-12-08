#!/usr/bin/env python3
"""MemDerive adapter smoke test on a tiny synthetic world (no network, no
model; extractions pre-filled in the cache).

Log: a hotel is booked, canceled and rebooked; a fee is corrected; a policy
is stated; a trip is canceled entirely (attribute "*"). A checkpoint after
the second session asks for the hotel, the end question too.

Checks: replay loss-free with provenance; the end context names the new
hotel with the cancellation and the earlier booking as history and their
event ids; the corrected fee replaces the old one; the canceled trip's
attributes are no longer valid; the checkpoint context shows the state at
the checkpoint (first hotel). Run with one project scope per world
(ADR-0030): every derived claim lands in the world's scope.

Creates and drops the database lm_md_smoke and a temporary data dir.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
DB = "lm_md_smoke"
WORLD = "tripops_t0"

EVENTS = [
    ("t_e1", "2026-01-05 09:00", "BookingTool", "s001", "Hotel for Trip-Wren booked: Arcade Hotel, 600 CR."),
    ("t_e2", "2026-01-05 09:10", "Email", "s001", "Conference Wren registration fee is 410 CR."),
    ("t_e3", "2026-01-05 09:20", "Chat", "s001", "Lunch was nice."),
    ("t_e4", "2026-02-01 10:00", "FinancePolicy", "s002", "Meals are capped at 40 CR per day."),
    ("t_e5", "2026-03-01 10:00", "BookingTool", "s003", "Arcade Hotel reservation for Trip-Wren canceled."),
    ("t_e6", "2026-03-01 10:10", "BookingTool", "s003", "Trip-Wren now booked at Copperline Hotel, 655 CR."),
    ("t_e7", "2026-03-01 10:20", "Email", "s003", "Correction: Conference Wren fee is actually 360 CR."),
    ("t_e8", "2026-03-02 08:00", "TravelDesk", "s004", "Trip-Gull booked: flight 470 CR."),
    ("t_e9", "2026-03-03 08:00", "TravelDesk", "s004", "Trip-Gull was canceled entirely."),
]
FACTS = {
    "s001": [("t_e1", "state", "Trip-Wren", "hotel_booking", "Arcade Hotel, 600 CR"),
             ("t_e2", "state", "Conference Wren", "registration_fee", "410 CR")],
    "s002": [("t_e4", "policy", "policy", "meal_allowance", "Meals are capped at 40 CR per day.")],
    "s003": [("t_e5", "retract", "Trip-Wren", "hotel_booking", "reservation canceled"),
             ("t_e6", "state", "Trip Wren", "hotel_booking", "Copperline Hotel, 655 CR"),
             ("t_e7", "state", "Conference-Wren", "registration_fee", "360 CR")],
    "s004": [("t_e8", "state", "Trip-Gull", "flight_booking", "470 CR"),
             ("t_e9", "retract", "Trip-Gull", "*", "canceled entirely")],
}


def recall_checks(s):
    q = "Which hotel is booked for Trip-Wren?"
    r = s.recall(q, observed_until="2026-03-10T09:00Z", k_cards=2, k_observations=2, group_by="session",
                 within="own", terms=["md.state"])
    card = r["cards"][0]
    assert card["card"] == f"{WORLD}/trip wren", card["card"]
    assert any(c["value"]["value"] == "Copperline Hotel, 655 CR" for c in card["claims"]), card
    assert r["observations"] and r["observations"][0]["group"] in ("s001", "s003"), r["observations"]
    early = s.recall(q, observed_until="2026-01-06T00:00Z", k_cards=0, k_observations=5, group_by="session",
                     within="own")
    assert [g["group"] for g in early["observations"]] == ["s001"], early["observations"]


def main():
    tmp = Path(tempfile.mkdtemp(prefix="lm-md-smoke-"))
    os.environ["LM_DATA_DIR"] = str(tmp)
    sys.path.insert(0, str(HERE))
    import extract
    import harness
    d = harness.bench_dir() / "benchmark" / "data" / WORLD
    d.mkdir(parents=True)
    rows = [{"event_id": i, "time": t, "source": s, "text": x, "session_id": sid} for i, t, s, sid, x in EVENTS]
    (d / "chronicle.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    q = {"query_id": "q1", "as_of": "2026-03-10T09:00", "question": "Which hotel is booked for Trip-Wren?"}
    (d / "queries.jsonl").write_text(json.dumps(q) + "\n")
    cp = {"type": "checkpoint", "checkpoint_id": "p50", "as_of": "2026-02-01T10:00", "boundary_session_id": "s002",
          "panel_gold": [{"query_id": "q1", "as_of": "2026-02-01T10:00",
                          "question": "Which hotel is booked for Trip-Wren?"}]}
    (d / "checkpoints.jsonl").write_text(json.dumps({"type": "meta"}) + "\n" + json.dumps(cp) + "\n")
    w = harness.load_world(WORLD)
    for sid, events in w["sessions"]:
        facts = [{"event_id": e, "kind": k, "subject": s, "attribute": a, "value": v} for e, k, s, a, v in FACTS.get(sid, [])]
        rec = {"key": extract.cache_key(WORLD, sid, events), "world": WORLD, "session": sid, "facts": facts}
        with open(extract.cache_path("haiku"), "a") as fh:
            fh.write(json.dumps(rec) + "\n")

    subprocess.run(["dropdb", "--if-exists", DB], check=True)
    subprocess.run(["createdb", DB], check=True)
    try:
        for f in sorted((REPO / "schema").glob("*.sql")) + [HERE / "ontology.sql"]:
            subprocess.run(["psql", "-q", "-v", "ON_ERROR_STOP=1", "-d", DB, "-f", str(f)], check=True,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        r = subprocess.run([sys.executable, str(HERE / "replay.py"), "--db", f"dbname={DB}", "--worlds", WORLD,
                            "--out", str(tmp / "replay.csv"), "--scope-per-world"], check=True, capture_output=True, text=True,
                           env={**os.environ}, cwd=REPO)
        row = json.loads(r.stdout.splitlines()[0].split("  diffs")[0])
        assert row["loss_free"] and row["provenance"] and row["extraction_misses"] == 0, row
        ctx = [json.loads(line) for line in open(harness.data_root() / "contexts-lm.jsonl")]
        end = next(c for c in ctx if c["checkpoint"] is None)
        at_cp = next(c for c in ctx if c["checkpoint"] == "p50")
        state = [i["text"] for i in end["items"] if i["kind"] == "state"]
        hotel = next(t for t in state if "hotel booking" in t)
        assert "Copperline Hotel" in hotel and "Arcade Hotel" in hotel and "reservation canceled" in hotel, hotel
        assert all(x in hotel for x in ("t_e6", "t_e5", "t_e1")), hotel
        cp_hotel = next(i["text"] for i in at_cp["items"] if i["kind"] == "state" and "hotel booking" in i["text"])
        assert "Arcade Hotel" in cp_hotel and "Copperline" not in cp_hotel, cp_hotel

        import psycopg
        with psycopg.connect(f"dbname={DB}") as conn, conn.cursor() as cur:
            cur.execute("""select c.subject, cv.value from claims c join claim_versions cv on cv.claim_id = c.id
                            where c.term_id = 'md.state' and cv.status = 'active'""")
            st = {s.split("/", 1)[1]: v for s, v in cur.fetchall()}
            cur.execute("select distinct cv.scope_id::text from claim_versions cv")
            scopes = {r[0] for r in cur.fetchall()}
        sys.path.insert(0, str(HERE))
        import replay
        assert scopes == {replay.world_scope(WORLD)}, scopes

        # MCP core on the same data: token of the world's scope, recall (ADR-0030)
        sys.path.insert(0, str(HERE.parent))
        import mcp_core
        with psycopg.connect(f"dbname={DB}", autocommit=True) as conn, conn.cursor() as cur:
            cur.execute("""insert into actors (id, kind, display_name)
                           values ('00000000-0000-0000-0010-0000000000f1', 'model', 'smoke-agent')""")
            cur.execute("""select issue_access_token('00000000-0000-0000-0010-0000000000f1', %s, 'smoke')""",
                        (replay.world_scope(WORLD),))
            tok = cur.fetchone()[0]
        s = mcp_core.Session.from_token(f"dbname={DB}", tok)
        try:
            recall_checks(s)
        finally:
            s.close()
        try:
            mcp_core.authenticate(f"dbname={DB}", tok + "x")
            raise AssertionError("bad token accepted")
        except PermissionError:
            pass
        assert st["conference wren|registration_fee"]["value"] == "360 CR", st
        assert st["trip gull|flight_booking"]["status"] == "retracted", st["trip gull|flight_booking"]
        assert st["policy|meal_allowance"]["status"] == "current"
        print(json.dumps({"ok": True, "state_claims": len(st)}))
    finally:
        subprocess.run(["dropdb", "--if-exists", DB], check=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
