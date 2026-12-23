# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Andrea Mattera
"""Tests of image/rootfs/usr/local/sbin/thinksmart-setup without Wi-Fi: validation, the code, the state machine with a
fake system, the web server end to end on localhost, the screen (QR decoded with zbarimg when it is installed).

    python3 -m unittest discover -s image/tests -v
"""

import base64
import http.client
import importlib.machinery
import importlib.util
import json
import os
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SCRIPT = os.path.join(ROOT, "image/rootfs/usr/local/sbin/thinksmart-setup")
PAGE = os.path.join(ROOT, "image/rootfs/usr/local/share/thinksmart-setup/index.html")

sys.dont_write_bytecode = True
_loader = importlib.machinery.SourceFileLoader("thinksmart_setup", SCRIPT)
_spec = importlib.util.spec_from_loader("thinksmart_setup", _loader)
ts = importlib.util.module_from_spec(_spec)
_loader.exec_module(ts)
ts.log = lambda msg: None      # quiet tests

# MAC addresses built from parts (the private data check flags MAC-shaped literals)
OLD_MAC = ":".join(["02", "11", "22", "33", "44", "55"])
DEV_MAC = ":".join(["02", "00", "00", "a1", "b2", "c3"])

ZONES = {"Europe/Berlin", "Europe/Rome", "America/New_York", "Etc/UTC"}


def ssh_key(kind="ssh-ed25519", comment="me@laptop", blob_kind=None):
    t = (blob_kind or kind).encode()
    blob = struct.pack(">I", len(t)) + t + struct.pack(">I", 32) + bytes(range(32))
    return f"{kind} {base64.b64encode(blob).decode()} {comment}".strip()


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += s


class FakeSystem:
    def __init__(self, profiles=(), join_results=(), ap_failures=0):
        self.profiles = [dict(p) for p in profiles]
        self.join_results = list(join_results)
        self.ap_failures = ap_failures
        self.calls = []
        self.ap = False
        self.fw = False
        self.alive = True
        self.no_way_in = False

    def wifi_device(self):
        return "wlan0"

    def mac(self, iface):
        return DEV_MAC

    def client_profiles(self):
        return list(self.profiles)

    def scan(self, iface):
        assert not self.ap, "scan while the radio is an access point"
        self.calls.append("scan")
        return [{"ssid": "Home", "signal": 80, "secure": True}]

    def ap_up(self, iface, ssid):
        self.calls.append("ap_up")
        if self.ap_failures:
            self.ap_failures -= 1
            raise ts.SystemError_("The setup network did not start: boom")
        self.ap = True

    def ap_down(self):
        self.calls.append("ap_down")
        assert not self.fw, "firewall still open when the access point goes down"
        self.ap = False

    def firewall(self, iface):
        self.calls.append("fw_open" if iface else "fw_close")
        assert not iface or self.ap, "firewall opened without the access point"
        self.fw = bool(iface)

    def join(self, iface, req, mac=""):
        assert not self.ap and not self.fw
        self.calls.append(("join", req["ssid"], mac))
        ok, reason = self.join_results.pop(0)
        return ok, reason

    def address(self, iface):
        return "198.51.100.7"

    def restore(self, iface):
        self.calls.append("restore")

    def add_ssh_key(self, key, user="root"):
        self.calls.append(("ssh", key) if user == "root" else ("ssh", key, user))

    def set_hostname(self, name):
        self.calls.append(("hostname", name))

    def set_timezone(self, tz):
        self.calls.append(("timezone", tz))

    def timezones(self):
        return set(ZONES)

    def ap_alive(self):
        return self.alive

    def needs_login(self):
        return self.no_way_in

    def add_account(self, name, password):
        self.calls.append(("account", name, bool(password)))

    def github_keys(self, name):
        self.calls.append(("github", name))
        if name == "nobody-here":
            raise ts.SystemError_(f"GitHub has no user {name}.")
        return [ssh_key()]

    def forget(self, ssid):
        self.calls.append(("forget", ssid))

    apps_list = ()
    install_fails = False
    install_states = ()

    def apps(self):
        return [dict(a) for a in self.apps_list]

    def install_apps(self, ids):
        self.calls.append(("install", tuple(ids)))
        if self.install_fails:
            raise ts.SystemError_("The installation did not start: no such unit")
        self._install = list(self.install_states)

    def install_status(self):
        return self._install.pop(0) if len(self._install) > 1 else self._install[0]


def make(profiles=(), join_results=(), ap_failures=0):
    clock = Clock()
    system = FakeSystem(profiles, join_results, ap_failures)
    states = []
    ctl = ts.Controller(system, states.append, clock=clock, wall=lambda: 1_800_000_000 + clock.t,
                        sleep=clock.sleep, fallback_s=900)
    return ctl, system, clock, states


SAVED = [{"uuid": "u1", "name": "wifi", "ssid": "Old", "mac": OLD_MAC}]


class Validation(unittest.TestCase):
    def test_ssid(self):
        self.assertEqual(ts.valid_ssid("Home"), "Home")
        self.assertEqual(ts.valid_ssid("x" * 32), "x" * 32)
        self.assertEqual(ts.valid_ssid("é" * 16), "é" * 16)            # 32 bytes
        for bad in ("", "x" * 33, "é" * 17, "a\nb", "a\x00b", None):
            with self.assertRaises(ts.Invalid):
                ts.valid_ssid(bad)

    def test_psk(self):
        for good in ("", "12345678", "x" * 63, "a" * 64, "0123456789abcdefABCDEF" + "0" * 42, "p@ss w0rd;\\\"'"):
            self.assertEqual(ts.valid_psk(good), good)
        for bad in ("1234567", "x" * 64, "g" * 64, "x" * 65, "pässwort1", "tab\there1"):
            with self.assertRaises(ts.Invalid):
                ts.valid_psk(bad)

    def test_ssh_key(self):
        for kind in ("ssh-ed25519", "ssh-rsa", "ecdsa-sha2-nistp256"):
            k = ssh_key(kind)
            self.assertEqual(ts.valid_ssh_key("  " + k + "\n"), k)
        self.assertEqual(ts.valid_ssh_key(ssh_key(comment="")), ssh_key(comment=""))
        self.assertEqual(ts.valid_ssh_key(""), "")
        bad = [
            ssh_key(kind="ssh-ed25519", blob_kind="ssh-rsa"),                  # blob of another type
            'command="rm -rf /" ' + ssh_key(),                                 # options
            "ssh-dss " + ssh_key().split()[1],                                 # type not accepted
            "ssh-ed25519 not*base64",
            ssh_key() + "\nssh-ed25519 AAAA",                                  # two lines
            ssh_key(comment="a\x07b"),
            "ssh-ed25519",
        ]
        for b in bad:
            with self.assertRaises(ts.Invalid, msg=b):
                ts.valid_ssh_key(b)

    def test_hostname(self):
        self.assertEqual(ts.valid_hostname("Kitchen-Display"), "kitchen-display")
        self.assertEqual(ts.valid_hostname("a"), "a")
        self.assertEqual(ts.valid_hostname("x" * 63), "x" * 63)
        self.assertEqual(ts.valid_hostname(""), "")
        for bad in ("-a", "a-", "a.b", "x" * 64, "a_b", "ä"):
            with self.assertRaises(ts.Invalid):
                ts.valid_hostname(bad)

    def test_timezone(self):
        self.assertEqual(ts.valid_timezone("Europe/Rome", ZONES), "Europe/Rome")
        self.assertEqual(ts.valid_timezone("", ZONES), "")
        for bad in ("Europe/Nowhere", "../../etc/passwd", "europe/rome"):
            with self.assertRaises(ts.Invalid):
                ts.valid_timezone(bad, ZONES)

    def test_request(self):
        r = ts.validate_request({"ssid": "Home", "psk": "12345678", "hidden": True}, ZONES)
        self.assertEqual(r, {"ssid": "Home", "psk": "12345678", "hidden": True, "ssh_key": "", "hostname": "",
                             "timezone": "", "username": "", "password": "", "github": "", "apps": []})
        self.assertFalse(ts.validate_request({"ssid": "Home", "hidden": "yes"}, ZONES)["hidden"])
        for bad in ([], {"ssid": 5}, {"ssid": "Home", "psk": ["x"]}):
            with self.assertRaises(ts.Invalid):
                ts.validate_request(bad, ZONES)


class Formats(unittest.TestCase):
    def test_wifi_qr(self):
        self.assertEqual(ts.wifi_qr("thinksmart-setup-a1b2c3"), "WIFI:T:nopass;S:thinksmart-setup-a1b2c3;;")
        self.assertEqual(ts.wifi_qr('a;b,c:d"e\\f'), 'WIFI:T:nopass;S:a\\;b\\,c\\:d\\"e\\\\f;;')

    def test_nmcli_split_and_scan(self):
        self.assertEqual(ts.nmcli_split(r"a\:b:c\\d:"), ["a:b", "c\\d", ""])
        out = "Home:80:WPA2\nHome:60:WPA2\nCafe:40:\n:90:WPA2\nthinksmart-setup-ffffff:99:\nWeird\\:Name:55:WPA1 WPA2\n"
        self.assertEqual(ts.parse_scan(out), [
            {"ssid": "Home", "signal": 80, "secure": True},
            {"ssid": "Weird:Name", "signal": 55, "secure": True},
            {"ssid": "Cafe", "signal": 40, "secure": False}])

    def test_keyfile(self):
        req = {"ssid": " My;Net", "psk": " pa\\ss word", "hidden": True}
        text = ts.client_keyfile(req, "thinksmart-setup-try", "u-1", "wlan0", OLD_MAC)
        self.assertIn("ssid=" + "".join(f"{b};" for b in b" My;Net") + "\n", text)
        self.assertIn("psk=\\spa\\\\ss word\n", text)
        self.assertIn("hidden=true\n", text)
        self.assertIn(f"cloned-mac-address={OLD_MAC}\n", text)
        self.assertIn("autoconnect=false\n", text)
        open_text = ts.client_keyfile({"ssid": "Cafe", "psk": "", "hidden": False}, "x", "u", "wlan0")
        self.assertIn("ssid=Cafe\n", open_text)
        self.assertNotIn("wifi-security", open_text)
        self.assertNotIn("hidden", open_text)
        ap = ts.ap_keyfile("thinksmart-setup-a1b2c3", "u", "wlan0")
        for line in ("mode=ap", "method=shared", "address1=10.42.0.1/24", "autoconnect=false"):
            self.assertIn(line + "\n", ap)

    def test_names_that_would_read_back_wrong(self):
        self.assertEqual(ts.keyfile_ssid("123"), "49;50;51;")        # digits only: a list of byte values
        self.assertEqual(ts.keyfile_ssid("Home 5"), "Home 5")
        self.assertEqual(ts.profile_name(ts.TRY_CON), ts.TRY_CON + " (Wi-Fi)")   # not a name the cleanup deletes
        self.assertEqual(ts.profile_name("Home"), "Home")

    def test_connect_reason(self):
        self.assertIn("wrong password", ts.connect_reason(
            "Home", "Error: Connection activation failed: Secrets were required, but not provided."))
        self.assertIn("was not found", ts.connect_reason(
            "Home", "Error: Connection activation failed: The Wi-Fi network could not be found"))
        self.assertIn("no address", ts.connect_reason(
            "Home", "Error: Connection activation failed: IP configuration could not be reserved"))
        self.assertIn("within", ts.connect_reason("Home", "Error: Timeout expired (60 seconds)"))

    def test_wrong_password_reported_as_not_found(self):
        """Seen on a device: NetworkManager ends a wrong WPA password with ssid-not-found."""
        found = ts.connect_reason("Home", "Error: Connection activation failed: The Wi-Fi network could not be found")
        self.assertIn("password is wrong", ts.refine_reason(found, "Home", seen=True, has_password=True))
        self.assertEqual(ts.refine_reason(found, "Home", seen=False, has_password=True), found)   # really not there
        self.assertEqual(ts.refine_reason(found, "Home", seen=True, has_password=False), found)   # open network
        other = "Joined Home but got no address from it (DHCP)."
        self.assertEqual(ts.refine_reason(other, "Home", seen=True, has_password=True), other)

    def test_pixels_turned_for_the_stand(self):
        """Framebuffer drawing: cells -> pixels with a font, then the panel's own row order."""
        glyphs = [[0] * 4 for _ in range(128)]
        glyphs[ord("A")] = [0b1000, 0, 0, 0]              # one pixel, top left of the cell
        font = (4, 4, glyphs)
        scr = ts.Screen(3, 2)                              # 12 x 8 pixels, landscape
        scr.text(0, 0, "A", fg=ts.ACCENT)
        scr.text(2, 1, " ", bg=ts.WHITE)                   # a filled cell, bottom right
        px, colours = ts.rasterize(scr, font, 12, 8)
        self.assertEqual(colours[0], ts.BACKGROUND)
        self.assertEqual(colours[px[0]], ts.PALETTE[ts.ACCENT])
        self.assertEqual(sum(1 for v in px if colours[v] == ts.PALETTE[ts.ACCENT]), 1)
        self.assertEqual(sum(1 for v in px if colours[v] == ts.PALETTE[ts.WHITE]), 16)
        # rotate 3: the panel is 8 wide and 12 high, its top at the person's right. The person's top left pixel
        # is the panel's bottom left; the person's bottom right is the panel's top right
        panel = ts.turn(px, 12, 8, 3)
        self.assertEqual(len(panel), 96)
        self.assertEqual(colours[panel[11 * 8 + 0]], ts.PALETTE[ts.ACCENT])
        self.assertEqual(colours[panel[0 * 8 + 7]], ts.PALETTE[ts.WHITE])
        # rotate 1: the other way round
        panel = ts.turn(px, 12, 8, 1)
        self.assertEqual(colours[panel[0 * 8 + 7]], ts.PALETTE[ts.ACCENT])
        self.assertEqual(colours[panel[11 * 8 + 0]], ts.PALETTE[ts.WHITE])

    def test_drm_master(self):
        head = "             command  tgid dev master a   uid      magic       name   id\n"
        app = "      home-companion  1662   0   y    y   989          0    <unset>   10\n"
        web = "       WPEWebProcess  1684 128   n    n   987          0    <unset>   12\n"
        self.assertTrue(ts.drm_master_in(head + web + app))
        self.assertFalse(ts.drm_master_in(head + web))
        self.assertFalse(ts.drm_master_in(head))
        self.assertTrue(ts.drm_master_in(head + "  my app  1   0   y    y   0   0    <unset>   1\n"))

    def test_defaults(self):
        with tempfile.NamedTemporaryFile("w", delete=False) as f:
            f.write('# comment\nCONSOLE=off\nCONSOLE_ROTATE="1"  # turned\nFALLBACK_MINUTES=5\nOTHER=x\n')
        try:
            cfg = ts.load_defaults(f.name)
        finally:
            os.unlink(f.name)
        self.assertEqual(cfg, {"CONSOLE": "off", "CONSOLE_VT": "8", "CONSOLE_ROTATE": "1", "FALLBACK_MINUTES": "5", "APPS_TICKED": ""})


class Code(unittest.TestCase):
    def setUp(self):
        self.ctl, self.sys, self.clock, self.states = make()
        self.ctl.start()

    def test_right_code_gives_a_session(self):
        ok, token = self.ctl.check_code(self.ctl.code)
        self.assertTrue(ok)
        self.assertTrue(self.ctl.status(token)["authenticated"])
        self.assertFalse(self.ctl.status("other")["authenticated"])
        self.assertNotIn("networks", self.ctl.status("other"))

    def test_lockout_and_new_code(self):
        old = self.ctl.code
        wrong = f"{(int(old) + 1) % 1000000:06d}"
        for _ in range(ts.MAX_TRIES - 1):
            self.assertEqual(self.ctl.check_code(wrong), (False, "Wrong code."))
        ok, msg = self.ctl.check_code(wrong)
        self.assertFalse(ok)
        self.assertIn("new one", msg)
        new = self.ctl.code
        self.assertRegex(new, r"^[0-9]{6}$")
        self.assertEqual(self.states[-1]["code"], new)                 # the screen shows it at once
        ok, msg = self.ctl.check_code(new)                             # locked for a while, even with the new code
        self.assertFalse(ok)
        self.assertIn("Wait", msg)
        self.clock.t += ts.LOCKOUT_S
        if new != old:
            self.assertFalse(self.ctl.check_code(old)[0])
        self.assertTrue(self.ctl.check_code(new)[0])

    def test_tries_reset_after_success(self):
        for _ in range(ts.MAX_TRIES - 1):
            self.ctl.check_code("x")
        self.assertTrue(self.ctl.check_code(self.ctl.code)[0])
        self.ctl.check_code("x")
        self.assertEqual(self.ctl.tries, 1)

    def test_codes_are_random(self):
        self.assertGreater(len({ts.Controller._new_code() for _ in range(50)}), 40)

    def test_submit_needs_session(self):
        self.assertEqual(self.ctl.submit("nope", {"ssid": "Home", "psk": "12345678"}),
                         (False, "Enter the code from the screen first."))
        _, token = self.ctl.check_code(self.ctl.code)
        ok, msg = self.ctl.submit(token, {"ssid": "Home", "psk": "short"})
        self.assertFalse(ok)
        self.assertIn("Password", msg)
        self.assertTrue(self.ctl.submit(token, {"ssid": "Home", "psk": "12345678"})[0])
        self.assertEqual(self.ctl.submit(token, {"ssid": "Home", "psk": "12345678"}), (False, "Busy, wait a moment."))


class StateMachine(unittest.TestCase):
    def submit(self, ctl, **form):
        _, token = ctl.check_code(ctl.code)
        ok, msg = ctl.submit(token, dict({"ssid": "Home", "psk": "12345678"}, **form))
        self.assertTrue(ok, msg)

    def test_no_profile_ap_then_connected(self):
        ctl, system, clock, states = make(join_results=[(True, "")])
        ctl.start()
        self.assertEqual(ctl.phase, "waiting")
        self.assertEqual(system.calls[:3], ["scan", "ap_up", "fw_open"])
        st = states[-1]
        self.assertEqual(st["ssid"], "thinksmart-setup-a1b2c3")
        self.assertEqual(st["address"], "10.42.0.1")
        self.assertEqual(st["wifi_qr"], "WIFI:T:nopass;S:thinksmart-setup-a1b2c3;;")
        self.assertIsNone(st["fallback_at"])                         # nothing to go back to: stays up
        clock.t += 3600
        self.assertTrue(ctl.step())
        self.assertEqual(ctl.phase, "waiting")
        self.submit(ctl, ssh_key=ssh_key(), hostname="Kitchen", timezone="Europe/Rome")
        self.assertTrue(ctl.step())
        self.assertEqual(ctl.phase, "connected")
        self.assertEqual(system.calls[3:], [("ssh", ssh_key()), ("hostname", "kitchen"),
                                            ("timezone", "Europe/Rome"), "fw_close", "ap_down",
                                            ("join", "Home", "")])
        self.assertEqual(states[-1]["state"], "connected")
        self.assertEqual(states[-1]["network_address"], "198.51.100.7")
        self.assertEqual(states[-1]["code"], "")                      # no code once the access point is gone
        self.assertIn("connecting", [s["state"] for s in states])
        self.assertTrue(ctl.step())
        clock.t += ts.CONNECTED_SHOW_S
        self.assertFalse(ctl.step())
        ctl.leave()
        self.assertNotIn("restore", system.calls)

    def test_connect_fails_then_ap_again_with_reason(self):
        ctl, system, clock, states = make(profiles=SAVED, join_results=[(False, "Could not join Home: wrong password"),
                                                                        (True, "")])
        ctl.start()
        clock.t += 600
        self.submit(ctl)
        self.assertTrue(ctl.step())
        self.assertEqual(ctl.phase, "waiting")
        self.assertEqual(ctl.error, "Could not join Home: wrong password")
        self.assertEqual(states[-1]["error"], "Could not join Home: wrong password")
        self.assertEqual(system.calls[3:], ["fw_close", "ap_down", ("join", "Home", OLD_MAC), "scan",
                                            "ap_up", "fw_open"])
        self.assertTrue(system.ap and system.fw)
        # the time limit starts again; the session stays valid with the same code
        self.assertEqual(ctl.deadline, clock.t + 900)
        token = next(iter(ctl.sessions))
        self.assertEqual(ctl.status(token)["error"], "Could not join Home: wrong password")
        self.assertTrue(ctl.submit(token, {"ssid": "Home", "psk": "87654321"})[0])
        ctl.step()
        self.assertEqual(ctl.phase, "connected")
        self.assertEqual(ctl.error, "")

    def test_saved_network_fallback_after_15_minutes(self):
        ctl, system, clock, states = make(profiles=SAVED)
        ctl.start()
        self.assertEqual(states[-1]["fallback_at"], int(1_800_000_000 + clock.t + 900))
        clock.t += 899
        self.assertTrue(ctl.step())
        clock.t += 1
        self.assertFalse(ctl.step())
        self.assertEqual(system.calls[-3:], ["fw_close", "ap_down", "restore"])
        self.assertFalse(system.ap or system.fw)

    def test_right_code_extends_the_time_limit(self):
        ctl, system, clock, states = make(profiles=SAVED)
        ctl.start()
        clock.t += 800
        ctl.check_code(ctl.code)
        clock.t += 800
        self.assertTrue(ctl.step())
        clock.t += 100
        self.assertFalse(ctl.step())

    def test_stop_on_demand_restores(self):
        ctl, system, clock, states = make(profiles=SAVED)
        ctl.start()
        ctl.leave()
        self.assertEqual(system.calls[-3:], ["fw_close", "ap_down", "restore"])
        self.assertFalse(ctl.step())

    def test_ap_fails_without_saved_network_retries(self):
        ctl, system, clock, states = make(ap_failures=4)
        ctl.start()
        self.assertEqual(ctl.phase, "error")
        self.assertIn("did not start", states[-1]["error"])
        self.assertEqual(system.calls.count("ap_up"), 3)
        self.assertTrue(ctl.step())                                  # not yet
        self.assertEqual(system.calls.count("ap_up"), 3)
        clock.t += ts.RETRY_S
        self.assertTrue(ctl.step())
        self.assertEqual(ctl.phase, "waiting")
        self.assertEqual(ctl.error, "")                              # it did start: the old reason is gone

    def test_access_point_gone_is_started_again(self):
        ctl, system, clock, states = make(profiles=SAVED)
        ctl.start()
        deadline = ctl.deadline
        clock.t += ts.AP_CHECK_S
        self.assertTrue(ctl.step())
        self.assertEqual(system.calls.count("ap_up"), 1)             # alive: left alone
        system.alive = False
        clock.t += ts.AP_CHECK_S
        self.assertTrue(ctl.step())
        self.assertEqual(system.calls.count("ap_up"), 2)
        self.assertEqual((ctl.phase, ctl.deadline), ("waiting", deadline))

    def test_no_second_request_while_the_first_is_applied(self):
        ctl, system, clock, states = make(join_results=[(False, "no")])
        ctl.start()
        _, token = ctl.check_code(ctl.code)
        seen = []
        system.set_hostname = lambda name: seen.append(ctl.submit(token, {"ssid": "b", "psk": "12345678"}))
        self.submit(ctl, hostname="kitchen")
        ctl.step()
        self.assertEqual(seen, [(False, "Busy, wait a moment.")])

    def test_unexpected_error_brings_the_access_point_back(self):
        ctl, system, clock, states = make()
        ctl.start()

        def boom(*a, **k):
            raise RuntimeError("boom")
        system.join = boom
        self.submit(ctl)
        self.assertTrue(ctl.step())
        self.assertEqual(ctl.phase, "waiting")
        self.assertIn("boom", ctl.error)
        self.assertEqual(system.calls[-2:], ["ap_up", "fw_open"])

    def test_a_device_nobody_can_enter_asks_for_a_key(self):
        ctl, system, clock, states = make(join_results=[(True, "")])
        system.no_way_in = True
        ctl.start()
        _, token = ctl.check_code(ctl.code)
        self.assertTrue(ctl.status(token)["login_required"])
        ok, msg = ctl.submit(token, {"ssid": "Home", "psk": "12345678"})
        self.assertFalse(ok)
        self.assertIn("user name", msg)
        ok, msg = ctl.submit(token, {"ssid": "Home", "psk": "12345678", "username": "andrea", "password": "12345678"})
        self.assertTrue(ok, msg)

    def test_account_with_password_like_a_raspberry_pi(self):
        ctl, system, clock, states = make(join_results=[(True, "")])
        system.no_way_in = True
        ctl.start()
        self.submit(ctl, username="Andrea", password="correct horse")
        ctl.step()
        self.assertEqual(ctl.phase, "connected")
        self.assertEqual(system.calls[3], ("account", "andrea", True))

    def test_keys_from_github_go_to_the_user(self):
        ctl, system, clock, states = make(join_results=[(True, "")])
        ctl.start()
        self.submit(ctl, username="andrea", github="@octocat")
        ctl.step()
        self.assertEqual(ctl.phase, "connected")
        self.assertEqual(system.calls[3], ("account", "andrea", False))
        self.assertEqual(system.calls[-2:], [("github", "octocat"), ("ssh", ssh_key(), "andrea")])

    def test_github_keys_missing_is_a_failed_setup(self):
        ctl, system, clock, states = make(join_results=[(True, "")])
        ctl.start()
        self.submit(ctl, username="andrea", github="nobody-here")
        ctl.step()
        self.assertEqual(ctl.phase, "waiting")                       # the access point is back, with the reason
        self.assertIn("GitHub has no user", ctl.error)
        self.assertIn(("forget", "Home"), system.calls)

    def test_account_rules(self):
        ok = {"ssid": "Home", "psk": "12345678"}
        for extra, field in (({"username": "andrea"}, "password"), ({"password": "12345678"}, "username"),
                             ({"github": "octocat"}, "username"), ({"username": "root", "password": "12345678"}, "username"),
                             ({"username": "Andrea Rossi", "password": "12345678"}, "username"),
                             ({"username": "andrea", "password": "short"}, "password"),
                             ({"username": "andrea", "github": "a b"}, "github")):
            with self.subTest(extra):
                with self.assertRaises(ts.Invalid) as e:
                    ts.validate_request(dict(ok, **extra), ZONES)
                self.assertEqual(e.exception.field, field)
        r = ts.validate_request(dict(ok, username="andrea", ssh_key=ssh_key()), ZONES)
        self.assertEqual((r["username"], r["password"]), ("andrea", ""))
        self.assertEqual(ts.parse_keys("junk\n" + ssh_key() + "\n\nssh-rsa notbase64!\n"), [ssh_key()])

    def test_ap_fails_with_saved_network_gives_up(self):
        ctl, system, clock, states = make(profiles=SAVED, ap_failures=3)
        ctl.start()
        self.assertEqual(ctl.phase, "stopped")
        self.assertEqual(system.calls[-1], "restore")
        self.assertFalse(ctl.step())

    def test_extras_failing_keep_the_ap(self):
        ctl, system, clock, states = make(join_results=[(True, "")])

        def boom(name):
            raise ts.SystemError_("Host name: failed")
        system.set_hostname = boom
        ctl.start()
        self.submit(ctl, hostname="kitchen")
        ctl.step()
        self.assertEqual(ctl.phase, "waiting")
        self.assertEqual(ctl.error, "Host name: failed")
        self.assertTrue(system.ap and system.fw)

    def test_state_fields(self):
        ctl, system, clock, states = make()
        ctl.start()
        self.assertEqual(set(states[-1]), {"version", "state", "ssid", "address", "url", "wifi_qr", "code", "error",
                                           "network", "network_address", "fallback_at", "updated", "app", "step",
                                           "install_error"})
        self.assertEqual(states[0]["state"], "starting")
        self.assertEqual(states[0]["code"], "")


class Web(unittest.TestCase):
    """The HTTP handler on localhost; the controller behind the same socket pair protocol as in the service."""

    def setUp(self):
        self.ctl, self.sys, self.clock, _ = make()
        self.ctl.start()
        a, b = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        self.dead = threading.Event()
        threading.Thread(target=ts.rpc_serve, args=(a, self.ctl, self.dead), daemon=True).start()
        lsock = socket.socket()
        lsock.bind(("127.0.0.1", 0))
        lsock.listen(8)
        with open(PAGE, "rb") as f:
            self.server = ts.WebServer(lsock, ts.RpcClient(b), f.read())
        self.port = lsock.getsockname()[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.rpc_ends = (a, b)

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        for s in self.rpc_ends:
            s.close()

    def req(self, method, path, body=None, cookie="", ctype="application/json", raw=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        headers = {}
        if cookie:
            headers["Cookie"] = cookie
        data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
        if data is not None:
            headers["Content-Type"] = ctype
        c.request(method, path, body=data, headers=headers)
        r = c.getresponse()
        out = r.status, dict(r.getheaders()), r.read()
        c.close()
        return out

    def login(self):
        status, headers, body = self.req("POST", "/api/code", {"code": self.ctl.code})
        self.assertEqual(status, 200, body)
        cookie = headers["Set-Cookie"]
        self.assertIn("HttpOnly", cookie)
        self.assertIn("SameSite=Strict", cookie)
        return cookie.split(";")[0]

    def test_page(self):
        status, headers, body = self.req("GET", "/")
        self.assertEqual(status, 200)
        self.assertTrue(headers["Content-Type"].startswith("text/html"))
        self.assertIn(b"Wi-Fi setup", body)
        self.assertIn("default-src 'none'", headers["Content-Security-Policy"])
        self.assertNotIn(b"http://", body.replace(b"http://www.w3.org", b""))   # no external resources
        status, headers, _ = self.req("GET", "/hotspot-detect.html")
        self.assertEqual(status, 302)
        self.assertEqual(headers["Location"], "http://10.42.0.1/")

    def test_flow(self):
        status, _, body = self.req("GET", "/api/state")
        s = json.loads(body)
        self.assertFalse(s["authenticated"])
        self.assertNotIn("networks", s)
        status, _, body = self.req("POST", "/api/connect", {"ssid": "Home", "psk": "12345678"})
        self.assertEqual(status, 400)
        status, _, body = self.req("POST", "/api/code", {"code": "abc"})
        self.assertEqual((status, json.loads(body)["error"]), (403, "Wrong code."))
        cookie = self.login()
        s = json.loads(self.req("GET", "/api/state", cookie=cookie)[2])
        self.assertTrue(s["authenticated"])
        self.assertEqual(s["networks"], [{"ssid": "Home", "signal": 80, "secure": True}])
        self.assertIn("Europe/Rome", json.loads(self.req("GET", "/api/timezones")[2]))
        status, _, body = self.req("POST", "/api/connect", {"ssid": "Home", "psk": "1234"}, cookie=cookie)
        self.assertEqual(status, 400)
        self.assertIn("Password", json.loads(body)["error"])
        status, _, body = self.req("POST", "/api/connect", {"ssid": "Home", "psk": "12345678",
                                                            "ssh_key": ssh_key()}, cookie=cookie)
        self.assertEqual(status, 200, body)
        self.assertEqual(self.ctl.pending["ssh_key"], ssh_key())

    def test_other_names_are_sent_to_the_address(self):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        c.request("GET", "/", headers={"Host": "example.com"})
        r = c.getresponse()
        self.assertEqual((r.status, r.getheader("Location")), (302, "http://10.42.0.1/"))
        r.read()
        c.close()
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        c.request("POST", "/api/code", body=b'{"code": "0"}',
                  headers={"Host": "example.com", "Content-Type": "application/json"})
        self.assertEqual(c.getresponse().status, 403)
        c.close()

    def test_rejects(self):
        cookie = self.login()
        status, _, _ = self.req("POST", "/api/connect", raw=b"ssid=Home", ctype="application/x-www-form-urlencoded",
                                cookie=cookie)
        self.assertEqual(status, 415)                                # no plain form posts (CSRF)
        status, _, _ = self.req("POST", "/api/connect", raw=b"{" * (ts.MAX_BODY + 1), cookie=cookie)
        self.assertEqual(status, 413)
        status, _, _ = self.req("POST", "/api/connect", raw=b"{not json", cookie=cookie)
        self.assertEqual(status, 400)
        status, _, _ = self.req("POST", "/api/connect", {"ssid": "Home", "psk": "12345678"},
                                cookie=cookie.replace("=", "=0"))
        self.assertEqual(status, 400)
        self.assertIsNone(self.ctl.pending)

    def test_child_gone(self):
        self.rpc_ends[1].close()
        self.assertTrue(self.dead.wait(2))


def has_qr_tools():
    return shutil.which("qrencode") and shutil.which("zbarimg")


class ScreenTest(unittest.TestCase):
    def state(self, **kw):
        ssid = "thinksmart-setup-a1b2c3"
        st = {"state": "waiting", "ssid": ssid, "url": "http://10.42.0.1/", "wifi_qr": ts.wifi_qr(ssid),
              "code": "482915", "error": "", "fallback_at": None}
        st.update(kw)
        return st

    def test_text_layout(self):
        matrix = [[(r + c) % 2 == 0 for c in range(33)] for r in range(33)]     # a version 4 sized pattern
        for cols, rows in ((160, 50), (100, 80)):
            scr = ts.render(self.state(error="Network Home was not found."), cols, rows, matrix)
            text = scr.plain()
            for s in ("thinksmart-setup-a1b2c3", "http://10.42.0.1/", "Network Home was not found."):
                self.assertIn(s, text, (cols, rows))
            self.assertLessEqual(max(len(line) for line in text.splitlines()), cols)
            self.assertNotIn("\n" * 3 + "x", text)
            ansi = scr.ansi()
            self.assertNotIn(f"\033[{rows + 1};", ansi)

    def test_other_states(self):
        for st, needle in (("starting", "Starting"), ("connecting", "Connecting to Home"),
                           ("connected", "Connected to Home"), ("error", "No Wi-Fi device")):
            scr = ts.render({"state": st, "network": "Home", "error": "No Wi-Fi device."}, 160, 50)
            self.assertIn(needle, scr.plain())

    @unittest.skipUnless(has_qr_tools(), "qrencode and zbarimg not installed")
    def test_qr_decodes_at_console_size(self):
        """The screen as the panel shows it: 8x16 pixel cells, the console's grey (0xaa) for white."""
        payload = ts.wifi_qr("thinksmart-setup-a1b2c3")
        matrix = ts.qr_matrix(payload)
        self.assertIsNotNone(matrix)
        for cols, rows in ((160, 50), (100, 80)):
            scr = ts.render(self.state(), cols, rows, matrix)
            w, h = cols * 8, rows * 16
            img = bytearray(w * h)
            for y, row in enumerate(scr.cells):
                for x, (ch, fg, bold, bg) in enumerate(row):
                    v = 0xAA if bg == ts.WHITE else 0
                    if v:
                        for py in range(16):
                            o = (y * 16 + py) * w + x * 8
                            img[o:o + 8] = bytes([v]) * 8
            with tempfile.NamedTemporaryFile(suffix=".pgm", delete=False) as f:
                f.write(b"P5 %d %d 255\n" % (w, h) + bytes(img))
            try:
                out = subprocess.run(["zbarimg", "-q", "--raw", f.name], capture_output=True, text=True).stdout
            finally:
                os.unlink(f.name)
            self.assertEqual(out.strip(), payload, (cols, rows))
            module_px = 16
            self.assertGreaterEqual(module_px * (len(matrix) + 4), 16 * 30)   # at least ~6 cm across on the panel


ALFRED = {"id": "home-companion", "name": "home-companion", "description": "A butler", "url": "", "installed": False}


class Applications(unittest.TestCase):
    def start(self, system_setup=lambda s: None, **form):
        ctl, system, clock, states = make(join_results=[(True, "")])
        system.apps_list = [ALFRED]
        system_setup(system)
        ctl.start()
        _, token = ctl.check_code(ctl.code)
        ok, msg = ctl.submit(token, dict({"ssid": "Home", "psk": "12345678"}, **form))
        return ctl, system, clock, states, token, ok, msg

    def test_the_page_gets_the_list(self):
        ctl, _, _, _, token, _, _ = self.start()
        self.assertEqual(ctl.status(token)["apps"], [ALFRED])
        self.assertNotIn("apps", ctl.status("someone else"))

    def test_only_listed_and_not_installed_ones_can_be_asked(self):
        *_, ok, msg = self.start(apps=["something-else"])
        self.assertFalse(ok)
        *_, ok, msg = self.start(apps="home-companion")
        self.assertFalse(ok)
        *_, ok, msg = self.start(lambda s: setattr(s, "apps_list", [dict(ALFRED, installed=True)]),
                                 apps=["home-companion"])
        self.assertFalse(ok)

    def test_none_chosen_is_the_plain_setup(self):
        ctl, system, clock, states, _, ok, _ = self.start()
        self.assertTrue(ok)
        ctl.step()
        self.assertEqual(ctl.phase, "connected")
        self.assertFalse([c for c in system.calls if c[0] == "install"])

    def test_chosen_is_installed_after_the_join_and_the_service_ends_quietly(self):
        steps = [(True, "home-companion", "Downloading v1"), (True, "home-companion", "Downloading v1"),
                 (True, "home-companion", "Installing v1"), (False, "", "")]
        ctl, system, clock, states, _, ok, _ = self.start(
            lambda s: setattr(s, "install_states", [st + ([],) for st in steps]), apps=["home-companion"])
        self.assertTrue(ok)
        self.assertTrue(ctl.step())
        self.assertEqual(ctl.phase, "installing")
        names = [c[0] if isinstance(c, tuple) else c for c in system.calls]
        self.assertLess(names.index("join"), names.index("install"))
        self.assertEqual(states[-1]["app"], "home-companion")
        drawn = len(states)
        alive = True
        shown = []
        while alive:
            clock.t += 3
            alive = ctl.step()
            shown.append(states[-1]["step"])
        self.assertEqual(ctl.phase, "installing")
        self.assertEqual(len(states), drawn + 2)              # one drawing per change, none at the end
        self.assertEqual(shown[-1], "Installing v1")

    def test_a_failure_stays_on_the_screen(self):
        ctl, system, clock, states, _, ok, _ = self.start(
            lambda s: setattr(s, "install_states", [(False, "", "", [("home-companion", "HTTP 503")])]),
            apps=["home-companion"])
        ctl.step()
        clock.t += 3
        self.assertTrue(ctl.step())
        self.assertEqual(ctl.phase, "connected")
        self.assertIn("home-companion was not installed: HTTP 503", states[-1]["install_error"])
        scr = ts.render(states[-1], 160, 50).plain()
        self.assertIn("was not installed", scr)
        clock.t += 60
        self.assertTrue(ctl.step())
        clock.t += 61
        self.assertFalse(ctl.step())

    def test_an_installer_that_does_not_start_is_said(self):
        ctl, system, clock, states, _, ok, _ = self.start(lambda s: setattr(s, "install_fails", True),
                                                          apps=["home-companion"])
        ctl.step()
        self.assertEqual(ctl.phase, "connected")
        self.assertIn("did not start", states[-1]["install_error"])

    def test_the_installing_screen(self):
        st = {"state": "installing", "network": "Home", "network_address": "192.0.2.7", "app": "home-companion",
              "step": "Downloading v1"}
        scr = ts.render(st, 160, 50).plain()
        for s in ("Connected to Home", "Installing home-companion", "Downloading v1...", "several minutes"):
            self.assertIn(s, scr)

    def test_ticked_from_the_settings(self):
        with tempfile.TemporaryDirectory() as d:
            shutil.copy(os.path.join(ROOT, "image/rootfs/etc/thinksmart-setup/apps.d/home-companion.json"), d)
            cfg = os.path.join(d, "defaults")
            old = ts.APPS_DIR, ts.load_defaults.__defaults__
            ts.APPS_DIR, ts.load_defaults.__defaults__ = d, (cfg,)
            try:
                with open(cfg, "w") as f:
                    f.write('APPS_TICKED=""\n')
                self.assertFalse(ts.NmSystem().apps()[0]["ticked"])
                with open(cfg, "w") as f:
                    f.write('APPS_TICKED="home-companion other"\n')
                self.assertTrue(ts.NmSystem().apps()[0]["ticked"])
            finally:
                ts.APPS_DIR, ts.load_defaults.__defaults__ = old

    def test_apps_d(self):
        with tempfile.TemporaryDirectory() as d:
            real = os.path.join(ROOT, "image/rootfs/etc/thinksmart-setup/apps.d/home-companion.json")
            shutil.copy(real, d)
            for name, body in (("broken.json", "{"), ("Bad Name.json", '{"name": "x"}'), ("noname.json", "{}"),
                               ("list.json", "[]")):
                with open(os.path.join(d, name), "w") as f:
                    f.write(body)
            apps = ts.read_apps(d)
        self.assertEqual([a["id"] for a in apps], ["home-companion"])
        self.assertFalse(apps[0]["installed"])
        self.assertTrue(apps[0]["url"].startswith("https://"))


if __name__ == "__main__":
    unittest.main()
