#!/usr/bin/env bash
# Disposable GitHub-hosted VM only. Exercise the packaged hooks under the service manager.
set -euo pipefail
[[ ${RUNNER_ENVIRONMENT:-} == github-hosted ]]
work=$(mktemp -d)
unit="bookmark-alerts-test-${GITHUB_RUN_ID}.service"
unitfile="/run/systemd/system/$unit"
statedir=/var/lib/x-bookmark-migrator-alerts
[[ ! -e $statedir && ! -e $unitfile && ! -e /etc/openclaw-x-migrator/alert-webhook ]]
trap 'sudo systemctl stop "$unit" || true; sudo rm -f "$unitfile"; sudo systemctl daemon-reload' EXIT

python=$(realpath -s .venv/bin/python)
app="$work/alerts.pyz"
mkdir -m 0700 "$work/state"
"$python" -m zipapp src -m x_bookmark_migrator.worker_alerts:main -o "$app"
cat > "$work/config" <<JSON
{"schema_version":1,"owner_id":"100","max_items":1,"max_calls":1,"max_batches":1,
 "catalog_dir":"$work/catalog","restore_dir":"$work/restore","raindrop_ledger_dir":"$work/ledger"}
JSON
chmod 0600 "$work/config"
cat > "$work/$unit" <<UNIT
[Service]
Type=oneshot
User=$(id -un)
ProtectSystem=strict
ReadWritePaths=$work/state
RestrictAddressFamilies=AF_INET AF_INET6
NoNewPrivileges=yes
ExecStartPre=/usr/bin/test ! -e $work/guard-failure
ExecStart=$python -IB $PWD/.venv/bin/x-migrator --state-dir $work/state worker --config $work/config --once --live --allow-delete --scheduled
UNIT
# Use the shipped drop-in, changing only paths from the desktop to this fixture.
sed -e "s|/opt/x-bookmark-migrator/[^ ]*/bin/python|$python|g" \
    -e "s|/usr/local/libexec/x-bookmark-alerts.pyz|$app|g" \
    -e "s|/var/lib/x-bookmark-migrator/state|$work/state|g" \
    -e "s|/etc/openclaw-x-migrator/scheduled-20x45.json|$work/config|g" \
    deploy/50-bookmark-alerts.conf >> "$work/$unit"
sudo install -m 0644 "$work/$unit" "$unitfile"
sudo systemctl daemon-reload
# The very first guard failure must enqueue the run alert while baselining old holds.
(umask 077; echo '{"items":{"101":{"state":"blocked"}}}' > "$work/state/worker.private.json")
for failure in guard worker; do
    if [[ $failure == guard ]]; then
        touch "$work/guard-failure"
    else
        rm "$work/guard-failure"
        echo '{"items":{"101":{"state":"blocked"},"102":{"state":"blocked"}}}' > "$work/state/worker.private.json"
    fi
    if sudo systemctl start "$unit"; then exit 1; fi
    [[ $(systemctl show "$unit" --property=Result --value) == exit-code ]]
    "$python" - "$statedir/alerts.private.json" "$failure" <<'PY'
import json, sys
from pathlib import Path
p = Path(sys.argv[1])
state = json.loads(p.read_text())
assert p.stat().st_mode & 0o777 == 0o600
new = {} if sys.argv[2] == "guard" else {"102": "archive"}
assert state["items"] == {"101": "archive", **new}
assert state["pending"] == {"items": new, "runs": ["service"]}
assert state["failures"] == ["service"] and "start" not in state
PY
done
