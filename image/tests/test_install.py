# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Andrea Mattera
"""image/tools/install.py against a file that stands for the eMMC (fake-edl.py)."""
import importlib.util
import os
import struct
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("install", os.path.join(HERE, "..", "tools", "install.py"))
inst = importlib.util.module_from_spec(spec)
spec.loader.exec_module(inst)
S = inst.SECTOR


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

    def test_no_means_no(self):
        self.assertEqual(self.run_install("--skip-backup", answers=["no"]), 1)
        self.assertEqual(self.at(790528, 8), bytes(8))

    def test_stock_to_installed(self):
        os.environ["FAKE_FAIL"] = "1"                                # the first read fails: asked once, then goes on
        self.assertEqual(self.run_install("--skip-backup", answers=["", "yes"]), 0)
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


if __name__ == "__main__":
    unittest.main()
