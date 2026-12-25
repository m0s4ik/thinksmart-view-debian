# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Andrea Mattera
"""The speaker driver when the I2C bus fails, without a device: tas5782m-bench.c runs the real driver on a chip made of
an array.

    python3 -m unittest discover -s image/tests

It needs a C compiler: without one these tests are skipped."""

import os
import pathlib
import re
import shutil
import subprocess
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parent
DRIVER = HERE.parent.parent / "driver/tas5782m"
CC = os.environ.get("CC") or shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")


def firmware():
    """Register and value pairs in the order of the Lenovo firmware, which is not ours to publish."""
    def page(book, number):
        return [(0x00, 0), (0x7f, book), (0x00, number)]
    pairs = [(0x00, 0), (0x7f, 0), (0x02, 0x80), (0x00, 0), (0x7f, 0), (0x22, 3), (0x00, 0), (0x7f, 0), (0x02, 0)]
    for number in range(0x1b, 0x20):
        pairs += page(0x8c, number) + [(reg, (number * 7 + reg) & 0xff) for reg in range(0x40, 0x50)]
    pairs += page(0x8c, 0x23) + [(0x14, 0), (0x15, 0), (0x16, 0), (0x17, 1)]
    pairs += page(0, 0) + [(0x07, 0), (0x08, 0x20), (0x55, 7)] + page(0, 0) + [(0x3d, 0x30), (0x3e, 0x30)]
    pairs += page(0, 1) + [(0x02, 0), (0x00, 0), (0x7f, 0), (0x03, 0), (0x2a, 0x11)]
    return bytes(b for pair in pairs for b in pair)


@unittest.skipUnless(CC, "no C compiler")
class Driver(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = pathlib.Path(folder.name)
        # the headers of the kernel are empty files: what the driver needs of them is in the bench
        for source in DRIVER.glob("*.[ch]"):
            for name in re.findall(r"#include <((?:linux|sound)/[\w/]+\.h)>", source.read_text()):
                (cls.folder / name).parent.mkdir(exist_ok=True)
                (cls.folder / name).touch()
        (cls.folder / "firmware.bin").write_bytes(firmware())
        subprocess.run([CC, "-std=gnu11", "-g", "-O1", "-Wall", "-fsanitize=address,undefined",
                        "-fno-sanitize-recover=undefined", "-I", cls.folder, "-I", DRIVER,
                        HERE / "tas5782m-bench.c", "-o", cls.folder / "bench"], check=True)

    def bench(self, name, volume_mode=0):
        done = subprocess.run([self.folder / "bench", self.folder / "firmware.bin", name, str(volume_mode)],
                              text=True, capture_output=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr[-3000:])

    def test_no_errors(self):
        self.bench("no_errors")

    def test_one_error(self):
        self.bench("one_error")
        self.bench("one_error", volume_mode=1)

    def test_lost_write(self):
        self.bench("lost_write")
        self.bench("lost_write", volume_mode=1)

    def test_bus_away_for_a_moment(self):
        self.bench("away")

    def test_write_always_refused(self):
        self.bench("refused")

    def test_never_louder_than_asked_nor_silent_for_good(self):
        self.bench("volume")

    def test_bus_stuck(self):
        self.bench("stuck")

    def test_chip_never_answers(self):
        self.bench("dead")

    def test_no_sleep_in_the_middle(self):
        self.bench("sleep")


if __name__ == "__main__":
    unittest.main()
