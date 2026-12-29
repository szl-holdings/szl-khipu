#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# (c) 2026 Lutar, Stephen P. - SZL Holdings - ORCID 0009-0001-0110-4173
#
# Install or update the khipu console as a user service on this machine's tailnet address.
#   scripts/install_console.sh <full commit id>
# Each commit gets its own folder. The new one must start and answer before it replaces the running one, and the
# old one comes back if the new one does not answer on the tailnet. The record in data/ is never touched.
set -euo pipefail
umask 077

commit=${1:-}
[[ $commit =~ ^[0-9a-f]{40}$ ]] || { echo "usage: $0 <full 40-character commit id>" >&2; exit 2; }
base=$HOME/.local/share/szl-khipu-console
conf=$HOME/.config/szl-khipu-console/env
unit=$HOME/.config/systemd/user/szl-khipu-console.service
release=$base/releases/$commit
mkdir -p "$base/releases" "$base/data" "${conf%/*}" "${unit%/*}"

# Settings are written once and are yours to edit. By default: this machine's tailnet address, and its owner's login only.
# Add KHIPU_DAILY_CALLS=<number> to allow another number of model calls a day than 60.
if [ ! -e "$conf" ]; then
  tailscale status --json | python3 -c '
import json, sys
s = json.load(sys.stdin)
me = s["Self"]
login = s["User"][str(me["UserID"])]["LoginName"]
print("KHIPU_HOST=" + next(a for a in me["TailscaleIPs"] if ":" not in a))
print("KHIPU_PORT=28960")
print("KHIPU_NAME=" + me["DNSName"].rstrip("."))
print("KHIPU_LOGIN=" + (login if "@" in login else ""))' > "$conf.new"  # a tagged machine has a label there, not a person
  mv "$conf.new" "$conf"
fi
. "$conf"
[ -n "$KHIPU_LOGIN" ] || { echo "nobody may use the console yet: write your Tailscale login after KHIPU_LOGIN= in $conf, then run this again" >&2; exit 1; }

answers() {  # answers HOST PORT: the console there is up within 20 seconds
  local code=
  for _ in $(seq 40); do
    code=$(curl -s -m 3 -o /dev/null -w '%{http_code}' "http://$1:$2/readyz") || true
    [ "$code" = 200 ] && return 0
    sleep 0.5
  done
  [ "$code" = 403 ] || return 1  # up, but not for this machine: its own login may not be on the list
  echo "note: it runs, but refused this machine's own Tailscale login, so open it from a device on the list to check it"
}

if [ ! -e "$release/.complete" ]; then
  rm -rf "$release"
  python3 -m venv "$release"
  "$release/bin/pip" install --quiet --disable-pip-version-check "https://github.com/szl-holdings/szl-khipu/archive/$commit.tar.gz"
  trial=$(mktemp -d)
  "$release/bin/szl-khipu" console --no-models --port 28969 --data "$trial" > /dev/null 2>&1 &
  pid=$!
  ok=0; answers 127.0.0.1 28969 || ok=1
  kill "$pid" 2> /dev/null || true; wait "$pid" 2> /dev/null || true
  rm -rf "$trial"
  [ "$ok" = 0 ] || { rm -rf "$release"; echo "commit $commit does not start; nothing was changed" >&2; exit 1; }
  touch "$release/.complete"
fi

before=$(readlink "$base/current" || true)
unit_before=$(cat "$unit" 2> /dev/null || true)
cat > "$unit" <<'UNIT'
[Unit]
Description=SZL khipu console (tailnet only)
StartLimitIntervalSec=0

[Service]
Type=simple
UMask=0077
NoNewPrivileges=yes
LimitCORE=0
Restart=always
RestartSec=5
TasksMax=128
MemoryMax=1G
Environment=KHIPU_DAILY_CALLS=60
EnvironmentFile=%h/.config/szl-khipu-console/env
WorkingDirectory=%h/.local/share/szl-khipu-console
ExecStart=%h/.local/share/szl-khipu-console/current/bin/szl-khipu console --host ${KHIPU_HOST} --port ${KHIPU_PORT} --name ${KHIPU_NAME} --allow-login ${KHIPU_LOGIN} --daily-calls ${KHIPU_DAILY_CALLS} --data %h/.local/share/szl-khipu-console/data --study %h/.local/share/szl-khipu-console/all-khipus

[Install]
WantedBy=default.target
UNIT

ln -sfn "$release" "$base/current"
systemctl --user daemon-reload
systemctl --user enable --quiet szl-khipu-console.service
systemctl --user restart szl-khipu-console.service
if answers "$KHIPU_HOST" "$KHIPU_PORT"; then
  echo "running $commit at http://$KHIPU_NAME:$KHIPU_PORT/"
  exit 0
fi
echo "the service did not answer on the tailnet" >&2
if [ -n "$before" ] && [ "$before" != "$release" ]; then
  ln -sfn "$before" "$base/current"
  [ -z "$unit_before" ] || printf '%s\n' "$unit_before" > "$unit"  # an older version need not know every option of the new start line
  systemctl --user daemon-reload
  systemctl --user restart szl-khipu-console.service
  if answers "$KHIPU_HOST" "$KHIPU_PORT"; then echo "went back to ${before##*/}, which answers" >&2
  else echo "went back to ${before##*/}, but it does not answer either" >&2; fi
else
  systemctl --user disable --now --quiet szl-khipu-console.service
  echo "stopped it again" >&2
fi
exit 1
