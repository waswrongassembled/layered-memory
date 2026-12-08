#!/usr/bin/env python3
"""launchd agent for the dependency cycle (roadmap M11, ADR-0031).

Writes a LaunchAgent plist that runs testbed/deps/cycle.py every N hours
(and once at load). The plist is generated, not committed: it contains the
contact for the User-Agent (LM_CONTACT) and local paths. Logs go to
$LM_DATA_DIR/deps/launchd.log.

  python testbed/deps/launchd.py --db dbname=lm_pool --hours 6            # print the plist
  python testbed/deps/launchd.py --db dbname=lm_pool --hours 6 --install  # write + load
  python testbed/deps/launchd.py --uninstall

Postgres must be running (brew services run postgresql@16 does not start at
login); a cycle without Postgres fails and is logged, the next one retries.
"""

from __future__ import annotations

import argparse
import os
import plistlib
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
LABEL = "local.layered-memory.deps-cycle"
PLIST = Path("~/Library/LaunchAgents").expanduser() / f"{LABEL}.plist"


def plist(db, hours, config):
    data_dir = os.environ.get("LM_DATA_DIR", str(Path("~/layered-memory-data").expanduser()))
    contact = os.environ.get("LM_CONTACT")
    if not contact:
        sys.exit("LM_CONTACT is not set (contact for the User-Agent)")
    args = [sys.executable, str(HERE / "cycle.py"), "--db", db]
    if config:
        args += ["--config", str(Path(config).expanduser())]
    log = str(Path(data_dir) / "deps" / "launchd.log")
    return {"Label": LABEL, "ProgramArguments": args, "StartInterval": int(hours * 3600), "RunAtLoad": True,
            "WorkingDirectory": str(HERE.parent.parent), "StandardOutPath": log, "StandardErrorPath": log,
            "EnvironmentVariables": {"LM_DATA_DIR": data_dir, "LM_CONTACT": contact,
                                     "PATH": "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"},
            "LowPriorityIO": True, "Nice": 5}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--db", default="dbname=lm_pool")
    ap.add_argument("--hours", type=float, default=6)
    ap.add_argument("--config", help="projects.json (default: ~/.config/layered-memory/projects.json)")
    ap.add_argument("--install", action="store_true")
    ap.add_argument("--uninstall", action="store_true")
    args = ap.parse_args(argv)
    if args.uninstall:
        subprocess.run(["launchctl", "unload", str(PLIST)], check=False)
        PLIST.unlink(missing_ok=True)
        print(f"removed {PLIST}")
        return 0
    body = plistlib.dumps(plist(args.db, args.hours, args.config))
    if not args.install:
        sys.stdout.write(body.decode())
        return 0
    PLIST.parent.mkdir(parents=True, exist_ok=True)
    PLIST.write_bytes(body)
    os.chmod(PLIST, 0o600)
    subprocess.run(["launchctl", "unload", str(PLIST)], check=False, capture_output=True)
    subprocess.run(["launchctl", "load", str(PLIST)], check=True)
    print(f"installed and loaded {PLIST}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
