# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Andrea Mattera
"""Tests of image/rootfs/usr/local/sbin/thinksmart-app-install without a network: the apps.d files, the choice of the
release's files, the checksum, the unpacking and a whole install against a made-up release."""

import contextlib
import hashlib
import importlib.machinery
import importlib.util
import io
import json
import os
import stat
import subprocess
import sys
import tarfile
import tempfile
import threading
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SCRIPT = os.path.join(ROOT, "image/rootfs/usr/local/sbin/thinksmart-app-install")
REAL = os.path.join(ROOT, "image/rootfs/etc/thinksmart-setup/apps.d/home-companion.json")

sys.dont_write_bytecode = True
_loader = importlib.machinery.SourceFileLoader("thinksmart_app_install", SCRIPT)
_spec = importlib.util.spec_from_loader("thinksmart_app_install", _loader)
ai = importlib.util.module_from_spec(_spec)
_loader.exec_module(ai)

APP = {"name": "Example", "description": "An example", "url": "https://example.org/", "repo": "someone/example",
       "asset": "example-*-arm64.tar.gz", "sums": "SHA256SUMS", "run": ["./install.sh", "--yes"],
       "installed": "/nonexistent/example"}


def bundle(files, top="example-1.0-arm64"):
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as t:
        for name, body in files.items():
            info = tarfile.TarInfo(f"{top}/{name}" if top else name)
            info.size, info.mode = len(body), 0o755
            t.addfile(info, io.BytesIO(body))
    return out.getvalue()


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        d = self.tmp.name
        self.apps_dir = os.path.join(d, "apps.d")
        os.mkdir(self.apps_dir)
        ai.WORK, ai.LOG_DIR, ai.STATUS = os.path.join(d, "work"), d, os.path.join(d, "run/status")
        ai.INFO = os.path.join(d, "run/info.json")

    def write(self, app_id, app):
        path = os.path.join(self.apps_dir, app_id + ".json")
        with open(path, "w") as f:
            f.write(app if isinstance(app, str) else json.dumps(app))
        return path

    def patch(self, patcher):
        patcher.start()
        self.addCleanup(patcher.stop)


class AppsDir(Base):
    def test_the_one_in_the_image(self):
        app = ai.load_app(REAL)
        self.assertEqual((app["id"], app["repo"], app["run"]),
                         ("home-companion", "m0s4ik/home-companion", ["./install.sh", "--yes"]))

    def test_bad_files_are_left_out(self):
        self.write("example", APP)
        bad = {"no-run": dict(APP, run=[]), "abs-run": dict(APP, run=["/bin/sh", "-c", "x"]),
               "up-run": dict(APP, run=["./../x"]), "repo": dict(APP, repo="https://example.org/x"),
               "asset": dict(APP, asset="../x.tar.gz"), "http": dict(APP, url="http://example.org/"),
               "noname": dict(APP, name=""), "icon": dict(APP, icon="../x.png"), "broken": "{", "Upper": APP}
        for k, v in bad.items():
            self.write(k, v)
        self.assertEqual([a["id"] for a in ai.load_apps(self.apps_dir)], ["example"])
        for k in bad:
            with self.assertRaises(ai.Failed):
                ai.load_app(os.path.join(self.apps_dir, k + ".json"))

    def test_installed_is_a_file_that_is_not_empty(self):
        app = ai.load_app(self.write("example", dict(APP, installed=os.path.join(self.tmp.name, "VERSION"))))
        self.assertFalse(ai.is_installed(app))
        for text, want in ("", False), ("version=1.0\n", True):
            with open(app["installed"], "w") as f:
                f.write(text)
            self.assertIs(ai.is_installed(app), want)
        self.assertFalse(ai.is_installed(dict(app, installed="")))


class Release(Base):
    def release(self, names):
        return {"tag_name": "v1.0", "assets": [{"name": n, "browser_download_url": "https://example.org/dl/" + n}
                                               for n in names]}

    def test_pick(self):
        app = ai.load_app(self.write("example", APP))
        got = ai.pick_release(app, self.release(["example-1.0-arm64.tar.gz", "SHA256SUMS", "notes.txt"]))
        self.assertEqual(got, ("v1.0", "example-1.0-arm64.tar.gz", "https://example.org/dl/example-1.0-arm64.tar.gz",
                               "https://example.org/dl/SHA256SUMS"))
        for names in (["SHA256SUMS"], ["example-1.0-arm64.tar.gz"],
                      ["example-1.0-arm64.tar.gz", "example-1.1-arm64.tar.gz", "SHA256SUMS"]):
            with self.assertRaises(ai.Failed):
                ai.pick_release(app, self.release(names))
        with self.assertRaises(ai.Failed):
            ai.pick_release(app, {"message": "Not Found"})
        http = self.release(["example-1.0-arm64.tar.gz", "SHA256SUMS"])
        http["assets"][0]["browser_download_url"] = "http://example.org/x"
        with self.assertRaises(ai.Failed):
            ai.pick_release(app, http)

    def test_info_for_the_page_is_kept_for_an_hour(self):
        app = ai.load_app(self.write("example", APP))
        broken = dict(app, id="broken", repo="someone/broken")
        release = self.release(["example-1.0-arm64.tar.gz", "SHA256SUMS"])
        release["assets"][0]["size"] = 1234
        asked = []

        def get(url, timeout=0):
            asked.append(url)
            if "broken" in url:
                raise ai.Failed("HTTP 503")
            return json.dumps(release).encode()
        want = {"example": {"version": "v1.0", "size": 1234}}
        self.assertEqual(ai.release_info([app, broken], get, lambda: 1000), want)       # the broken one is left out
        self.assertEqual(ai.release_info([app], get, lambda: 1000 + ai.INFO_KEEP_S - 1), want)
        self.assertEqual(len(asked), 2)                                                 # answered from the file
        ai.release_info([app], get, lambda: 1000 + ai.INFO_KEEP_S)
        self.assertEqual(len(asked), 3)
        with open(ai.INFO, "w") as f:
            f.write("junk")
        self.assertEqual(ai.release_info([app], get, lambda: 1000), want)

    def test_sums(self):
        h = "a" * 64
        sums = f"{'b' * 64}  other.tar.gz\n{h.upper()} *x.tar.gz\n".encode()
        self.assertEqual(ai.expected_sha256(sums, "x.tar.gz"), h)
        with self.assertRaises(ai.Failed):
            ai.expected_sha256(sums, "y.tar.gz")

    def test_unpack_refuses_what_leaves_the_directory(self):
        d = self.tmp.name
        evil = io.BytesIO()
        with tarfile.open(fileobj=evil, mode="w:gz") as t:
            info = tarfile.TarInfo("../outside")
            info.size = 1
            t.addfile(info, io.BytesIO(b"x"))
        path = os.path.join(d, "evil.tar.gz")
        with open(path, "wb") as f:
            f.write(evil.getvalue())
        with self.assertRaises(ai.Failed):
            ai.unpack(path, os.path.join(d, "tree1"))
        self.assertFalse(os.path.exists(os.path.join(d, "outside")))
        flat = os.path.join(d, "flat.tar.gz")
        with open(flat, "wb") as f:
            f.write(bundle({"install.sh": b"#!/bin/sh\n"}, top=""))
        with self.assertRaises(ai.Failed):
            ai.unpack(flat, os.path.join(d, "tree2"))


class Install(Base):
    def world(self, script=b"#!/bin/sh\necho installed \"$@\" > \"$MARK\"\n", sums=None, fail_first=0):
        data = bundle({"install.sh": script})
        name = "example-1.0-arm64.tar.gz"
        good = f"{hashlib.sha256(data).hexdigest()}  {name}\n".encode()
        release = {"tag_name": "v1.0", "assets": [
            {"name": name, "browser_download_url": "https://example.org/dl/" + name, "size": len(data)},
            {"name": "SHA256SUMS", "browser_download_url": "https://example.org/dl/SHA256SUMS"}]}
        answers = {ai.API.format(repo="someone/example"): json.dumps(release).encode(),
                   "https://example.org/dl/" + name: data,
                   "https://example.org/dl/SHA256SUMS": good if sums is None else sums}
        left = [fail_first]

        def get(url, dest=None, limit=0, timeout=0, progress=None):
            if left[0]:
                left[0] -= 1
                raise ai.Failed(f"{url}: temporary failure in name resolution")
            if dest is None:
                return answers[url]
            with open(dest, "wb") as f:
                f.write(answers[url])
            progress(len(answers[url]) // 2)
            progress(len(answers[url]))
            return len(answers[url])
        return get

    def app(self):
        return ai.load_app(self.write("example", APP))

    def test_whole_install(self):
        mark = os.path.join(self.tmp.name, "mark")
        os.environ["MARK"] = mark
        self.addCleanup(os.environ.pop, "MARK")
        steps, waits = [], []
        version = ai.install(self.app(), lambda *a: steps.append(a), get=self.world(fail_first=2), sleep=waits.append)
        self.assertEqual(version, "v1.0")
        with open(mark) as f:
            self.assertEqual(f.read(), "installed --yes\n")
        self.assertEqual([s for s, _ in steps], ["looking for the latest release"] + ["downloading v1.0"] * 3 +
                         ["checking sha256", "installing v1.0, a few minutes"])
        percents = [p for _, p in steps]
        self.assertEqual(percents, sorted(percents))
        self.assertLess(percents[1], percents[2])                     # the download moves the bar
        self.assertEqual(waits, [5, 10])
        self.assertFalse(os.path.exists(ai.WORK + "/example"))

    def test_wrong_checksum_runs_nothing(self):
        ran = []
        with self.assertRaises(ai.Failed) as e:
            ai.install(self.app(), get=self.world(sums=f"{'0' * 64}  example-1.0-arm64.tar.gz\n".encode()),
                       run=lambda *a, **k: ran.append(a))
        self.assertIn("SHA-256", str(e.exception))
        self.assertEqual(ran, [])
        self.assertFalse(os.path.exists(ai.WORK + "/example"))

    def test_failing_installer(self):
        with self.assertRaises(ai.Failed) as e:
            ai.install(self.app(), get=self.world(script=b"#!/bin/sh\necho no luck\nexit 3\n"))
        self.assertIn("ended with 3", str(e.exception))
        with open(os.path.join(self.tmp.name, "thinksmart-app-install-example.log")) as f:
            self.assertEqual(f.read(), "no luck\n")

    def test_install_all_writes_the_status(self):
        app = self.app()
        done = []

        def do(a, status):
            status("downloading", 7)
            with open(ai.STATUS) as f:
                done.append(json.load(f))
            if a["id"] == "bad":
                raise ai.Failed("HTTP 503")
            return "v1.0"
        failures = ai.install_all(["example", "bad", "unknown"], [app, dict(app, id="bad", name="Bad")], do)
        self.assertEqual(done[0], {"done": False, "app": "Example", "step": "downloading", "percent": 7, "failures": [],
                                   "installed": []})
        self.assertEqual(failures, [("Bad", "HTTP 503"), ("unknown", "not an application of this image")])
        with open(ai.STATUS) as f:
            self.assertEqual(json.load(f), {"done": True, "app": "", "step": "", "percent": None,
                                            "installed": [["Example", "v1.0"]],
                                            "failures": [["Bad", "HTTP 503"], ["unknown", "not an application of this image"]]})

    def test_usage(self):
        r = subprocess.run([sys.executable, "-B", SCRIPT], capture_output=True, text=True)
        self.assertEqual(r.returncode, 2)
        self.assertIn("apps.d", r.stderr)


class Run(Base):
    """The program as the service and a person start it."""

    def setUp(self):
        super().setUp()
        d = self.tmp.name
        self.patch(mock.patch.multiple(ai, REQUEST=os.path.join(d, "request"), LOCK=os.path.join(d, "lock"),
                                       APPS_DIR=self.apps_dir))
        self.patch(mock.patch.object(os, "geteuid", lambda: 0))

    def ask(self, *ids):
        with open(ai.REQUEST, "w") as f:
            f.writelines(i + "\n" for i in ids)

    def test_one_at_a_time(self):
        """By hand while the setup installs: the second one stops there and leaves the first one's files alone."""
        started, end, asked = threading.Event(), threading.Event(), []

        def install_all(ids):
            asked.append(ids)
            if ids == ["first"]:
                started.set()
                end.wait(30)
            return []
        self.patch(mock.patch.object(ai, "install_all", install_all))
        first = threading.Thread(target=ai.main, args=(["", "install", "first"],))
        self.addCleanup(first.join)
        self.addCleanup(end.set)
        first.start()
        self.assertTrue(started.wait(30))
        self.ask("second")
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(ai.main(["", "run"]), 1)
        self.assertEqual(err.getvalue(), "another installation is running\n")
        self.assertEqual(asked, [["first"]])
        self.assertEqual(stat.S_IMODE(os.stat(ai.LOCK).st_mode), 0o600)       # nobody else can hold it
        end.set()
        first.join()
        self.assertEqual(ai.main(["", "run"]), 0)
        self.assertEqual(asked, [["first"], ["second"]])


if __name__ == "__main__":
    unittest.main()
