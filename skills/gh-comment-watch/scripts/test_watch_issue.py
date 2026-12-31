#!/usr/bin/env python3
"""Regression tests for watch_issue.sh, run against a fake `gh`: old comments must never be reported
as NEW, and new ones must never be missed.

Usage: python3 -m unittest test_watch_issue
"""
import os, shutil, subprocess, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SLUG = "gcw-o_r-7"

# Serves each channel from a file; a channel listed in `down` fails like an HTTP error.
GH = r"""#!/usr/bin/env bash
case "$*" in
  *"api user"*) f=user;;
  *"/issues/7/comments"*) f=conv;;
  *"/pulls/7/comments"*) f=rc;;
  *"/pulls/7/reviews"*) f=rv;;
  *"/pulls/7 "*) f=pull;;
  *"/issues/7 "*) f=state;;
esac
if grep -qx "$f" "$FAKE/down"; then echo "HTTP 502" >&2; exit 1; fi
cat "$FAKE/$f"
"""
# The watcher sleeps once per poll. This counts polls instead of waiting, runs the test's step for
# that poll, and stops the watcher after the last one.
SLEEP = r"""#!/usr/bin/env bash
n=$(( $(cat "$FAKE/polls") + 1 )); echo $n > "$FAKE/polls"
if [ -f "$FAKE/after-$n" ]; then . "$FAKE/after-$n"; fi
if [ $n -ge "$POLLS" ]; then kill $PPID; fi
"""


@unittest.skipIf(os.name == "nt" or not shutil.which("bash"), "needs bash")
class WatchTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="watch-test-")
        self.addCleanup(shutil.rmtree, self.tmp)
        self.dir = os.path.join(self.tmp, "gcw")
        os.makedirs(self.dir)
        for name, text in (("gh", GH), ("sleep", SLEEP)):
            self.fake(os.path.join("bin", name), text)
            os.chmod(os.path.join(self.tmp, "bin", name), 0o755)
        self.fake("down", "")
        for name, text in (("user", "me"), ("pull", "7"), ("state", "open"), ("conv", "1\tann\told comment"),
                           ("rc", "1\tann\ta.py:1 old note"), ("rv", "1\tann\t[APPROVED] old review")):
            self.fake(name, text + "\n")

    def fake(self, name, text, mode="w"):
        path = os.path.join(self.tmp, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, mode) as fh:
            fh.write(text)

    def watch(self, polls=2):
        """Run the watcher for that many polls and return the lines it reported."""
        self.fake("polls", "0\n")
        env = dict(os.environ, PATH=os.path.join(self.tmp, "bin") + os.pathsep + os.environ["PATH"], FAKE=self.tmp,
                   POLLS=str(polls), GCW_REPO="o/r", GCW_NUMBER="7", GCW_DIR=self.dir)
        env.pop("GCW_ME", None)
        r = subprocess.run(["bash", os.path.join(HERE, "watch_issue.sh")], env=env, capture_output=True, text=True, timeout=60)
        self.stderr = r.stderr
        return r.stdout.splitlines()

    def files(self):
        return {f[len(SLUG) + 1:] for f in os.listdir(self.dir)}

    def remove(self, *kinds):
        for kind in kinds:
            os.remove(os.path.join(self.dir, SLUG + "." + kind))

    def from_previous_version(self, seen="1\nrc:1\nrv:1\n"):
        """The state files the version before .base left for a thread it had read in full."""
        self.fake(os.path.join("gcw", SLUG + ".seen"), seen)
        self.fake(os.path.join("gcw", SLUG + ".baselined"), "")

    def assertReportsOnlyNew(self):
        """The next new comment is reported, once, and nothing old is."""
        self.fake("conv", "2\tbob\ta reply\n", mode="a")
        lines = self.watch()
        self.assertEqual(len(lines), 1, lines)
        self.assertIn("NEW COMMENT on o/r#7 by bob (id 2): a reply", lines[0])

    def test_first_launch_is_silent(self):
        self.assertEqual(self.watch(), [])
        self.assertEqual(self.files(), {"seen", "base", "alive", "err"})
        self.assertReportsOnlyNew()

    def test_comment_that_arrives_while_watching(self):
        self.fake("after-1", "printf '2\\tbob\\ta reply\\n' >> \"$FAKE/conv\"\n")
        self.assertEqual(len(self.watch(polls=3)), 1)

    def test_state_change(self):
        self.fake("after-1", "echo closed > \"$FAKE/state\"\n")
        self.assertEqual(self.watch(polls=3), ["STATE changed on o/r#7: open -> closed"])

    def test_upgrade_from_previous_version(self):
        self.from_previous_version()
        self.assertEqual(self.watch(), [])
        self.assertNotIn("baselined", self.files())
        self.assertReportsOnlyNew()

    def test_upgrade_reports_what_arrived_meanwhile(self):
        self.from_previous_version(seen="1\nrc:1\n")
        self.assertEqual(len(self.watch()), 1)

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
        self.assertEqual(self.watch(), [])
        self.assertReportsOnlyNew()

    def test_reset_while_running(self):
        self.fake("after-2", 'rm "$GCW_DIR"/*.seen\n')
        self.assertEqual(self.watch(polls=4), [])
        self.assertReportsOnlyNew()

    def test_one_failing_channel_does_not_hide_the_others(self):
        self.fake("down", "rv\n")
        self.assertEqual(self.watch(), [])
        self.assertReportsOnlyNew()
        self.assertNotIn("alive", self.files())  # the heartbeat must not claim all is well
        self.fake("down", "")
        self.assertEqual(self.watch(), [])  # the first good read of that channel is its baseline

    def test_relaunch_after_a_launch_where_every_read_failed(self):
        self.fake("down", "conv\nrc\nrv\nstate\n")
        self.assertEqual(self.watch(), [])
        self.fake("down", "")
        self.assertEqual(self.watch(), [])
        self.assertReportsOnlyNew()

    def test_half_finished_first_launch_is_not_trusted(self):
        self.fake(os.path.join("gcw", SLUG + ".seen"), "1\n")  # stopped before the other two channels
        self.assertEqual(self.watch(), [])
        self.assertReportsOnlyNew()

    def test_refuses_to_run_without_an_account_to_exclude(self):
        self.fake("down", "user\n")
        self.assertEqual(self.watch(), [])
        self.assertIn("cannot resolve the account", self.stderr)


if __name__ == "__main__":
    unittest.main()
