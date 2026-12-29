# SPDX-License-Identifier: Apache-2.0
# (c) 2026 Lutar, Stephen P. - SZL Holdings - ORCID 0009-0001-0110-4173
"""The console's installer, run for real in an empty home folder.

The script, the service's start line and the console are the real ones. Only what would reach outside is replaced:
tailscale, systemctl, and the download, which gives a console that works, one that does not start, or one that does
not answer on the tailnet.
"""

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GOOD, NEWER, BROKEN, DEAF = ("a" * 40, "c" * 40, "b" * 40, "d" * 40)
STAND_INS = {
    "tailscale": """
[ "$1" = status ] && cat "$HOME/status.json"
[ "$1" = whois ] && echo '{"Node": {}, "UserProfile": {"LoginName": "me@example.com"}}'
exit 0
""",
    "systemctl": """
unit="$HOME/loaded.service"
case "$*" in *daemon-reload*) cp "$HOME/.config/systemd/user/szl-khipu-console.service" "$unit";; esac
case "$*" in *restart*|*--now*) if [ -f "$HOME/pid" ]; then pid=$(cat "$HOME/pid"); kill "$pid" 2> /dev/null; while kill -0 "$pid" 2> /dev/null; do sleep 0.05; done; rm "$HOME/pid"; fi;; esac
case "$*" in *restart*)
  eval "$(sed -n "s/^Environment=//p" "$unit")"
  . "$HOME/.config/szl-khipu-console/env"
  eval "exec $(sed -n "s#%h#$HOME#g; s/^ExecStart=//p" "$unit")" > "$HOME/service.log" 2>&1 & echo $! > "$HOME/pid";;
esac
exit 0
""",
    "python3": f"""
[ "$1 $2" = "-m venv" ] || exec {sys.executable} "$@"
mkdir -p "$3/bin"
printf '#!/bin/bash\\necho "$@" >> "$HOME/downloads"\\n' > "$3/bin/pip"
cp "$HOME/bin/szl-khipu" "$3/bin/"
chmod +x "$3/bin/pip"
""",
    "szl-khipu": f"""
case "$(readlink -f "$0") $*" in *{BROKEN}*|*{DEAF}*--allow-login*) echo "this one does not work" >&2; exit 1;; esac
exec {sys.executable} -m szl_khipu.cli "$@"
""",
}


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@unittest.skipUnless(os.name == "posix" and all(map(shutil.which, ("bash", "curl"))), "needs bash and curl")
class Install(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.home, True)
        self.addCleanup(self.stop)
        self.base = self.home / ".local/share/szl-khipu-console"
        self.settings = self.home / ".config/szl-khipu-console/env"
        self.unit = self.home / ".config/systemd/user/szl-khipu-console.service"
        (self.home / "bin").mkdir()
        for name, text in STAND_INS.items():
            (self.home / "bin" / name).write_text("#!/bin/bash" + text)
            (self.home / "bin" / name).chmod(0o755)
        self.owner("me@example.com")
        self.port = free_port()
        script = (ROOT / "scripts/install_console.sh").read_text(encoding="utf-8")
        for a, b in (("28960", str(self.port)), ("28969", str(free_port())), ("seq 40", "seq 12")):
            self.assertIn(a, script)
            script = script.replace(a, b)
        (self.home / "install.sh").write_text(script)

    def owner(self, login):
        (self.home / "status.json").write_text(json.dumps({
            "Self": {"TailscaleIPs": ["fd7a::1", "127.0.0.1"], "DNSName": "demo.example.ts.net.", "UserID": 7}, "User": {"7": {"LoginName": login}}}))

    def stop(self):
        if (self.home / "pid").exists():
            os.kill(int((self.home / "pid").read_text()), 9)

    def install(self, *args):
        env = {**os.environ, "HOME": str(self.home), "PATH": f"{self.home / 'bin'}:{os.environ['PATH']}", "PYTHONPATH": str(ROOT), "no_proxy": "*"}
        done = subprocess.run(["bash", str(self.home / "install.sh"), *args], env=env, capture_output=True, text=True, timeout=120)
        return done.returncode, done.stdout + done.stderr

    def running(self):
        return (self.base / "current").resolve().name

    def answer(self):
        for _ in range(100):
            try:
                with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(f"http://127.0.0.1:{self.port}/readyz", timeout=5) as r:
                    return r.status, json.loads(r.read())["ledger"]["entries"]
            except urllib.error.HTTPError as e:
                return e.code, None
            except OSError:
                time.sleep(0.1)
        return None, None

    def limit(self):
        self.answer()
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(f"http://127.0.0.1:{self.port}/api/scoreboard", timeout=5) as r:
            return json.loads(r.read())["daily_calls"]

    def test_an_update_that_does_not_work_never_replaces_one_that_does(self):
        self.assertEqual(self.install(GOOD), (0, f"running {GOOD} at http://demo.example.ts.net:{self.port}/\n"))
        self.assertEqual(self.settings.read_text().splitlines(), ["KHIPU_HOST=127.0.0.1", f"KHIPU_PORT={self.port}", "KHIPU_NAME=demo.example.ts.net", "KHIPU_LOGIN=me@example.com"])
        self.assertEqual((self.running(), self.answer()), (GOOD, (200, 0)))
        record = urllib.request.Request(f"http://127.0.0.1:{self.port}/api/show", data=b'{"khipu": "KH0405"}', headers={"Content-Type": "application/json"})
        urllib.request.build_opener(urllib.request.ProxyHandler({})).open(record, timeout=20).close()
        kept = (self.base / "data/ledger.jsonl").read_bytes()

        self.assertEqual(self.install(BROKEN), (1, f"commit {BROKEN} does not start; nothing was changed\n"))
        self.assertEqual((self.running(), self.answer()), (GOOD, (200, 1)))
        self.assertFalse((self.base / "releases" / BROKEN).exists())

        older = self.unit.read_text().replace(" --study ", " --no-models --study ")
        self.unit.write_text(older)
        self.assertEqual(self.install(DEAF), (1, f"the service did not answer on the tailnet\nwent back to {GOOD}, which answers\n"))
        self.assertEqual((self.running(), self.answer()), (GOOD, (200, 1)))
        self.assertEqual((self.unit.read_text(), (self.home / "loaded.service").read_text()), (older, older), "with the start line it had")

        self.assertEqual(self.install(NEWER)[0], 0)
        self.assertEqual((self.running(), self.answer()), (NEWER, (200, 1)))
        self.assertEqual((self.base / "data/ledger.jsonl").read_bytes(), kept)
        asked = (self.home / "downloads").read_text().splitlines()
        self.assertEqual([line.split("/")[-1] for line in asked], [f"{c}.tar.gz" for c in (GOOD, BROKEN, DEAF, NEWER)])

    def test_a_first_install_that_does_not_answer_is_stopped_again(self):
        status, said = self.install(DEAF)
        self.assertEqual((status, said), (1, "the service did not answer on the tailnet\nstopped it again\n"))
        self.assertFalse((self.home / "pid").exists())

    def test_a_console_that_refuses_this_machine_is_still_running(self):
        self.settings.parent.mkdir(parents=True)
        self.settings.write_text(f"KHIPU_HOST=127.0.0.1\nKHIPU_PORT={self.port}\nKHIPU_NAME=demo.example.ts.net\nKHIPU_LOGIN=someone-else@example.com\n")
        status, said = self.install(GOOD)
        self.assertEqual(status, 0)
        self.assertRegex(said, f"^note: it runs, but refused this machine's own Tailscale login.*\nrunning {GOOD} at ")
        self.assertEqual(self.answer(), (403, None))
        self.assertIn("someone-else", self.settings.read_text(), "settings are the owner's to edit")

    def test_a_machine_without_an_owner_needs_a_login_first(self):
        for label in ("tagged-devices", "demo.example.ts.net"):  # Tailscale has used either for a tagged machine
            self.owner(label)
            self.settings.unlink(missing_ok=True)
            status, said = self.install(GOOD)
            self.assertEqual((status, "write your Tailscale login after KHIPU_LOGIN=" in said, (self.base / "current").exists()), (1, True, False), label)
        self.settings.write_text(self.settings.read_text().replace("KHIPU_LOGIN=", "KHIPU_LOGIN=me@example.com"))
        self.assertEqual(self.install(GOOD)[0], 0)
        self.assertEqual(self.answer(), (200, 0))

    def test_the_daily_limit_is_the_owners_to_set_and_a_planned_test_is_shown(self):
        self.assertEqual(self.install(GOOD)[0], 0)
        self.assertEqual(self.limit(), 60)
        (self.base / "all-khipus").mkdir()
        (self.base / "all-khipus/ledger.jsonl").write_text("half a li")
        with self.assertRaises(urllib.error.HTTPError) as seen:
            urllib.request.build_opener(urllib.request.ProxyHandler({})).open(f"http://127.0.0.1:{self.port}/api/study", timeout=5)
        self.assertIn(b"the last line is cut short", seen.exception.read())
        seen.exception.close()
        self.settings.write_text(self.settings.read_text() + "KHIPU_DAILY_CALLS=400\n")
        self.assertEqual(self.install(GOOD)[0], 0)
        self.assertEqual(self.limit(), 400)

    def test_only_a_full_commit_id_is_taken(self):
        for bad in ((), ("main",), ("a" * 39,), ("A" * 40,), (f"{'a' * 39};",)):
            status, said = self.install(*bad)
            self.assertEqual((status, said.startswith("usage:"), self.base.exists()), (2, True, False), bad)


if __name__ == "__main__":
    unittest.main()
