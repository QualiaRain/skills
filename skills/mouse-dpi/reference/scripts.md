# mouse-dpi: script details

Flag-level detail behind [`../SKILL.md`](../SKILL.md) for the DPI readers (Step 1), `sens_calc.py` (Step 5), and the fresh-session smoke test. Read it when a script's output or exit code needs interpreting, or before choosing which `sens_calc.py` flags to pass. Every script's `--help` is the final word.

## Step 1: the three DPI sources in full

1. **HID++ read - this is the answer (Logitech only).** Talks HID++ 2.0 straight
   to the mouse through the receiver and reports what the sensor is actually set
   to; no Logitech software need be running. Also reports the DPI stages and the
   report rate. *Not a Logitech mouse?* It says so and exits non-zero -
   Razer/SteelSeries/Corsair keep onboard DPI in vendor software with no open
   protocol here, so read it out of that software, treat it as intent (same
   caveat as 2), and confirm with 3.
2. **G HUB `settings.db` - intent only, and often wrong.** Reads
   `%LOCALAPPDATA%\LGHUB\settings.db` read-only and follows the two-hop card
   chain to the DPI table; it also reports the polling rate and whether the G HUB
   agent is running. **Read the `lghub_agent` line before quoting any number from
   it** - see Landmines for why this source lies.
3. **Raw-input distance test - last resort, needs an explicit yes.** Works on any
   mouse, because it measures the sensor instead of asking software. It registers
   a system-wide raw-input sink that sees **every** mouse movement for the capture
   window, so it refuses to run without `--yes`, and never start it while a game
   or anything else that matters is in the foreground. Its `--help` carries the
   ruler procedure to hand over.

## `sens_calc.py` flags and exit codes

Pure stdlib, no dependencies. `--game` for the built-ins (`--list` shows them with
provenance and slider range), `--k` for a linear game whose constant you measured,
`--formula` for anything nonlinear. `--setting` reports where they are now,
`--target-cm360` solves for where they want to be, both together print the
faster/slower ratio, and `--ref-*` sets the target from another game's feel. If the
answer falls outside a slider range that has a checkable source it prints
`VERDICT: OUT OF RANGE`, says what DPI *would* reach the target, and exits 3 - a
setting the game will clamp is not an answer. Where `games.md` marks the range
UNVERIFIED (Valorant and Overwatch 2 today) it hands the number over with
`range unverified` in the VERDICT and exits 0 instead. Neither applies to a
hand-supplied `--k` or `--formula`: those describe the curve, not the slider.

## `smoke.ps1`: what the seven checks mean

Seven checks, one `PASS`/`FAIL`/`SKIP` line each; verified on Windows 11 with
pwsh 7 and Python 3.11 and 3.12. Off a Logitech rig the `logi_dpi` and
`ghub_dpi` lines report `SKIP` with the reason and the other five still PASS - that
is correct, not a failure. A `windows_pointer_check` FAIL is a finding about the
machine, not a defect here. `rawinput_dpi_test.py` is excluded because starting it
at all opens a system-wide capture window; only its `--help` is checked.
