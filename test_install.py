#!/usr/bin/env python3
"""Regression tests for install.sh and install.ps1: a reinstall that fails must never cost the user
their baseline.md, or leave Claude Code with a second copy of a skill.

Every scenario runs against each installer that can run here: install.sh under bash, install.ps1
under PowerShell 7 (pwsh) and, on Windows, Windows PowerShell 5.1.

Usage: python3 -m unittest test_install
"""
import os, shutil, subprocess, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
WINDOWS = os.name == "nt"

# Stand-ins that fail the way a full disk or a file in use does. $FAIL says which step fails:
#   copy    copying the new mouse-dpi folder, part of the way through
#   remove  deleting the installed mouse-dpi folder, after baseline.md is already gone
#   aside   moving a leftover copy of mouse-dpi out of the way
#   keep    copying baseline.md
#   kill    the same, but the whole installer is killed when half of the file has been copied
SH_STUBS = {
    "cp": 'if [ "$FAIL" = copy ] && [ "$1" = -R ] && [ "$(basename "$2")" = mouse-dpi ]; then\n'
          '  mkdir -p "$3"; echo "cp: No space left on device" >&2; exit 1; fi\n'
          'if [ "$FAIL" = keep ] && [ "$1" = -p ]; then echo "cp: No space left on device" >&2; exit 1; fi\n'
          'if [ "$FAIL" = kill ] && [ "$1" = -p ]; then head -c 4 "$2" > "$3"; kill -9 $PPID; exit 1; fi',
    "rm": 'last="${@: -1}"\nif [ "$FAIL" = remove ] && [ "$last" = "$HOME/.claude/skills/mouse-dpi" ]; then\n'
          '  @REAL@ -f "$last/baseline.md"; echo "rm: Device or resource busy" >&2; exit 1; fi',
    "mv": 'if [ "$FAIL" = aside ] && [ "$(basename "$1")" = mouse-dpi ] && [[ "$2" == *.prev-* ]]; then\n'
          '  echo "mv: Permission denied" >&2; exit 1; fi',
}
PS_STUBS = r"""
param([string]$Script, [string]$HomeDir, [string]$Fail, [switch]$Force)
Set-Variable HOME $HomeDir -Force
$real = 'Microsoft.PowerShell.Management'
if ($Fail -in 'copy', 'keep', 'kill') {
  function Copy-Item($Path, $Destination, [switch]$Recurse, [switch]$Force) {
    if ($Fail -eq 'copy' -and $Recurse -and (Split-Path $Path -Leaf) -eq 'mouse-dpi') {
      New-Item -ItemType Directory $Destination | Out-Null
      throw 'There is not enough space on the disk.'
    }
    if ($Fail -eq 'keep' -and -not $Recurse) { throw 'There is not enough space on the disk.' }
    if ($Fail -eq 'kill' -and -not $Recurse) {
      Set-Content $Destination '1600'
      Stop-Process -Id $PID -Force
      Start-Sleep 60
    }
    & "$real\Copy-Item" @PSBoundParameters
  }
}
if ($Fail -eq 'remove') {
  function Remove-Item($Path, [switch]$Recurse, [switch]$Force, $ErrorAction) {
    if ($Path -eq (Join-Path $HOME '.claude\skills\mouse-dpi')) {
      & "$real\Remove-Item" (Join-Path $Path 'baseline.md')
      throw 'The process cannot access the file because it is being used by another process.'
    }
    if ($Path) { & "$real\Remove-Item" @PSBoundParameters }
  }
}
if ($Fail -eq 'aside') {
  function Move-Item($Path, $Destination, [switch]$Force) {
    if ((Split-Path $Path -Leaf) -eq 'mouse-dpi' -and $Destination -like '*.prev-*') { throw 'Access to the path is denied.' }
    & "$real\Move-Item" @PSBoundParameters
  }
}
& $Script -Force:$Force
exit $LASTEXITCODE
"""


class Scenarios:
    """The tests. Each subclass supplies run_installer()."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="install-test-")
        self.addCleanup(shutil.rmtree, self.tmp)
        self.home = os.path.join(self.tmp, "home")
        self.skills = os.path.join(self.home, ".claude", "skills")
        self.pack = os.path.join(self.tmp, "pack")
        os.makedirs(self.home)
        for name in ("alpha", "mouse-dpi", "zeta"):
            self.put(os.path.join(self.pack, "skills", name, "SKILL.md"), "new " + name)
        self.put(os.path.join(self.pack, "skills", "mouse-dpi", "__pycache__", "x.pyc"), "")
        for script in ("install.sh", "install.ps1"):
            shutil.copy(os.path.join(HERE, script), self.pack)

    def put(self, path, text):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as fh:
            fh.write(text)

    def read(self, *parts):
        path = os.path.join(self.skills, *parts)
        if not os.path.exists(path):
            return None
        with open(path) as fh:
            return fh.read().strip()

    def install(self, fail="", force=True, code=0):
        r = self.run_installer(fail, force)
        if fail != "kill":
            self.assertEqual(r.returncode, code, r.stdout + r.stderr)
        self.assertNoSecondCopy()
        return r.stdout + r.stderr

    def assertNoSecondCopy(self):
        """Claude Code loads skills/<any folder>/SKILL.md, hidden folders included."""
        loaded = {d for d in os.listdir(self.skills) if os.path.exists(os.path.join(self.skills, d, "SKILL.md"))}
        self.assertLessEqual(loaded, {"alpha", "mouse-dpi", "zeta"} | self.known_leftovers)

    known_leftovers = frozenset()  # what a test itself put there

    def installed_with(self, baseline):
        self.put(os.path.join(self.skills, "mouse-dpi", "SKILL.md"), "old mouse-dpi")
        self.put(os.path.join(self.skills, "mouse-dpi", "only-in-old.txt"), "x")
        if baseline:
            self.put(os.path.join(self.skills, "mouse-dpi", "baseline.md"), baseline)

    def leftover(self, folder, baseline):
        self.put(os.path.join(self.skills, folder, "SKILL.md"), "stale")
        if baseline:
            self.put(os.path.join(self.skills, folder, "baseline.md"), baseline)

    def assertInstalled(self, baseline):
        self.assertEqual(self.read("mouse-dpi", "SKILL.md"), "new mouse-dpi")
        self.assertEqual(self.read("mouse-dpi", "baseline.md"), baseline)
        self.assertFalse(os.path.exists(os.path.join(self.skills, "mouse-dpi", "only-in-old.txt")), "not replaced")
        self.assertFalse(os.path.exists(os.path.join(self.skills, "mouse-dpi", "__pycache__")))

    def all_baselines(self):
        found = []
        for d, _, files in os.walk(self.skills):
            if "baseline.md" in files:
                found.append(self.read(os.path.relpath(d, self.skills), "baseline.md"))
        return sorted(found)

    def test_first_install_then_skip_then_force(self):
        self.assertIn("Installed 3 skill(s)", self.install(force=False))
        self.assertEqual(sorted(os.listdir(self.skills)), ["alpha", "mouse-dpi", "zeta"])
        self.installed_with("1600 dpi")
        out = self.install(force=False)
        self.assertIn("Installed 0 skill(s)", out)
        self.assertIn("Skipped", out)
        self.assertEqual(self.read("mouse-dpi", "SKILL.md"), "old mouse-dpi")
        self.install()
        self.assertInstalled("1600 dpi")
        self.assertEqual(sorted(os.listdir(self.skills)), ["alpha", "mouse-dpi", "zeta"])

    def test_failed_copy_changes_nothing(self):
        self.installed_with("1600 dpi")
        self.install(fail="copy", code=1)
        self.assertEqual(self.read("mouse-dpi", "SKILL.md"), "old mouse-dpi")
        self.assertEqual(self.read("mouse-dpi", "baseline.md"), "1600 dpi")
        self.assertFalse(os.path.exists(os.path.join(self.skills, ".installing")), "leftover not cleaned up")

    def test_failed_baseline_copy_changes_nothing(self):
        self.installed_with("1600 dpi")
        self.install(fail="keep", code=1)
        self.assertEqual(self.read("mouse-dpi", "SKILL.md"), "old mouse-dpi")
        self.assertEqual(self.read("mouse-dpi", "baseline.md"), "1600 dpi")

    def test_failed_removal_then_success(self):
        self.installed_with("1600 dpi")
        out = self.install(fail="remove", code=1)
        self.assertIn("baseline.md", out)
        self.assertEqual(self.all_baselines(), ["1600 dpi"])
        out = self.install()
        self.assertIn("baseline.md was missing, so it was taken from", out)
        self.assertIn("delete it once the new copy works", out)
        self.assertInstalled("1600 dpi")

    def test_killed_while_copying_the_only_baseline(self):
        self.installed_with("1600 dpi")
        self.install(fail="remove", code=1)
        self.install(fail="kill")
        self.install()
        self.assertInstalled("1600 dpi")  # not the half-copied "1600"

    def test_newest_leftover_that_has_the_file_wins(self):
        self.installed_with(None)
        self.leftover(".installing/mouse-dpi.prev-20260101000000-1", "400 dpi")
        self.leftover(".installing/mouse-dpi.prev-20260102000000-1", "1600 dpi")
        self.leftover(".installing/mouse-dpi", None)
        self.install()
        self.assertInstalled("1600 dpi")

    def test_last_run_is_the_newest_even_if_the_clock_went_back(self):
        self.installed_with(None)
        self.leftover(".installing/mouse-dpi.prev-29990101000000-1", "400 dpi")
        self.leftover(".installing/mouse-dpi", "1600 dpi")
        self.install()
        self.assertInstalled("1600 dpi")

    def test_failed_removal_then_failed_copies_then_success(self):
        self.installed_with("1600 dpi")
        self.install(fail="remove", code=1)
        self.install(fail="copy", code=1)
        self.install(fail="copy", code=1)
        self.assertEqual(self.all_baselines(), ["1600 dpi"])
        self.install()
        self.assertInstalled("1600 dpi")

    def test_repeated_failed_removals_then_success(self):
        self.installed_with("1600 dpi")
        for _ in range(3):
            self.install(fail="remove", code=1)
        self.install()
        self.assertInstalled("1600 dpi")

    def test_leftover_that_cannot_be_moved_is_not_deleted(self):
        self.installed_with("1600 dpi")
        self.install(fail="remove", code=1)
        self.install(fail="aside", code=1)
        self.assertEqual(self.all_baselines(), ["1600 dpi"])
        self.install()
        self.assertInstalled("1600 dpi")

    def test_deleted_baseline_does_not_come_back(self):
        self.installed_with("1600 dpi")
        self.install(fail="remove", code=1)
        self.install()
        os.remove(os.path.join(self.skills, "mouse-dpi", "baseline.md"))
        self.install()
        self.assertInstalled(None)

    def test_installed_baseline_beats_leftover_and_neither_is_lost(self):
        self.installed_with("1600 dpi")
        self.install(fail="remove", code=1)
        self.installed_with("800 dpi")  # measured again before the reinstall was retried
        self.assertIn("so check it before you delete it", self.install())
        self.assertInstalled("800 dpi")
        self.assertEqual(self.all_baselines(), ["1600 dpi", "800 dpi"])

    def test_leftovers_of_the_previous_installer_version(self):
        self.known_leftovers = {".mouse-dpi.installing", ".mouse-dpi.installing.prev-20261231000000"}
        self.installed_with(None)
        self.leftover(".mouse-dpi.installing.prev-20261231000000", "400 dpi")
        self.leftover(".mouse-dpi.installing", "1600 dpi")
        self.install(fail="copy", code=1)
        self.known_leftovers = frozenset()
        self.install()  # also checks that the stale copies are no longer loaded
        self.assertInstalled("1600 dpi")
        self.assertEqual(self.all_baselines(), ["1600 dpi", "1600 dpi", "400 dpi"])


@unittest.skipIf(WINDOWS or not shutil.which("bash"), "needs bash")
class BashInstallerTest(Scenarios, unittest.TestCase):
    def run_installer(self, fail, force):
        stubs = os.path.join(self.tmp, "bin")
        for name, body in SH_STUBS.items():
            path = os.path.join(stubs, name)
            real = shutil.which(name)
            self.put(path, "#!/usr/bin/env bash\n" + body.replace("@REAL@", real) + '\nexec %s "$@"\n' % real)
            os.chmod(path, 0o755)
        env = dict(os.environ, HOME=self.home, FAIL=fail, FORCE="1" if force else "0",
                   PATH=stubs + os.pathsep + os.environ["PATH"])
        return subprocess.run(["bash", os.path.join(self.pack, "install.sh")], env=env, capture_output=True, text=True)

    def test_read_only_pack(self):
        for path in (self.pack, self.home):  # so that setUp's cleanup can delete them again
            self.addCleanup(subprocess.run, ["chmod", "-R", "u+w", path])
        subprocess.run(["chmod", "-R", "a-w", os.path.join(self.pack, "skills")], check=True)
        if os.access(os.path.join(self.pack, "skills"), os.W_OK):
            self.skipTest("this user may write to read-only folders")
        self.install(force=False)
        self.installed_with("1600 dpi")  # fails if the installed copy is read-only
        self.install()
        self.assertInstalled("1600 dpi")


class PowerShellInstallerTest(Scenarios):
    def run_installer(self, fail, force):
        wrapper = os.path.join(self.tmp, "wrapper.ps1")
        self.put(wrapper, PS_STUBS)
        cmd = [self.exe, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", wrapper,
               "-Script", os.path.join(self.pack, "install.ps1"), "-HomeDir", self.home]
        cmd += ["-Fail", fail] if fail else []
        return subprocess.run(cmd + (["-Force"] if force else []), capture_output=True, text=True)

    @unittest.skipUnless(WINDOWS, "only Windows refuses to delete a file that is open")
    def test_file_really_in_use(self):
        self.installed_with("1600 dpi")
        locked = os.path.join(self.skills, "mouse-dpi", "only-in-old.txt")
        with open(locked):
            self.install(code=1)
            self.install(code=1)
            self.assertIn("1600 dpi", self.all_baselines())
        self.install()
        self.assertInstalled("1600 dpi")


@unittest.skipUnless(shutil.which("pwsh"), "needs PowerShell 7 (pwsh)")
class PowerShell7InstallerTest(PowerShellInstallerTest, unittest.TestCase):
    exe = "pwsh"


@unittest.skipUnless(shutil.which("powershell"), "needs Windows PowerShell")
class WindowsPowerShellInstallerTest(PowerShellInstallerTest, unittest.TestCase):
    exe = "powershell"


if __name__ == "__main__":
    unittest.main()
