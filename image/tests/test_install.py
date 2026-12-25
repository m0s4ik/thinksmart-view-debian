# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Andrea Mattera
"""image/tools/install.py against a file that stands for the eMMC (fake-edl.py)."""
import contextlib
import importlib.util
import io
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("install", os.path.join(HERE, "..", "tools", "install.py"))
inst = importlib.util.module_from_spec(spec)
spec.loader.exec_module(inst)
S = inst.SECTOR
inst.usb_seen = lambda: None          # the stand-in for edl is not on USB: the installer just tries to read


def stock_table():
    """Lenovo's table as far as the installer looks: system short, the old persist after it."""
    t = bytearray(inst.blob(inst.GPT_MAIN, inst.GPT_MAIN_SHA))
    e = 2 * S + 23 * 128                                             # entry 24, system
    struct.pack_into("<Q", t, e + 40, inst.SYSTEM_START + inst.STOCK_SYSTEM_SECTORS - 1)
    e = 2 * S + 26 * 128                                             # entry 27, persist
    struct.pack_into("<QQ", t, e + 32, 5238784, 5238784 + 65536 - 1)
    return bytes(t)


class Tables(unittest.TestCase):
    def test_our_table(self):
        main = inst.blob(inst.GPT_MAIN, inst.GPT_MAIN_SHA)
        tail = inst.blob(inst.GPT_BACKUP, inst.GPT_BACKUP_SHA)
        total, parts = inst.parse_gpt(main)
        self.assertEqual(total, inst.TOTAL)
        self.assertEqual(parts[24], ("system", inst.SYSTEM_START, inst.SYSTEM_SECTORS))
        self.assertEqual(parts[27], ("persist", 15204319, 65536))
        self.assertEqual(parts[21], ("boot", 790528, 65536))
        self.assertEqual(tail[-S:][:8], b"EFI PART")                # entries, then the header in the last sector
        self.assertEqual(len(tail) // S, 14)
        self.assertEqual(inst.classify(main)[0], "installed")

    def test_stock_and_strangers(self):
        self.assertEqual(inst.classify(stock_table())[0], "stock")
        t = bytearray(stock_table())
        struct.pack_into("<Q", t, 2 * S + 20 * 128 + 32, 800000)     # boot somewhere else
        with self.assertRaises(inst.Stop):
            inst.classify(bytes(t))
        t = bytearray(stock_table())
        struct.pack_into("<Q", t, S + 32, 30000000)                  # a larger eMMC
        with self.assertRaises(inst.Stop):
            inst.classify(bytes(t))
        with self.assertRaises(inst.Stop):
            inst.classify(bytes(34 * S))


class Flow(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        d = self.tmp.name
        self.emmc = os.path.join(d, "emmc")
        with open(self.emmc, "wb") as f:                             # sparse: only the tables are there
            f.truncate(inst.TOTAL * S)
            f.write(stock_table())
            f.seek(5238784 * S)
            f.write(b"old persist")
        self.image = os.path.join(d, "system.img")
        with open(self.image, "wb") as f:
            f.write(b"\x11" * 510 + b"\x55\xaa" + b"root" * 1000)
        self.lk2nd = os.path.join(d, "lk2nd.img")
        with open(self.lk2nd, "wb") as f:
            f.write(b"ANDROID!" + b"\x22" * 5000)
        self.splash = os.path.join(d, "x.splash")
        with open(self.splash, "wb") as f:
            f.write(b"SPLASH!!" + b"\x33" * 1016)
        self.backup = os.path.join(d, "backup")
        os.environ["FAKE_EMMC"] = self.emmc
        os.environ.pop("FAKE_FAIL", None)
        self.edl = f"{sys.executable} {os.path.join(HERE, 'fake-edl.py')}"

    def at(self, sector, n):
        with open(self.emmc, "rb") as f:
            f.seek(sector * S)
            return f.read(n)

    def run_install(self, *extra, answers=()):
        answers = iter(answers)
        return inst.main(["--image", self.image, "--lk2nd", self.lk2nd, "--splash", self.splash,
                          "--backup-dir", self.backup, "--edl", self.edl, *extra], ask=lambda _: next(answers))

    def test_dry_run_writes_nothing(self):
        before = self.at(0, 34 * S)
        self.assertEqual(self.run_install("--dry-run"), 0)
        self.assertEqual(self.at(0, 34 * S), before)
        self.assertEqual(self.at(790528, 8), bytes(8))
        self.assertNotIn(" ws ", " " + open(self.emmc + ".log").read().replace("\n", " "))

    def test_an_enter_by_mistake_asks_again(self):
        self.assertEqual(self.run_install("--skip-backup", answers=["", "yess", "no"]), 1)
        self.assertEqual(self.at(790528, 8), bytes(8))
        self.assertEqual(self.run_install("--skip-backup", answers=["", "YES"]), 0)
        self.assertEqual(self.at(790528, 8), b"ANDROID!")

    def test_no_means_no(self):
        self.assertEqual(self.run_install("--skip-backup", answers=["no"]), 1)
        self.assertEqual(self.at(790528, 8), bytes(8))

    def test_stock_to_installed(self):
        # the first two looks at the device fail: the script goes on looking by itself, and says what edl says
        os.environ["FAKE_FAIL"] = "2"
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(self.run_install("--skip-backup", answers=["yes"]), 0)
        self.assertIn("edl ended with: DeviceClass - USBError(5, 'Input/Output Error')", out.getvalue())
        main = inst.blob(inst.GPT_MAIN, inst.GPT_MAIN_SHA)
        tail = inst.blob(inst.GPT_BACKUP, inst.GPT_BACKUP_SHA)
        self.assertEqual(self.at(0, len(main)), main)
        self.assertEqual(self.at(inst.TOTAL - 14, len(tail)), tail)
        self.assertEqual(self.at(790528, 8), b"ANDROID!")
        self.assertEqual(self.at(inst.SYSTEM_START, 512)[510:], b"\x55\xaa")
        self.assertEqual(self.at(655360 + 8, 8), b"SPLASH!!")
        self.assertEqual(self.at(655360, 8), bytes(8))               # the table in front of the picture is left alone
        self.assertEqual(open(self.emmc + ".log").read().split("\n")[-2], "reset")
        # a second run finds our table and leaves it
        os.environ.pop("FAKE_FAIL")
        open(self.emmc + ".log", "w").close()
        self.assertEqual(self.run_install("--skip-backup", "--yes"), 0)
        self.assertNotIn("ws 0 ", open(self.emmc + ".log").read())

    def test_packed_image(self):
        import gzip
        with open(self.image, "ab") as f:
            f.write(bytes(3 << 20) + b"end")
        with open(self.image, "rb") as f, gzip.open(self.image + ".gz", "wb") as g:
            g.write(f.read())
        os.makedirs(self.backup)
        out = inst.unpacked(self.image + ".gz", self.backup)
        with open(out, "rb") as a, open(self.image, "rb") as b:
            self.assertEqual(a.read(), b.read())

    def test_wrong_files_are_refused_before_writing(self):
        with open(self.lk2nd, "wb") as f:
            f.write(b"not a boot image")
        self.assertEqual(self.run_install("--skip-backup", "--yes"), 1)
        self.assertEqual(self.at(790528, 8), bytes(8))

    def test_backup_in_parts_resumes_and_restores(self):
        os.makedirs(self.backup)
        small = os.path.join(self.tmp.name, "small")
        with open(small, "wb") as f:
            f.write(os.urandom(10 * S + 100)[:10 * S])
        os.environ["FAKE_EMMC"] = small
        edl = inst.Edl(self.edl.split(), ask=lambda _: "")
        with open(os.path.join(self.backup, "part-00000000.bin"), "wb") as f:      # a part from an earlier run
            f.write(open(small, "rb").read(4 * S))
        out = inst.backup(edl, self.backup, total=10, part=4)
        self.assertEqual(open(out, "rb").read(), open(small, "rb").read())
        self.assertEqual(open(small + ".log").read().split("\n")[:2], ["rs 4 4 " + self.backup + "/part-00000004.bin.part",
                                                                     "rs 8 2 " + self.backup + "/part-00000008.bin.part"])
        self.assertEqual(open(out + ".sha256").read().split()[0], inst.sha256(small))
        self.assertEqual([f for f in os.listdir(self.backup) if f.startswith("part-")], [])


class Guided(unittest.TestCase):
    """What keeps someone from staring at a screen that says nothing."""

    def test_edl_missing_is_explained_and_offered(self):
        asked = []
        with self.assertRaises(inst.Stop):
            inst.get_edl("/nowhere/edl", asked.append)               # --edl that does not exist: said, not installed
        self.assertEqual(asked, [])
        old, inst.find_edl = inst.find_edl, lambda given: None
        try:
            with self.assertRaises(inst.Stop) as e:
                inst.get_edl(None, lambda q: asked.append(q) or "n")
        finally:
            inst.find_edl = old
        self.assertIn("Install it now", asked[0])
        self.assertIn("run this script again", str(e.exception))

    def test_the_edl_that_is_installed(self):
        """The commit that was used on a device, the same in the guides; and a Python that it can be installed with."""
        self.assertRegex(inst.EDL_SOURCE, "@[0-9a-f]{40}$")
        for guide in ("flashing.md", "install.md"):
            with open(os.path.join(HERE, "..", "..", "docs", guide), encoding="utf-8") as f:
                self.assertIn(f"pip install {inst.EDL_SOURCE}", f.read())
        with mock.patch.object(sys, "version_info", (3, 9, 6)), contextlib.redirect_stderr(io.StringIO()) as err, \
                self.assertRaises(SystemExit):
            inst.main([])
        self.assertIn("Python 3.10 or newer is needed", err.getvalue())

    def test_an_edl_that_does_not_start_is_said_in_its_own_words(self):
        """And at once: later it would look like a device that does not answer. The one of this script is used then."""
        with tempfile.TemporaryDirectory() as d, contextlib.redirect_stdout(io.StringIO()) as out:
            def program(name, text):
                os.makedirs(os.path.join(d, os.path.dirname(name)), exist_ok=True)
                with open(os.path.join(d, name), "w") as f:
                    f.write("#!/bin/sh\n" + text)
                os.chmod(os.path.join(d, name), 0o755)
                return os.path.join(d, name)

            broken = program("path/edl", "echo Traceback; echo \"NameError: name 'ModuleType' is not defined\"; exit 1")
            cwd = os.getcwd()
            os.chdir(d)
            try:
                with mock.patch.dict(os.environ, PATH=os.path.dirname(broken) + ":/bin:/usr/bin"):
                    self.assertIsNone(inst.find_edl(None))
                    self.assertIn("NameError: name 'ModuleType' is not defined", out.getvalue())
                    with self.assertRaises(inst.Stop):
                        inst.get_edl(broken, lambda q: self.fail("asked"))
                    program("edl-venv/bin/edl", "[ \"$1\" = --help ]\n")
                    self.assertEqual(inst.get_edl(None, lambda q: self.fail("asked")), ["edl-venv/bin/edl"])
            finally:
                os.chdir(cwd)

    def test_waits_for_the_device_without_asking(self):
        with tempfile.TemporaryDirectory() as d:
            emmc = os.path.join(d, "emmc")
            with open(emmc, "wb") as f:
                f.write(stock_table())
            os.environ["FAKE_EMMC"] = emmc
            os.environ.pop("FAKE_FAIL", None)
            looks = iter([False, False, False, True])
            old, inst.usb_seen = inst.usb_seen, lambda: next(looks)
            waits = []
            try:
                edl = inst.Edl([sys.executable, os.path.join(HERE, "fake-edl.py")], ask=lambda _: self.fail("asked"))
                edl.find_device(os.path.join(d, "gpt.bin"), wait=waits.append)
            finally:
                inst.usb_seen = old
            self.assertEqual(len(waits), 3)                          # not on USB three times: no edl started
            with open(emmc + ".log") as f:
                self.assertEqual(len(f.read().splitlines()), 1)
            self.assertEqual(os.path.getsize(os.path.join(d, "gpt.bin")), 34 * S)

    def test_an_edl_that_only_waits_is_given_up(self):
        """Without a device edl prints a dot a second and never ends: that is not a sign of life."""
        code = "import time\nwhile True:\n    print('.', end='', flush=True)\n    time.sleep(0.1)"
        start = time.monotonic()
        self.assertFalse(inst.Edl([sys.executable, "-c", code]).run("ws", quiet=1, timeout=20))
        self.assertLess(time.monotonic() - start, 10)

    def test_a_talkative_edl_does_not_hang(self):
        code = "import sys\nfor i in range(101):\n    sys.stdout.write('x' * 4000 + 'Progress: |###| %d.0%% Write\\r' % i)\n"
        edl = inst.Edl([sys.executable, "-c", code])
        self.assertTrue(edl.run("ws"))
        self.assertIn("100.0%", edl.last)
        edl = inst.Edl([sys.executable, "-c", "import sys; print('USBError\\nSerial: 0x12'); sys.exit(1)"])
        self.assertFalse(edl.run("ws"))
        self.assertEqual(edl.error, "USBError")                      # what the person is told: never a serial number

    def test_the_demo_needs_nothing_and_leaves_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            cwd, old = os.getcwd(), inst.time.sleep
            os.chdir(d)
            inst.time.sleep = lambda s: None           # the bars and the wait for the "device" without their seconds
            clock = iter(range(0, 10 ** 6, 3))
            real, inst.time.monotonic = inst.time.monotonic, lambda: next(clock)
            try:
                self.assertEqual(inst.main(["--demo", "--app", "home-companion", "--edl", "/nowhere/edl"],
                                           ask=lambda q: "yes"), 0)
                self.assertEqual(os.listdir(d), [])
                self.assertEqual(inst.main(["--demo"], ask=lambda q: "no"), 1)
                asked = []
                self.assertEqual(inst.main(["--demo"], ask=lambda q: asked.append(q) or "q"), 1)
                self.assertEqual(len(asked), 1)                  # q at the first pause: stopped, nothing more asked
                self.assertIn("Enter", asked[0])
            finally:
                inst.time.sleep, inst.time.monotonic = old, real
                os.chdir(cwd)

    def test_no_room_is_said_before_anything_else(self):
        old = inst.shutil.disk_usage
        inst.shutil.disk_usage = lambda p: type("U", (), {"free": 5 << 30})()
        try:
            with tempfile.TemporaryDirectory() as d:
                self.assertEqual(inst.main(["--backup-dir", d, "--edl", sys.executable], ask=lambda _: self.fail("asked")), 1)
        finally:
            inst.shutil.disk_usage = old


class FromARelease(Flow):
    """Without --image the files come from a release, each checked against its SHA256SUMS."""

    def setUp(self):
        super().setUp()
        import gzip
        import hashlib
        d = self.tmp.name
        packed = os.path.join(d, "thinksmart-debian-generic-20260101.img.gz")
        with open(self.image, "rb") as f, gzip.open(packed, "wb") as g:
            g.write(f.read())
        self.files = {os.path.basename(packed): packed, "lk2nd-23.1-quiet-cd-18781y.img": self.lk2nd,
                      "debian.splash": self.splash}
        sums = os.path.join(d, "SHA256SUMS")
        with open(sums, "w") as f:
            for name, path in self.files.items():
                with open(path, "rb") as src:
                    f.write(f"{hashlib.sha256(src.read()).hexdigest()}  {name}\n")
        self.files["SHA256SUMS"] = sums
        self.asked, self.fetched = [], []
        self.release = {"tag_name": "v9.9", "assets": [{"name": n, "browser_download_url": "https://x.invalid/" + n}
                                                       for n in self.files]}

        def json(url):
            self.asked.append(url)
            return self.release

        def download(url, path):
            name = url.rsplit("/", 1)[1]
            self.fetched.append(name)
            with open(self.files[name], "rb") as src, open(path, "wb") as dst:
                dst.write(src.read())

        self.old = inst.http_json, inst.http_download
        inst.http_json, inst.http_download = json, download
        self.addCleanup(lambda: (setattr(inst, "http_json", self.old[0]), setattr(inst, "http_download", self.old[1])))

    def go(self, *extra, answers=("yes",)):
        answers = iter(answers)
        return inst.main(["--backup-dir", self.backup, "--edl", self.edl, "--skip-backup", *extra],
                         ask=lambda _: next(answers))

    def test_latest_release_downloaded_checked_and_written(self):
        self.assertEqual(self.go(), 0)
        self.assertTrue(self.asked[0].endswith("/releases/latest"))
        self.assertEqual(self.at(790528, 8), b"ANDROID!")
        self.assertEqual(self.at(inst.SYSTEM_START, 4), b"\x11" * 4)
        self.assertEqual(self.at(inst.by_name(inst.parse_gpt(self.at(0, 34 * S))[1], "splash")[1] + inst.SPLASH_OFFSET, 8),
                         b"SPLASH!!")
        self.fetched.clear()
        self.assertEqual(self.go("--release", "v9.9"), 0)             # a second run downloads only the sums
        self.assertTrue(self.asked[-1].endswith("/releases/tags/v9.9"))
        self.assertEqual(self.fetched, ["SHA256SUMS"])

    def test_no_splash_and_own_files(self):
        self.assertEqual(self.go("--no-splash"), 0)
        self.assertNotIn("debian.splash", self.fetched)
        self.fetched.clear()
        self.assertEqual(self.go("--image", self.image, "--lk2nd", self.lk2nd), 0)
        self.assertEqual(self.fetched, [])                           # nothing asked of GitHub with one's own files

    def test_a_wrong_checksum_writes_nothing(self):
        with open(self.files["lk2nd-23.1-quiet-cd-18781y.img"], "ab") as f:
            f.write(b"tampered")
        self.assertEqual(self.go(), 1)
        self.assertEqual(self.at(790528, 8), bytes(8))
        self.assertFalse(os.path.exists(os.path.join(self.backup, "lk2nd-23.1-quiet-cd-18781y.img")))

    def test_releases_that_cannot_be_used(self):
        keep = self.release["assets"]
        self.release["assets"] = [a for a in keep if not a["name"].endswith(".img.gz")]
        self.assertEqual(self.go(), 1)                               # no image (a release before v0.6)
        self.release["assets"] = [a for a in keep if a["name"] != "SHA256SUMS"]
        self.assertEqual(self.go(), 1)                               # nothing to check against
        self.release["assets"] = keep + [{"name": "lk2nd-other.img", "browser_download_url": "https://x.invalid/l"}]
        self.assertEqual(self.go(), 1)                               # two lk2nd: which one?
        self.assertEqual(self.at(790528, 8), bytes(8))


class Ticked(unittest.TestCase):
    """--app: the list of ticked applications inside the image file."""

    def image(self, folder, copies=1, body=b""):
        room = inst.TICKED_SIZE - len(inst.TICKED_MAGIC)
        path = os.path.join(folder, "image.img")
        with open(path, "wb") as f:
            f.write(b"\0" * 4096)
            for n in range(copies):
                f.seek((1 << 24) * (n + 1) - 7 + n * 5000)          # one of them across a read boundary
                f.write(inst.TICKED_MAGIC + body + b"\n" * (room - len(body)))
            f.write(b"\0" * 4096)
        return path

    def listed(self, path):
        with open(path, "rb") as f:
            data = f.read()
        out, i = [], data.find(inst.TICKED_MAGIC)
        while i >= 0:
            out.append(data[i + len(inst.TICKED_MAGIC):i + inst.TICKED_SIZE].split())
            i = data.find(inst.TICKED_MAGIC, i + 1)
        return out

    def test_tick_untick_and_size(self):
        with tempfile.TemporaryDirectory() as d:
            path = self.image(d, copies=2)
            size = os.path.getsize(path)
            self.assertEqual(inst.tick_apps(path, ["home-companion", "other.app"]), 2)
            self.assertEqual(self.listed(path), [[b"home-companion", b"other.app"]] * 2)
            self.assertEqual(inst.tick_apps(path, []), 2)             # a later run without --app unticks
            self.assertEqual(self.listed(path), [[], []])
            self.assertEqual(os.path.getsize(path), size)

    def test_refusals(self):
        with tempfile.TemporaryDirectory() as d:
            path = self.image(d)
            for bad in ("Home", "a b", "../x", ""):
                with self.assertRaises(inst.Stop):
                    inst.tick_apps(path, [bad])
            with self.assertRaises(inst.Stop):
                inst.tick_apps(path, ["a" * 60] * 5)                  # no room
            old = os.path.join(d, "old.img")
            with open(old, "wb") as f:
                f.write(b"\0" * 8192)
            with self.assertRaises(inst.Stop):
                inst.tick_apps(old, ["home-companion"])               # an image without the list
            self.assertEqual(inst.tick_apps(old, []), 0)              # nothing to untick is fine

    def test_text_that_only_looks_like_the_list_is_left_alone(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "image.img")
            with open(path, "wb") as f:
                f.write(inst.TICKED_MAGIC + b"some words of a document\n" + b"x" * 300)
            with open(path, "rb") as f:
                before = f.read()
            with self.assertRaises(inst.Stop):
                inst.tick_apps(path, ["home-companion"])
            with open(path, "rb") as f:
                self.assertEqual(f.read(), before)

    def test_the_file_in_the_image(self):
        with open(os.path.join(HERE, "..", "rootfs", "etc", "thinksmart-setup", "ticked"), "rb") as f:
            data = f.read()
        self.assertEqual(len(data), inst.TICKED_SIZE)
        self.assertEqual(data, inst.TICKED_MAGIC + b"\n" * (inst.TICKED_SIZE - len(inst.TICKED_MAGIC)))


@unittest.skipUnless(shutil.which("curl"), "needs curl")
class InstallSh(unittest.TestCase):
    TOOLS = os.path.abspath(os.path.join(HERE, "..", "tools"))

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name

    def program(self, name, text):
        os.makedirs(os.path.join(self.tmp, "bin"), exist_ok=True)
        with open(os.path.join(self.tmp, "bin", name), "w") as f:
            f.write("#!/bin/sh\n" + text)
        os.chmod(os.path.join(self.tmp, "bin", name), 0o755)

    def go(self, *args, script=os.path.join(TOOLS, "install.py"), **env):
        env = {**os.environ, "TMPDIR": self.tmp, "PYTHONDONTWRITEBYTECODE": "1",
               "THINKSMART_INSTALL_URL": "file://" + script, **env}
        return subprocess.run(["/bin/sh", os.path.join(self.TOOLS, "install.sh"), *args], env=env, text=True,
                              capture_output=True)

    def test_it_runs_in_a_folder_of_its_own(self):
        """In /tmp anybody can leave a gzip.py, and Python takes what is next to a script for its own."""
        with open(os.path.join(self.tmp, "gzip.py"), "w") as f:
            f.write("raise SystemExit('planted')\n")
        r = self.go("--help")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("--backup-dir", r.stdout)
        self.assertEqual(os.listdir(self.tmp), ["gzip.py"])          # and nothing is left behind

    def test_the_python_that_edl_can_be_installed_with(self):
        old = "import sys; sys.version_info = (3, 9, 6); exec(sys.argv[1])"
        for name in ("python3", "python", *(f"python3.{n}" for n in range(10, 16))):
            self.program(name, f'exec {sys.executable} -c "{old}" "$2"\n')              # as python3 is on a Mac
        path = os.path.join(self.tmp, "bin") + os.pathsep + os.environ["PATH"]
        r = self.go("--help", PATH=path)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("Python 3.10 or newer is needed", r.stdout)
        self.program("python3.12", f'exec {sys.executable} "$@"\n')
        r = self.go("--help", PATH=path)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
