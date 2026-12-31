#!/usr/bin/env python3
"""Regression tests for watch_issue.sh, run against a fake `gh`: old comments must never be reported
as NEW, and new ones must never be missed.

The fake runs the watcher's own --jq filters with jq. It also fails the way the real gh does: the
error message goes to stdout, where the answer would be, and only the exit status gives it away.

Usage: python3 -m unittest test_watch_issue   (needs bash and jq; on Windows, Git Bash)
"""
import json, os, shutil, subprocess, tempfile, unittest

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
# planned for after that poll, and stops the watcher after the last one. For the shorter waits, it notes
# how many lines had been printed by then.
SLEEP = r"""#!/usr/bin/env bash
if [ "$1" != "$GCW_INTERVAL" ]; then
  echo "$1 $(wc -l < "$FAKE/out")" >> "$FAKE/waits"
  if [ -f "$FAKE/during-$1" ]; then . "$FAKE/during-$1"; fi
  exit
fi
n=$(( $(cat "$FAKE/polls") + 1 )); echo $n > "$FAKE/polls"
if [ -f "$FAKE/after-$n" ]; then . "$FAKE/after-$n"; fi
if [ $n -ge "$POLLS" ]; then kill $PPID; fi
"""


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

    def watch(self, polls=2, unread=False, me=None):
        """Run the watcher for that many polls and return the lines it reported. With unread=True nobody
        reads them, as when Claude Code crashed and left the watcher running."""
        self.fake("polls", "0\n")
        for name in ("calls", "waits", "out"):
            self.fake(name, "")
        path = os.pathsep.join([os.path.join(self.tmp, "bin"), os.path.dirname(BASH), os.environ["PATH"]])
        env = dict(os.environ, PATH=path, FAKE=self.tmp.replace(os.sep, "/"), GCW_DIR=self.dir.replace(os.sep, "/"),
                   POLLS=str(polls), GCW_REPO="o/r", GCW_NUMBER="7", GCW_INTERVAL="77")
        env.pop("GCW_ME", None)
        if me:
            env["GCW_ME"] = me
        if unread:
            reader, out = os.pipe()
            os.close(reader)
        else:
            out = os.open(os.path.join(self.tmp, "out"), os.O_WRONLY)
        p = subprocess.Popen([BASH, os.path.join(HERE, "watch_issue.sh")], env=env, stdout=out, stderr=subprocess.PIPE, text=True)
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
        self.add("conv", self.item(2, "two\r\n\nlines", by="bob"))
        self.add("rc", self.item(2, None, path="b.py", line=None, original_line=9), self.item(3, "x" * 400, path="b.py", line=3))
        self.add("rv", self.item(2, "", state="CHANGES_REQUESTED"), self.item(3, "", state="COMMENTED"))  # 3 only wraps inline notes
        self.assertEqual(self.watch(), [
            "NEW COMMENT on o/r#7 by bob (id 2): two lines",
            "NEW REVIEW COMMENT on o/r#7 by ann (id 2): b.py:9 ",
            "NEW REVIEW COMMENT on o/r#7 by ann (id 3): b.py:3 " + "x" * 300,
            "NEW REVIEW on o/r#7 by ann (id 2): [CHANGES_REQUESTED] "])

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
        self.assertEqual(self.watch(me="ANN"), ["NEW COMMENT on o/r#7 by bob (id 3): a reply", "NEW COMMENT on o/r#7 by null (id 4): x"])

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


if __name__ == "__main__":
    unittest.main()
