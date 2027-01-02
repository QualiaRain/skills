#!/usr/bin/env python3
"""ghsafe - safe programmatic edits to GitHub comment / PR / issue bodies from Windows.

Closes the two traps that have each corrupted LIVE upstream content from Windows:

  1. cp1252 mojibake - capturing gh's UTF-8 output with the Windows locale codec
     turns an em-dash into `a-eur-"` and publishes it. (PYTHONUTF8=1 also helps,
     but this tool NEVER relies on it; it always decodes UTF-8 explicitly, so it is
     correct with or without that setting.)

  2. CRLF doubling - writing an already-CRLF body through a Windows text-mode file
     (`open(p,"w")` without newline="") turns every `\\r\\n` into `\\r\\r\\n`. GitHub
     renders the double-CR as a paragraph break, SHATTERING fenced code blocks into
     one box per line. The fence COUNT stays the same, so content-only checks miss it.

Invariants enforced on every write:
  - fetch body as BYTES, decode utf-8 (never the locale codec)
  - normalize to `\\n`-only (strip every `\\r`) before posting
  - PATCH/POST via `gh api --input -` with a JSON payload on stdin
    (no text-mode temp file - that is exactly what doubled the CRs)
  - round-trip verify: re-fetch and assert 0 carriage returns + content matches
  - refuse (before any write) an empty body or text that is already cp1252 mojibake;
    `--allow-empty` / `--allow-mojibake` override

Exit codes: 0 ok; 1 refused before writing, a usage error, or a gh call failed; 2 written but
the verify found a mismatch. Where the message of a 1 says "the write WAS applied" or "most
likely posted", the text is live. Any other POST or PATCH that failed may have landed too, so
look at the live text before you try again.

CLI:
  python ghsafe.py get     --repo O/R --kind comment|review-comment|issue|pr --id N [--out F]
  python ghsafe.py set     --repo O/R --kind ...           --id N --body-file F
  python ghsafe.py prepend --repo O/R --kind ...           --id N --note-file F [--if-absent MARK]
  python ghsafe.py append  --repo O/R --kind ...           --id N --text-file F [--sep S]
  python ghsafe.py post    --repo O/R --issue N --body-file F     # new issue/PR comment

`--kind` maps to the GitHub API object:
  comment        = a conversation comment   -> /repos/{repo}/issues/comments/{id}
  review-comment = an inline code comment   -> /repos/{repo}/pulls/comments/{id}
  issue          = an issue body            -> /repos/{repo}/issues/{id}
  pr             = a pull-request body       -> /repos/{repo}/pulls/{id}

Body files are read as BYTES + utf-8 (text-mode reads would re-introduce trap #2).
Run `python test_ghsafe.py` for the offline self-test of the pure invariants.
"""
import argparse
import json
import os
import re
import subprocess
import sys

ENDPOINTS = {
    "comment":        "repos/{repo}/issues/comments/{id}",
    "review-comment": "repos/{repo}/pulls/comments/{id}",
    "issue":          "repos/{repo}/issues/{id}",
    "pr":             "repos/{repo}/pulls/{id}",
}


def normalize(body):
    """Collapse every line ending to a single `\\n`. Idempotent.

    A run of one-or-more `\\r` before a `\\n` (covers `\\r\\n` AND the doubled
    `\\r\\r\\n` that shattered live code blocks) collapses to one `\\n`; any
    remaining lone-`\\r` run (old-Mac endings) also becomes a single `\\n`.
    A naive `.replace` chain would turn `\\r\\r\\n` into a blank line instead.
    """
    body = re.sub(r"\r+\n", "\n", body)
    return re.sub(r"\r+", "\n", body)


class GhError(RuntimeError):
    """gh exited non-zero, or could not be started."""


class VerifyError(AssertionError):
    """The write reached GitHub, but the re-fetched body is not what was sent."""


# NBSP, guillemets, curly quotes, low quotes, ellipsis, en and em dash.
_TYPO = "\u00a0\u00ab\u00bb\u201c\u201d\u2018\u2019\u201e\u201a\u2026\u2013\u2014"
# The five bytes Windows-1252 leaves undefined. Python's codec refuses them; .NET and
# browsers map them to the C1 control with the same number.
_C1 = "\x81\x8d\x8f\x90\x9d"
# How a UTF-8 dash, curly quote, ellipsis or bullet starts when read as code page 437 / 850,
# the console pages PowerShell can decode gh output with. Only these two pairs: a full decode
# under those pages would also flag box drawing.
_CONSOLE = ("\u0393\u00c7", "\u00d4\u00c7")
# Capitals that end real words. The ones common mojibake starts with (A-circumflex, A-tilde,
# A-umlaut, A-ring, the Cyrillic and Greek leads) are left out.
_CAPS = "\u00c7\u00c8\u00c9\u00ca\u00cb\u00cc\u00cd\u00d2\u00d3\u00d4\u00d5\u00d6\u00d8\u00d9\u00da\u00db\u00dc\u00dd"


def _is_typography(run, prev):
    """True for a word-final letter followed by punctuation, which is correct text whose
    cp1252 bytes happen to be valid UTF-8: `Spa\u00df\u201c`, `r\u00e9gl\u00e9<NBSP>\u00bb`, `CAF\u00c9\u2014`.

    `prev` is the character before the run (always ASCII, or "" at the start). Asking
    for a letter there keeps a lone mangled character flagged (an okina, a combining
    accent, an IPA letter, a CJK character after a space). Still missed: such a character
    glued to an ASCII letter of the matching case, e.g. mangled `abc\u3092`.
    """
    lead, tail = run[0], run[1:]
    if run.startswith("\u00e1\u00bb"):   # mangled Vietnamese (`Nguy\u1ec5n`, `t\u1eeb`)
        return False
    if not 1 <= len(tail) <= 2 or any(c not in _TYPO for c in tail):
        return False
    if lead == "\u00df":
        return True
    if lead in "\u00e0\u00e1" or "\u00e3" <= lead <= "\u00ef":
        return prev.isalpha()
    if lead in _CAPS:
        return prev.isupper()
    return False


def find_mojibake(text):
    """Return the runs of `text` that look like UTF-8 already mis-decoded as cp1252.

    A run of non-ASCII characters is flagged when it re-encodes to cp1252 AND those
    bytes decode as different, valid UTF-8 (so `\u00e2\u20ac\u201d` -> an em-dash).
    Legitimate accented text (`\u00e9`, an em-dash) fails one of the two steps.
    Punctuation mangled by a console code page (437, 850) is flagged too.
    """
    hits = []
    for m in re.finditer(r"[^\x00-\x7f]{2,}", text):
        run = m.group()
        before, after = text[m.start() - 1:m.start()], text[m.end():m.end() + 1]
        # A letter never follows a closing guillemet, but it does follow one inside a mangled okina.
        if _is_typography(run, before) and not (run[-1] == "\u00bb" and after.isalpha()):
            continue
        if any(c in run for c in _CONSOLE):
            hits.append(run)
            continue
        try:
            raw = b"".join(bytes([ord(c)]) if c in _C1 else c.encode("cp1252") for c in run)
            fixed = raw.decode("utf-8")
        except (UnicodeEncodeError, UnicodeDecodeError):
            continue
        if fixed != run:
            hits.append(run)
    return hits


def _check_body(body, allow_empty=False, allow_mojibake=False,
                empty_hint="; pass --allow-empty if you really mean to blank it"):
    """Refuse bodies that would silently damage the live text. Raises ValueError."""
    if not allow_empty and not body.strip():
        raise ValueError("refusing to post an empty body (an empty or failed body file?)" + empty_hint)
    if not allow_mojibake:
        bad = find_mojibake(body)
        if bad:
            raise ValueError("body already contains mojibake %r - the text (your file, or the "
                             "existing live body) was mangled before this tool saw it; fix the source (or pass "
                             "--allow-mojibake if it is intentional)" % bad[:3])


def _gh(args, input_bytes=None):
    """Run `gh <args>`; return stdout BYTES. Raises GhError on non-zero with utf-8 stderr."""
    # With either of these set, gh colours its JSON even into a pipe, and then it cannot be parsed.
    env = {k: v for k, v in os.environ.items() if k not in ("CLICOLOR_FORCE", "GH_FORCE_TTY")}
    try:
        r = subprocess.run(["gh"] + args, input=input_bytes, capture_output=True, env=env)
    except FileNotFoundError:
        raise GhError("gh not found on PATH - install GitHub CLI and run `gh auth login`")
    if r.returncode != 0:
        raise GhError("gh %s failed (%d): %s" % (" ".join(args[:3]), r.returncode,
                                                 r.stderr.decode("utf-8", "replace").strip()))
    return r.stdout


def _path(repo, kind, ident):
    if kind not in ENDPOINTS:
        raise ValueError("unknown --kind %r (choose from %s)" % (kind, ", ".join(ENDPOINTS)))
    return ENDPOINTS[kind].format(repo=repo, id=ident)


def get_body(repo, kind, ident):
    """Fetch the body as a str decoded from utf-8 bytes (not the locale codec), with its
    line endings as stored."""
    raw = _gh(["api", _path(repo, kind, ident)])
    obj = json.loads(raw.decode("utf-8"))
    return obj.get("body") or ""


def _verify(repo, kind, ident, expected_clean):
    try:
        back = get_body(repo, kind, ident)
    except (GhError, ValueError) as e:   # ValueError: the answer was not JSON
        raise GhError("the write WAS applied, but the re-fetch to verify it failed (%s); "
                      "run `get` to see what landed before any retry" % e)
    crs = back.count("\r")
    if crs:  # the primary guarantee: no CRs -> no shattered code blocks
        raise VerifyError("post-write verify FAILED: %d carriage return(s) stored. The write WAS "
                          "applied; the previous body is in GitHub's edit history" % crs)
    # Content match tolerates leading/trailing newline diffs: GitHub strips/normalizes
    # surrounding blank lines on storage, which is not corruption. Interior content must match.
    if normalize(back).strip("\n") != expected_clean.strip("\n"):
        raise VerifyError("post-write verify FAILED: stored body does not match what was sent. "
                          "The write WAS applied; inspect it with `get` before retrying")
    return back


def set_body(repo, kind, ident, body, verify=True, allow_empty=False, allow_mojibake=False):
    """Replace the body. Normalizes to `\\n`, PATCHes via stdin JSON, verifies."""
    clean = normalize(body)
    _check_body(clean, allow_empty, allow_mojibake)
    payload = json.dumps({"body": clean}).encode("utf-8")
    _gh(["api", "-X", "PATCH", _path(repo, kind, ident), "--input", "-"], input_bytes=payload)
    if verify:
        _verify(repo, kind, ident, clean)
    return clean


def prepend(repo, kind, ident, note, sep="\n\n---\n\n", if_absent=None, allow_mojibake=False):
    """Prepend `note` (+ separator) to the existing body.

    If `if_absent` is given and already present in the body, do nothing (idempotent).
    """
    body = get_body(repo, kind, ident)
    if if_absent is not None and normalize(if_absent) in normalize(body):
        return None  # already prepended; no-op
    if not normalize(note).strip():
        raise ValueError("refusing to prepend an empty note")
    new = _join(normalize(note), sep, normalize(body))
    return set_body(repo, kind, ident, new, allow_mojibake=allow_mojibake)


def _join(left, sep, right):
    """Join with `sep`, dropping only the newlines `sep` itself supplies (so a custom
    separator like "" keeps each side's own line boundaries intact)."""
    if sep.startswith("\n"):
        left = left.rstrip("\n")
    if sep.endswith("\n"):
        right = right.lstrip("\n")
    return left + sep + right


def append(repo, kind, ident, text, sep="\n\n", allow_mojibake=False):
    if not normalize(text).strip():
        raise ValueError("refusing to append empty text")
    body = get_body(repo, kind, ident)
    new = _join(normalize(body), sep, normalize(text))
    return set_body(repo, kind, ident, new, allow_mojibake=allow_mojibake)


def post_comment(repo, issue_number, body, verify=True, allow_mojibake=False):
    """Create a new conversation comment on an issue/PR. Returns the new comment id."""
    clean = normalize(body)
    _check_body(clean, allow_mojibake=allow_mojibake, empty_hint="")  # GitHub rejects empty comments
    payload = json.dumps({"body": clean}).encode("utf-8")
    raw = _gh(["api", "-X", "POST", "repos/%s/issues/%s/comments" % (repo, issue_number),
               "--input", "-"], input_bytes=payload)
    try:
        cid = json.loads(raw.decode("utf-8"))["id"]
    except (ValueError, KeyError, TypeError) as e:
        raise GhError("gh reported success, so the comment was most likely posted, but the answer could not be "
                      "read (%s: %s); look at the thread before any retry" % (type(e).__name__, e))
    if verify:
        try:
            _verify(repo, "comment", cid, clean)
        except (VerifyError, GhError) as e:
            raise type(e)("new comment id=%s: %s" % (cid, e))
    return cid


def _read(path):
    """Read a body/note file as BYTES + utf-8 (text-mode reads would re-add CRs).

    utf-8-sig drops a leading BOM: Windows PowerShell 5.1 writes one with `-Encoding utf8`,
    and posted as-is it lands as an invisible U+FEFF at the top of the GitHub body.
    A UTF-16 BOM (what PowerShell 5.1's `>` / `Out-File` write by default) is decoded as
    UTF-16. Anything else that is not UTF-8 raises a clear error instead of guessing.
    """
    with open(path, "rb") as f:
        raw = f.read()
    if raw[:4] in (b"\xff\xfe\x00\x00", b"\x00\x00\xfe\xff"):
        raise ValueError("%s is UTF-32. Re-save it as UTF-8" % path)
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        text = raw.decode("utf-16")
        if "\x00" in text:
            raise ValueError("%s decodes with NUL characters. Re-save it as UTF-8" % path)
        return text
    if b"\x00" in raw:
        raise ValueError("%s contains NUL bytes (BOM-less UTF-16?). Re-save it as UTF-8" % path)
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError as e:
        raise ValueError("%s is not UTF-8 (%s). Re-save it as UTF-8; do not let the tool guess "
                         "a codepage" % (path, e))


def _sep(value):
    """CLI separators: turn a typed `\\n` into a real newline (shells pass it literally)."""
    return value.replace("\\n", "\n")


class _Parser(argparse.ArgumentParser):
    """Usage errors exit 1, not argparse's 2: exit 2 means "written, verify mismatch"."""

    def error(self, message):
        self.print_usage(sys.stderr)
        self.exit(1, "ghsafe: usage error: %s\n" % message)


def main(argv=None):
    p = _Parser(description="Safe GitHub body edits (UTF-8 + LF, verified).")
    sub = p.add_subparsers(dest="cmd", required=True)

    def common(sp, need_kind=True):
        sp.add_argument("--repo", required=True, help="owner/name")
        if need_kind:
            sp.add_argument("--kind", required=True, choices=list(ENDPOINTS))
            sp.add_argument("--id", required=True, dest="ident")

    def guards(sp):
        sp.add_argument("--allow-mojibake", action="store_true",
                        help="post even if the text already looks cp1252-mangled")

    g = sub.add_parser("get"); common(g)
    g.add_argument("--out", default=None, help="write the body to this file as UTF-8 bytes instead of stdout")
    s = sub.add_parser("set"); common(s); s.add_argument("--body-file", required=True)
    s.add_argument("--allow-empty", action="store_true", help="allow blanking the body")
    guards(s)
    pr = sub.add_parser("prepend"); common(pr)
    pr.add_argument("--note-file", required=True)
    pr.add_argument("--sep", default="\n\n---\n\n", help="separator; a typed \\n becomes a newline, so a literal backslash-n cannot be passed")
    pr.add_argument("--if-absent", default=None)
    guards(pr)
    ap = sub.add_parser("append"); common(ap)
    ap.add_argument("--text-file", required=True)
    ap.add_argument("--sep", default="\n\n", help="separator; a typed \\n becomes a newline, so a literal backslash-n cannot be passed")
    guards(ap)
    po = sub.add_parser("post"); common(po, need_kind=False)
    po.add_argument("--issue", required=True)
    po.add_argument("--body-file", required=True)
    guards(po)

    a = p.parse_args(argv)
    try:
        return _run(a)
    except (GhError, VerifyError, ValueError, OSError) as e:
        sys.stderr.write("ghsafe: %s: %s\n" % (type(e).__name__, e))
        return 2 if isinstance(e, VerifyError) else 1


def _run(a):
    if a.cmd == "get":
        data = get_body(a.repo, a.kind, a.ident).encode("utf-8")
        if a.out:
            with open(a.out, "wb") as f:
                f.write(data)
        else:
            sys.stdout.buffer.write(data)
    elif a.cmd == "set":
        set_body(a.repo, a.kind, a.ident, _read(a.body_file),
                 allow_empty=a.allow_empty, allow_mojibake=a.allow_mojibake)
        print("set OK (verified: 0 CR, content matches)")
    elif a.cmd == "prepend":
        r = prepend(a.repo, a.kind, a.ident, _read(a.note_file), sep=_sep(a.sep), if_absent=a.if_absent,
                    allow_mojibake=a.allow_mojibake)
        print("prepend skipped (marker already present)" if r is None
              else "prepend OK (verified: 0 CR, content matches)")
    elif a.cmd == "append":
        append(a.repo, a.kind, a.ident, _read(a.text_file), sep=_sep(a.sep),
               allow_mojibake=a.allow_mojibake)
        print("append OK (verified: 0 CR, content matches)")
    elif a.cmd == "post":
        cid = post_comment(a.repo, a.issue, _read(a.body_file), allow_mojibake=a.allow_mojibake)
        print("posted comment id=%s (verified: 0 CR, content matches)" % cid)
    return 0


if __name__ == "__main__":
    sys.exit(main())
