#!/usr/bin/env python3
"""Tests for zip-skills.sh and zip-skills.ps1: each dist/<skill>.zip must be one claude.ai can take
(the skill folder as the ZIP root, SKILL.md inside it) and must leave out caches and the
personal baseline.md that mouse-dpi writes.

Usage: python3 -m unittest test_zip_skills
"""
import os, shutil, subprocess, tempfile, unittest, zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
WINDOWS = os.name == "nt"
JUNK = ("scripts/__pycache__/x.cpython-312.pyc", "stray.pyc", ".pytest_cache/v/cache", ".DS_Store",
        "Thumbs.db", "baseline.md")


class Scenarios:
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="zip-test-")
        self.addCleanup(shutil.rmtree, self.tmp)
        shutil.copytree(os.path.join(HERE, "skills"), os.path.join(self.tmp, "skills"),
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "baseline.md"))
        for f in ("zip-skills.sh", "zip-skills.ps1"):
            shutil.copy(os.path.join(HERE, f), self.tmp)
        for rel in JUNK:
            p = os.path.join(self.tmp, "skills", "mouse-dpi", *rel.split("/"))
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "w"):
                pass

    def test_every_skill_zips_with_its_folder_as_root(self):
        r = self.run_zip()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        skills = sorted(os.listdir(os.path.join(self.tmp, "skills")))
        dist = os.path.join(self.tmp, "dist")
        self.assertEqual(sorted(os.listdir(dist)), [s + ".zip" for s in skills])
        for name in skills:
            with self.subTest(skill=name), zipfile.ZipFile(os.path.join(dist, name + ".zip")) as z:
                entries = [e for e in z.namelist() if not e.endswith("/")]
                self.assertIn(name + "/SKILL.md", entries)
                self.assertTrue(all(e.startswith(name + "/") for e in entries), entries)
                self.assertFalse([e for e in entries if "\\" in e])
                src = os.path.join(self.tmp, "skills", name)
                shipped = sorted(os.path.relpath(os.path.join(d, f), src).replace(os.sep, "/")
                                 for d, _, fs in os.walk(src) for f in fs)
                if name == "mouse-dpi":
                    shipped = [f for f in shipped if f not in JUNK]
                    self.assertIn(name + "/baseline.template.md", entries)
                self.assertEqual(sorted(e[len(name) + 1:] for e in entries), shipped)
                with z.open(name + "/SKILL.md") as fh, open(os.path.join(src, "SKILL.md"), "rb") as orig:
                    self.assertEqual(fh.read(), orig.read())

    def test_rerun_replaces_old_zip(self):
        self.assertEqual(self.run_zip().returncode, 0)
        os.remove(os.path.join(self.tmp, "skills", "mouse-dpi", "games.md"))
        self.assertEqual(self.run_zip().returncode, 0)
        with zipfile.ZipFile(os.path.join(self.tmp, "dist", "mouse-dpi.zip")) as z:
            self.assertNotIn("mouse-dpi/games.md", z.namelist())


    def test_zip_that_cannot_be_written_is_not_announced(self):
        with open(os.path.join(self.tmp, "dist"), "w"):  # a file where the folder should be
            pass
        r = self.run_zip()
        self.assertNotEqual(r.returncode, 0)
        self.assertNotIn("built", r.stdout)


@unittest.skipIf(WINDOWS or not shutil.which("bash") or not shutil.which("zip"), "needs bash and zip")
class BashZipTest(Scenarios, unittest.TestCase):
    def test_link_does_not_bring_in_what_it_leads_to(self):
        os.makedirs(os.path.join(self.tmp, "private"))
        with open(os.path.join(self.tmp, "private", "notes.txt"), "w") as fh:
            fh.write("private text")
        skill = os.path.join(self.tmp, "skills", "mouse-dpi")
        os.symlink(os.path.join(self.tmp, "private", "notes.txt"), os.path.join(skill, "notes.txt"))
        os.symlink(os.path.join(self.tmp, "private"), os.path.join(skill, "more"))
        self.assertEqual(self.run_zip().returncode, 0)
        with zipfile.ZipFile(os.path.join(self.tmp, "dist", "mouse-dpi.zip")) as z:
            self.assertIn("mouse-dpi/games.md", z.namelist())
            self.assertFalse([e for e in z.namelist() if b"private text" in z.read(e)])

    def test_unreadable_file_leaves_no_zip_without_it(self):
        secret = os.path.join(self.tmp, "skills", "mouse-dpi", "games.md")
        os.chmod(secret, 0)
        if os.access(secret, os.R_OK):  # root reads anything: a zip that fails the same way stands in
            real, stub = shutil.which("zip"), os.path.join(self.tmp, "bin", "zip")
            os.makedirs(os.path.dirname(stub))
            with open(stub, "w") as fh:
                fh.write('#!/bin/sh\n%s "$@" || exit $?\n[ "$3" != mouse-dpi ] || exit 18\n' % real)
            os.chmod(stub, 0o755)
        r = self.run_zip()
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("could not build dist/mouse-dpi.zip", r.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "dist", "mouse-dpi.zip")))
        self.assertTrue(os.path.exists(os.path.join(self.tmp, "dist", "bash-on-windows.zip")))

    def run_zip(self):
        path = os.path.join(self.tmp, "bin") + os.pathsep + os.environ["PATH"]
        return subprocess.run([os.path.join(self.tmp, "zip-skills.sh")], capture_output=True, text=True, env=dict(os.environ, PATH=path))


class PowerShellZipTest(Scenarios):
    @unittest.skipUnless(WINDOWS, "needs a file that another program holds open")
    def test_file_in_use_leaves_no_zip_without_it(self):
        import ctypes
        path = os.path.join(self.tmp, "skills", "mouse-dpi", "games.md")
        create = ctypes.windll.kernel32.CreateFileW
        create.restype = ctypes.c_void_p
        handle = create(path, 0x80000000, 0, None, 3, 0, None)  # GENERIC_READ, shared with nobody, OPEN_EXISTING
        try:
            r = self.run_zip()
        finally:
            ctypes.windll.kernel32.CloseHandle(ctypes.c_void_p(handle))
        self.assertNotEqual(r.returncode, 0)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "dist", "mouse-dpi.zip")))

    def test_folder_with_brackets_in_its_name(self):
        self.tmp = os.path.join(self.tmp, "pack [1]")
        os.makedirs(os.path.join(self.tmp, "skills", "alpha"))
        with open(os.path.join(self.tmp, "skills", "alpha", "SKILL.md"), "w"):
            pass
        shutil.copy(os.path.join(HERE, "zip-skills.ps1"), self.tmp)
        r = self.run_zip()
        self.assertIn("alpha.zip", r.stdout, r.stderr)
        with zipfile.ZipFile(os.path.join(self.tmp, "dist", "alpha.zip")) as z:
            self.assertEqual(z.namelist(), ["alpha/SKILL.md"])

    def run_zip(self):
        return subprocess.run([self.exe, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                               os.path.join(self.tmp, "zip-skills.ps1")], capture_output=True, text=True)


@unittest.skipUnless(shutil.which("pwsh"), "needs PowerShell 7 (pwsh)")
class PowerShell7ZipTest(PowerShellZipTest, unittest.TestCase):
    exe = "pwsh"


@unittest.skipUnless(shutil.which("powershell"), "needs Windows PowerShell")
class WindowsPowerShellZipTest(PowerShellZipTest, unittest.TestCase):
    exe = "powershell"


if __name__ == "__main__":
    unittest.main()
