# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Andrea Mattera
"""thinksmart-setup-watch: the Wi-Fi setup starts by itself when a saved network stays away."""
import os
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
WATCH = os.path.join(HERE, "..", "rootfs", "usr", "local", "sbin", "thinksmart-setup-watch")


class Watch(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = self.tmp.name
        self.stamp = os.path.join(self.d, "stamp")
        self.set(defaults="OFFLINE_MINUTES=10\n", uptime="1000.00 0\n", devices="wifi:disconnected\nloopback:unmanaged\n",
                 radio="enabled\n", active="1\n", needed="1\n")
        self.tool("nmcli", 'case "$*" in *radio*) cat "$D/radio" ;; *) cat "$D/devices" ;; esac')
        self.tool("systemctl", 'case "$1" in is-active) exit "$(cat "$D/active")" ;; *) echo "$*" >> "$D/started" ;; esac')
        self.tool("is-needed", 'exit "$(cat "$D/needed")"')      # 1 = a network is saved

    def tearDown(self):
        self.tmp.cleanup()

    def set(self, **files):
        for name, text in files.items():
            with open(os.path.join(self.d, name), "w") as f:
                f.write(text)

    def tool(self, name, body):
        path = os.path.join(self.d, name)
        with open(path, "w") as f:
            f.write(f'#!/bin/sh\nD="{self.d}"\n{body}\n')
        os.chmod(path, 0o755)

    def run_at(self, seconds):
        self.set(uptime=f"{seconds}.00 0\n")
        env = dict(os.environ, PATH=self.d + ":" + os.environ["PATH"], SETUP_DEFAULTS=os.path.join(self.d, "defaults"),
                   WATCH_STAMP=self.stamp, WATCH_UPTIME=os.path.join(self.d, "uptime"),
                   SETUP_NEEDED=os.path.join(self.d, "is-needed"))
        subprocess.run(["sh", WATCH], env=env, check=True, capture_output=True)
        try:
            with open(os.path.join(self.d, "started")) as f:
                return f.read().strip()
        except FileNotFoundError:
            return ""

    def test_a_setup_cut_short_before_the_login_comes_back(self):
        """thinksmart-setup-needed: a network is saved, but nobody can log in yet."""
        mark = os.path.join(self.d, "unfinished")

        def needed():
            return subprocess.run(["sh", os.path.join(os.path.dirname(WATCH), "thinksmart-setup-needed")], text=True,
                                  env=dict(os.environ, SETUP_UNFINISHED=mark), capture_output=True)
        self.assertNotIn("did not get to a login", needed().stdout)
        with open(mark, "w"):
            pass
        self.assertEqual((needed().returncode, needed().stdout),
                         (0, "the last setup did not get to a login: starting the Wi-Fi setup\n"))

    def test_starts_after_ten_minutes_without_a_network(self):
        self.assertEqual(self.run_at(1000), "")
        self.assertEqual(self.run_at(1000 + 599), "")
        self.assertEqual(self.run_at(1000 + 600), "--no-block start thinksmart-setup.service")
        self.assertFalse(os.path.exists(self.stamp))                 # the next outage is timed from its start

    def test_a_connection_in_between_starts_the_count_again(self):
        self.run_at(1000)
        self.set(devices="wifi:connected\n")
        self.run_at(1300)
        self.set(devices="wifi:disconnected\n")
        self.assertEqual(self.run_at(1700), "")
        self.assertEqual(self.run_at(2299), "")
        self.assertNotEqual(self.run_at(2300), "")

    def test_ethernet_counts_as_online(self):
        self.set(devices="wifi:disconnected\nethernet:connected\n")
        self.run_at(1000)
        self.assertEqual(self.run_at(5000), "")

    def test_never_when_off_running_unsaved_or_radio_off(self):
        for change in ({"defaults": "OFFLINE_MINUTES=0\n"}, {"active": "0\n"}, {"needed": "0\n"},
                       {"radio": "disabled\n"}, {"defaults": "OFFLINE_MINUTES=soon\n"}):
            with self.subTest(change):
                self.setUp()
                self.set(**change)
                self.run_at(1000)
                self.assertEqual(self.run_at(9000), "")

    def test_after_a_reboot_the_old_time_is_not_used(self):
        self.run_at(5000)
        self.assertEqual(self.run_at(700), "")                       # uptime went back: count from here
        self.assertNotEqual(self.run_at(1300), "")


if __name__ == "__main__":
    unittest.main()
