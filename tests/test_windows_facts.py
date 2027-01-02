#!/usr/bin/env python3
"""What the Windows skills say about Git Bash, PowerShell and elevation, checked on a real Windows machine.

When a test fails, Windows, Git or PowerShell no longer does what the named skill says: correct the skill too.

Usage, from this folder: python -m unittest -v test_windows_facts   (skipped off Windows)
"""
import json, os, re, shutil, subprocess, sys, tempfile, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
E_ACUTE, EM_DASH = "\u00e9", "\u2014"
UTF8_BOM, UTF16_BOM = b"\xef\xbb\xbf", b"\xff\xfe"


def find_bash():
    folder = shutil.which("git") or ""  # plain `bash` may be WSL's, so take the one that came with Git
    while folder != os.path.dirname(folder):
        folder = os.path.dirname(folder)
        if os.path.exists(os.path.join(folder, "usr", "bin", "bash.exe")):
            return os.path.join(folder, "usr", "bin", "bash.exe")
    return None


BASH = find_bash() if os.name == "nt" else None
SHELLS = [s for s in ("powershell", "pwsh") if os.name == "nt" and shutil.which(s)]


def skill(name):
    with open(os.path.join(ROOT, "skills", name, "SKILL.md"), encoding="utf-8") as fh:
        return fh.read()


def note(*words):
    print("   measured:", *words, file=sys.stderr, flush=True)


class FactCase(unittest.TestCase):
    def setUp(self):
        top = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, top, True)
        self.dir = os.path.join(top, "my task (1)")
        os.mkdir(self.dir)

    def write(self, name, text, encoding="utf-8"):
        with open(os.path.join(self.dir, name), "wb") as fh:
            fh.write(text.encode(encoding))

    def read(self, name):
        with open(os.path.join(self.dir, name), "rb") as fh:
            return fh.read()

    def run_in(self, *command, **env):
        p = subprocess.run(command, cwd=self.dir, env=dict(os.environ, **env), stdin=subprocess.DEVNULL,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120)
        return p.returncode, p.stdout.decode("utf-8", "replace").replace("\r\n", "\n").strip()

    def ps(self, shell, script, encoding="ascii"):
        self.write("t.ps1", script, encoding)
        return self.run_in(shell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "t.ps1")[1]


@unittest.skipUnless(BASH, "needs Git Bash")
class GitBash(FactCase):
    """skills/bash-on-windows"""

    def bash(self, script):
        self.write("t.sh", script + "\n")
        return self.run_in(BASH, "t.sh", PY=sys.executable.replace("\\", "/"),
                           PATH=os.path.dirname(BASH) + os.pathsep + os.environ["PATH"])[1].split("\n")

    def test_path_is_converted_as_an_argument_but_not_inside_code_or_data(self):
        self.write("exists.py", "import os, sys\nprint(os.path.exists(sys.argv[1]))\n")
        self.write("stdin.py", "import json, os, sys\nprint(os.path.exists(json.load(sys.stdin)['p']))\n")
        self.assertEqual(self.bash("""
            "$PY" exists.py /c/Windows/win.ini
            "$PY" exists.py C:/Windows/win.ini
            "$PY" -c 'import os; print(os.path.exists("/c/Windows/win.ini"))'
            echo '{"p": "/c/Windows/win.ini"}' | "$PY" stdin.py
            echo '{"p": "C:/Windows/win.ini"}' | "$PY" stdin.py
            test -e C:/Windows/win.ini && echo builtin
            ls C:/Windows/win.ini"""), ["True", "True", "False", "False", "True", "builtin", "C:/Windows/win.ini"])

    def test_what_happens_to_arguments_with_a_slash(self):
        self.write("argv.py", "import sys\nprint(sys.argv[1:])\n")
        for line in self.bash("""
            "$PY" argv.py /PID 12 /F //F /v //v /repos/o/r repos/o/r /tmp/x --out=/c/x "open('/c/x')" 'p="/c/x"' '{"p":"/c/x"}'
            MSYS_NO_PATHCONV=1 "$PY" argv.py /PID 12 /F /repos/o/r /c/x
            reg query 'HKLM\\SOFTWARE\\Microsoft\\Windows NT\\CurrentVersion' /v ProductName; echo rc=$?
            reg query 'HKLM\\SOFTWARE\\Microsoft\\Windows NT\\CurrentVersion' //v ProductName; echo rc=$?
            reg query 'HKLM/SOFTWARE/Microsoft/Windows NT/CurrentVersion' //v ProductName; echo rc=$?"""):
            note(line)

    def test_grep_i_with_several_patterns(self):
        out = self.bash("""grep --version | head -1; printf 'one\\nTWO\\nthree\\n' > t.txt
            for form in '-ci -e ONE -e two' '-cil -e ONE -e two' '-ci -e ONE' '-c -e one -e TWO' '-ciE ONE|two'; do
              echo "$form: $(grep $form t.txt 2>&1 | head -2 | tr '\\n' ' ') rc=${PIPESTATUS[0]}"; grep $form t.txt > /dev/null 2>&1; echo "  rc=$?"
            done""")
        for line in out:
            note(line)

    def test_git_output_read_without_an_encoding(self):
        self.write("f", '[x]\n\ty = "%s"\n' % EM_DASH)
        command = ["git", "config", "--file", "f", "x.y"]
        plain = subprocess.run(command, cwd=self.dir, capture_output=True, text=True).stdout.strip()
        note("Python", sys.version.split()[0], "text=True gives", ascii(plain))
        self.assertEqual(subprocess.run(command, cwd=self.dir, capture_output=True, text=True,
                                        encoding="utf-8").stdout.strip(), EM_DASH)


@unittest.skipUnless(len(SHELLS) == 2, "needs Windows PowerShell and PowerShell 7")
class PowerShell(FactCase):
    """skills/powershell-scripting-encoding"""

    def test_script_file_with_and_without_a_bom(self):
        for shell, encoding, length in (("powershell", "utf-8", 3), ("powershell", "utf-8-sig", 1),
                                        ("powershell", "cp1252", 1), ("pwsh", "utf-8", 1), ("pwsh", "utf-8-sig", 1)):
            with self.subTest(shell=shell, encoding=encoding):
                self.assertEqual(self.ps(shell, "'%s'.Length" % EM_DASH, encoding), str(length))

    def test_encoding_of_what_it_writes(self):
        script = """$e = [string][char]0xE9
            $e | Out-File outfile; $e > redirect; $e | Tee-Object tee | Out-Null; $e | Set-Content set
            $e | Out-File outfile8 -Encoding utf8; $e | Set-Content set8 -Encoding utf8
            [pscustomobject]@{ x = $e } | Export-Csv csv8 -Encoding utf8 -NoTypeInformation
            if ($PSVersionTable.PSVersion.Major -ge 7) { $e | Set-Content bom8 -Encoding utf8BOM }"""
        want = {"powershell": dict(outfile=UTF16_BOM + b"\xe9\0", redirect=UTF16_BOM + b"\xe9\0", tee=UTF16_BOM + b"\xe9\0",
                                   set=b"\xe9\r", outfile8=UTF8_BOM, set8=UTF8_BOM, csv8=UTF8_BOM),
                "pwsh": dict(outfile=b"\xc3\xa9", redirect=b"\xc3\xa9", tee=b"\xc3\xa9", set=b"\xc3\xa9",
                             outfile8=b"\xc3\xa9", set8=b"\xc3\xa9", csv8=b'"x"', bom8=UTF8_BOM)}
        for shell in SHELLS:
            self.assertEqual(self.ps(shell, script), "")
            for name, start in want[shell].items():
                with self.subTest(shell=shell, file=name):
                    self.assertTrue(self.read(name).startswith(start), self.read(name)[:12])

    def test_csv_that_import_csv_cannot_read(self):
        for shell in SHELLS:
            for encoding in ("utf-8", "utf-8-sig", "cp1252", "utf-16"):
                self.write("in.csv", "x\r\n%s\r\n" % E_ACUTE, encoding)
                note(shell, "Import-Csv", encoding, self.ps(shell, "@((Import-Csv in.csv).x.ToCharArray() | % { [int]$_ }) -join ' '"))

    def test_snippet_that_writes_without_a_bom(self):
        blocks = re.findall(r"```powershell\n(.*?)```", skill("powershell-scripting-encoding"), re.S)
        for shell in SHELLS:
            with self.subTest(shell=shell):
                out = self.ps(shell, "$rows = [pscustomobject]@{ x = [string][char]0xE9 }\n$path = Join-Path $PWD 'net.csv'\n" + blocks[1])
                self.assertEqual(out, "")
                self.assertEqual(self.read("net.csv").split(), [b'"x"', b'"\xc3\xa9"'])
                self.assertEqual(self.ps(shell, "Set-Location ..; [IO.Path]::GetFullPath('x') -eq (Join-Path $PWD 'x')"), "False")

    def test_one_liner_that_adds_a_bom(self):
        text = skill("powershell-scripting-encoding")
        line = re.search(r"`(\$p = \(Resolve-Path x\.ps1\)\.Path; .*?)`\.", text).group(1)
        ansi = re.search(r"`(ReadAllText\(\$p, .*?)` instead", text).group(1)
        for shell in SHELLS:
            for encoding, command in (("utf-8", line), ("cp1252", line.replace("ReadAllText($p)", ansi))):
                with self.subTest(shell=shell, encoding=encoding):
                    self.write("x.ps1", "'%s'" % EM_DASH, encoding)
                    self.assertEqual(self.ps(shell, command), "")
                    self.assertEqual(self.read("x.ps1"), ("'%s'" % EM_DASH).encode("utf-8-sig"))

    @unittest.skipUnless(BASH, "needs Git Bash")
    def test_snippet_typed_in_git_bash(self):
        for shell in SHELLS:
            with self.subTest(shell=shell):
                for quote, want in (("'", "42"), ('"', None)):
                    self.write("t.sh", "%s -NoProfile -Command %s21 | ForEach-Object { $_ * 2 }%s\n" % (shell, quote, quote))
                    out = self.run_in(BASH, "t.sh", PATH=os.path.dirname(BASH) + os.pathsep + os.environ["PATH"])[1]
                    (self.assertEqual if want else self.assertNotEqual)(out, "42")


@unittest.skipUnless(SHELLS, "needs Windows")
class Elevation(FactCase):
    """skills/windows-elevation-uac"""

    # Only there: GitHub's runners elevate without a prompt, and nobody else should get one from a test.
    @unittest.skipUnless(os.environ.get("GITHUB_ACTIONS") == "true", "would raise a UAC prompt")
    def test_minimal_pattern(self):
        task, launch = re.findall(r"```powershell\n(.*?)```", skill("windows-elevation-uac"), re.S)
        slot = "# ... all elevated work here, absolute paths only ...\n"
        check = "if ($LASTEXITCODE -ne 0) { throw \"exit $LASTEXITCODE\" }"
        self.assertIn(slot, task)
        self.assertIn(check, task)
        for shell in SHELLS:
            for work, done in (("cmd /c exit 0", True), ("cmd /c exit 3", False), ("Get-Item C:\\nope", False)):
                with self.subTest(shell=shell, work=work):
                    self.write("task.ps1", task.replace(slot, "Get-Location\n%s\n%s\n" % (work, check)), "ascii")
                    self.write("launch.ps1", launch, "ascii")
                    out = self.run_in(shell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "launch.ps1")[1]
                    if shell == SHELLS[0]:
                        note(work, "\n" + out)
                    self.assertEqual("TASK-DONE" in out, done, out)
                    if not done:
                        self.assertRegex(out, "exit 3|C:.nope")

    def test_comments_and_parentheses_in_a_batch_block(self):
        blocks = {":: first": "  :: note\n  echo inside", ":: last": "  echo inside\n  :: note", ":: twice": "  :: note\n  :: note\n  echo inside",
                  ":: alone": "  :: note", "REM last": "  echo inside\n  REM note", "echo with parentheses": "  echo inside (really)\n  echo more",
                  "echo with escaped ones": "  echo inside ^(really^)\n  echo more"}
        for name, body in blocks.items():
            self.write("t.bat", "@echo off\nif 1==1 (\n%s\n)\necho after\n".replace("\n", "\r\n") % body.replace("\n", "\r\n"), "ascii")
            note(name, "->", self.run_in("cmd", "/c", "t.bat"))


if __name__ == "__main__":
    unittest.main()
