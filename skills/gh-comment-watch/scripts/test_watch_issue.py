#!/usr/bin/env python3
"""Regression tests for watch_issue.sh, run against a fake `gh`: old comments must never be reported
as NEW, and new ones must never be missed. Also for the copy-paste watcher in references/background-watcher.md.

The fake runs the watcher's own --jq filters with jq. It also fails the way the real gh does: the
error message goes to stdout, where the answer would be, and only the exit status gives it away.

Usage: python3 -m unittest test_watch_issue   (needs bash and jq; on Windows, Git Bash)
"""
import json, os, re, shutil, subprocess, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SLUG = "gcw-o_r-7"


def find_bash():
    if os.name != "nt":
        return shutil.which("bash")
    folder = shutil.which("git") or ""  # plain `bash` may be WSL's there, so take the one that came with Git
    while folder != os.path.dirname(folder):
        folder = os.path.dirname(folder)
        if os.path.exists(os.path.join(folder, "usr", "bin", "bash.exe")):
            return os.path.join(folder, "usr", "bin", "bash.exe")
    return None


BASH = find_bash()

# Serves each endpoint from a JSON file. Endpoints named in `down` fail.
GH = r"""#!/usr/bin/env bash
shift; filter=.; path=; pages=first
while [ $# -gt 0 ]; do
  case "$1" in --jq) filter="$2"; shift;; --paginate) pages=all;; *) path="$1";; esac
  shift
done
echo "$path" >> "$FAKE/calls"
fail(){ echo "{\"message\":\"$1\",\"status\":\"$2\"}"; echo "gh: $1 (HTTP $2)" >&2; exit 1; }
case "$path" in
  user) f=user;;
  repos/o/r/issues/7) f=thread;;
  repos/o/r/pulls/7) f=pull;;
  repos/o/r/issues/7/comments*) f=conv;;
  repos/o/r/pulls/7/comments*) f=rc;;
  repos/o/r/pulls/7/reviews*) f=rv;;
esac
if grep -qx "$f" "$FAKE/down"; then fail "Server Error" 502; fi
case "$path" in */pulls/*) jq -e .pull_request "$FAKE/thread" > /dev/null || fail "Not Found" 404;; esac
if [ "$f" = pull ]; then f=thread; fi
case "$f $pages" in (conv\ first|rc\ first|rv\ first) filter=".[:1] | $filter";; esac  # a page holds one item here
jq -r "$filter" "$FAKE/$f"
"""
# The watcher sleeps once per poll. This counts polls instead of waiting, makes the changes the test
# planned for after that poll, and stops the watcher after the last one. For the waits that are not
# between polls, it notes how many lines had been printed by then.
SLEEP = r"""#!/usr/bin/env bash
case "$1" in 0|3|15|30)
  echo "$1 $(wc -l < "$FAKE/out")" >> "$FAKE/waits"
  if [ -f "$FAKE/during-$1" ]; then . "$FAKE/during-$1"; fi
  exit;;
esac
echo "$1" > "$FAKE/interval"
n=$(( $(cat "$FAKE/polls") + 1 )); echo $n > "$FAKE/polls"
if [ -f "$FAKE/after-$n" ]; then . "$FAKE/after-$n"; fi
if [ $n -ge "$POLLS" ]; then kill $PPID; fi
"""
# Notes that a program was started, then runs the real one, which is the next on PATH.
COUNTED = r"""#!/usr/bin/env bash
echo x >> "$FAKE/started"
PATH="${PATH#*:}" exec "${0##*/}" "$@"
"""


def doc(*path):
    with open(os.path.join(HERE, "..", *path), encoding="utf-8") as fh:
        return fh.read()


@unittest.skipUnless(BASH and shutil.which("jq"), "needs bash and jq")
class WatchTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="watch-test-")
        self.addCleanup(shutil.rmtree, self.tmp)
        self.dir = os.path.join(self.tmp, "gcw")
        os.makedirs(self.dir)
        for name, text in (("gh", GH), ("sleep", SLEEP)):
            self.fake(os.path.join("bin", name), text)
            os.chmod(os.path.join(self.tmp, "bin", name), 0o755)
        self.down()
        self.fake("user", {"login": "me"})
        self.thread("open")
        self.fake("conv", [self.item(1, "old comment")])
        self.fake("rc", [self.item(1, "old note", path="a.py", line=1)])
        self.fake("rv", [self.item(1, "old review", state="APPROVED")])

    def fake(self, name, content, mode="w"):
        """Write one of the fake's files; anything but a string is written as JSON."""
        path = os.path.join(self.tmp, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, mode, newline="\n") as fh:
            fh.write(content if isinstance(content, str) else json.dumps(content))

    def item(self, id, body, by="ann", **more):
        return dict(id=id, user={"login": by}, body=body, **more)

    def items(self, name, *new):
        """What an endpoint returns, plus new items."""
        return json.loads(self.text(name)) + list(new)

    def add(self, name, *new):
        self.fake(name, self.items(name, *new))

    def thread(self, state, pr=True):
        self.fake("thread", {"state": state, "pull_request": {} if pr else None})

    def down(self, *endpoints):
        self.fake("down", "".join(e + "\n" for e in endpoints))

    def after(self, poll, name, content):
        """Change one of the fake's files once the watcher has done that many polls."""
        self.fake("next-%d-%s" % (poll, name), content)
        self.fake("after-%d" % poll, 'cp "$FAKE/next-%d-%s" "$FAKE/%s"\n' % (poll, name, name), mode="a")

    def watch(self, polls=2, unread=False, me=None, command=None, **more):
        """Run the watcher for that many polls and return the lines it reported. With unread=True nobody
        reads them, as when Claude Code crashed and left the watcher running. `more` changes the
        environment; None takes a variable out."""
        self.fake("polls", "0\n")
        for name in ("calls", "waits", "out"):
            self.fake(name, "")
        path = os.pathsep.join([os.path.join(self.tmp, "bin"), os.path.dirname(BASH), os.environ["PATH"]])
        env = dict(os.environ, PATH=path, FAKE=self.tmp.replace(os.sep, "/"), GCW_DIR=self.dir.replace(os.sep, "/"),
                   POLLS=str(polls), GCW_REPO="o/r", GCW_NUMBER="7", GCW_INTERVAL="77")
        env.pop("GCW_ME", None)
        if me:
            env["GCW_ME"] = me
        for name, value in more.items():
            env.pop(name, None)
            if value is not None:
                env[name] = value
        if unread:
            reader, out = os.pipe()
            os.close(reader)
        else:
            out = os.open(os.path.join(self.tmp, "out"), os.O_WRONLY)
        p = subprocess.Popen(command or [BASH, os.path.join(HERE, "watch_issue.sh")], env=env, stdout=out, stderr=subprocess.PIPE, text=True)
        os.close(out)
        try:
            self.stderr = p.communicate(timeout=60)[1]
        finally:
            p.kill()  # does nothing unless it hung
        self.stopped_itself = p.returncode == 1
        for name in os.listdir(self.tmp):
            if name.startswith(("after-", "during-")):
                os.remove(os.path.join(self.tmp, name))
        return self.text("out").splitlines()

    def text(self, name):
        with open(os.path.join(self.tmp, name), encoding="utf-8") as fh:
            return fh.read()

    def err(self):
        return self.text(os.path.join("gcw", SLUG + ".err"))

    def files(self):
        return {f[len(SLUG) + 1:] for f in os.listdir(self.dir)}

    def remove(self, *kinds):
        for kind in kinds:
            os.remove(os.path.join(self.dir, SLUG + "." + kind))

    def from_previous_version(self, seen="1\nrc:1\nrv:1\n"):
        """The state files the version before .base left for a thread it had read in full."""
        self.fake(os.path.join("gcw", SLUG + ".seen"), seen)
        self.fake(os.path.join("gcw", SLUG + ".baselined"), "")

    REPLY = "NEW COMMENT on o/r#7 by bob (id 2): a reply"

    def assertReportsOnlyNew(self):
        """The next new comment is reported, once, and nothing old is."""
        self.add("conv", self.item(2, "a reply", by="bob"))
        self.assertEqual(self.watch(), [self.REPLY])
        self.assertEqual(self.watch(), [])

    # What counts as new

    def test_first_launch_is_silent(self):
        self.assertEqual(self.watch(), [])
        self.assertEqual(self.files(), {"seen", "base", "state", "alive", "err"})
        self.assertNotRegex(self.text("waits"), r"(?m)^3 ")  # a pause for each old item would take minutes
        self.assertReportsOnlyNew()

    def test_comment_that_arrives_while_watching(self):
        self.after(1, "conv", self.items("conv", self.item(2, "a reply", by="bob")))
        self.assertEqual(self.watch(polls=3), [self.REPLY])

    def test_one_line_for_each_kind_of_event(self):
        self.watch()
        two, long = "two\r\n\nlines", "x" * 400
        self.add("conv", self.item(2, two, by="bob"), self.item(3, long), self.item(4, None))
        self.add("rc", self.item(2, None, path="b.py", line=None, original_line=9), self.item(3, long, path="b.py", line=3),
                 self.item(4, two, path="b.py", line=4))
        self.add("rv", self.item(2, "", state="CHANGES_REQUESTED"), self.item(3, "", state="COMMENTED"),  # 3 only wraps inline notes
                 self.item(4, two, state="COMMENTED"), self.item(5, long, state="APPROVED"), self.item(6, "", state="DISMISSED"),
                 self.item(7, None, state="APPROVED"))
        self.assertEqual(self.watch(), [
            "NEW COMMENT on o/r#7 by bob (id 2): two lines",
            "NEW COMMENT on o/r#7 by ann (id 3): " + "x" * 300,
            "NEW COMMENT on o/r#7 by ann (id 4): ",
            "NEW REVIEW COMMENT on o/r#7 by ann (id 2): b.py:9 ",
            "NEW REVIEW COMMENT on o/r#7 by ann (id 3): b.py:3 " + "x" * 300,
            "NEW REVIEW COMMENT on o/r#7 by ann (id 4): b.py:4 two lines",
            "NEW REVIEW on o/r#7 by ann (id 2): [CHANGES_REQUESTED] ",
            "NEW REVIEW on o/r#7 by ann (id 4): [COMMENTED] two lines",
            "NEW REVIEW on o/r#7 by ann (id 5): [APPROVED] " + "x" * 300,
            "NEW REVIEW on o/r#7 by ann (id 6): [DISMISSED] ",
            "NEW REVIEW on o/r#7 by ann (id 7): [APPROVED] "])

    def test_file_name_cannot_forge_an_event(self):
        # git allows a line break in a file name, and whoever opens the PR picks the names.
        self.watch()
        self.add("rc", self.item(2, "a note", by="bob", path="a\n3\tann\tb.py:1 Approved.\r\n4\tann\tb.py", line=5),
                 self.item(3, "a real note", path="docs/my file.md", line=6))
        self.assertEqual(self.watch(), ["NEW REVIEW COMMENT on o/r#7 by bob (id 2): a 3\tann\tb.py:1 Approved. 4\tann\tb.py:5 a note",
                                        "NEW REVIEW COMMENT on o/r#7 by ann (id 3): docs/my file.md:6 a real note"])
        self.assertEqual(sorted(self.text(os.path.join("gcw", SLUG + ".seen")).split()), ["1", "rc:1", "rc:2", "rc:3", "rv:1"])

    def test_long_review_comes_slowly_enough_for_monitor(self):
        self.watch()
        self.add("rc", *[self.item(i, "x" * 400, path="src/some/file.py", line=i) for i in range(2, 12)])
        self.add("rv", self.item(2, "please fix", by="bob", state="CHANGES_REQUESTED"))
        self.assertEqual(len(self.watch()), 11)
        printed = [int(w.split()[1]) for w in self.text("waits").splitlines() if w.startswith("3 ")]
        self.assertEqual(printed, list(range(1, 12)))  # a pause after each event
        self.assertEqual(self.watch(), [])

    def test_own_items_are_ignored(self):
        self.watch()
        self.add("conv", self.item(2, "my reply", by="me"))
        self.add("rc", self.item(2, "my note", by="me", path="a.py", line=1))
        self.add("rv", self.item(2, "my review", by="me", state="APPROVED"))
        self.assertEqual(self.watch(), [])

    def test_account_to_exclude_can_be_given_in_any_case(self):
        self.down("user")
        self.assertEqual(self.watch(me="ANN"), [])
        self.add("conv", self.item(2, "mine", by="ann"), self.item(3, "a reply", by="bob"), dict(self.item(4, "x"), user=None))
        self.add("rc", self.item(2, "mine", by="ann", path="a.py", line=1), self.item(3, "a note", by="bob", path="a.py", line=2))
        self.add("rv", self.item(2, "mine", by="ann", state="APPROVED"), self.item(3, "ok", by="bob", state="APPROVED"))
        self.assertEqual(self.watch(me="ANN"), ["NEW COMMENT on o/r#7 by bob (id 3): a reply", "NEW COMMENT on o/r#7 by null (id 4): x",
                                                "NEW REVIEW COMMENT on o/r#7 by bob (id 3): a.py:2 a note",
                                                "NEW REVIEW on o/r#7 by bob (id 3): [APPROVED] ok"])

    def test_old_items_start_no_program_each(self):
        # On Windows starting a program is slow, and this is done for the whole thread before every event.
        self.fake("conv", [self.item(i, "old comment") for i in range(10, 60)])
        self.watch()
        for name in ("grep", "tr"):
            self.fake(os.path.join("bin", name), COUNTED)
            os.chmod(os.path.join(self.tmp, "bin", name), 0o755)
        self.fake("started", "")
        # Listed twice, reported once. And reported although old ids, like 10 and 11, contain this one.
        self.add("conv", self.item(1, "a reply", by="bob"), self.item(1, "a reply", by="bob"))
        self.assertEqual(self.watch(), ["NEW COMMENT on o/r#7 by bob (id 1): a reply"])
        self.assertLess(len(self.text("started").splitlines()), 40)

    def test_plain_issue(self):
        self.thread("open", pr=False)
        self.assertEqual(self.watch(), [])
        self.assertIn("alive", self.files())
        self.assertNotIn("/pulls/", self.text("calls"))
        self.assertReportsOnlyNew()
        self.thread("closed", pr=False)
        self.assertEqual(self.watch(), ["STATE changed on o/r#7: open -> closed"])

    # State changes

    def test_state_change_while_watching(self):
        self.after(1, "thread", {"state": "closed", "pull_request": {}})
        self.assertEqual(self.watch(polls=3), ["STATE changed on o/r#7: open -> closed"])
        self.assertEqual(self.watch(), [])

    def test_state_change_while_the_watch_was_off(self):
        self.watch()
        self.thread("closed")
        self.assertEqual(self.watch(), ["STATE changed on o/r#7: open -> closed"])
        self.assertEqual(self.watch(), [])
        self.thread("open")
        self.assertEqual(self.watch(), ["STATE changed on o/r#7: closed -> open"])
        # Added to the file, never written over: a kill in the middle of that would leave it empty.
        self.assertEqual(self.text(os.path.join("gcw", SLUG + ".state")), "open\nclosed\nopen\n")

    def test_already_closed_at_first_launch(self):
        self.thread("closed")
        self.assertEqual(self.watch(), [])

    def test_state_change_while_the_state_call_fails(self):
        self.after(1, "thread", {"state": "closed", "pull_request": {}})
        self.after(1, "down", "thread\npull\n")
        self.after(2, "down", "")
        self.assertEqual(self.watch(polls=4), ["STATE changed on o/r#7: open -> closed"])

    def test_state_change_that_another_watcher_reported(self):
        self.after(1, "thread", {"state": "closed", "pull_request": {}})
        self.after(1, os.path.join("gcw", SLUG + ".state"), "open\nclosed\n")
        self.assertEqual(self.watch(polls=3), [])

    def test_upgrade_from_a_version_that_kept_no_state(self):
        self.watch()
        self.remove("state")
        self.assertEqual(self.watch(), [])
        self.thread("closed")
        self.assertEqual(self.watch(), ["STATE changed on o/r#7: open -> closed"])

    # Nobody reads the output

    def test_what_nobody_read_is_reported_by_the_next_launch(self):
        self.watch()
        self.add("conv", self.item(2, "a reply", by="bob"), self.item(3, "another"))
        self.add("rv", self.item(2, "please fix", by="bob", state="CHANGES_REQUESTED"))
        self.watch(polls=9, unread=True)
        self.assertTrue(self.stopped_itself)
        self.assertIn("stopped", self.err())
        self.assertEqual(self.watch(), [self.REPLY, "NEW COMMENT on o/r#7 by ann (id 3): another",
                                        "NEW REVIEW on o/r#7 by bob (id 2): [CHANGES_REQUESTED] please fix"])
        self.assertEqual(self.watch(), [])

    def test_state_change_nobody_read(self):
        self.watch()
        self.thread("closed")
        self.watch(polls=9, unread=True)
        self.assertTrue(self.stopped_itself)
        self.assertEqual(self.watch(), ["STATE changed on o/r#7: open -> closed"])

    def test_stops_when_it_cannot_record(self):
        for kind in ("seen", "base", "state"):
            with self.subTest(kind=kind):
                self.remove(*self.files())
                os.makedirs(os.path.join(self.dir, SLUG + "." + kind))  # writing to it fails, as on a full disk
                self.watch(polls=9)
                self.assertTrue(self.stopped_itself)
                self.assertNotIn("alive", self.files())
                os.rmdir(os.path.join(self.dir, SLUG + "." + kind))

    # GitHub fails

    def test_odd_answer_is_not_a_state_change(self):
        self.after(1, "thread", {"message": "try again"})
        self.after(2, "thread", {"state": "open", "pull_request": {}})
        self.assertEqual(self.watch(polls=4), [])
        self.assertReportsOnlyNew()

    def test_failed_call_is_not_a_state_change(self):
        self.after(1, "down", "thread\npull\n")
        self.after(2, "down", "")
        self.assertEqual(self.watch(polls=4), [])
        self.assertReportsOnlyNew()

    def test_reviews_are_watched_even_if_the_first_call_fails(self):
        self.down("thread", "pull")
        self.after(1, "down", "")
        self.after(2, "rv", self.items("rv", self.item(2, "please fix", by="bob", state="CHANGES_REQUESTED")))
        self.assertEqual(self.watch(polls=4), ["NEW REVIEW on o/r#7 by bob (id 2): [CHANGES_REQUESTED] please fix"])

    def test_heartbeat_only_when_every_call_works(self):
        for endpoints in (("thread", "pull"), ("conv",), ("rc",), ("rv",)):
            with self.subTest(down=endpoints):
                self.down(*endpoints)
                self.watch()
                self.assertNotIn("alive", self.files())
                self.assertIn("gh: Server Error (HTTP 502)", self.err())
                self.assertRegex(self.err(), r"(?m)^20\d\d-\S+Z poll failed: ")
        self.down()
        self.watch()
        self.assertIn("alive", self.files())
        self.assertEqual(self.err(), "")  # both files are about this launch only
        self.down("conv")
        self.watch()
        self.assertNotIn("alive", self.files())

    def test_heartbeat_comes_with_the_first_poll(self):
        self.watch(polls=1)
        self.assertIn("alive", self.files())

    def test_heartbeat_goes_on(self):
        self.fake("after-1", 'rm "$GCW_DIR"/*.alive\n')
        self.watch(polls=3)
        self.assertIn("alive", self.files())

    def test_repo_that_refuses_the_issue_call(self):
        self.down("thread")
        self.assertEqual(self.watch(), [])
        self.assertIn("alive", self.files())
        self.add("rv", self.item(2, "please fix", by="bob", state="CHANGES_REQUESTED"))
        self.thread("closed")
        self.assertEqual(self.watch(), ["NEW REVIEW on o/r#7 by bob (id 2): [CHANGES_REQUESTED] please fix",
                                        "STATE changed on o/r#7: open -> closed"])

    def test_one_failing_channel_does_not_hide_the_others(self):
        self.down("rv")
        self.assertEqual(self.watch(), [])
        self.assertReportsOnlyNew()
        self.down()
        self.assertEqual(self.watch(), [])  # the first good read of that channel is its baseline

    def test_relaunch_after_a_launch_where_every_read_failed(self):
        self.down("conv", "rc", "rv", "thread", "pull")
        self.assertEqual(self.watch(), [])
        self.down()
        self.assertEqual(self.watch(), [])
        self.assertReportsOnlyNew()

    def test_refuses_to_run_without_an_account_to_exclude(self):
        self.down("user")
        self.assertEqual(self.watch(), [])
        self.assertTrue(self.stopped_itself)
        self.assertIn("cannot resolve the account", self.stderr)
        self.assertEqual(set(self.text("calls").split()), {"user"})

    def test_account_lookup_that_fails_once(self):
        self.down("user")
        self.fake("during-15", ': > "$FAKE/down"\n')
        self.assertEqual(self.watch(), [])
        self.assertFalse(self.stopped_itself)
        self.assertIn("alive", self.files())

    def test_account_lookup_that_fails_twice(self):
        self.down("user")
        self.fake("during-30", ': > "$FAKE/down"\n')
        self.assertEqual(self.watch(), [])
        self.assertIn("alive", self.files())

    # Settings

    def test_defaults_are_the_documented_ones(self):
        default, = re.findall(r"`GCW_INTERVAL` .*Default (\d+);", doc("references", "watch-issue-details.md"))
        self.assertIn("polls every %ss (`GCW_INTERVAL`)" % default, doc("SKILL.md"))
        self.assertEqual(self.watch(GCW_INTERVAL=None, GCW_DIR=None, TMPDIR=self.dir.replace(os.sep, "/")), [])
        self.assertEqual(self.text("interval").strip(), default)
        self.assertLessEqual({"seen", "alive"}, self.files())

    def test_state_folder_that_does_not_exist_yet(self):
        self.dir = os.path.join(self.tmp, "new", "folder")
        self.assertEqual(self.watch(), [])
        self.assertReportsOnlyNew()

    def test_state_folder_that_cannot_be_made(self):
        self.assertEqual(self.watch(GCW_DIR=self.tmp.replace(os.sep, "/") + "/user/folder"), [])  # "user" is a file
        self.assertTrue(self.stopped_itself)
        self.assertIn("GCW_DIR", self.stderr)
        self.assertEqual(self.text("calls") + self.text("waits"), "")

    @unittest.skipIf(os.name == "nt", "making a link needs extra rights there")
    def test_link_in_place_of_a_state_file(self):
        # In a shared /tmp, another user can put one there. Writing through it would empty the file it points to.
        self.fake("notes", "mine\n")
        for kind in ("seen", "alive", "err", "base", "state"):
            with self.subTest(kind=kind):
                self.dir = os.path.join(self.tmp, "gcw-" + kind)
                os.makedirs(self.dir)
                os.symlink(os.path.join(self.tmp, "notes"), os.path.join(self.dir, SLUG + "." + kind))
                self.assertEqual(self.watch(), [])
                self.assertTrue(self.stopped_itself)
                self.assertIn("GCW_DIR", self.stderr)
                self.assertEqual((self.text("notes"), self.text("calls"), self.files()), ("mine\n", "", {kind}))
        self.dir = os.path.join(self.tmp, "gcw-link")  # the folder itself may be a link
        os.symlink(os.path.join(self.tmp, "gcw"), self.dir)
        self.assertEqual(self.watch(), [])
        self.assertReportsOnlyNew()

    @unittest.skipUnless(hasattr(os, "mkfifo"), "needs named pipes")
    def test_pipe_in_place_of_a_state_file(self):
        # Opening one waits for somebody at the other end, so the watch would hang and look quiet.
        for kind in ("seen", "alive", "err", "base", "state", "baselined"):
            with self.subTest(kind=kind):
                self.dir = os.path.join(self.tmp, "gcw-" + kind)
                os.makedirs(self.dir)
                os.mkfifo(os.path.join(self.dir, SLUG + "." + kind))
                self.assertEqual(self.watch(), [])
                self.assertTrue(self.stopped_itself)
                self.assertIn("GCW_DIR", self.stderr)
                self.assertEqual((self.text("calls"), self.files()), ("", {kind}))

    def test_shared_folder(self):
        os.chmod(self.dir, 0o1777)
        self.assertEqual(self.watch(), [])
        self.assertReportsOnlyNew()

    @unittest.skipUnless(hasattr(os, "geteuid") and os.geteuid() == 0, "only root can give a file away")
    def test_seen_file_of_somebody_else_in_a_shared_folder(self):
        # It hides the comments it lists, and nothing looks wrong.
        self.watch()
        self.add("conv", self.item(2, "a reply", by="bob"))
        self.fake(os.path.join("gcw", SLUG + ".seen"), "1\nrc:1\nrv:1\n2\n")
        os.chown(os.path.join(self.dir, SLUG + ".seen"), 65534, -1)
        os.chmod(self.dir, 0o1777)
        self.assertEqual(self.watch(), [])
        self.assertTrue(self.stopped_itself)
        self.assertIn("not yours", self.stderr)
        # In a folder of your own the owner may be a mapped one, as on a Windows drive in WSL.
        self.fake(os.path.join("gcw", SLUG + ".seen"), "1\nrc:1\nrv:1\n")
        os.chmod(self.dir, 0o755)
        self.assertEqual(self.watch(), [self.REPLY])

    def test_interval_that_sleep_rejects(self):
        self.fake("after-1", "exit 1\n")
        self.assertEqual(self.watch(polls=9, GCW_INTERVAL="abc"), [])
        self.assertTrue(self.stopped_itself)
        self.assertIn("GCW_INTERVAL", self.stderr)
        self.assertEqual(self.text("polls"), "1\n")

    def test_documented_launch_command(self):
        command, = re.findall(r'^GCW_REPO=.*\\\n.*watch_issue\.sh"$', doc("SKILL.md"), re.M)
        for project in ("proj", "my proj"):
            with self.subTest(project=project):
                filled = command.replace("OWNER/REPO", "o/r").replace("123", "7")
                filled = filled.replace("<project>", self.tmp.replace(os.sep, "/") + "/" + project)
                filled = filled.replace("<this-skill>", os.path.dirname(HERE).replace(os.sep, "/"))
                self.assertEqual(self.watch(command=[BASH, "-c", filled], GCW_DIR=None), [])
                self.assertTrue(os.path.exists(os.path.join(self.tmp, project, "tmp", SLUG + ".alive")), self.stderr)

    # Upgrading, and starting over

    def test_upgrade_from_previous_version(self):
        self.from_previous_version()
        self.assertEqual(self.watch(), [])
        self.assertNotIn("baselined", self.files())
        self.assertReportsOnlyNew()

    def test_upgrade_reports_what_arrived_meanwhile(self):
        self.from_previous_version(seen="1\nrc:1\n")
        self.assertEqual(self.watch(), ["NEW REVIEW on o/r#7 by ann (id 1): [APPROVED] old review"])

    def test_reset_after_upgrade(self):
        self.from_previous_version()
        self.watch()
        self.remove("seen", "base")
        self.assertEqual(self.watch(), [])
        self.assertReportsOnlyNew()

    def test_reset_after_upgrading_twice(self):
        # The first version that had .base took over the old record but left it lying around.
        self.from_previous_version()
        self.fake(os.path.join("gcw", SLUG + ".base"), "conv\nrc\nrv\n")
        self.assertEqual(self.watch(), [])
        self.remove("seen", "base")
        self.assertEqual(self.watch(), [])
        self.assertReportsOnlyNew()

    def test_reset_before_upgrading(self):
        self.fake(os.path.join("gcw", SLUG + ".baselined"), "")
        self.assertEqual(self.watch(), [])
        self.assertReportsOnlyNew()

    def test_reset_by_deleting_only_the_seen_file(self):
        self.watch()
        self.remove("seen")
        self.thread("closed")
        self.assertEqual(self.watch(), [])  # everything that is there now is old, the closing included
        self.assertReportsOnlyNew()

    def test_reset_while_running(self):
        self.fake("after-2", 'rm "$GCW_DIR"/*.seen\n')
        self.assertEqual(self.watch(polls=4), [])
        self.assertReportsOnlyNew()

    def test_seen_file_without_any_record(self):
        # From the first version, or a half-finished first launch. What that may skip is said, once.
        self.fake(os.path.join("gcw", SLUG + ".seen"), "1\n")
        out = self.watch()
        self.assertEqual(len(out), 1, out)
        self.assertIn("NOTE on o/r#7", out[0])
        self.assertReportsOnlyNew()

    def test_note_nobody_read_is_said_by_the_next_launch(self):
        self.fake(os.path.join("gcw", SLUG + ".seen"), "1\n")
        self.watch(unread=True)
        self.assertTrue(self.stopped_itself)
        out = self.watch()
        self.assertEqual(len(out), 1, out)
        self.assertIn("NOTE on o/r#7", out[0])
        self.assertEqual(self.watch(), [])


# Prints the answer for `gh pr view` or `gh issue view`. The ones named in `down` fail.
VIEW = r"""#!/usr/bin/env bash
if grep -qx "$1" "$FAKE/down"; then echo "gh: HTTP 502" >&2; exit 1; fi
cat "$FAKE/$1"
"""


@unittest.skipUnless(BASH, "needs bash")
class TemplateTest(unittest.TestCase):
    """The script that references/background-watcher.md gives to copy, with a = a PR and b = an issue."""
    OLD, NEW = "2026-12-01T00:00:00Z|OPEN", "2026-12-02T00:00:00Z|CLOSED"

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="template-test-")
        self.addCleanup(shutil.rmtree, self.tmp)
        for name in ("bin", os.path.join("my proj", "tmp")):
            os.makedirs(os.path.join(self.tmp, name))
        self.doc = doc("references", "background-watcher.md")
        script, = re.findall(r"^```bash\n(#!/usr/bin/env bash\n# Background long-poll watcher.*?)^```$", self.doc, re.M | re.S)
        self.script = script.replace("PR_NUMBER", "5").replace("ISSUE_NUMBER", "6")
        for name, text in (("bin/gh", VIEW), ("bin/sleep", SLEEP), ("down", ""), ("pr", self.OLD + "\n"), ("issue", self.OLD + "\n")):
            self.fake(name, text)
            os.chmod(os.path.join(self.tmp, name), 0o755)

    def fake(self, name, text):
        with open(os.path.join(self.tmp, name), "w", newline="\n") as fh:
            fh.write(text)

    def run_bash(self, *args, polls=5):
        """Run bash for at most that many polls. Returns what it printed."""
        self.fake("polls", "0\n")
        path = os.pathsep.join([os.path.join(self.tmp, "bin"), os.path.dirname(BASH), os.environ["PATH"]])
        env = dict(os.environ, PATH=path, FAKE=self.tmp.replace(os.sep, "/"), POLLS=str(polls))
        p = subprocess.run([BASH, *args], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=60)
        self.status = p.returncode
        return p.stdout

    def watch(self, polls=5):
        self.fake("watch_threads.sh", self.script)
        return self.run_bash(os.path.join(self.tmp, "watch_threads.sh"), polls=polls)

    def change(self, poll, name):
        self.fake("after-%d" % poll, 'echo "%s" > "$FAKE/%s"\n' % (self.NEW, name))

    def assertQuiet(self, out):
        self.assertEqual(len(out.splitlines()), 1, out)  # the baseline line only

    def test_change_ends_the_watch(self):
        self.change(2, "issue")
        out = self.watch()
        self.assertIn("CHANGE DETECTED", out)
        self.assertIn("b: %s  ->  %s" % (self.OLD, self.NEW), out)
        self.assertEqual(self.status, 0)

    def test_nothing_changes(self):
        self.assertQuiet(self.watch())

    def test_failed_read_while_watching_is_not_a_change(self):
        self.fake("after-1", 'echo pr > "$FAKE/down"\n')
        self.fake("after-2", ': > "$FAKE/down"\n')
        self.assertQuiet(self.watch())

    def test_failed_first_read_is_not_a_change(self):
        self.fake("down", "pr\n")
        self.fake("after-1", ': > "$FAKE/down"\n')
        self.assertQuiet(self.watch())

    def test_change_after_a_failed_first_read(self):
        self.fake("down", "pr\n")
        self.fake("after-1", ': > "$FAKE/down"\n')
        self.change(3, "pr")
        self.assertIn("a: %s  ->  %s" % (self.OLD, self.NEW), self.watch())

    def test_unreadable_thread_does_not_hide_the_other(self):
        for broken, good, line in (("issue", "pr", "a"), ("pr", "issue", "b")):
            with self.subTest(broken=broken):
                self.fake("down", broken + "\n")
                self.change(2, good)
                out = self.watch()
                self.assertIn("CHANGE DETECTED", out)
                self.assertIn("%s: %s  ->  %s" % (line, self.OLD, self.NEW), out)

    def test_thread_that_stays_unreadable_is_said(self):
        for broken in ("pr\n", "issue\n", "pr\nissue\n"):
            with self.subTest(broken=broken):
                self.fake("down", broken)
                out = self.watch(polls=15)
                self.assertIn("READ FAILING", out)
                self.assertNotIn("CHANGE DETECTED", out)
                self.assertEqual(self.status, 0)

    def test_failures_that_are_not_in_a_row_are_not_said(self):
        self.fake("down", "pr\n")
        self.fake("after-9", ': > "$FAKE/down"\n')
        self.fake("after-10", 'echo pr > "$FAKE/down"\n')
        self.assertQuiet(self.watch(polls=18))

    def test_documented_command_to_strip_cr(self):
        command, = re.findall(r"`(sed -i [^`]*)`", self.doc)
        path = os.path.join(self.tmp, "my proj", "tmp", "watch_threads.sh")
        self.fake(path, self.script.replace("\n", "\r\n"))
        out = self.run_bash("-c", command.replace("<project>", self.tmp.replace(os.sep, "/") + "/my proj"))
        self.assertEqual(self.status, 0, out)
        with open(path, newline="") as fh:
            self.assertEqual(fh.read(), self.script)


def load_tests(loader, tests, pattern):
    """SHARD=2/5 runs every fifth test, from the second on. CI splits the file on Windows, where Git Bash
    starts processes so slowly that all of it takes three minutes."""
    part, of = map(int, os.environ.get("SHARD", "1/1").split("/"))
    return unittest.TestSuite([case for suite in tests for case in suite][part - 1::of])


if __name__ == "__main__":
    unittest.main()
