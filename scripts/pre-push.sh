#!/bin/sh
# Pre-push check for this public repository. Install: make hooks
#
# 1. gitleaks over the commits being pushed (.gitleaks.toml: default rules
#    plus MCP access tokens and Notion tokens), output redacted.
# 2. Literal values that must never be published, read at run time from
#    local files outside the repository; only the name of the source is
#    printed, never the value:
#      ~/.config/layered-memory/openalex_key, lineage_salt
#      ~/.config/notion/*.token
#      ~/.config/layered-memory/projects.json (org, project keys, paths)
#      ~/.config/layered-memory/forbidden.txt (one value per line, e.g. the
#        LM_CONTACT address; lines starting with # are ignored)
# Any hit aborts the push.
set -u
ZERO=0000000000000000000000000000000000000000
ROOT=$(git rev-parse --show-toplevel)
CFG="$HOME/.config/layered-memory"
fail=0

command -v gitleaks >/dev/null 2>&1 || { echo "pre-push: gitleaks not installed (brew install gitleaks)" >&2; exit 1; }

while read -r local_ref local_sha remote_ref remote_sha; do
    [ "$local_sha" = "$ZERO" ] && continue            # branch deletion
    if [ "$remote_sha" = "$ZERO" ]; then
        base=$(git merge-base "$local_sha" origin/main 2>/dev/null || true)
        range=${base:+$base..}$local_sha
    else
        range=$remote_sha..$local_sha
    fi
    [ -n "$(git rev-list "$range")" ] || continue

    if ! gitleaks git --no-banner --redact --config "$ROOT/.gitleaks.toml" \
            --log-opts="$range" "$ROOT" >&2; then
        echo "pre-push: gitleaks found secrets in $range" >&2
        fail=1
    fi

    # values from local files, checked against the pushed diff in one process;
    # only the source name of a hit is printed, never the value
    git log -p --format= "$range" | /usr/bin/python3 -c '
import glob, json, os, sys
cfg = os.path.expanduser("~/.config/layered-memory")
diff = sys.stdin.read()
vals = []
for name in ("openalex_key", "lineage_salt"):
    p = os.path.join(cfg, name)
    if os.path.exists(p):
        vals.append((name, open(p).read().strip()))
for p in glob.glob(os.path.expanduser("~/.config/notion/*.token")):
    vals.append(("notion/" + os.path.basename(p), open(p).read().strip()))
p = os.path.join(cfg, "projects.json")
if os.path.exists(p):
    c = json.load(open(p))
    if c.get("org"):
        vals.append(("projects.json org", c["org"]))
    for i, pr in enumerate(c.get("projects", [])):
        for k in ("key", "path"):
            if pr.get(k):
                vals.append(("projects.json project %d %s" % (i, k), pr[k]))
p = os.path.join(cfg, "forbidden.txt")
if os.path.exists(p):
    for i, line in enumerate(open(p)):
        line = line.strip()
        if line and not line.startswith("#"):
            vals.append(("forbidden.txt line %d" % (i + 1), line))
hits = [src for src, v in vals if len(v) >= 4 and v in diff]
for src in hits:
    print("pre-push: forbidden value from %s found" % src, file=sys.stderr)
sys.exit(1 if hits else 0)
' || fail=1
done

[ "$fail" -eq 0 ] || { echo "pre-push: push aborted" >&2; exit 1; }
exit 0
