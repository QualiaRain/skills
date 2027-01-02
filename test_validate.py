#!/usr/bin/env python3
"""Regression tests for validate.py.

ValidateTest breaks a copy of the real pack once per check and expects a failure. InputFormsTest
feeds a one-skill pack the forms a skill can be written in: valid ones must pass, and broken ones
next to them must still fail.

Usage: python3 -m unittest test_validate
"""
import contextlib, io, os, re, shutil, subprocess, sys, tempfile, unittest
from unittest import mock

try:
    import yaml  # noqa: F401  (loaded once here, so that no run of the linter has to)
except ImportError:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.join("skills", "gh-comment-watch", "SKILL.md")
WORKFLOW = os.path.join(".github", "workflows", "validate.yml")
VALIDATE = os.path.join(HERE, "validate.py")
with open(VALIDATE, "rb") as fh:
    CODE = compile(fh.read(), VALIDATE, "exec")


REAL_BASH = shutil.which("bash")
NO_PYYAML = "note: PyYAML is not installed, so the frontmatter was only partly checked; CI reads it in full\n"


def lint(root, pyyaml=True):
    """What `python3 validate.py root` does, in this process: (exit code, output).

    Every run executes the whole file in a namespace of its own. Starting an interpreter for each
    of some 400 runs took most of the suite's time; CommandLineTest covers the program itself.
    """
    out, argv, loaded = io.StringIO(), sys.argv, sys.modules.get("yaml")
    sys.argv = [VALIDATE, root]
    if not pyyaml:
        sys.modules["yaml"] = None  # `import yaml` now raises ImportError
    try:
        with contextlib.redirect_stdout(out):
            exec(CODE, {"__name__": "__main__", "__file__": VALIDATE})
        return 0, out.getvalue()
    except SystemExit as e:
        return e.code, out.getvalue()
    finally:
        sys.argv = argv
        if loaded is not None:
            sys.modules["yaml"] = loaded
        elif not pyyaml:
            del sys.modules["yaml"]


class ValidateTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="validate-test-")
        for item in ("skills", "README.md", ".github"):
            src = os.path.join(HERE, item)
            dst = os.path.join(self.root, item)
            (shutil.copytree if os.path.isdir(src) else shutil.copy)(src, dst)

    def tearDown(self):
        shutil.rmtree(self.root)

    def assertPasses(self):
        code, out = lint(self.root)
        self.assertEqual(code, 0, out)
        return out

    def edit(self, rel, old, new):
        with open(os.path.join(self.root, rel), encoding="utf-8") as fh:
            text = fh.read()
        self.assertIn(old, text)
        self.write(rel, text.replace(old, new, 1).encode("utf-8"))

    def append(self, rel, extra):
        with open(os.path.join(self.root, rel), "a", encoding="utf-8") as fh:
            fh.write(extra)

    def assertFails(self, needle, pyyaml=True):
        code, out = lint(self.root, pyyaml)
        self.assertEqual(code, 1, out)
        self.assertIn(needle, out)

    def test_clean_pack_passes(self):
        self.assertPasses()

    def test_broken_link_with_fragment(self):
        self.append(SKILL, "\n[ref](references/does-not-exist.md#instructions)\n")
        self.assertFails("broken relative link")

    def test_fragment_only_link_is_fine(self):
        self.append(SKILL, "\n[up](#usage)\n")
        self.assertPasses()

    def test_broken_link_in_reference_file(self):
        self.append(os.path.join("skills", "loop-engineering", "references",
                                 "decompose-dogfood-results.md"), "\n[x](missing.md)\n")
        self.assertFails("broken relative link")

    def test_python_that_parses_but_does_not_compile(self):
        self.write(os.path.join("skills", "gh-comment-watch", "bad.py"), b"return 1\n")
        self.assertFails("syntax check failed")

    def test_unclosed_quote_in_frontmatter(self):
        p = os.path.join("skills", "youtube-transcript-captions", "SKILL.md")
        self.edit(p, 'local audio/video files."\n', "local audio/video files.\n")
        self.assertFails("not valid YAML")

    def test_unclosed_quote_without_pyyaml(self):
        p = os.path.join("skills", "youtube-transcript-captions", "SKILL.md")
        self.edit(p, 'local audio/video files."\n', "local audio/video files.\n")
        self.assertFails("not valid YAML", pyyaml=False)

    def test_angle_brackets_in_description(self):
        p = os.path.join("skills", "mouse-dpi", "SKILL.md")
        self.edit(p, "[game]", "<game>")
        self.assertFails("contains < or >")

    def write(self, rel, data):
        p = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as fh:
            fh.write(data)

    def test_crlf_shell_script(self):
        self.write(os.path.join("skills", "gh-comment-watch", "scripts", "crlf.sh"), b"#!/bin/sh\r\necho hi\r\n")
        self.assertFails("crlf.sh: has CRLF line endings")

    def test_non_ascii_ps1_needs_bom(self):
        rel = os.path.join("skills", "gh-comment-watch", "x.ps1")
        self.write(rel, "Write-Host '\u2014'\r\n".encode("utf-8"))
        self.assertFails("x.ps1: non-ASCII text without a UTF-8 BOM")
        self.write(rel, b"\xef\xbb\xbf" + "Write-Host '\u2014'\r\n".encode("utf-8"))
        self.assertPasses()
        self.write(rel, "\ufeffWrite-Host '\u2014'\r\n".encode("utf-16-le"))
        self.assertPasses()
        self.write("install.ps1", "# caf\u00e9\r\n".encode("utf-8"))  # the pack's own root scripts too
        self.assertFails("install.ps1: non-ASCII text without a UTF-8 BOM")

    def test_missing_feedback_heading(self):
        with open(os.path.join(self.root, SKILL), encoding="utf-8") as fh:
            text, n = re.subn(r"^(#+[ \t]+)Feedback", r"\1Notes", fh.read(), flags=re.M | re.I)
        self.assertTrue(n)
        self.write(SKILL, text.encode("utf-8"))
        self.assertFails('no "Feedback" heading')

    def test_named_script_missing(self):
        self.append(SKILL, "\nRun `python scripts/not_there.py` first.\n")
        self.assertFails("names 'scripts/not_there.py', which is not in the skill")

    def test_test_file_not_run_by_ci(self):
        self.write(os.path.join("skills", "gh-comment-watch", "scripts", "test_orphan.py"), b"")
        self.assertFails("test_orphan.py: not run by any workflow")

    def test_js_and_pester_tests_not_run_by_ci(self):
        self.write(os.path.join("skills", "pc-health-sweep", "scripts", "orphan.test.js"), b"")
        self.assertFails("orphan.test.js: not run by any workflow")
        os.remove(os.path.join(self.root, "skills", "pc-health-sweep", "scripts", "orphan.test.js"))
        self.write(os.path.join("skills", "mouse-dpi", "scripts", "orphan.Tests.ps1"), b"")
        self.assertFails("orphan.Tests.ps1: not run by any workflow")

    def test_pester_tests_under_a_named_runner(self):
        runner = os.path.join("tests", "powershell", "run-pester.ps1")
        self.write(os.path.join("tests", "powershell", "sub", "new.Tests.ps1"), b"")
        # A runner the workflow names but that calls no Pester does not count; a root script the
        # workflows name does not either, even if it calls Pester.
        self.write(runner, b"Write-Output hi\n")
        self.write("install.ps1", b"Invoke-Pester\n")
        self.assertFails("tests/powershell/sub/new.Tests.ps1: not run by any workflow")
        self.write(runner, b"$r = Invoke-Pester -Configuration $cfg\n")
        self.assertPasses()

    def test_pester_runner_counts_only_by_its_path(self):
        # The workflow names tests/powershell/run-pester.ps1, not this one of the same name.
        self.write(os.path.join("skills", "mouse-dpi", "scripts", "run-pester.ps1"), b"Invoke-Pester\n")
        self.write(os.path.join("skills", "mouse-dpi", "scripts", "orphan.Tests.ps1"), b"")
        self.assertFails("skills/mouse-dpi/scripts/orphan.Tests.ps1: not run by any workflow")

    @unittest.skipUnless("yaml" in sys.modules, "without PyYAML the linter only estimates this")
    def test_step_must_enter_the_folder_of_the_test(self):
        # A step runs test_watch_issue, but the one in gh-comment-watch. InputFormsTest has the ways to run a test.
        self.write(os.path.join("skills", "pc-health-sweep", "scripts", "test_watch_issue.py"), b"")
        self.assertFails("skills/pc-health-sweep/scripts/test_watch_issue.py: not run by any workflow")
        self.write(os.path.join(".github", "workflows", "other.yml"), b"jobs: [\n")
        self.assertFails("other.yml: not valid YAML")

    def test_lists_of_skills(self):
        form = os.path.join(".github", "ISSUE_TEMPLATE", "skill-report.yml")
        for rel, old, new, problem in (
                ("README.md", "19 Claude Code skills", "18 Claude Code skills", "README.md: says 18 skills, pack has 19"),
                # Named elsewhere in the README too, but the list is where a reader looks.
                ("README.md", "- `mouse-dpi` \u2014", "- mouse \u2014", "README.md: skill 'mouse-dpi' not listed"),
                (form, "mouse-dpi, ", "", "dropdown missing 'mouse-dpi'")):
            with self.subTest(problem=problem):
                with open(os.path.join(self.root, rel), encoding="utf-8") as fh:
                    before = fh.read()
                self.edit(rel, old, new)
                self.assertFails(problem)
                self.write(rel, before.encode("utf-8"))

    def test_shell_script_that_does_not_parse(self):
        self.write(os.path.join("skills", "gh-comment-watch", "scripts", "broken.sh"), b"if true; then\n")
        self.assertFails("broken.sh: syntax check failed")

    def test_name_that_is_no_longer_a_skill(self):
        self.edit("README.md", "- `mouse-dpi`", "- `old-skill` - renamed.\n- `mouse-dpi`")
        self.assertFails("README.md: lists 'old-skill'")
        self.edit("README.md", "- `old-skill` - renamed.\n", "")
        self.edit(os.path.join(".github", "ISSUE_TEMPLATE", "skill-report.yml"), "mouse-dpi,", "mouse-dpi, old-skill,")
        self.assertFails("skill-report.yml: dropdown lists 'old-skill'")

    def test_commented_out_step_does_not_count(self):
        step = "run: python3 -m unittest test_sens_calc\n"  # one that no other job runs too
        self.edit(WORKFLOW, step, step[:-1] + "  # preflight\n")
        self.assertPasses()
        self.edit(WORKFLOW, step[:-1], "# " + step[:-1])
        self.assertFails("test_sens_calc.py: not run by any workflow")

    def test_scripts_outside_skills_are_checked(self):
        rel = os.path.join("tests", "powershell", "helper.ps1")
        self.write(rel, "Write-Host '\u2014'\r\n".encode("utf-8"))
        self.assertFails("tests/powershell/helper.ps1: non-ASCII text without a UTF-8 BOM")
        self.write(rel, "\ufeffWrite-Host '\u2014'\r\n".encode("utf-8"))
        self.assertPasses()
        self.write(os.path.join("tests", "helper.sh"), b"#!/bin/sh\r\necho hi\r\n")
        self.assertFails("tests/helper.sh: has CRLF line endings")

    def test_one_query_claimed_by_two_skills(self):
        import json
        other = os.path.join("skills", "gh-safe-comment-edit", "evals", "trigger-evals.json")
        self.write(self.EVALS, json.dumps([{"query": "Watch  this PR", "should_trigger": True},
                                           {"query": "list my repos", "should_trigger": False}]).encode())
        self.write(other, json.dumps([{"query": "edit my comment", "should_trigger": True},
                                      {"query": "watch this pr", "should_trigger": True}]).encode())
        self.assertFails("also says this query should trigger it")
        # One skill saying yes and another saying no is a good negative, not a clash.
        self.write(other, json.dumps([{"query": "edit my comment", "should_trigger": True},
                                      {"query": "watch this pr", "should_trigger": False}]).encode())
        self.assertPasses()

    def test_untested_script_warns(self):
        self.write(os.path.join("skills", "gh-comment-watch", "scripts", "new_helper.py"), b"print(1)\n")
        self.assertIn("new_helper.py: no test file names this script", self.assertPasses())
        # A test in another encoding still counts, and the name search reports nothing itself.
        self.write(os.path.join("skills", "gh-comment-watch", "scripts", "test_watch_issue.py"),
                   "# coding: cp1252\n# caf\u00e9\nimport new_helper\n".encode("cp1252"))
        self.write(os.path.join("tests", "powershell", "sub", "a.Tests.ps1"), b"")
        self.write(os.path.join("tests", "powershell", "run-pester.ps1"),
                   "\ufeffInvoke-Pester # caf\u00e9\n".encode("utf-16-le"))
        self.assertNotIn("new_helper.py: no test file names", self.assertPasses())
        self.assertNotIn("no test file names this script", lint(HERE)[1])

    def test_virtualenv_tests_are_ignored(self):
        self.write(os.path.join("myenv", "pyvenv.cfg"), b"home = /usr\n")
        self.write(os.path.join("myenv", "lib", "test_thirdparty.py"), b"")
        self.write(os.path.join("venv", "test_other.py"), b"")
        self.assertPasses()

    EVALS = os.path.join("skills", "gh-comment-watch", "evals", "trigger-evals.json")

    def test_every_skill_keeps_to_the_pack_rules(self):
        # CLAUDE.md is stricter than the linter: only the two keys that every upload takes, the
        # Feedback section last, and trigger evals.
        for name in sorted(os.listdir(os.path.join(HERE, "skills"))):
            with self.subTest(skill=name):
                with open(os.path.join(HERE, "skills", name, "SKILL.md"), encoding="utf-8") as fh:
                    _, front, body = fh.read().split("---\n", 2)
                self.assertEqual(re.findall(r"^([\w-]+):", front, re.M), ["name", "description"])
                headings = re.findall(r"^#{1,6} .*", re.sub(r"^(```|~~~).*?^\1", "", body, flags=re.M | re.S), re.M)
                self.assertRegex(headings[-1], "^## Feedback")
                self.assertTrue(os.path.isfile(os.path.join(HERE, "skills", name, "evals", "trigger-evals.json")))


class InputFormsTest(unittest.TestCase):
    NAME = "name: demo\n"

    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="validate-test-")
        self.addCleanup(shutil.rmtree, self.root)
        os.makedirs(os.path.join(self.root, "skills", "demo", "references"))
        self.write("README.md", "`demo`")
        self.write("skills/demo/real.md", "x")
        # Both frontmatter readers: PyYAML (when installed, as in CI) and the built-in one.
        self.readers = {"default": True, "without PyYAML": False}

    def write(self, rel, data):
        p = os.path.join(self.root, *rel.split("/"))
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as fh:
            fh.write(data if isinstance(data, bytes) else data.encode("utf-8"))

    def verdict(self, fm=NAME + "description: Watch.", body="", pyyaml=True, feedback=True):
        # Every skill needs a Feedback heading; put it first so it is outside any fence in `body`.
        self.write("skills/demo/SKILL.md", "---\n" + fm + "\n---\n" + ("## Feedback\n" if feedback else "") + body)
        return lint(self.root, pyyaml)[1].replace(NO_PYYAML, "")

    def test_which_steps_run_a_test(self):
        # demo and two both have a test_a.py. A step runs the one in two; does any run the one in demo?
        self.write("README.md", "`demo` `two`")
        self.write("skills/two/SKILL.md", "---\nname: two\ndescription: Watch.\n---\n## Feedback\n")
        for skill in ("demo", "two"):
            self.write("skills/%s/scripts/test_a.py" % skill, "")
        self.write(".github/workflows/two.yml", "jobs:\n  a:\n    steps:\n      - run: python3 skills/two/scripts/test_a.py\n")
        folder = "skills/demo/scripts"
        steps = "jobs:\n  a:\n    steps:\n"
        lines = steps + "      - run: |\n          "
        unit = "      - run: python3 -m unittest test_a\n"
        by_name = "      - run: python3 -m unittest $TEST\n        working-directory: " + folder + "\n"
        defaults = "%sdefaults:\n%s  run:\n%s    working-directory: " + folder + "\n"
        matrix = "jobs:\n  a:\n    strategy:\n      matrix:\n        dir: [" + folder + "]\n"
        runs = (
            steps + unit + "        working-directory: " + folder + "\n",
            steps + unit + "        working-directory: " + folder + "/\n",
            steps + "      - run: python3 " + folder + "/test_a.py\n",
            lines + "cd " + folder + "\n          python3 -m unittest \\\n            test_a\n",
            # by the rest of its path, from a folder above
            steps + "      - run: python3 scripts/test_a.py\n        working-directory: skills/demo\n",
            steps + "      - run: cd skills/demo/ && python3 scripts/test_a.py\n",
            # in the folder of all steps, or in one from a matrix, also by way of env
            defaults % ("", "", "") + steps + unit,
            "jobs:\n  a:\n" + defaults % (("    ",) * 3) + "    steps:\n" + unit,
            matrix + "    steps:\n" + unit + "        working-directory: ${{ matrix.dir }}\n",
            matrix + "    steps:\n      - run: cd \"$DIR\" && python3 -m unittest test_a\n        env: {DIR: \"${{ matrix.dir }}\"}\n",
            matrix + "    env: {DIR: \"${{ matrix.dir }}\"}\n    steps:\n" + unit + "        working-directory: ${{ env.DIR }}\n",
            # from env: the folder, or the name of the test, for the workflow, the job or the step
            "env: {DIR: " + folder + "}\n" + steps + unit + "        working-directory: ${{ env.DIR }}\n",
            steps + "      - run: cd \"$DIR\" && python3 -m unittest test_a\n        env: {DIR: " + folder + "}\n",
            steps + "      - run: cd $env:DIR; python -m unittest test_a\n        env: {DIR: " + folder + "}\n",
            steps + "      - run: cd %DIR% && python -m unittest test_a\n        env: {DIR: " + folder + "}\n",
            lines + "Set-Location (Join-Path $env:GITHUB_WORKSPACE '" + folder + "')\n          python -m unittest test_a\n",
            "env: {TEST: test_a}\n" + steps + by_name,
            "jobs:\n  a:\n    env: {TEST: test_a}\n    steps:\n" + by_name,
            "jobs:\n  a:\n    strategy: {matrix: {test: [test_a]}}\n    steps:\n" + by_name.replace("$TEST", "${{ matrix.test }}"),
            steps + by_name + "        env: {TEST: test_a}\n",
            # the folder in two parts
            "jobs:\n  a:\n    strategy: {matrix: {skill: [demo, two]}}\n    steps:\n" + unit + "        working-directory: skills/${{ matrix.skill }}/scripts\n",
            steps + "      - run: cd scripts && python3 -m unittest test_a\n        working-directory: skills/demo\n",
            lines + "(cd skills/two && ls)\n          pushd skills/demo\n          cd scripts\n          python3 -m unittest test_a\n",
            lines + "cd skills/demo\n          (cd references && ls)\n          (cd scripts && python3 -m unittest test_a)\n",
            # the ways to enter it, and where a repo checked out with path: pack has it
            steps + "      - run: cd " + folder + "; python3 -m unittest test_a\n",
            lines + "Set-Location -LiteralPath '" + folder + "'\n          python -m unittest test_a\n",
            lines + "cd /d skills\\demo\\scripts\n          python -m unittest ^\n            test_a\n",
            lines + "chdir " + folder + "\n          python -m unittest test_a\n",
            lines + "sl " + folder + "\n          python -m unittest test_a\n",
            lines + "Set-Location (Join-Path (Get-Location) '" + folder + "')\n          python -m unittest test_a\n",
            lines + "cd skills\n" + "".join("          (cd s%d && ls)\n" % i for i in range(12)) + "          (cd demo/scripts && python3 -m unittest test_a)\n",
            steps + unit + "        working-directory: pack/" + folder + "\n",
            steps + unit + "        env: {PYTHONPATH: " + folder + "}\n",
            lines + "export PYTHONPATH=" + folder + "\n          python3 -m unittest test_a\n",
            # other ways to write its path, and other programs that run it
            steps + "      - run: python skills\\demo\\scripts\\test_a.py\n",
            steps + unit + "        working-directory: .\\skills\\demo\\scripts\n",
            steps + "      - run: python3 ../../demo/scripts/test_a.py\n        working-directory: skills/two/scripts\n",
            steps + "      - run: python3 skills/{demo,two}/scripts/test_a.py\n",
            steps + "      - run: python3 skills/*/scripts/test_a.py\n",
            steps + "      - run: python3 skills/d?mo/scripts/test_a.py\n",
            steps + "      - run: cd skills/[d]emo/scripts && python3 -m unittest test_a\n",
            steps + "      - run: python3 -m unittest scripts.test_a\n        working-directory: skills/demo\n",
            steps + "      - run: python3 -m unittest discover -s " + folder + " -p test_a.py\n",
            *(steps + "      - run: " + program + " " + folder + "/test_a.py\n" for program in (
                "py -3", "python3-dbg", "pypy3", "pytest -q", "uv run", "coverage run", "sudo -u me $EXE -m unittest", "${{ matrix.python }}", "${{ steps.a.outputs.python-path }}", "$RUN", "${{ matrix.exe }}")),
            *(lines + program + " " + folder + "/test_a.py\n" for program in (
                "ls; \"$RUN\"", "A=1; (${RUN}", "for exe in python3; do $exe", "if true; then $RUN", "& $exe", "%EXE%")),
            *(lines + before + " $EXE " + folder + "/test_a.py\n" for before in (
                "{", "if", "elif", "else", "while", "until", "if !", "echo y |", "sudo", "env A=1", "A=1 B=", "time", "timeout 1.5", "nice -n 5",
                "nohup", "exec", "eval", "call", "bash -c", "sh -c", "xvfb-run -a")),
            steps + "      - run: bash -c \"$EXE " + folder + "/test_a.py\"\n",
            "jobs:\n  a:\n    strategy: {matrix: {cmd: [python3 " + folder + "/test_a.py]}}\n    steps:\n      - run: timeout 600 ${{ matrix.cmd }}\n",
            # its name is in another line than the program
            lines + "$a = '-v', '" + folder + "/test_a.py'\n          python @a\n",
            lines + "echo " + folder + "/test_a.py |\n            xargs python3\n",
            lines + "xargs python3 <<EOF\n          " + folder + "/test_a.py\n          EOF\n",
            steps + "      - uses: some/retry@v1\n        with:\n          command: python3 " + folder + "/test_a.py\n",
            # in quotes, a # starts no comment
            lines + "echo \"step # 4\"; python3 " + folder + "/test_a.py\n",
            lines + "echo 'step # 4'; python3 " + folder + "/test_a.py\n")
        does_not = (
            "on:\n  push:\n    paths:\n      - " + folder + "/test_a.py\njobs: {}\n",  # named, but not run
            steps + "      - run: ruff check python/ my-python " + folder + "/test_a.py\n",
            lines + "cat TEST\n          python3 x.py; cat TEST && python3 x.py || cat TEST\n".replace("TEST", folder + "/test_a.py"),
            lines + "python3 $DIR/my-test_a.py\n          python3 $DIR/test_ab.py\n        env: {DIR: " + folder + "}\n",
            lines + "cd " + folder + "\n          # python3 -m unittest test_a\n",
            lines + "echo \"step 4\"  # python3 " + folder + "/test_a.py\n",
            lines + "echo it\\'s 4  # it's python3 " + folder + "/test_a.py\n",
            lines + "$test = '" + folder + "/test_a.py'\n          echo $test\n",
            lines + "$env:TESTS += '" + folder + "/test_a.py'\n          echo $env:TESTS\n",
            lines + "TEST=$GITHUB_WORKSPACE/" + folder + "/test_a.py\n          echo $TEST\n",
            lines + "ruff check --config=$CFG " + folder + "/test_a.py\n",
            lines + "echo \"test=${ROOT}/" + folder + "/test_a.py\" >> $GITHUB_OUTPUT\n",
            # another step is in its folder; the rest of its path, but from another skill
            "jobs:\n  a:\n" + defaults % (("    ",) * 3) + "    steps:\n      - run: ls\n",
            steps + "      - run: python3 scripts/test_a.py\n        working-directory: skills/two\n",
            # the step, the job or the file names the folder, but what it runs is the other test
            lines + "python3 -m compileall -q skills/demo\n          python3 skills/two/scripts/test_a.py\n",
            lines + "ls " + folder + "\n          python3 skills/two/scripts/test_a.py\n",
            lines + "{ python3 skills/two/scripts/test_a.py; }\n",
            lines + "cd skills/two/scripts\n          python3 -m unittest test_a\n          cd ../../demo/scripts\n",
            matrix + "    steps:\n      - run: shellcheck ${{ matrix.dir }}/*.sh\n" + unit + "        working-directory: skills/two/scripts\n",
            "env: {DIR: " + folder + "}\n" + lines + "cd skills/two/scripts\n          python3 -m unittest test_a | tee $LOG\n"
            "          python3 -m unittest test_a > $LOG\n")
        for text in runs + does_not:
            self.write(".github/workflows/other.yml", text)
            for reader, pyyaml in self.readers.items():
                with self.subTest(text=text, reader=reader):
                    out = self.verdict(pyyaml=pyyaml)
                    if text in runs:
                        self.assertEqual(out, "OK: 2 skills valid.\n")
                    else:
                        self.assertIn(folder + "/test_a.py: not run by any workflow", out)
        # tests/test_b.py is no skills/two/tests/test_b.py that was checked out somewhere else.
        for rel in ("tests/test_b.py", "skills/two/tests/test_b.py"):
            self.write(rel, "")
        self.write(".github/workflows/other.yml", runs[2] + "      - run: python3 skills/two/tests/test_b.py\n")
        for reader, pyyaml in self.readers.items():
            with self.subTest(reader=reader):
                self.assertEqual(self.verdict(pyyaml=pyyaml).count("not run by any workflow"), 1)

    def test_name_that_no_other_test_has_is_enough(self):
        # From a wrong folder the step fails, and CI shows that. So any way to enter the right one will do.
        for rel in ("skills/demo/scripts/test_v.py", "test_r.py"):
            self.write(rel, "")
        folder, unit = "skills/demo/scripts", "python3 -m unittest test_v"
        steps = "jobs:\n  a:\n    steps:\n      - run: python3 pack/test_r.py\n"  # checked out with path: pack
        for text, wanted in (
                ("      - uses: some/xvfb@v1\n        with:\n          run: " + unit + "\n          working-directory: " + folder + "\n", True),
                ("      - run: |\n          python3 x.py; cat " + folder + "/test_v.py\n          # " + unit + "\n", False),
                ("      - run: ls " + folder + "\n", False)):
            self.write(".github/workflows/ci.yml", steps + text)
            for reader, pyyaml in self.readers.items():
                with self.subTest(text=text, reader=reader):
                    out = self.verdict(pyyaml=pyyaml)
                    self.assertEqual(out.count("not run by any workflow"), 0 if wanted else 1, out)

    def test_pester_file_named_by_a_variable(self):
        self.write("skills/demo/scripts/a.Tests.ps1", "")
        for values, wanted in (("matrix: {suite: [skills/demo/scripts/a.Tests.ps1]}", "OK: 1 skills valid.\n"),
                               ("matrix: {suite: [b.Tests.ps1]}", "a.Tests.ps1: not run by any workflow")):
            self.write(".github/workflows/ci.yml", "jobs:\n  a:\n    strategy: {" + values + "}\n    steps:\n"
                       "      - run: Invoke-Pester ${{ matrix.suite }}\n")
            for reader, pyyaml in self.readers.items():
                with self.subTest(values=values, reader=reader):
                    self.assertIn(wanted, self.verdict(pyyaml=pyyaml))

    def test_dollar_and_digit_in_the_body(self):
        # Claude Code puts the words typed after /demo there.
        for body, line, found in (("Fable costs $8/$40.", 6, "$8 $4"), ("| $0.10 |", 6, "$0"), ("It said $4,225.", 6, "$4"),
                                  ("```\nawk '{print $1}'\n```", 7, "$1"), ("`$1`", 6, "$1"), ("\\\\$1", 6, "$1")):
            with self.subTest(body=body):
                self.assertIn("SKILL.md:%d: %s: " % (line, found), self.verdict(body=body))
        self.write("skills/demo/references/prices.md", "Fable costs $8.")  # not a body: nothing is replaced in it
        for body in ("Fable costs \\$8.", "8 USD", "awk '{print $(1)}'", "echo ${1} $_ $? $x1", "[a](references/prices.md)"):
            with self.subTest(body=body):
                self.assertEqual(self.verdict(body=body), "OK: 1 skills valid.\n")

    def test_valid_frontmatter(self):
        for fm in ("name: demo # must match the folder\ndescription: Watch.",
                   self.NAME + "description: Watch.\nlicense: MIT # SPDX id: MIT",
                   self.NAME + "description: Watch.\n  # a comment: on its own line\nlicense: MIT",
                   self.NAME + 'description: "Watch a\nthread."',
                   self.NAME + 'description: "%s\n  #"' % ("x" * 1022),  # 1,024 characters: the # is one of them
                   self.NAME + "description: Watch:\u00a0a thread.",
                   self.NAME + "description: Watch.\nallowed-tools:\n- Read\n- Grep",
                   "name: demo\n# a comment: with a colon\ndescription: Watch.",
                   self.NAME + 'description: "Watch: all of it." # keep it short',
                   self.NAME + 'description: "Watch a\n  thread."',
                   self.NAME + 'description: "Say \\"hi\\" to C:\\\\Users."',
                   self.NAME + "description: 'It''s a thread.'",
                   self.NAME + "description: 'It''s a thread.'\n  ",
                   self.NAME + "description: >+\n  Watch: a thread.",
                   self.NAME + "description: >- # folded\n  Watch.\n  # not a comment here",
                   self.NAME + "description: |2\n  Watch.\n# a comment again: here\nlicense: MIT",
                   self.NAME + "description: Use when writing a session handoff.",
                   self.NAME + "description: See http://example.com/#top and C:\\Users.",
                   self.NAME + "description: Watch.\nmetadata: # extra\n  version: 1.0",
                   self.NAME + 'description: Watch.\nallowed-tools: # list\n- "Bash(git: *)"',
                   self.NAME + 'description: Watch.\nallowed-tools: [Read, "Bash(git: *)"]',
                   self.NAME + "description: Watch.\nwhen_to_use: Use when a thread changes.\nlicense : MIT",
                   self.NAME + "description: Watch.\ncompatibility: Needs gh\ndisable-model-invocation: true",
                   self.NAME + "description: Old\ndescription: New",
                   self.NAME + 'description: "Old"\ndescription: New',
                   self.NAME + 'description: "%s"' % ('\\"' * 1024),
                   # Between double quotes \ escapes and '' is two characters; between single
                   # quotes it is the other way round.
                   self.NAME + 'description: "%s"' % ("\\u00e9" * 1024),
                   self.NAME + 'description: "%s"' % ("a" * 1022 + "''"),
                   self.NAME + "description: '%s'" % ("a" * 1022 + '\\"'),
                   self.NAME + 'description: "%s"' % ("\\e" * 512 + "\\x41" * 512),
                   self.NAME + 'description: "a\\\tb"',
                   # A \ at a line end joins the lines. Two of them are one \, and \ before a
                   # space is that space: the line break then counts as a space, as it always does.
                   self.NAME + 'description: "%s\\\n  %s"' % ("a" * 1000, "a" * 24),
                   self.NAME + 'description: "%s\\\\\n  %s"' % ("a" * 1000, "b" * 22),
                   self.NAME + 'description: "%s\\ \n  b"' % ("a" * 1021),
                   self.NAME + 'description: "Watch."#c',
                   self.NAME + 'description:\n  "Watch: a thread." # on the next line',
                   # An anchor, and aliases that refer back to one.
                   self.NAME + "description: &summary Watch a thread.",
                   self.NAME + "description: &d !!str >-\n  Watch: a thread.",
                   self.NAME + "description: !!str &d Watch a thread.",
                   self.NAME + "description: >-\n  [beta] Watch: a thread.",
                   self.NAME + "license: &s Watch a thread.\ndescription: *s # the same text",
                   "name: &n demo\ndescription: *n",
                   # An alias to a nested value, or to one that starts below its key, is left to PyYAML.
                   self.NAME + "metadata:\n  summary: &s Watch a thread.\ndescription: *s",
                   self.NAME + "license: &s\n  Watch a thread. # <x>\ndescription: *s",
                   "metadata:\n  id: &n demo\nname: *n\ndescription: Watch."):
            for reader, pyyaml in self.readers.items():
                with self.subTest(fm=fm[:90], reader=reader):
                    self.assertEqual(self.verdict(fm, pyyaml=pyyaml), "OK: 1 skills valid.\n")

    def test_broken_frontmatter(self):
        for fm, problem in ((self.NAME + 'description: "Watch. # note', "not valid YAML"),
                            # YAML starts a comment at " #" and drops the rest of the description.
                            (self.NAME + "description: Watch PR #12 and reply.", "' #'"),
                            (self.NAME + "description: Watch a thread\n  and PR #12 too.", "' #'"),
                            (self.NAME + "description:\n  Watch PR #12 and reply.", "' #'"),
                            (self.NAME + "description: Watch\n\n  PR #12 too.", "' #'"),
                            (self.NAME + '"description": Watch PR #12 too.', "' #'"),
                            (self.NAME + "description: !!str Watch PR #12 too.", "' #'"),
                            (self.NAME + "description: Watch.\nlicense: MIT: Expat", "not valid YAML"),
                            (self.NAME + 'description: "Watch\n  # <tag> too."', "contains < or >"),  # no comment in quotes
                            # Only an indented line carries a plain or block value on.
                            (self.NAME + "description: Watch a thread\nand more text here", "not valid YAML"),
                            (self.NAME + "description: >-\nWatch.", "not valid YAML"),
                            (self.NAME + "description:\nWatch a thread.", "not valid YAML"),
                            (self.NAME + "description: Watch.\n- item", "not valid YAML"),
                            (self.NAME + 'description: "Say "hi" now"', "not valid YAML"),
                            (self.NAME + "description: 'It's bad'", "not valid YAML"),
                            (self.NAME + 'description: "Fixes C:\\Users paths."', "not valid YAML"),
                            (self.NAME + "description: Watch it. Triggers: a, b.", "not valid YAML"),
                            (self.NAME + "description: Use when:", "not valid YAML"),
                            (self.NAME + "description: **Important**: watch.", "not valid YAML"),
                            (self.NAME + "description: [beta] Watch.", "not valid YAML"),
                            (self.NAME + "description: [beta]", "not valid YAML"),
                            (self.NAME + "description: >--\n  Watch.", "not valid YAML"),
                            (self.NAME + 'description: "Old\ndescription: New', "not valid YAML"),
                            (self.NAME + 'description: ""', "empty description"),
                            (self.NAME + "description: # todo", "empty description"),
                            (self.NAME + "description: >+\n  Watch <tag>.", "contains < or >"),
                            (self.NAME + 'description: "Fires when a > b."', "contains < or >"),
                            (self.NAME + "description: Not for audio (windows-audio-endpoints).", "unshipped skill"),
                            (self.NAME + 'description: "%s"' % ("x" * 1025), "1025 chars"),
                            ("name: other # demo\ndescription: Watch.", "does not match folder"),
                            ("description: Watch.", "does not match folder"),
                            (self.NAME + 'description: "%s"' % ("a" * 1023 + "''"), "1025 chars"),
                            (self.NAME + "description: '%s'" % ("a" * 1023 + '\\"'), "1025 chars"),
                            (self.NAME + 'description: "%s"' % ("\\u00e9" * 1025), "1025 chars"),
                            (self.NAME + 'description:\n  "%s"' % ("a" * 1025), "1025 chars"),
                            (self.NAME + 'description: >-\n  "%s\\\n  %s' % ("a" * 1000, "a" * 22), "1025 chars"),
                            (self.NAME + 'description: "%s"' % ("\\e" * 512 + "\\x41" * 513), "1025 chars"),
                            (self.NAME + 'description: "%s\\\\\n  %s"' % ("a" * 1000, "b" * 23), "1025 chars"),
                            (self.NAME + 'description: "%s\\ \n  b"' % ("a" * 1022), "1025 chars"),
                            (self.NAME + "description: >-\n  " + "a" * 1000 + "\n  # " + "b" * 22, "1025 chars"),
                            (self.NAME + 'description: "\\UFFFFFFFF"', "not valid YAML"),
                            (self.NAME + 'description: "\\x\u0663\u0663"', "not valid YAML"),
                            # A number too long to print: an error, not a traceback.
                            (self.NAME + "description: 0x" + "f" * 3600, "description"),
                            (self.NAME + "description: !!int", "not valid YAML"),
                            (self.NAME + "description: *nope", "not valid YAML"),
                            (self.NAME + "license: &summary Watch.\ndescription: *s", "not valid YAML"),
                            (self.NAME + "license: R&D\ndescription: *D", "not valid YAML"),
                            (self.NAME + "license: &s Watch.\ndescription: &t *s", "not valid YAML"),
                            (self.NAME + "license: &s Watch.\ndescription: !!str *s", "not valid YAML"),
                            (self.NAME + "license: &s <b>\ndescription: *s", "contains < or >"),
                            (self.NAME + "description: *later\nlicense: &later Watch.", "not valid YAML"),
                            (self.NAME + "description: &a &b Watch.", "not valid YAML"),
                            (self.NAME + "description: &caf\u00e9 Watch.", "not valid YAML"),
                            (self.NAME + "license: &s Watch.\nmodel: &s Again.\ndescription: Watch.", "not valid YAML"),
                            (self.NAME + "allowed-tools: &t [a, b]\ndescription: *t", "not valid YAML"),
                            ("name: &n other\ndescription: Watch.", "does not match folder")):
            for reader, pyyaml in self.readers.items():
                with self.subTest(fm=fm[:90], reader=reader):
                    self.assertIn(problem, self.verdict(fm, pyyaml=pyyaml))

    def test_missing_frontmatter(self):
        for text in ("# Demo\n## Feedback\n", "---\nname: demo\ndescription: Watch.\n## Feedback\n", "\n---\nname: demo\ndescription: Watch.\n---\n## Feedback\n"):
            self.write("skills/demo/SKILL.md", text)
            for reader, pyyaml in self.readers.items():
                with self.subTest(text=text, reader=reader):
                    self.assertIn("SKILL.md: missing YAML frontmatter", lint(self.root, pyyaml)[1])

    def test_says_when_the_frontmatter_is_only_partly_checked(self):
        self.verdict()
        self.assertEqual(lint(self.root, pyyaml=False), (0, NO_PYYAML + "OK: 1 skills valid.\n"))

    def test_unknown_keys_warn_but_pass(self):
        fm = self.NAME + 'description: Watch.\ni18n: true\nfoo.bar: 1\n"a:b": 2\nallowed_tools: Read\nlicense : MIT'
        for reader, pyyaml in self.readers.items():
            with self.subTest(reader=reader):
                out = self.verdict(fm, pyyaml=pyyaml)
                self.assertTrue(out.endswith("OK: 1 skills valid. 4 warning(s).\n"), out)
                self.assertIn("unknown frontmatter key 'i18n'", out)
                self.assertIn("unknown frontmatter key 'a:b'", out)
                self.assertIn("unknown frontmatter key 'allowed_tools'; did you mean 'allowed-tools'?", out)
                out = self.verdict(self.NAME + "description: Watch.\nwhen-to-use: x", pyyaml=pyyaml)
                self.assertIn("did you mean 'when_to_use'?", out)

    def test_length_warnings(self):
        out = self.verdict(body="line\n" * 496)  # 501 lines in all
        self.assertIn("501 lines; keep SKILL.md under 500", out)
        self.assertIn("OK", out)
        self.assertEqual(self.verdict(body="line\n" * 495), "OK: 1 skills valid.\n")
        fm = self.NAME + "description: %s\nwhen_to_use: %s" % ("d" * 1000, "w" * 537)
        for reader, pyyaml in self.readers.items():
            with self.subTest(reader=reader):
                out = self.verdict(fm, pyyaml=pyyaml)
                self.assertIn("description + when_to_use is 1537 chars", out)
                self.assertIn("OK", out)
                self.assertEqual(self.verdict(fm[:-1], pyyaml=pyyaml), "OK: 1 skills valid.\n")

    def test_compatibility_limit(self):
        for reader, pyyaml in self.readers.items():
            with self.subTest(reader=reader):
                self.assertIn("compatibility is 501 chars", self.verdict(self.NAME + "description: W.\ncompatibility: " + "x" * 501, pyyaml=pyyaml))

    def test_feedback_heading(self):
        for body in ("Feedback welcome.\n", "see ## Feedback\n",
                     "#`x` Feedback\n", "## `x` Feedback\n"):  # inline code is no space behind the "#", and no part of the word
            with self.subTest(body=body):
                self.assertIn('SKILL.md: no "Feedback" heading (the README', self.verdict(feedback=False, body=body))
        self.assertIn('no "Feedback" heading', self.verdict(feedback=False, body="```\n## Feedback\n```\n"))
        self.assertEqual(self.verdict(feedback=False, body="# Watch\n\n### feedback (optional)\n"), "OK: 1 skills valid.\n")

    def test_feedback_heading_in_what_may_be_code(self):
        # Where the linter can't tell code from text it checks the links, but counts no heading:
        # a sample of the heading in what some Markdown reader shows as code is no Feedback section.
        # The error names the line of the last such sample, the earlier ones (`also`) and, if it
        # comes before the last, the line from which the linter can't tell (`lost`). The body
        # starts on line 5 of the file.
        outline = "".join(" " * 2 * n + "- x\n" for n in range(10))
        twice = "".join(f"{n}. a\n" + "".join(" " * (len(str(n)) + 2 + 2 * k) + "- x\n" for k in range(4)) for n in (1, 10))
        for body, line, lost, also in (
                ("```\n## Feedback\n```\n", 6, 0, ""),                             # a code block for every reader
                ("```\n## Feedback\n", 6, 0, ""),                                  # nothing closes the block
                ("  ```\n## Feedback\n```\n", 6, 0, ""),                           # the fence is indented, its end is not
                ("1. step\n   ```\n   code\n```\n\n## Feedback\n", 10, 0, ""),     # the list item ends the block, so "```" opens one
                ("10. a\n    ```\n    code\n  ```\n## Feedback\n", 9, 0, ""),      # so does a fence left of the item's text
                ("<div>\n## Feedback\n</div>\n", 6, 0, ""), ("<!--\n## Feedback\n-->\n", 6, 0, ""),
                ("  <div>\n## Feedback\n", 6, 0, ""),                              # indented, but in no list item
                ("<search>b\n## Feedback\n```\nw\n", 6, 0, ""),                    # the fence that can't be placed comes later
                ("<div>\n```\n## Feedback\n```\n", 7, 0, ""),                      # in an HTML block a fence is none
                ("<pre>\n</style>\n<div>\n</pre>\n## Feedback\n", 9, 0, ""),       # it ends at the first end tag, and <div> starts one
                ("1 w\n<br>\n<pre>\n\n## Feedback\n", 9, 0, ""),                   # <br> may start a block or not: <pre> does in either case
                ("> <!--\n<pre>\n-->\n## Feedback\n", 8, 0, ""),                    # the comment ended with its quote: <pre> starts a block
                ("- a\n  <!--\n<pre>\n-->\n## Feedback\n", 9, 0, ""),              # and with its list item,
                ("1. <details\n<pre>\n\n## Feedback\n", 8, 0, ""),                  # behind a list marker too
                ("    <!--\n<pre>\n-->\n## Feedback\n", 8, 0, ""),                  # 4 columns in, a comment is code
                ("<div> | x\n---|---\n<pre>\n\n## Feedback\n", 9, 0, ""),          # <div> is in a table for markdown-it
                ("<search>b\n<pre>\n\n## Feedback\n", 8, 0, ""), ("<source src=a>b\n<pre>\n\n## Feedback\n", 8, 0, ""),
                ("<search>b\n<!--\n\n<div>\n-->\n## Feedback\n", 10, 0, ""),      # HTML for one parser: the other starts a block in it
                ("<pre\xa0\n<div>\n</pre>\n## Feedback\n", 8, 0, ""),              # so with a tag name that only one of them ends there
                ("<lin\u212a>\n```\n\n## Feedback\n", 8, 6, ""),                   # a Kelvin sign is no "k": that is no <link> tag
                ("<div class=a>text\n## Feedback\n", 6, 0, ""), ("</details>x\n## Feedback\n", 6, 0, ""),  # tags that start HTML
                ('<img src="a.png" alt="<b>">\n## Feedback\n', 6, 0, ""),        # any tag that has the line to itself does
                ("<source src=a>b\n## Feedback\n", 6, 0, ""), ("<search>b\n## Feedback\n", 6, 0, ""),  # for one parser each
                ("<search>b\n```\n## Feedback\n```\n", 7, 6, ""),                  # so the fence may be one or not
                ("```\ncode\n```\n\n<search>b\n```\n## Feedback\n```\n", 11, 10, ""),  # the same below a block that is dropped
                ("> ```\n> code\n<search>b\n```\n## Feedback\n```\n", 9, 8, ""),   # and below one that ends with its quote
                ("- a\n# h\n  ```\n## Feedback\n```\n", 8, 7, ""),                 # the list item may hold the fence: it does not
                ("w\n\n    ```\n```\n## Feedback\n", 9, 0, ""),                     # indented code: the fence below it opens a block
                ("> - a\n\n    ```\n```\n## Feedback\n", 9, 7, ""),                 # so below a list item in a quote, which may hold it
                ("<!DOCTYPE html\n## Feedback\n", 6, 0, ""),                       # a declaration ends at a ">"
                ("<hr>\n## Feedback\n\n```\n## Feedback\n```\n", 9, 0, "6"),       # two samples, and the first may be the heading
                ("```\n## Feedback\n```\n```\n## Feedback\n```\n<div>\n## Feedback\n", 12, 0, "6, 9"),
                ("## Feedback | x\n---|---\n", 5, 0, ""),                          # the header row of a table, for markdown-it
                ("## Feedback | x |\n---|---\n", 5, 0, ""), ("## Feedback | x\n   |---|---|\n", 5, 0, ""),  # so with pipes at the ends
                ("## Feedback \\| x | y\n--- | ---\n", 5, 0, ""),                  # a pipe behind a backslash divides nothing,
                ("## Feedback \\| x\n---\n", 5, 0, ""),                            # so this is one cell above one
                ("## Feedback | x |\xa0\n---|---\n", 5, 0, ""),                    # white space that not every version takes off,
                ("## Feedback | x |\ufeff\n---|---\n", 5, 0, ""),                  # as JavaScript does a byte order mark
                ("> > -\tw\n```\n## Feedback\n```\n", 7, 5, ""),                   # below a tab that parsers place differently
                ("- - - - - - - - - - x\n\n## Feedback\n", 7, 5, ""),              # markdown-it reads nothing below 10 lists in each other
                ("- - - - - a\n          - - - - - b\n\n## Feedback\n", 8, 6, ""),  # 5 that are open and 5 that the line starts
                (outline + "\n## Feedback\n", 16, 14, "")):                        # nor if each of them starts on a line of its own
            with self.subTest(body=body):
                want = f'skills/demo/SKILL.md:{line}: no "Feedback" heading that every Markdown reader shows: this line'
                want += f" (and line{'s' * (',' in also)} {also})" * bool(also) + " may be read as code, raw HTML or part of a table"
                want += f" (from line {lost} on the linter cannot tell: look there for " if lost else "\n"
                self.assertIn(want, self.verdict(feedback=False, body=body))
        # The lines are counted from the top of the file, whatever the length of the frontmatter.
        out = self.verdict(self.NAME + "description: >-\n  Watch\n  it.", feedback=False, body="<search>b\n```\n## Feedback\n```\n")
        self.assertIn('SKILL.md:9: no "Feedback" heading', out)
        self.assertIn("(from line 8 on the linter cannot tell", out)
        for body in ("```\ncode\n```\n\n## Feedback\n", "- step\n\n  ```\n  code\n  ```\n\n## Feedback\n",
                     "> ```\n> code\n## Feedback\n",                                # the quote ends, and the block with it
                     "- a\n  ```\n  code\nb\n\n## Feedback\n",                      # so does the list item
                     "* a\n\n    ```bash\n    npm i\n   ```\n\n## Feedback\n",       # a fence that is left of the first, but in the item
                     "  ```\ncode\n```\n\n## Feedback\n",                           # the fence is indented, its end is not
                     "x\n    ```\n## Feedback\n```\n",                              # no fence: it carries on the paragraph
                     "<div>\n</div>\n\n## Feedback\n", "<pre>x</pre>\n## Feedback\n", "| a | b |\n|---|---|\n## Feedback\n",
                     "<https://example.com>\n## Feedback\n", '<a id="feedback"></a>\n## Feedback\n',  # no HTML block starts so
                     "<kbd>Ctrl</kbd> + C\n## Feedback\n", '<a id="x"></a>\n```\ncode\n```\n## Feedback\n',
                     "<progress value=1></progress> done\n## Feedback\n",           # "p" is not the tag's whole name
                     "<! x\n## Feedback\n",                                         # no declaration without a letter
                     "<!--\n<pre>\n-->\n## Feedback\n", "<pre>\n<div>\n</pre>\n## Feedback\n",  # a tag in an HTML block starts none
                     "<details>\n<summary>x</summary>\n```\ncode\n```\n</details>\n\n## Feedback\n",  # nor does a fence
                     "<pre>\n</style>\n## Feedback\n",                             # a raw-text block ends at any of the four end tags
                     "<DIV>\n<Pre>\n\n## Feedback\n",                               # in capitals too
                     "> <div>\n## Feedback\n", "> <!--\n## Feedback\n",             # HTML ends with its quote,
                     "- <div>\n## Feedback\n", "- a\n  <div>\n## Feedback\n",       # and with its list item
                     "- a\nb\n    <div>\n## Feedback\n",                           # 4 columns in, it is in one or is no HTML
                     "- - - - - - - - - x\n\n## Feedback\n", "> - - - - - - - - - - x\n\n## Feedback\n",  # 9 lists; 10 in a quote
                     "- - - - - a\n          - - - - b\n\n## Feedback\n",          # 5 that are open and 4 more
                     twice + "\n## Feedback\n",                                   # 10 list items, but only 5 in each other,
                     twice + " " * 12 + "w\n\n## Feedback\n",                       # and a line that starts none
                     "    ~~~\n\n## Feedback\n", "- a\n\n      ~~~\n  more\n\n## Feedback\n",  # indented code is no fence
                     "## Feedback | Questions\n---\n", "## Feedback | \u00dcn\u00ef\n---\n",  # no table: the rule has one cell, the row two
                     "## Feedback | x | \n---|---|---\n",                           # or the ruler three, and a space ends the row
                     "## Feedback | x\n---||---\n",                               # nor if the ruler has an empty cell in the middle,
                     "## Feedback | x\n--- | -:- \n", "## Feedback | x\n---|:\n",   # or one that is not dashes between colons,
                     "## Feedback | x\n    ---|---\n",                            # or one that is indented code,
                     "## Feedback | x\n- | -\n", "## Feedback |\n-\n"):           # or a list item
            with self.subTest(body=body):
                self.assertEqual(self.verdict(feedback=False, body=body), "OK: 1 skills valid.\n")

    def test_feedback_heading_under_a_tag(self):
        # One tag that has a line to itself starts an HTML block, which holds a heading straight
        # under it. Not under the text of a paragraph: the tag carries that on. The text must be
        # known for one: it starts in the first column with a letter, after a blank line, a code
        # block or a heading, in no quote and no list item.
        for body in ('Some text\n<img src="x.png">\n## Feedback\n', "# Title\nSome text\n<br>\n## Feedback\n",
                     "w\n   more\n<br>\n</span>\n## Feedback\n", "```\nx\n```\nw\n<br>\n## Feedback\n"):
            with self.subTest(body=body):
                self.assertEqual(self.verdict(feedback=False, body=body), "OK: 1 skills valid.\n")
        for body in ("<br>\n## Feedback\n", "# Title\n<br>\n## Feedback\n",          # no text above the tag,
                     "w\n\n<br>\n## Feedback\n", "w\n```\nx\n```\n<br>\n## Feedback\n",  # or a blank line or a code block between
                     "w\n<div>\n## Feedback\n", "w\n<pre>\n## Feedback\n",           # these tags start a block under text too
                     # Text that is or may be in a list item or a quote: GitHub's parser starts a block under it.
                     "- a\nw\n<br>\n## Feedback\n", "- a\n\n  w\n<br>\n## Feedback\n", "> w\n<br>\n## Feedback\n",
                     "- a\n#b\nw\n<br>\n## Feedback\n", "- a\n####### b\nw\n<br>\n## Feedback\n",  # so under what is no heading,
                     "- a\n      # b\nw\n<br>\n## Feedback\n",                       # or is text of the list item
                     "[a]: b\n<br>\n## Feedback\n",                                  # a link definition is no paragraph for markdown-it
                     "<!X\n\ni>\n<br>\n## Feedback\n",                               # "i>" ends an HTML block
                     "w\n- <br>\n  x\n<br>\n## Feedback\n"):                         # behind a marker the tag starts a block, with x in it
            with self.subTest(body=body):
                want = f'SKILL.md:{4 + body.count(chr(10))}: no "Feedback" heading that every Markdown reader shows'
                self.assertIn(want, self.verdict(feedback=False, body=body))
        # What one tag is: each of these is one for a parser, and so starts a block. The last four
        # hold white space that is not ASCII where only some versions of markdown-it take it for
        # white space, in JavaScript a byte order mark too: there any text up to a ">" counts.
        for tag in ("<x a=b>", "<x a='b' />", "</x >", "<x a = b>", "<x _a>", "<x :a>", "<x a.b-c:d_e1>", '<x a="b>c">', "<x a=b/>",
                    "<x-y1>", "<x a=b c>", "<x> ", "<x\x0ba>", "<x a>\x0b", "<x a=b\xa0@>", "<br>\xa0",
                    "<x\xa0a>", '<x\xa0a="b>c">', "<x\ufeffa>", "<x a>\ufeff"):
            with self.subTest(tag=tag):
                self.assertIn('SKILL.md:6: no "Feedback" heading that every Markdown reader shows',
                              self.verdict(feedback=False, body=tag + "\n## Feedback\n"))
        # And each of these is none, so the line is text.
        for tag in ("<x @>", "<x a=b=c>", '<x a="1"b="2">', "<x a=`b`>", "</x a>", "<x 1a>", "<x a=>", "<x/ >", "<x_y>", '<x a=b"c>',
                    "</x/>", "<x .a>", "<x.\xa0>", "<kbd>Ctrl</kbd>\xa0+ C"):
            with self.subTest(tag=tag):
                self.assertEqual(self.verdict(feedback=False, body=tag + "\n## Feedback\n"), "OK: 1 skills valid.\n")

    def test_feedback_heading_is_the_section_not_a_topic(self):
        for heading in ("## Feedback", "## Feedback (optional)", "### feedback ##", "## Feedback & bugs"):
            with self.subTest(heading=heading):
                self.assertEqual(self.verdict(body=heading + "\nx\n", feedback=False), "OK: 1 skills valid.\n")
        for heading in ("## Feedback loops in hook design", "### Feedback-driven retries"):
            with self.subTest(heading=heading):
                self.assertIn('no "Feedback" heading', self.verdict(body=heading + "\nx\n", feedback=False))

    def test_names(self):
        for name, problem in (("my--helper", "breaks the naming rule"), ("My-helper", "breaks the naming rule"),
                              ("x" * 65, "breaks the naming rule"), ("claude-helper", "uses a reserved word"),
                              ("h2-o", None), ("x" * 64, None)):
            with self.subTest(name=name):
                self.write("README.md", "`demo` `%s`" % name)
                self.write("skills/%s/SKILL.md" % name, "---\nname: %s\ndescription: W.\n---\n## Feedback\n" % name)
                out = self.verdict()
                shutil.rmtree(os.path.join(self.root, "skills", name))
                if problem:
                    self.assertIn(problem, out)
                else:
                    self.assertEqual(out, "OK: 2 skills valid.\n")

    def test_personal_text(self):
        for body in ("Open C:\\Users\\<you>\\x, C:/Users/[name]/x, /home/you/x, /Users/$USER/x, %USERPROFILE%\\x.\n",
                     "Anything under C:\\Users\\ or /home/ counts; so does `~/.claude/skills/`.\n", "Ask the owner; they decide.\n",
                     # not a home folder, or not a person's
                     "`src/home/page.tsx`, https://docs.example.com/home/intro, `gh api /users/OWNER/repos`\n",
                     "/home/linuxbrew/.linuxbrew/bin, /Users/Shared/x, /home/runner/work, C:\\Users\\Public\\x\n",
                     "GET /api/v1/users/bob, ../users/bob, https://example.com/t/users/bob, /mnt/c/Users/<you>/x\n"):
            with self.subTest(body=body):
                self.assertEqual(self.verdict(body=body), "OK: 1 skills valid.\n")
        for body in ("Open C:\\Users\\jsmith\\x.\n", "`/home/jsmith/x`\n", "See /Users/jane.smith.\n", '"C:\\\\Users\\\\jsmith"\n',
                     "cd /c/Users/jsmith\n", "cd /mnt/c/Users/jsmith/x\n", "cmd //c/Users/jsmith/x\n", "/cygdrive/c/users/jsmith\n",
                     "C:\\USERS\\jsmith\n", "file:///home/jsmith/x\n", "gcc -I/home/jsmith/inc\n"):
            with self.subTest(body=body):
                self.assertIn("SKILL.md:6: home folder of a person", self.verdict(body=body))
                self.write("skills/demo/references/r.md", "\n" + body)
                self.assertIn("skills/demo/references/r.md:2: home folder of a person", self.verdict())
                os.remove(os.path.join(self.root, "skills", "demo", "references", "r.md"))
        out = self.verdict(body="He prefers it short.\n")
        self.assertIn("warning: skills/demo/SKILL.md:6: 'He' reads like notes about one person", out)
        self.assertIn("OK: 1 skills valid. 1 warning(s).", out)

    def test_folder_without_a_skill(self):
        self.write("skills/.DS_Store", "x")  # a stray file ships nowhere
        self.assertEqual(self.verdict(), "OK: 1 skills valid.\n")
        self.write("skills/new-thing/skill.md", "---\nname: new-thing\ndescription: W.\n---\n## Feedback\n")
        self.assertIn("skills/new-thing: has no SKILL.md", self.verdict())

    def test_link_in_a_skill(self):
        self.write("private/notes.txt", "x")
        self.write("skills/demo/notes.txt", "x")
        self.assertEqual(self.verdict(), "OK: 1 skills valid.\n")
        for rel, target in (("skills/demo/more.txt", "private/notes.txt"), ("skills/demo/references/more", "private"),
                            ("skills/demo/gone.txt", "nothing/here"), ("skills/more", "skills/demo")):
            with self.subTest(rel=rel):
                link, target = (os.path.join(self.root, *p.split("/")) for p in (rel, target))
                try:
                    os.symlink(target, link, os.path.isdir(target))
                except OSError:
                    self.skipTest("this account may not make links")
                self.assertIn(rel + ": is a link", self.verdict())
                os.unlink(link)

    @unittest.skipUnless(shutil.which("node"), "needs node")
    def test_scripts_are_checked_the_way_they_run(self):
        flow = "export const meta = {name: 'x'}\nconst r = await agent('x')\n"
        for src in (flow + "return r\n", "if (!process.argv[2]) return\nmodule.exports = 1\n",
                    "import fs from 'node:fs'\nexport const a = fs.existsSync('.')\n", "import('node:fs').then(console.log)\n"):
            with self.subTest(src=src):
                self.write("skills/demo/tool.js", src)
                self.assertIn("OK: 1 skills valid.", self.verdict())
        for src in (flow + "const = ;\n", "const = ;\n", "import fs from 'node:fs'\nconst = ;\n",
                    "const a = 1\nexport default a\nfunction ( {\n"):
            with self.subTest(src=src):
                self.write("skills/demo/tool.js", src)
                self.assertIn("skills/demo/tool.js: syntax check failed: SyntaxError", self.verdict())

    @unittest.skipIf(os.name == "nt" or not shutil.which("bash"), "stands in for Windows")
    def test_bash_on_windows_is_the_one_git_brings(self):
        launcher = os.path.join(self.root, "System32", "bash")  # like WSL's, where no Linux is installed
        self.write("System32/bash", "#!/bin/sh\nexit 1\n")
        os.chmod(launcher, 0o755)
        git = os.path.join(self.root, "Git", "cmd", "git.exe")
        found = {"bash": launcher, "git": git}
        self.write("skills/demo/ok.sh", "echo hi\n")
        with mock.patch("os.name", "nt"), mock.patch("shutil.which", found.get):
            self.assertIn("OK: 1 skills valid.", self.verdict())  # no Git: not checked
            self.write("skills/demo/broken.sh", "if true; then\n")
            self.assertIn("OK: 1 skills valid.", self.verdict())
            os.makedirs(os.path.join(self.root, "Git", "bin"))
            os.symlink(REAL_BASH, os.path.join(self.root, "Git", "bin", "bash.exe"))
            out = self.verdict()
        self.assertIn("skills/demo/broken.sh: syntax check failed", out)
        self.assertNotIn("ok.sh: syntax", out)

    def test_step_with_its_command_on_several_lines(self):
        self.write("skills/demo/scripts/test_a.py", "")
        for step in ("|\n          cd skills/demo/scripts\n          python3 -m unittest \\\n            %s\n",
                     ">-\n          python3 -m unittest\n          %s\n        working-directory: skills/demo/scripts\n",
                     "python3 -m unittest\n          %s\n        working-directory: skills/demo/scripts\n"):
            for pyyaml in (True, False):
                for name, wanted in (("test_a", "OK: 1 skills valid.\n"), ("test_b", "test_a.py: not run by any workflow")):
                    with self.subTest(step=step, pyyaml=pyyaml, name=name):
                        self.write(".github/workflows/ci.yml", "on: push\njobs:\n  a:\n    steps:\n      - run: " + step % name)
                        self.assertIn(wanted, self.verdict(pyyaml=pyyaml))
        # Two commands stay two: the one that names the file does not run it. Nor does the step's title.
        for step in ("name: skip test_a for now\n        run: python3 -m unittest test_b\n        working-directory: skills/demo/scripts\n",
                     "run: |\n          cd skills/demo/scripts\n          ls test_a.py\n          python3 -m unittest test_b\n"):
            for pyyaml in (True, False):
                with self.subTest(step=step, pyyaml=pyyaml):
                    self.write(".github/workflows/ci.yml", "on: push\njobs:\n  a:\n    steps:\n      - " + step)
                    self.assertIn("test_a.py: not run by any workflow", self.verdict(pyyaml=pyyaml))

    def test_messages_use_forward_slashes_on_windows(self):
        self.write("skills/demo/references/r.md", "[x](no.md)")
        self.write("skills/demo/scripts/bad.py", "return 1\n")
        self.write("skills/demo/scripts/test_orphan.py", "")
        self.write(".github/workflows/ci.yml", "on: push\n")
        relpath = os.path.relpath
        with mock.patch("os.sep", "\\"), mock.patch("os.path.relpath", lambda *a: relpath(*a).replace("/", "\\")):
            out = self.verdict()
        for rel in ("skills/demo/references/r.md: broken", "skills/demo/scripts/bad.py: syntax",
                    "skills/demo/scripts/test_orphan.py: not run", "warning: skills/demo/scripts/bad.py: no test"):
            self.assertIn(rel, out)

    def test_named_bundled_files(self):
        self.write("skills/demo/scripts/run.py", "print(1)\n")
        self.write("skills/other/SKILL.md", "---\nname: other\ndescription: O.\n---\n## Feedback\n")
        self.write("skills/other/scripts/probe.py", "print(1)\n")
        self.write("README.md", "`demo` `other`")
        for body in ("Run `python scripts/run.py`.\n", "```\npython scripts/run.py --x\n```\n",
                     "Use `other`'s `scripts/probe.py`.\n", "See ~/.claude/scripts/x.py and $HOME/scripts/y.sh.\n",
                     "Keep references/applies short.\n", "Run ./scripts/run.py or \"$CLAUDE_SKILL_DIR/scripts/run.py\".\n"):
            with self.subTest(body=body):
                self.assertEqual(self.verdict(body=body), "OK: 2 skills valid.\n")
        for body in ("Run scripts/gone.py.\n", "```\npwsh scripts/gone.ps1\n```\n", "Read `references/gone.md`.\n",
                     "Use `scripts/probe.py`.\n", "Use `another`'s `scripts/probe.py`.\n", "Use `other`'s `scripts/gone.py`.\n",
                     "Run ./scripts/gone.py.\n", "Run `python ${CLAUDE_SKILL_DIR}/scripts/gone.py`.\n"):
            with self.subTest(body=body):
                self.assertIn("which is not in the skill", self.verdict(body=body))

    def reported(self, bodies):
        """Check each body as a file of its own. Returns, for each, the link targets that were reported."""
        for n, body in enumerate(bodies):
            self.write("skills/demo/references/%d.md" % n, body.replace("real.md", "../real.md"))
        out = self.verdict()
        return [re.findall(r"references/%d\.md: broken relative link '(.*)'" % n, out) for n in range(len(bodies))]

    def test_code_that_looks_like_a_link(self):
        self.write("skills/demo/references/my guide.md", "x")
        bodies = (
            # Fenced blocks, also in list items and quotes.
            "```powershell\n[int]($a/2)\n```\n", "~~~md\n[x](no.md)\n```\n[x](no.md)\n~~~\n",
            "````md\n```\n[x](no.md)\n```\n[x](no.md)\n````\n", "- a\n  ```\n  [x](no.md)\n  ```\n",
            "1. ```bash\n   [x](no.md)\n   ```\n", "> ```\n> [x](no.md)\n> ```\n",
            "1. Do this:\n    ```bash\n    [x](no.md)\n    ```\n", "1. Do this\n   and that:\n    ```\n    [x](no.md)\n    ```\n",
            "- a\n  - b:\n      ```\n      [x](no.md)\n      ```\n", "1. a\n2. ```\n   [x](no.md)\n   ```\n",
            "1. item\n\n   more\n    ```\n    [x](no.md)\n    ```\n", "- a\n\t```\n\t[x](no.md)\n\t```\n",
            "text\n1. ```\n   [x](no.md)\n   ```\n", "text\n- ```\n  [x](no.md)\n  ```\n",
            "- outer\n  1. first\n  2. ```\n     [x](no.md)\n     ```\n", "9. a\n10. b:\n    ```\n    [x](no.md)\n    ```\n",
            "- a\n\n  - b\n\n    text\n    ```\n    [x](no.md)\n    ```\n", "1. a\n\n   - b\n     ```\n     [x](no.md)\n     ```\n",
            "> - a\n>   - b\n>     ```\n>     [x](no.md)\n>     ```\n", "- a\n\n\n  ```\n  [x](no.md)\n  ```\n",
            "10. ```\n    x\n    ```\n    more\n    ```\n    [x](no.md)\n    ```\n",
            # Up to 99 markers on one line start list items. A tab behind one quote marker, or
            # straight behind a second one, is in the same column for every parser.
            "- " * 99 + "~~~\n" + " " * 198 + "[x](no.md)\n" + " " * 198 + "~~~\n",
            "> -\t~~~\n>   [x](no.md)\n>   ~~~\n", "> > ```\n> >\tcode [x](no.md)\n> > ```\n",
            # What a block holds is code whatever it looks like. One that is never closed ends
            # with its list item or quote, and the next fence opens a block again.
            "```\n> [x](no.md)\n```\n", "```\n---\n[x](no.md)\n```\n", "> ```\n> example\n\n```\n[x](no.md)\n```\n",
            "- ```\n  example\n\n```\n[x](no.md)\n```\n",
            # Indented code after a blank line. A fenced block after text that only looks like one:
            # that far in, a fence opens a block only in a list item, and none there can hold it.
            "text\n\n    ```\n    [x](no.md)\n    ```\n", "- a\n\n      ~~~\n      [x](no.md)\n      ~~~\n",
            "text\n\n    - b\n      ```\n      [x](no.md)\n      ```\n", "```\nx\n```\n    ```\n    [x](no.md)\n    ```\n",
            "text\n    ~~~\n    x\n    ~~~\n\n```\n[x](no.md)\n```\n",
            "* item\n  text:\n      ```\n      x\n      ```\n\n```\n[x](no.md)\n```\n",
            "- a\n\ntext\n    ~~~\n    x\n    ~~~\n\n```\n[x](no.md)\n```\n",
            "text\n      - b\n    ~~~\n    x\n    ~~~\n\n```\n[x](no.md)\n```\n",
            "- > q\n\ntext\n    ~~~\n    x\n    ~~~\n\n```\n[x](no.md)\n```\n",
            # A byte order mark on a line of its own is at most a paragraph of its own.
            "\ufeff\n\n```\n[x](no.md)\n```\n",
            # Inline code on one line.
            "Write `[text](url)` or ``[a](`b`)``.\n", "[a]`x`(no.md)\n", "a \\\\`[x](no.md)` b\n",
            "- Run `git status [x](no.md)` now,\n  then `git add`.\n", "> Run `git status [x](no.md)` now,\n> then `git add`.\n",
            "`[x](no.md)` and a stray `` here\n",
            # A dropped block and an empty quote line each end a paragraph.
            "a stray `\n```\ncode\n```\n`[x](no.md)` b\n", "a stray `\n>\n`[x](no.md)` b\n",
            # After a link, whatever the form of its target and title.
            "See [the guide](real.md \"A \\\"good\\\" guide\") and `[x](no.md)`.\n",
            "See [the guide](real.md 'A guide') and `[x](no.md)`.\n", "See [the guide](real.md\n\"A guide\") and `[x](no.md)`.\n",
            "See [the guide](<real.md> (A guide)) and `[x](no.md)`.\n", "See [wiki](https://e.x/a_(b)) and `[x](no.md)`.\n",
            "See [the guide](<my guide.md>) and `[x](no.md)`.\n",
            # What would be raw text is code when it starts inside inline code.
            "Run `curl https://e.x/` and `[x](no.md)`.\n", "Write `<br` and `[x](no.md)`.\n",
            "Write `[text](url` and `[x](no.md)`.\n",
            # A label of more than 1,000 characters is none, so a backtick in it is one.
            "[a][" + "b" * 999 + "`c] [x](no.md) ` and `more`\n\n[" + "b" * 999 + "`c]: real.md\n",
            # Next to HTML, next to a "<" or a quote that is no HTML, and in a table.
            "Use <project>/tmp and `git status [x](no.md)` now.\n", "If a < b then `x [x](no.md)` and c > d.\n",
            "don't <b>x</b> `[x](no.md)` it's\n", "<!-- prettier-ignore -->\n```\n[x](no.md)\n```\n",
            "<details>\n<summary>S</summary>\n\n```\n[x](no.md)\n```\n\n</details>\n", "<PRE>\nx\n</PRE>\n\n```\n[x](no.md)\n```\n",
            "<prerequisites>\nx\n</prerequisites>\n\n```\n[x](no.md)\n```\n",
            "| a | b |\n| --- | --- |\n| `[x](no.md)` | c |\n", "| a | b |\n| --- | --- |\n| `x \\| [x](no.md)` | c |\n",
            # Links that resolve.
            "[ok](real.md) [ok](real.md#x) [up](#x) [web](https://a.b/#c)\n")
        for body, reported in zip(bodies, self.reported(bodies)):
            with self.subTest(body=body):
                self.assertEqual(reported, [])
        self.assertEqual(self.verdict(body=bodies[0]), "OK: 1 skills valid.\n")

    def test_broken_link_next_to_code(self):
        bodies = (
            # After a block has closed, in one that never closes, and where the closing line is no fence.
            "```\ncode\n```\n[x](no.md)\n", "1. ```bash\n   npm i\n   ```\n\n[x](no.md)\n\n```\ncode\n```\n",
            "````\n```\n````\n[x](no.md)\n", "```\n~~~\n```\n[x](no.md)\n", "```\nnever closed\n\n[x](no.md)\n",
            "```\n- ```\n```\n[x](no.md)\n\n```\ncode\n```\n", "```\n    ```\n```\n[x](no.md)\n```\n",
            "```\n``` js\n```\n[x](no.md)\n```\n", "```bash ` [x](no.md)\n```\n",
            # A block that is never closed ends with the list item or quote that it is in.
            "- ```\n  example\n\n[x](no.md)\n\n```\nanother\n```\n", "> ```\n> example\n\n[x](no.md)\n\n```\ncode\n```\n",
            "- ```\n  code `\ntext [x](no.md) `tick`\n", "- item\n\n  ```\n  code\n\n[x](no.md)\n\n```\ncode\n```\n",
            "- > ```\n    code\n\n    [x](no.md)\n    ```\n", "text\n    > ~~~\n    > [x](no.md)\n    > ~~~\n",
            "1. a\n   ```\n     ```\n     [x](no.md)\n   ```\n",
            # Quote markers in other columns may be another quote. And markdown-it takes a ">"
            # that is 4 columns in for more of the quote.
            "- a\n  > ```\n  > code\n> [x](no.md)\n> ```\n", "> - a\n>   > ```\n> > [x](no.md)\n> > ```\n",
            "> ~~~\n    > x\n> ~~~\n> [x](no.md)\n> ~~~\n", "- > ~~~\n  > code\n  > ~~~\n  > [x](no.md)\n  > ~~~\n",
            "> ~~~\n >  code\n > ~~~\n > [x](no.md)\n > ~~~\n",
            # Behind a quote marker that is not at the front of its line, nothing is known about
            # the list items that the line starts: a fence far in may be in one of them.
            "- > 1. x\n  >       ~~~\n  >    ~~~\n  >    [x](no.md)\n  >    ~~~\n",
            "> a\n    > - x\n>     ~~~\n>   ~~~\n>   [x](no.md)\n>   ~~~\n",
            # GitHub's parser starts no list item behind 99 markers on one line, quote markers
            # among them. markdown-it places a tab in another column than other parsers do when
            # it is behind two quote markers and one more marker.
            "- " * 100 + "~~~\n" + " " * 200 + "[x](no.md)\n" + " " * 200 + "~~~\n",
            "> " * 50 + "- " * 50 + "~~~\n" + "> " * 50 + " " * 100 + "[x](no.md)\n" + "> " * 50 + " " * 100 + "~~~\n",
            "> > -\t~~~\n> >   ~~~\n> >   [x](no.md)\n> >   ~~~\n",
            # Behind a list marker, a closing fence is at most 3 columns in and text at most 4.
            "- ```\n  a\n      ```\n  ```\n  [x](no.md)\n  ```\n", "-     a\n  b\n      ~~~\n      [x](no.md)\n      ~~~\n",
            # Straight under a paragraph, a fence far in or behind "2." is more of that paragraph.
            "text\n    ~~~\n    [x](no.md)\n    ~~~\n", "text\n2. ```\n   [x](no.md)\n   ```\n",
            "text\n    - ~~~\n      [x](no.md)\n      ~~~\n", "1. item\n\npara\n    ~~~\n    [x](no.md)\n    ~~~\n",
            "text\n2.      ~~~\n        [x](no.md)\n        ~~~\n", "text\n2. ~~~\n   ```\n```\n[x](no.md)\n```\n",
            "    ```\n[x](no.md)\n    ```\n", "- a\n        ~~~\n        [x](no.md)\n        ~~~\n",
            "1.    a\n    ~~~\n    [x](no.md)\n    ~~~\n", "- a\n  - b\n\n  text\n      ~~~\n      [x](no.md)\n      ~~~\n",
            "- outer\n  1. a\n\n  text\n  2. ~~~\n     [x](no.md)\n     ~~~\n", "1. a\n# h\ntext\n2. ```\n   [x](no.md)\n   ```\n",
            "* item\n>\n  ===\n    ```\n    > [x](no.md) `\n    > `code`\n\n    ``````\n",
            "text\n\n    2. x `\na | b\n10. ~~~\n    [x](no.md) `\n\n    ~~~~~~\n",
            "> word\ntwo words\n> 2. ```\n>        ~~~\n>    ```\n>   ```\n>   > [x](no.md)\n>   ```\n",
            # A list item is certainly open only until a line is further left: that line ends
            # it unless it carries on a paragraph in it, and a fenced block there always does.
            # From then on a fence far in is checked.
            "1. a\ntext\n2. ```\n   [x](no.md)\n   ```\n", "- a\ntext\n    ~~~\n    [x](no.md)\n    ~~~\n",
            "[c]: real.md\n\n- a\ntext\n    ~~~\n    [x](no.md)\n    ~~~\n", "- a\n\n  b\nlazy\n    ~~~\n    [x](no.md)\n    ~~~\n",
            "- - a\nlazy\n    ~~~\n    [x](no.md)\n    ~~~\n", "- > q\nfoo\n    ~~~\n    [x](no.md)\n    ~~~\n",
            "- >\nb\n    ~~~\n    [x](no.md)\n    ~~~\n", "- a\n```\ncode\n```\n  b\n    ~~~\n    [x](no.md)\n    ~~~\n",
            "> 1. a\n    ~~~\n    [x](no.md)\n    ~~~\n",
            # A fence that far in is text only if no list item above can hold it. One can after a
            # line that carries on its paragraph, with a quote in it, or with nothing behind its marker.
            "1.  a\nb\n    ~~~\n\n    ~~~\n    [x](no.md)\n    ~~~\n", "- a\n\n  > q\n    ~~~\n\n    ~~~\n    [x](no.md)\n    ~~~\n",
            "-\n  a\nb\n    ~~~\n\n    ~~~\n    [x](no.md)\n    ~~~\n",
            "  - a\n---\nfoo\n      ~~~\n      [x](no.md)\n      ~~~\n", "  - a\n-      x\nfoo\n      ~~~\n      [x](no.md)\n      ~~~\n",
            "1) x\n\n       b\ns\n    ~~~\n    [x](no.md)\n    ~~~\n", "- # h\nfoo\n    ~~~\n    [x](no.md)\n    ~~~\n",
            "1) x\n   # h\n       b\ns\n    ~~~\n    [x](no.md)\n    ~~~\n", "1. # h\ntext\n2. ~~~\n   [x](no.md)\n   ~~~\n",
            # A list marker that starts no item, and what may be in a code or HTML block, say
            # nothing about list items. Nor does a rule, or what markdown-it reads as the header
            # row of a table: a line with a "|" above a ruler, whatever it starts with.
            "- - -\n  text\n    ~~~\n    [x](no.md)\n    ~~~\n", "- * * *\n    text\n      ~~~\n      [x](no.md)\n      ~~~\n",
            "- Name | Use\n  --- | ---\n\n  Notes:\n    ~~~\n    [x](no.md)\n    ~~~\n",
            "- a | b\n  --- | ---\n  c | d\ne\n    ~~~\n    [x](no.md)\n    ~~~\n", "``` | x\n-|-\n[x](no.md)\n```\n",
            "text\n    - x\n      ~~~\n      [x](no.md)\n      ~~~\n", "- ```\n  - x\nfoo\n    ~~~\n    [x](no.md)\n    ~~~\n",
            "<!--\n- x\n-->\nfoo\n    ~~~\n    [x](no.md)\n    ~~~\n",
            "<!--\n - x\n   -->\n   foo\n     ~~~\n     [x](no.md)\n     ~~~\n",
            "  - a\n<!--\nx\n-->\nfoo\n      ~~~\n      [x](no.md)\n      ~~~\n",
            # Parsers differ on where a list item ends that holds a link definition: GitHub's
            # ends it at the second blank line.
            "- [c]: real.md\n\n\n  text\n    ~~~\n    [x](no.md)\n    ~~~\n", "1. [c]: real.md\nb\n2. ~~~\n   [x](no.md)\n   ~~~\n",
            "- a\n\n  [c\n  d]: real.md\nb\n    ~~~\n    [x](no.md)\n    ~~~\n",
            # Markdown's white space is the space and the tab, and its digits are 0-9.
            "```\na\n```\xa0\n```\n[x](no.md)\n```\n", "```\na\n```\u3000\n```\n[x](no.md)\n```\n",
            "`a\n\xa0\nb` [x](no.md) `c`\n", "<div>\n\xa0\n```\n</div>\n\n[x](no.md)\n\n```\ncode\n```\n",
            "\xa0- a\n    ~~~\n    [x](no.md)\n    ~~~\n", "\u0661. ~~~\n   [x](no.md)\n   ~~~\n",
            "1234567890. ~~~\n             [x](no.md)\n             ~~~\n",
            # Except behind a tag name: there GitHub's parser takes a form feed for white space
            # too, and markdown-it every kind.
            "<pre\x0c>\n\n```\n</pre>\n[x](no.md)\n```\ncode\n```\n", "<pre\xa0>\n\n```\n</pre>\n[x](no.md)\n```\ncode\n```\n",
            # A parser that does not skip a byte order mark reads line 1 as text, also when
            # nothing else is on it.
            "\ufeff```\ncode\n```\n[x](no.md)\n```\ncode\n```\n", "\ufeff```\n[x](no.md)\n```\n",
            "\ufeff<!--\n\n```\n-->\n[x](no.md)\n```\ncode\n```\n",
            "\ufeff\n    ~~~\n    [x](no.md)\n    ~~~\n", "\ufeff   \n    ~~~\n    [x](no.md)\n    ~~~\n",
            # GitHub reads a footnote as a block that holds what is 4 columns in below it.
            "[^a]: text\n    ~~~\n\n    ~~~\n    [x](no.md)\n    ~~~\n\nsee [^a]\n",
            "[^a]: ~~~\n    code\n\n    ~~~\n    [x](no.md)\n    ~~~\n\nsee [^a]\n",
            "[^a]: <pre>\n\n    ~~~\n    </pre>\n    [x](no.md)\n    ~~~\n\nsee [^a]\n",
            "[^a]: - x\n      ~~~\n\n      ~~~\n      [x](no.md)\n      ~~~\n\nsee [^a]\n",
            # Between pieces of inline code, not in one.
            "`a` [x](no.md) `b`\n", "[`code`](no.md)\n", "`git\nstatus` [x](no.md) `b`\n", "\\` [x](no.md) \\`\n",
            "`a [x](no.md) ``b\n", "[x](no.md#part)\n",
            # Inline code that runs over a line break is checked: where a paragraph ends is not always clear.
            "Run `git\nstatus [x](no.md)` now.\n", "[a\nb]: `x\n[x](no.md) `\n",
            "[a]:\n  real.md\n  'ti`tle'\n[x](no.md) ` and `more`\n",
            # Stray backticks in two blocks do not pair up.
            "a stray ` here\n\n[x](no.md) `b`\n", "- a stray `\n- [x](no.md) `b`\n",
            "A ` tick\n---\n[x](no.md) and another ` tick\n", "a `\n***\n[x](no.md) `\n", "a `\n> [x](no.md) `\n",
            "# h `\n[x](no.md) `\n", "1. > a\n   > ` `` [x](no.md)\n  > b ` tick\n", ">  ``\n`` [x](no.md) ``\n",
            "    `code\n[x](no.md) ` tick\n", "1. a ` [x](no.md)\n    > `\n", "[a]: `x\n[x](no.md) `\n",
            # Nor do two in different cells of a table, whose ruler needs no "|" if it has one
            # column, and may hold a form feed for GitHub.
            "a ` | b\n--- | ---\n[x](no.md) | `\n", "a ` | [x](no.md) `\n--- | ---\n",
            "| a | b |\n| --- | --- |\n| ` | [x](no.md) ` |\n", "text ` [x](no.md)\na ` | b\n--- | ---\n",
            "> a ` | [x](no.md) `\n> --- | ---\n", "> a ` | [x](no.md) `\n    > --- | ---\n",
            "| a |\n:-:\n` [x](no.md) | `\n", "| a |\n---\n` [x](no.md) | `\n",
            "10. > a | b\n    > --- | ---\n    > ` | [x](no.md) `\n", "a | b\n---\x0c| ---\n` | [x](no.md) `\n",
            # In a link's target, title or label, a backtick is not one.
            "[a](real.md 'ti`tle') [x](no.md) ` and `more`\n", "![a](real.md \"ti`tle\") [x](no.md) ` and `more`\n",
            "[a](real.md\n\"ti`tle\") [x](no.md) ` and `more`\n", "[a](<real.md> (a\\)`b)) [x](no.md) ` and `more`\n",
            "[a](r(e(a)l).md \"`\") [x](no.md) ` and `more`\n", "[a][b`c] [x](no.md) ` and `more`\n\n[b`c]: real.md\n",
            "[^a`b]: text [x](no.md) `c`\n\nsee [^a`b]\n",
            # Nor where one of those is long: a label of up to 1,000 characters, a title or a web address of any length.
            "[a][" + "b" * 998 + "`c] [x](no.md) ` and `more`\n\n[" + "b" * 998 + "`c]: real.md\n",
            "[^" + "a" * 998 + "`b]: text [x](no.md) `c`\n\nsee [^" + "a" * 998 + "`b]\n",
            "[a](real.md \"" + "t" * 1100 + "`\") [x](no.md) ` and `more`\n",
            "see http://e.x/" + "a" * 1100 + "` [x](no.md) ` and `more`\n",
            # In HTML, a backtick or a fence is not one. And one tag on a line may start HTML, for
            # the link check also under the text of a paragraph, where the Feedback check knows more.
            "w\n<br>\n```\n[x](no.md)\n```\n",
            "a `\n<!-- c -->\n[x](no.md) `\n", "text <!-- ` --> [x](no.md) `tick`\n",
            "text <!-- > ` --> [x](no.md) `tick`\n", "text <a title=\"`\"> [x](no.md) `tick`\n",
            "text <a title=\">`\"> [x](no.md) ` and `more`\n", "text <![cdata[ a > ` ]]> [x](no.md) ` and `more`\n",
            "text <?x > ` ?> [x](no.md) ` and `more`\n", "text <mailto:a'`b> [x](no.md) ` and `more`\n",
            "if x<y <!-- > ` --> [x](no.md) ` and `more`\n",
            # A tag can run over a line break, past the quote markers that the next line starts with.
            "> <a\n> b=\"`\"> [x](no.md) `\n", "> <a\n    > b=\"`\"> [x](no.md) `\n",
            "> - <a\n>   b=\"`\"> [x](no.md) `\n",
            "text <!-- > ` " + "x" * 1100 + " --> [x](no.md) ` and `more`\n",
            "<!--\n```\n-->\n[x](no.md)\n```\ncode\n```\n", "1. <div>\n   tick `\n[x](no.md) `\n",
            "<pre>\n```\n</pre>\n\n```bash\ncode\n```\n[x](no.md)\n```\n",
            "<div>\n>\n```\n</div>\n\n[x](no.md)\n\n```\ncode\n```\n",
            "- <pre>\n   x\n</pre>\n   ~~~ md\n\n   [x](no.md) text\n       ~~~ md\n   ~~~~~~\n",
            "    <b>x</b>\n<!--\n\n```\n-->\n   2. two words\n     [x](no.md) `\n\n```bash\n```\n",
            "- <!--\n  ```\n  -->\n  [x](no.md)\n  ```\n  code\n  ```\n",
            "> <!--\n> ```\n> -->\n> [x](no.md)\n> ```\n> code\n> ```\n", "<!--\na > b\n```\n-->\n[x](no.md)\n```\ncode\n```\n",
            # The ">" that ends a declaration is not a quote marker. A tag name ends where the name does.
            "> <!X\n> ```\n> >\n> [x](no.md)\n> ```\n", "- > <!X\n  > ```\n  > >\n  > [x](no.md)\n  > ```\n",
            "<pre-x a='</pre>'>\n```\n</pre-x>\n\n[x](no.md)\n\n```\ncode\n```\n",
            "<![CDATA[\nx > y\n\n```\n]]>\n[x](no.md)\n```\ncode\n```\n",
            # GitHub's parser pairs no more than 80 backticks, and not all that follow a stray one.
            # It reads a web address up to the next space, and a no-break space is none.
            "`" * 81 + " [x](no.md) " + "`" * 81 + "\n", "a `` b `c` and `[x](no.md)`\n",
            "see http://e.x/` [x](no.md) ` and `more`\n", "see www.e.x/` [x](no.md) ` and `more`\n",
            "see http://e.x/a\xa0` [x](no.md) `\n")
        # These kinds of HTML block end at their own closing mark, not at a blank line.
        bodies += tuple("%s\n\n```\n%s\n[x](no.md)\n```\ncode\n```\n" % kind for kind in (
            ("<pre>", "</pre>"), ("<script>", "</script>"), ("<style>", "</style>"), ("<textarea>", "</textarea>"),
            ("<?x", "?>"), ("<![CDATA[", "]]>"), ("<!X", ">"), ("<PRE>", "</PRE>")))
        for body, reported in zip(bodies, self.reported(bodies)):
            with self.subTest(body=body):
                self.assertIn("no.md", [target.split("#")[0] for target in reported])
        self.assertIn("SKILL.md: broken relative link 'no.md", self.verdict(body=bodies[0]))

    def test_link_forms(self):
        for rel in ("my guide.md", "a(b).md", "re_al.md"):
            self.write("skills/demo/references/" + rel, "x")
        for body in ("[x](<my guide.md>)", "[x](my%20guide.md)", "[x](a(b).md)", "[x](re\\_al.md)", "[x](re_al.md?plain=1#top)",
                     "[x](re_al.md 'A \\'good\\' guide')", "[x]( re_al.md (A guide) )", "[x][g]\n\n[g]: re_al.md 'T'",
                     "[x][g]\n\n[g]: HTTPS://e.x/a(b", "[m](MAILTO:a@b.c)", "A note.[^1]\n\n[^1]: see no.md", "[x](#top)"):
            with self.subTest(body=body):
                self.assertEqual(self.reported([body + "\n"]), [[]])
        for body, target in (("[x](no.md 'A guide')", "no.md"), ("[x](no.md (A guide))", "no.md"), ("[x]( no.md )", "no.md"),
                             ('[x](no.md "A \\"good\\" guide")', "no.md"), ("![x](no.png 'alt')", "no.png"),
                             ("[x](<no file.md>)", "no file.md"), ("[x](no%20file.md)", "no%20file.md"),
                             ("[x][g]\n\n[g]: no.md", "no.md"), ("[x][g]\n\n  [g]: <no.md> 'T'", "no.md"), ("[x](C:/no.md)", "C:/no.md")):
            with self.subTest(body=body):
                self.assertEqual(self.reported([body + "\n"]), [[target]])

    def test_one_line_cannot_stall_the_linter(self):
        # A backslash in a link target was once read in two ways, so each one doubled the time.
        # A run of "://" or "[^" was read to its end from each of them, and the list items that
        # one line may start were gone through again on every later line.
        self.assertEqual(self.verdict(), "OK: 1 skills valid.\n")
        self.write("skills/demo/references/slow.md", "[a](" + "\\a" * 60 + " x\n"
                   "[log](C:\\Users\\me\\AppData\\Local\\Temp\\a\\b\\c\\d\\e\\f\\g\\h\\i\\j my file.txt)\n"
                   + "<!-- x > " * 5000 + "\n\n" + "- " * 5000 + "x\n\n[a](b" + " " * 50000 + "x)\n\n"
                   + "://" * 60000 + "\n\n" + "[^" * 90000 + "\n\n" + "> " + "1.   " * 20000 + "x\n" + "\nx\n" * 20000)
        r = subprocess.run([sys.executable, os.path.join(HERE, "validate.py"), self.root],
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(r.stdout.replace(NO_PYYAML, ""), "OK: 1 skills valid.\n")

    def test_unshipped_name_that_is_also_a_word(self):
        self.assertIn("OK", self.verdict(body="Write a handoff.\n"))
        self.assertIn("'handoff' lacks", self.verdict(body="Use `handoff` first.\n"))
        self.assertIn("OK", self.verdict(body="Use `handoff` (not included in this pack) first.\n"))

    def test_python_encodings(self):
        self.write("skills/demo/bom.py", b"\xef\xbb\xbfprint(1)\n")
        self.write("skills/demo/cookie.py", b"# -*- coding: cp1252 -*-\nprint('\x93')\n")
        self.assertIn("OK", self.verdict())
        self.write("skills/demo/bad.py", b"print('\x93')\n")
        self.assertIn("skills/demo/bad.py: syntax check failed", self.verdict())

    EVALS = "skills/demo/evals/trigger-evals.json"

    def test_eval_queries_hold_no_character_the_probe_refuses(self):
        # The rule is written in both files. Over all of ASCII they must agree, whichever one changes.
        import importlib.util
        import json
        path = os.path.join(HERE, "skills", "skill-execution-hardening", "scripts", "trigger_probe.py")
        spec = importlib.util.spec_from_file_location("trigger_probe", path)
        probe = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(probe)
        queries = ["a %s b" % chr(n) for n in range(128)]
        self.write(self.EVALS, json.dumps([{"query": "%d: %s" % (n, q), "should_trigger": n % 2 == 0} for n, q in enumerate(queries)]))
        refused = [int(n) for n in re.findall(r"case (\d+): query contains", self.verdict())]
        self.assertEqual(refused, probe.unsafe_for_shim([{"query": q} for q in queries]))
        self.assertEqual([chr(n - 1) for n in refused], list('\n\r!"%&<>^|'))

    def test_trigger_evals_schema(self):
        import json
        pos = {"query": "watch this PR", "should_trigger": True}
        neg = {"query": "list my repos", "should_trigger": False}
        for data, problem in (
                ("[", "invalid JSON"),
                (json.dumps({"query": "x", "should_trigger": True}), "trigger evals must be a non-empty JSON list"),
                ("[]", "trigger evals must be a non-empty JSON list"),
                (json.dumps([pos, "watch it"]), "case 2 is not an object"),
                (json.dumps([pos, {"prompt": "x", "should_trigger": False}]), "case 2: 'query' must be"),
                (json.dumps([pos, {"query": "x", "should_trigger": "false"}]), "case 2: 'should_trigger' must be"),
                (json.dumps([pos, {"query": "x", "expected": False}]), "case 2: 'should_trigger' must be"),
                (json.dumps([pos, neg, {"query": "x", "should_trigger": []}]), "case 3: 'should_trigger' must be"),
                (json.dumps([pos, {"query": "  ", "should_trigger": False}]), "case 2: 'query' must be"),
                (json.dumps([pos]), "no should-not-trigger case"),
                (json.dumps([neg]), "no should-trigger case"),
                (json.dumps([pos, neg, {"query": "Watch  this PR", "should_trigger": True}]), "case 3: duplicate query"),
                (json.dumps([pos, {"query": "fix A & B", "should_trigger": False}]), "case 2: query contains '&'"),
                (json.dumps([pos, {"query": "say \"hi\"", "should_trigger": False}]), "case 2: query contains '\"'"),
                (json.dumps([pos, {"query": "is <tag> ok", "should_trigger": False}]), "case 2: query contains '<'"),
                (json.dumps([pos, {"query": "100% done", "should_trigger": False}]), "case 2: query contains '%'"),
                (json.dumps([pos, {"query": "done!", "should_trigger": False}]), "case 2: query contains '!'"),
                (json.dumps([pos, {"query": "a | b", "should_trigger": False}]), "case 2: query contains '|'"),
                (json.dumps([pos, {"query": "line one\nline two", "should_trigger": False}]), "case 2: query contains '\\n'")):
            with self.subTest(data=data):
                self.write(self.EVALS, data)
                self.assertIn(self.EVALS + ": " + problem, self.verdict())

    def test_trigger_evals_valid_forms(self):
        # Non-ASCII, apostrophes, ? and $ are fine; so is another JSON file in evals/ that is not a list.
        self.write(self.EVALS, '[{"query": "it\'s showing \u00e2\u20ac\u201d, why? $_ too", "should_trigger": true},'
                               ' {"query": "list my repos", "should_trigger": false}]')
        self.write("skills/demo/evals/other.json", '{"a": 1}')
        self.assertEqual(self.verdict(), "OK: 1 skills valid.\n")

    def test_unreadable_files_are_named(self):
        for rel in ("skills/demo/references/r.md", "skills/demo/x.json", "README.md",
                    ".github/ISSUE_TEMPLATE/skill-report.yml"):
            with self.subTest(rel=rel):
                self.write(rel, b"\x93quoted\x94")
                self.assertIn(rel + ": not UTF-8", self.verdict())
        self.write("skills/other/SKILL.md", b"---\nname: other\ndescription: \x93\n---\n")
        self.assertIn("skills/other/SKILL.md: not UTF-8", self.verdict())
        os.remove(os.path.join(self.root, "README.md"))
        self.assertIn("README.md: cannot read", self.verdict())


class CommandLineTest(unittest.TestCase):
    """The program itself, in a process of its own; every other test calls lint()."""

    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="validate-test-")
        self.addCleanup(shutil.rmtree, self.root)
        os.makedirs(os.path.join(self.root, "skills", "demo"))
        with open(os.path.join(self.root, "README.md"), "w") as fh:
            fh.write("`demo`")

    def run_program(self, description, encoding, body=""):
        with open(os.path.join(self.root, "skills", "demo", "SKILL.md"), "w", encoding="utf-8") as fh:
            fh.write("---\nname: demo\ndescription: %s\n---\n## Feedback\n%s" % (description, body))
        r = subprocess.run([sys.executable, VALIDATE, self.root], capture_output=True,
                           env=dict(os.environ, PYTHONIOENCODING=encoding))
        self.assertEqual(r.stderr, b"")
        return r.returncode, r.stdout.decode(encoding)

    def test_exit_codes(self):
        self.assertEqual(self.run_program("Watch.", "utf-8")[0], 0)
        self.assertEqual(self.run_program("Watch <tag>.", "utf-8")[0], 1)

    def test_report_survives_a_pipe_that_cannot_show_a_character(self):
        # Windows gives a pipe the ANSI code page, which has no arrow.
        for encoding, shown in (("cp1252", "dpi\\u2192cm.md"), ("utf-8", "dpi\u2192cm.md")):
            with self.subTest(encoding=encoding):
                code, out = self.run_program("Watch.", encoding, "[a](dpi\u2192cm.md)\n")
                self.assertEqual(code, 1)
                self.assertIn(shown, out)
                self.assertIn("1 problem(s)", out)


if __name__ == "__main__":
    unittest.main()
