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
if [ ! -e "$conf" ]; then
  tailscale status --json | python3 -c '
import json, sys
s = json.load(sys.stdin)
me = s["Self"]
print("KHIPU_HOST=" + next(a for a in me["TailscaleIPs"] if ":" not in a))
print("KHIPU_PORT=28960")
print("KHIPU_NAME=" + me["DNSName"].rstrip("."))
print("KHIPU_LOGIN=" + s["User"][str(me["UserID"])]["LoginName"])' > "$conf.new"
  mv "$conf.new" "$conf"
fi
. "$conf"

answers() {  # answers HOST PORT: the console there is ready within 20 seconds
  for _ in $(seq 40); do
    curl -fsS -m 3 "http://$1:$2/readyz" > /dev/null 2>&1 && return 0
    sleep 0.5
  done
  return 1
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
EnvironmentFile=%h/.config/szl-khipu-console/env
WorkingDirectory=%h/.local/share/szl-khipu-console
ExecStart=%h/.local/share/szl-khipu-console/current/bin/szl-khipu console --host ${KHIPU_HOST} --port ${KHIPU_PORT} --name ${KHIPU_NAME} --allow-login ${KHIPU_LOGIN} --data %h/.local/share/szl-khipu-console/data

[Install]
WantedBy=default.target
UNIT

before=$(readlink "$base/current" || true)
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
  systemctl --user restart szl-khipu-console.service
  if answers "$KHIPU_HOST" "$KHIPU_PORT"; then echo "went back to ${before##*/}, which answers" >&2
  else echo "went back to ${before##*/}, but it does not answer either" >&2; fi
else
  systemctl --user disable --now --quiet szl-khipu-console.service
  echo "stopped it again" >&2
fi
exit 1
