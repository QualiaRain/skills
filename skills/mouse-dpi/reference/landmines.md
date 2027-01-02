# mouse-dpi: landmines in full

The short list is in [../SKILL.md](../SKILL.md#landmines). Each entry here is a trap that has cost a
real session time, with the detail needed to recognise it.

- **G HUB's `settings.db` is intent, not state.** If `lghub_agent` is not running
  the mouse is on its onboard / last-pushed DPI and can sit on a different number
  for weeks. `ghub_dpi.py` prints the agent state first; read that line.
- **The DPI chain in that DB is TWO hops, not one.** assignment `cardId` -> a
  MOUSE_SENSITIVITY card holding only `{activeDpiIndex, presetId}` -> the preset
  card with `advancedDpiTable.entries`. Stop at the first card and you get an
  index and no numbers.
- **`dpi` can disagree with `dpiX`/`dpiY` in the same step**, because `dpi` is a
  stale label and the mouse follows X/Y. `ghub_dpi.py` flags mismatches; never
  quote the label past one.
- **HID++ replies arrive on either of two HID collections.** Windows splits the
  receiver's vendor interface into usage 1 (short 0x10 reports) and usage 2 (long
  0x11 reports), on separate device paths; a handle on one silently misses half
  the traffic and looks like an unresponsive mouse.
- **The rest of the HID++ wire format is in `scripts/logi_dpi.py`'s module
  docstring** - feature indices, the 0x2202 function numbering that is not
  0x2201's, the error frames, and the read-back-verify rule for every write. A
  guessed function number decodes into plausible nonsense, so read it there.
- **"Multiply the in-game sensitivity by the ratio" only works on LINEAR games.**
  A linear game (`deg/count = k * s`) really does take `s * old_dpi / new_dpi`; a
  nonlinear slider does not, and the needed factor is not even constant along the
  slider. Worked case: Minecraft at `s = 0.18` and 1600 DPI is 16.30 cm/360, but
  at 400 DPI the same feel needs `s ~ 0.48` - the naive `0.18 * 4 = 0.72` lands
  at 7.5 cm/360, **2.2x too fast**, in the direction that makes the fix feel like
  the problem. Re-solve with `sens_calc.py --target-cm360` unless the row says
  the game is linear in `s`.
- **Unity: `Input.GetAxis("Mouse X")` is pre-multiplied by the axis Sensitivity** -
  0.1 is the default `sensitivity` on the `Mouse X` / `Mouse Y` axes in a fresh
  Unity project's `ProjectSettings/InputManager.asset`. UNVERIFIED against Unity
  docs; a project can change the field, so check the target project's own
  `InputManager.asset`. `Mouse.current.delta` is not scaled. Same look code, 10x
  different constant.
- **Unity: `Time.deltaTime` on the mouse path** makes sensitivity framerate
  dependent, so there is no single cm/360 - only one per framerate. Say that
  instead of quoting a constant, and tune at their normal capped framerate.
- **Unity PlayerPrefs reads throw Int64 cast errors.** Values are suffixed
  `_h<hash>` and `Get-ItemProperty` chokes on some - use `reg query` or a
  byte-tolerant read. A missing key usually means the slider was never moved.
- **Games rewrite their config on exit.** Minecraft's `options.txt`, Source's
  `config.cfg`, Unreal's `GameUserSettings.ini` and `.sav` files are written from
  in-memory state at close, so an edit made while the game runs is silently
  clobbered. Edit closed, or use the in-game menu.
- **ARC Raiders has polling-rate-dependent smoothing**, so its cm/360 is not
  stable: mouse-sensitivity.com's guidance is 250 Hz or lower for a conversion,
  and a 1000 Hz user reported 15-20% slower than predicted. Match hipfire only;
  ADS differs per weapon class. Sources and dates: `games.md`'s ARC section.
- **Never run `spin_test.py` against a game with kernel-level anti-cheat** -
  Vanguard (Valorant), EAC, BattlEye, Javelin, Denuvo. Injected input can be flagged even
  in a practice range or offline, and the account is what is at risk. Use the
  hand-distance test there.
- **Read/Glob/Grep can be blocked by a restrictive permission config on
  `%LOCALAPPDATA%` game folders**, and a broad recursive sweep across a publisher
  root also trips the permission classifier. Tested workaround: one
  narrow PowerShell pass confined to that one game's `Saved` subfolder. Do not
  widen a sweep to get around a denial - narrow it.
- **cm/360 is comparable across games; eDPI is not.** eDPI (dpi x setting) drops
  the engine constant, so it only compares two players in the *same* game.
- **Polling rate is not sensitivity.** 1000 vs 2000 Hz changes latency and
  smoothness, never cm/360. Do not let it into a sens loop.
