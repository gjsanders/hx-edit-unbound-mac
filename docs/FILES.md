# What each file does

| File | What it does |
|---|---|
| `src/workbench_macos.js` | Runs inside the private HX Edit (Frida). Reads the preset and writes params, models, snapshots, controllers, footswitch labels and colors, favorites and Amp+Cab. |
| `src/workbench_live_macos.py` | Local server and page. Workbench, Classic+, Rig stage, Focus, phone and iPad layouts, block menu, assignments list, typed values, tuner, LAN access. |
| `src/workbench_nam_macos.py` | NAM library and TONE3000 captures. |
| `src/start-workbench-live-macos.py` | Launcher. Prepares the private HX Edit copy, keeps one Dock icon, starts everything. |
| `src/workbench_window_macos.m` | Native window (WKWebView). Keeps HX Edit hidden and shows its popups inside Unbound. Built with clang at launch. |
| `src/mobile_remote.html` | Stage remote at `/m`. |
| `src/qrcode.js` | QR code for phone and iPad. |
| `src/remote_icons/` | Home Screen icons. |
| `Install HX Edit Unbound Beta.command` | Installs the files and creates the app. |
