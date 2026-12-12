# HX Edit Unbound for Mac

The Workbench (new look) from [guitarland/Line-6-Hx-Edit-Unbound-Install](https://github.com/guitarland/Line-6-Hx-Edit-Unbound-Install), running as a real Mac app for a Helix Floor with HX Unbound.

It edits the Floor live through a private copy of HX Edit 3.82. Only Save writes to the Floor. It never touches firmware.

## What's here

These files sit on top of guitarland's macOS build. They replace or add to `~/Applications/HX Edit Unbound/src`.

| File | What it does |
|---|---|
| `src/workbench_macos.js` | Frida script inside HX Edit: reads the preset, writes params, models, snapshots, controllers, footswitches, favorites, Amp+Cab |
| `src/workbench_live_macos.py` | Local server and page patches: Workbench, Classic+, Rig stage, Focus, phone and iPad layouts, block menu, assignments list, tuner |
| `src/workbench_nam_macos.py` | NAM library and TONE3000 captures |
| `src/start-workbench-live-macos.py` | Launcher: prepares the private HX Edit copy, one Dock icon, starts everything |
| `src/workbench_window_macos.m` | Native window (WKWebView), keeps HX Edit hidden, shows its alerts inside Unbound |
| `src/mobile_remote.html`, `src/qrcode.js`, `src/remote_icons/` | Stage remote and QR for phone/iPad on the same Wi-Fi |
| `Install HX Edit Unbound Beta.command` | Builds `HX Edit Unbound Beta.app` from the port folder |
| `FINDINGS.md` | HX Edit 3.82 function offsets used |

## Install

1. Install guitarland's macOS version first (`Build HX Edit Unbound.command`).
2. Put these files in `~/Claude/HX-Edit-Unbound-Mac-Port/` (the `src` files go in that folder directly).
3. Run `Install HX Edit Unbound Beta.command`.
4. Quit HX Edit, then open HX Edit Unbound Beta.

The app copies the latest files from the port folder at each launch, so updates need no reinstall. The log is `app.log` in the port folder.

## Phone and iPad

Open the app, scan the QR code with a device on the same Wi-Fi.

## Notes

- No Line 6 files are in this repo. You need your own HX Edit 3.82.
- Based on guitarland's project. Check their terms before making this public.
