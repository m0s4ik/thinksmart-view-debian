# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Andrea Mattera
"""The status on the screen when nothing else is there: thinksmart-console in a terminal of its own, with a made-up
status."""
import os
import pty
import select
import shutil
import signal
import subprocess
import tempfile
import time
import unittest

ROOTFS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "rootfs")
CONSOLE = os.path.join(ROOTFS, "usr/local/sbin/thinksmart-console")


class Status(unittest.TestCase):
    """The script as it is, but for the programs it starts and its file in /run."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = tmp.name
        self.write("network", "not connected")
        # the network is read at the beginning, drawing takes a while
        self.tool("setup", 'n=$(cat "$D/network"); : > "$D/drawing"; sleep 0.5; echo "status: $n"; rm "$D/drawing"')
        self.tool("login", 'echo "login for: $*"')
        with open(CONSOLE) as f:
            text = f.read()
        for real, ours in (("/usr/local/sbin/thinksmart-setup", "setup"), ("/bin/login", "login"), ("/run/", "")):
            self.assertIn(real, text)
            text = text.replace(real, os.path.join(self.d, ours))
        self.write("console", text)
        self.screen, terminal = pty.openpty()
        self.addCleanup(os.close, self.screen)
        # the image's /bin/sh: a signal ends the "read" of dash, not that of bash
        self.p = subprocess.Popen([shutil.which("dash") or "sh", os.path.join(self.d, "console")], stdin=terminal,
                                  stdout=terminal, stderr=terminal, start_new_session=True)
        self.addCleanup(self.p.wait)
        self.addCleanup(self.p.kill)
        os.close(terminal)
        self.seen = ""

    def write(self, name, text):
        with open(os.path.join(self.d, name), "w") as f:
            f.write(text)

    def tool(self, name, body):
        self.write(name, f'#!/bin/sh\nD="{self.d}"\n{body}\n')
        os.chmod(os.path.join(self.d, name), 0o755)

    def wait_for(self, text, seconds=5):
        end = time.monotonic() + seconds
        while text not in self.seen and time.monotonic() < end:
            if select.select([self.screen], [], [], 0.1)[0]:
                self.seen += os.read(self.screen, 4096).decode()
        self.assertIn(text, self.seen)

    def connected(self):
        """What NetworkManager's dispatcher does."""
        self.write("network", "Home")
        with open(os.path.join(self.d, "thinksmart-console.pid")) as f:
            os.kill(int(f.read()), signal.SIGUSR1)

    def test_a_change_of_network_draws_it_again(self):
        self.wait_for("status: not connected")
        time.sleep(0.3)
        self.connected()
        self.wait_for("status: Home")

    def test_a_change_while_it_is_being_drawn_is_not_lost(self):
        """At boot the network often comes just then: "not connected" would stay until the next change."""
        while not os.path.exists(os.path.join(self.d, "drawing")):
            time.sleep(0.01)
        self.connected()
        self.wait_for("status: Home")

    @unittest.skipUnless(shutil.which("setsid"), "no setsid")
    def test_a_name_typed_goes_to_login(self):
        self.wait_for("status: not connected")
        os.write(self.screen, b"alex\n")
        self.wait_for("login for: -- alex")
        self.assertEqual(self.p.wait(5), 0)                           # the service starts a fresh one


class Unit(unittest.TestCase):
    def test_it_never_gives_up_and_never_takes_the_screen(self):
        section, keys = "", {}
        with open(os.path.join(ROOTFS, "etc/systemd/system/thinksmart-console.service")) as f:
            for line in f.read().replace("\\\n", " ").splitlines():
                if line.startswith("["):
                    section = line
                elif "=" in line and not line.startswith("#"):
                    keys[section, line.split("=")[0]] = line.split("=", 1)[1]
        self.assertEqual(keys["[Unit]", "StartLimitIntervalSec"], "0")    # systemd ignores it in [Service]
        self.assertEqual(keys["[Service]", "TTYReset"], "no")
        self.assertIn("until [ -e /dev/fb0 ]", keys["[Service]", "ExecStart"])


if __name__ == "__main__":
    unittest.main()
