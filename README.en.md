# AJAZZ Mouse Battery Tray (AJ179 APEX / AJ159 NearLink)

English · [简体中文](README.md)

[![Platform](https://img.shields.io/badge/platform-Windows-0078d4)](https://github.com/)
[![Python](https://img.shields.io/badge/python-3.9%2B-3776ab)](https://www.python.org/)
[![License](https://img.shields.io/badge/license-MIT-green)](LICENSE)
[![Driver](https://img.shields.io/badge/vendor%20driver-not%20required-success)]()

Battery percentage in the Windows system tray for the **AJAZZ AJ179 APEX** (Sonix 2.4G, with an OLED charging dock)
and the **AJAZZ AJ159 NearLink / 星闪版** (`7768:6425` receiver).
The app detects which mouse is connected automatically — install the same folder on both machines.

> The earlier standalone [ajazz-aj159-nealink-battery](https://github.com/Teristans/ajazz-aj159-nealink-battery)
> has been merged into this repository and is kept for history only.

Talks to HID directly — no vendor driver, no network, no changes to your mouse settings.

![Tray icon states](assets/icon-states.png)

## Features

- Tray icon shows the **battery percentage** (128 px master rendered at 4× and downsampled):
  green (>50%) / amber (21–50%) / red (≤20%), blue while charging; while asleep the last reading stays visible in grey for up to 30 minutes
- **Left-click** the tray icon to open a borderless battery card: gradient ring gauge, dot status chip, time since last charge,
  last charge completion, dock clock / connection type, last update, alert threshold.
  The card follows the light/dark taskbar theme; gauge, chip and ambient glow share one semantic palette per state,
  and closes on click / focus loss
- **Accumulated on-time since the last charge**, shown in the menu, tooltip and card
- **Low-battery alerts**: one alert at the threshold (default 20%), plus 10% and 5% tiers; re-arms only after
  the level climbs 10 points above the threshold or charging begins; never fires while charging; notifies once when full.
  Right-click → Low battery alert picks 15% / 20% / 25% / 30% / Off. If a low-battery state persists for 3 minutes
  (e.g. the notification was swallowed by Focus Assist), at most one gentle reminder is sent
- **Event-driven refresh**: USB plug/unplug and resume from sleep refresh immediately and resync the clock;
  HID I/O pauses while the system is suspended; startup retries at 3 / 7 / 15 s; light 15 s retry while asleep;
  otherwise 60 s by default, selectable 30 s / 60 s / 2 min / 5 min
- **Dock OLED clock** (AJ179 only): pushes system time every 30 s; hidden automatically on NearLink
- Run at login (`HKCU\...\Run`, no shortcut files), single instance, `error.log` for unexpected exceptions
- `--once` prints JSON; `--quit` exits gracefully via a named event (no per-second file polling)

## Usage time since last charge

Only counts periods when the app is running **and** the receiver reports a live wireless link:

- charging, mouse asleep, receiver unplugged — none of these count
- shutdown or PC suspend — not counted (a sample gap over 3 minutes is discarded as stale)
- percentage rising by ≥4 points since the last reading — treated as "it was charged", counter resets

The counter lives in `usage.json` and survives restarts. It resets on a `charging → wireless` transition, or on a percentage jump.

The "last charge finished" timestamp is only shown when the app **literally witnessed the unplug**. It never invents one:
first run, app started after charging finished, or a charge inferred from a percentage rebound ("~ HH:MM (inferred)").

> This is *accumulated on-time*, not *elapsed time since the last charge*.

## Quick start

Windows + Python 3.9 or newer.

```text
1. Double-click setup.bat    # creates .venv, installs deps (once, then trims it)
2. Double-click start.bat    # percentage appears in the tray
```

Or manually:

```bash
pip install -r requirements.txt
pythonw aj179_tray.py
```

## Usage

**Left-click** the tray icon: opens the battery card.

**Right-click**:

| Menu | Action |
|---|---|
| Open battery card | Same as left click |
| Since last charge: X | Accumulated on-time, read-only |
| Refresh now | Read once |
| Refresh interval | 30 s / 60 s / 2 min / 5 min (default 60 s) |
| Low battery alert | 15% / 20% / 25% / 30% / Off |
| Dock clock | Toggle clock sync (AJ179 only) |
| Sync clock now | Force one clock update (AJ179 only) |
| Diagnostics | State, current model, protocol, usage, refresh interval, timestamp, raw HID frame as hex |
| Run at login | Registry autostart toggle |
| Quit | Exit |

Re-toggle "Run at login" after moving the folder.

## CLI

```bash
python aj179_tray.py --once         # one-shot JSON (model / protocol / poll_seconds / usage)
python aj179_tray.py --sync-clock   # push the clock once (returns "no OLED dock" on NearLink)
python aj179_tray.py --quit         # graceful exit of a running instance
python aj179_battery.py             # human-readable state + protocol + raw frame
python tools/probe_hid.py --report  # read-only redacted report (AJ179 / AJ159 fields only, no paths/usernames)
python tools/probe_hid.py --report --json   # same as JSON
```

`--once` reads `usage.json` without touching the counter.

## Protocol

### 1. Sonix (AJ179 APEX, VID `0x3151`)

Vendor control collection `usage_page=0xFFFF, usage=0x02`.

| Form factor | PID | Product string |
|---|---|---|
| 2.4G receiver | `0x5007` (shared `0x5008`) | AJAZZ 2.4G 8K |
| Wired / charging | `0x4026` | AJAZZ AJ179 APEX |

**Battery: reading alone returns zeros**

1. **SET_FEATURE** status poll — report id `0x00`, opcode `0xF7`, rest zero — brings the 2.4G link up.
2. Wait ~50 ms.
3. **GET_FEATURE** report `0x05`:

```text
05 00 00 38 01 00 01 02
      ^^ ^^ ^^ ^^
      |  |  |  +-- mouse offline flag (1 = asleep/offline, level is stale)
      |  |  +----- keyboard offline flag
      |  +-------- mouse battery 0x38 = 56%
      +----------- keyboard battery (ignored)
```

Valid frames require zero bytes between the report id and the percentage; a zero percentage or all-zero frame means
"link not ready" and is never shown as 0%. Offline flag 1 is treated as asleep even when it carries an old level.

**Dock clock: `0x28 SET_OLEDCLOCK`** — 64-byte feature report, no checksum:

```text
frame[0]=0x00  frame[1]=0x28  frame[2..7]=0  frame[8]=0xD7 marker
frame[9..10]=year (BE)  frame[11]=month  frame[12]=day  frame[13]=hour  frame[14]=minute  frame[15]=second
```

1. Drop `0xD7` and the firmware silently discards the frame.
2. Resend every 30 s — the dock resets to `00:00` within minutes.
3. The firmware accepts frames only ~2 s after power-up; the app waits 3 s before the first send.
No acknowledgement — verify on the dock's screen.

### 2. NearLink / 星闪 (AJ159 NearLink, VID `0x7768`)

No feature report at all: input/output reports only (report id `0x06`, 64 bytes),
collection `usage_page=0xFFB2, usage=0x0001`. Protocol verified on real AJ159 hardware
(originally in `ajazz-aj159-nealink-battery`).

| Form factor | PID | Product string |
|---|---|---|
| Wireless receiver | `0x6425` | AJAZZ NearLink |
| Wired mouse body | `0x6D25` | AJ159 NearLink |

Read-only info query `class 0x05`:

```text
write: 06 05 01 00 00 00 + zero padding to 64 bytes
reply: 06 05 24 00 00 01 | <35-byte value>
       value[1..2] = product PID (zero = mouse asleep, empty block)
       value[7]    = battery percentage
```

- While asleep the receiver pushes `06 FA 02 00 00 01 00` (link tag 0x01 = 0) instead of waiting for a timeout.
- Status push `06 FA 03 00 00 03 [percent] [flag]` also carries the level; the forwarded charging flag is always 1 and is ignored.
- **Charging is detected by the mouse body being enumerated on USB** (`7768:6D25`) — the body wired means charging;
  the receiver may stay connected. Battery may still be read from the body.
- **Safety:** NearLink classes `0x12` / `0x31` clear the device's button mappings (observed during reverse engineering).
  This app only ever sends the read-only `class 0x05` query.

## Compatibility

| Model | Platform | Status |
|---|---|---|
| AJ179 APEX (2.4G, OLED dock) | Sonix `0x3151` | ✅ Tested working (dock clock included) |
| AJ159 NearLink | NearLink `0x7768` | ✅ Tested working (no dock clock) |
| Other models | — | Not supported; this project only targets the two above |

Run the read-only probe if unsure:

```bash
python tools/probe_hid.py                   # human readable
python tools/probe_hid.py --json            # paste into an issue
python tools/probe_hid.py --report          # read-only redacted report (AJ179 / AJ159 only)
python tools/probe_hid.py --report --json   # same as JSON
```

## Tests

```bash
python -m unittest discover -s tests -v
```

## Footprint

A freshly installed `.venv` is about 28 MB, but only ~7 MB is ever imported; `setup.bat` runs
`tools/slim_venv.py` to drop pip and the unused Pillow codecs (`slim.bat` for an existing venv).
The card and layered window use only Pillow core and Win32 APIs — no new dependencies; only `theme.py` was added for shared semantic colours and model names.

## Limitations

- Deep sleep: the receiver returns nothing; the tray keeps the last reading in grey for 30 minutes.
- While charging, the AJ179 dock's HID interface disappears, so clock sync pauses; it resumes immediately after unplugging.
- NearLink has no dock and no clock; charging only distinguishes "body present (charging)" vs "not present".
- Usage time only accumulates while the app is running.
- Windows only (tray, registry autostart, layered card and device notifications are Win32).

## Credits

- [Aiacos/ajazz-control-center](https://github.com/Aiacos/ajazz-control-center) — AJAZZ AJ-series protocol docs
- [reicheltp/ajazz-macos-mousetime-sync](https://github.com/reicheltp/ajazz-macos-mousetime-sync) — dock clock frame layout
- [xrfc/gpw-battery-tray](https://github.com/xrfc/gpw-battery-tray) — the project that inspired this one
- [alfaisaldev/AJ159-NL-P-web-based-driver-micetil](https://github.com/alfaisaldev/AJ159-NL-P-web-based-driver-micetil) — NearLink protocol reference
- [Teristans/ajazz-aj159-nealink-battery](https://github.com/Teristans/ajazz-aj159-nealink-battery) — the author's earlier AJ159 implementation, now merged here

## License

[MIT](LICENSE)
