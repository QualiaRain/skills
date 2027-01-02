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
#   in-use  moving the installed mouse-dpi folder out of the way
#   swap    moving the new mouse-dpi folder into its place
#   aside   moving a leftover copy of mouse-dpi out of the way
#   keep    copying baseline.md
#   kill    the same, but the whole installer is killed when half of the file has been copied
SH_STUBS = {
    "cp": 'if [ "$FAIL" = copy ] && [ "$1" = -R ] && [ "$(basename "$2")" = mouse-dpi ]; then\n'
          '  mkdir -p "$3"; echo "cp: No space left on device" >&2; exit 1; fi\n'
          'if [ "$FAIL" = keep ] && [ "$1" = -p ]; then echo "cp: No space left on device" >&2; exit 1; fi\n'
          'if [ "$FAIL" = kill ] && [ "$1" = -p ]; then head -c 4 "$2" > "$3"; kill -9 $PPID; exit 1; fi',
    "mv": 'busy() { echo "mv: Device or resource busy" >&2; exit 1; }\nskills="$HOME/.claude/skills"\n'
          'if [ "$FAIL" = in-use ] && [ "$1" = "$skills/mouse-dpi" ]; then busy; fi\n'
          'if [ "$FAIL" = swap ] && [ "$1" = "$skills/.installing/mouse-dpi" ] && [ "$2" = "$skills/mouse-dpi" ]; then busy; fi\n'
          'if [ "$FAIL" = aside ] && [ "$(basename "$1")" = mouse-dpi ] && [[ "$2" == *.prev-* ]]; then busy; fi',
}
PS_STUBS = r"""
param([string]$Script, [string]$HomeDir, [string]$Fail, [switch]$Force)
Set-Variable HOME $HomeDir -Force
$real = 'Microsoft.PowerShell.Management'
if ($Fail -in 'copy', 'keep', 'kill') {
  function Copy-Item([Alias('LiteralPath')]$Path, $Destination, [switch]$Recurse, [switch]$Force) {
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
if ($Fail -in 'swap', 'aside') {
  $installed = Join-Path $HOME '.claude\skills\mouse-dpi'
  $stage = Join-Path $HOME '.claude\skills\.installing\mouse-dpi'
  function Move-Item($Path, $Destination, [switch]$Force) {
    if ($Fail -eq 'swap' -and $Path -eq $stage -and $Destination -eq $installed) {
      # What Move-Item itself leaves when it stops halfway: part of the new copy in place.
      New-Item -ItemType Directory $installed | Out-Null
      Set-Content (Join-Path $installed 'SKILL.md') 'half'
      throw 'The process cannot access the file because it is being used by another process.'
    }
    if (($Fail -eq 'aside' -and (Split-Path $Path -Leaf) -eq 'mouse-dpi' -and $Destination -like '*.prev-*')) {
      throw 'The process cannot access the file because it is being used by another process.'
    }
    & "$real\Move-Item" @PSBoundParameters
  }
}
& $Script -Force:$Force
exit $LASTEXITCODE
"""


def link_folder(link, folder):
    os.makedirs(os.path.dirname(link), exist_ok=True)
    if WINDOWS:  # a junction, because not everyone may make a symbolic link
        subprocess.run(["cmd", "/c", "mklink", "/J", link, folder], check=True, capture_output=True)
    else:
        os.symlink(folder, link)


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

    def left_by_previous_version(self, baseline):
        """It deleted the old folder before the new one was in place. When that failed halfway, the
        finished new copy in .installing/ held the only baseline.md."""
        self.installed_with(None)
        self.leftover(".installing/mouse-dpi", baseline)

    def replaced(self):
        """The folders that forced reinstalls set aside, oldest first."""
        work = os.path.join(self.skills, ".installing")
        return sorted(d for d in os.listdir(work) if d.startswith("replaced-")) if os.path.isdir(work) else []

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
        self.assertEqual(sorted(os.listdir(self.skills)), [".installing", "alpha", "mouse-dpi", "zeta"])

    def test_replaced_folder_is_kept(self):
        # A row the skill told Claude to add to a shipped file, and a skill of the user's own that
        # only has the same name: neither may vanish with the folder.
        self.put(os.path.join(self.pack, "skills", "mouse-dpi", "games.md"), "shipped rows")
        self.installed_with("1600 dpi")
        self.put(os.path.join(self.skills, "mouse-dpi", "games.md"), "shipped rows\nmy own row")
        self.put(os.path.join(self.skills, "zeta", "SKILL.md"), "my own zeta")
        out = self.install()
        self.assertInstalled("1600 dpi")
        self.assertEqual(self.read("mouse-dpi", "games.md"), "shipped rows")
        [folder] = self.replaced()
        self.assertIn(folder, out)
        self.assertEqual(self.read(".installing", folder, "mouse-dpi", "games.md"), "shipped rows\nmy own row")
        self.assertEqual(self.read(".installing", folder, "zeta", "SKILL.md"), "my own zeta")

    def test_first_install_sets_nothing_aside(self):
        self.assertNotIn("replaced", self.install())
        self.assertEqual(sorted(os.listdir(self.skills)), ["alpha", "mouse-dpi", "zeta"])

    failing_swaps = ("in-use", "swap")

    def test_folder_in_use_changes_nothing(self):
        for fail in self.failing_swaps:
            with self.subTest(fail=fail):
                shutil.rmtree(self.skills, ignore_errors=True)
                self.installed_with("1600 dpi")
                for _ in range(2):  # a second failed run must be as harmless as the first
                    self.assertIn("mouse-dpi", self.install(fail=fail, code=1))
                    self.assertEqual(self.read("mouse-dpi", "SKILL.md"), "old mouse-dpi")
                    self.assertEqual(self.read("mouse-dpi", "only-in-old.txt"), "x")
                    self.assertEqual(self.all_baselines(), ["1600 dpi"])
                self.install()
                self.assertInstalled("1600 dpi")

    def test_failed_first_install_leaves_no_half_skill(self):
        # A half-copied folder would be "already present" to every later run.
        self.install(fail="swap", force=False, code=1)
        self.assertFalse(os.path.exists(os.path.join(self.skills, "mouse-dpi")))
        self.install(force=False)
        self.assertInstalled(None)

    def test_failed_run_says_where_replaced_folders_are(self):
        self.put(os.path.join(self.skills, "alpha", "SKILL.md"), "my own alpha")
        self.installed_with("1600 dpi")
        out = self.install(fail="copy", code=1)  # alpha was replaced before mouse-dpi failed
        [folder] = self.replaced()
        self.assertIn(folder, out)
        self.assertEqual(self.read(".installing", folder, "alpha", "SKILL.md"), "my own alpha")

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

    def test_baseline_is_taken_from_an_unfinished_install(self):
        self.left_by_previous_version("1600 dpi")
        out = self.install()
        self.assertIn("baseline.md was missing, so it was taken from", out)
        self.assertIn("delete it once the new copy works", out)
        self.assertInstalled("1600 dpi")

    def test_killed_while_copying_the_only_baseline(self):
        self.left_by_previous_version("1600 dpi")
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

    def test_only_baseline_survives_failed_copies(self):
        self.left_by_previous_version("1600 dpi")
        self.install(fail="copy", code=1)
        self.install(fail="copy", code=1)
        self.assertEqual(self.all_baselines(), ["1600 dpi"])
        self.install()
        self.assertInstalled("1600 dpi")

    def test_leftover_that_cannot_be_moved_is_not_deleted(self):
        self.left_by_previous_version("1600 dpi")
        self.install(fail="aside", code=1)
        self.assertEqual(self.all_baselines(), ["1600 dpi"])
        self.install()
        self.assertInstalled("1600 dpi")

    def test_run_that_stops_between_two_skills_says_where_replaced_folders_are(self):
        self.put(os.path.join(self.skills, "alpha", "SKILL.md"), "my own alpha")
        self.left_by_previous_version("1600 dpi")
        out = self.install(fail="aside", code=1)
        self.assertIn(self.replaced()[0], out)

    def test_deleted_baseline_does_not_come_back(self):
        self.left_by_previous_version("1600 dpi")
        self.install()
        os.remove(os.path.join(self.skills, "mouse-dpi", "baseline.md"))
        self.install()
        self.assertInstalled(None)

    def test_installed_baseline_beats_leftover_and_neither_is_lost(self):
        self.left_by_previous_version("1600 dpi")
        self.installed_with("800 dpi")  # measured again before the reinstall was retried
        self.assertIn("so check it before you delete it", self.install())
        self.assertInstalled("800 dpi")
        self.assertEqual(self.all_baselines(), ["1600 dpi", "800 dpi", "800 dpi"])  # the last one in the replaced folder

    def test_skills_folder_that_is_the_one_of_the_pack_is_left_alone(self):
        # Whoever edits the skills may link the folder instead of installing it.
        source = os.path.join(self.pack, "skills")
        self.put(os.path.join(source, "mouse-dpi", "baseline.md"), "1600 dpi")
        link_folder(self.skills, source)
        for force in (True, False):
            self.assertIn("nothing to install", self.install(force=force))
            self.assertEqual(sorted(os.listdir(source)), ["alpha", "mouse-dpi", "zeta"])
        self.assertEqual(self.read("mouse-dpi", "baseline.md"), "1600 dpi")

    def test_skills_folder_that_is_a_link_to_another_folder(self):
        other = os.path.join(self.tmp, "dotfiles")
        os.mkdir(other)
        link_folder(self.skills, other)
        for _ in range(2):
            self.assertIn("Installed 3 skill(s)", self.install())
        self.assertEqual(self.read("mouse-dpi", "SKILL.md"), "new mouse-dpi")
        self.assertEqual(sorted(os.listdir(other)), [".installing", "alpha", "mouse-dpi", "zeta"])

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
            self.put(path, "#!/usr/bin/env bash\n" + body + '\nexec %s "$@"\n' % shutil.which(name))
            os.chmod(path, 0o755)
        env = dict(os.environ, HOME=self.home, FAIL=fail, FORCE="1" if force else "0",
                   PATH=stubs + os.pathsep + os.environ["PATH"])
        return subprocess.run(["bash", os.path.join(self.pack, "install.sh")], env=env, capture_output=True, text=True)

    def test_link_whose_target_is_away_is_skipped(self):
        os.makedirs(self.skills)
        link = os.path.join(self.skills, "mouse-dpi")
        os.symlink(os.path.join(self.tmp, "not-mounted", "mouse-dpi"), link)
        self.assertIn("Installed 2 skill(s)", self.install(force=False))
        self.assertTrue(os.path.islink(link))
        self.install()  # forced: the link itself is set aside
        self.assertInstalled(None)
        self.assertTrue(os.path.islink(os.path.join(self.skills, ".installing", self.replaced()[0], "mouse-dpi")))

    def test_run_that_stops_after_the_last_skill_says_where_replaced_folders_are(self):
        self.installed_with("1600 dpi")
        r = subprocess.run(["bash", "-c", 'exec bash "$0" >&-', os.path.join(self.pack, "install.sh")],  # it can't print
                           env=dict(os.environ, HOME=self.home, FORCE="1"), capture_output=True, text=True)
        self.assertInstalled("1600 dpi")
        self.assertIn(self.replaced()[0], r.stderr)

    def test_runs_as_the_readme_says(self):
        r = subprocess.run(["./install.sh"], cwd=self.pack, env=dict(os.environ, HOME=self.home), capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)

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
    failing_swaps = ("swap",)  # setting the old folder aside is a .NET call: test_file_really_in_use makes it fail

    def run_installer(self, fail, force):
        wrapper = os.path.join(self.tmp, "wrapper.ps1")
        self.put(wrapper, PS_STUBS)
        cmd = [self.exe, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", wrapper,
               "-Script", os.path.join(self.pack, "install.ps1"), "-HomeDir", self.home]
        cmd += ["-Fail", fail] if fail else []
        return subprocess.run(cmd + (["-Force"] if force else []), capture_output=True, text=True)

    def test_pack_folder_with_brackets_in_its_name(self):
        # Not through the wrapper: -File starts a script from such a folder, & may not.
        pack = os.path.join(self.tmp, "pack [1]")
        os.rename(self.pack, pack)
        drive, path = os.path.splitdrive(self.home)
        env = dict(os.environ, HOME=self.home, USERPROFILE=self.home, HOMEDRIVE=drive, HOMEPATH=path)
        r = subprocess.run([self.exe, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", os.path.join(pack, "install.ps1")],
                           env=env, capture_output=True, text=True)
        self.assertIn("Installed 3 skill(s)", r.stdout, r.stderr)

    @unittest.skipUnless(WINDOWS, "only Windows refuses to move a folder with an open file in it")
    def test_file_really_in_use(self):
        self.installed_with("1600 dpi")
        locked = os.path.join(self.skills, "mouse-dpi", "only-in-old.txt")
        with open(locked):
            for _ in range(2):
                self.install(code=1)
                self.assertEqual(self.read("mouse-dpi", "SKILL.md"), "old mouse-dpi")
                self.assertEqual(self.read("mouse-dpi", "baseline.md"), "1600 dpi")
                self.assertEqual(self.all_baselines(), ["1600 dpi"])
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
