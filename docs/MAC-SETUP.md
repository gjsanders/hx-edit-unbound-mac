# Mac setup guide

## What you need

- A Mac with Apple Silicon (M1 or newer), macOS 11 or later
- A Helix Floor with HX Unbound, connected by USB
- HX Edit 3.82 from Line 6, in `/Applications/Line6`
- Xcode Command Line Tools (the app builds its window at launch)

## 1. Install the tools

Open Terminal and run:

```bash
xcode-select --install
```

Skip it if it says the tools are already installed.

## 2. Install HX Edit Unbound for macOS

This app sits on top of guitarland's macOS version.

1. Download [guitarland/Line-6-Hx-Edit-Unbound-Install](https://github.com/guitarland/Line-6-Hx-Edit-Unbound-Install) (Code, then Download ZIP) and unzip it.
2. In the `macos` folder, right-click `Installer HX Edit Unbound.command` and choose Open.
3. Follow the prompts. When it's done, `~/Applications/HX Edit Unbound` exists.

Then make sure Frida is there:

```bash
~/Applications/"HX Edit Unbound"/.venv/bin/pip install frida==17.5.2
```

## 3. Install this app

1. Download this repo (Code, then Download ZIP) and unzip it.
2. Right-click `Install HX Edit Unbound Beta.command` and choose Open.
3. If macOS blocks it, open System Settings, Privacy & Security, and click Open Anyway.

The installer:

- copies `src` to `~/Claude/HX-Edit-Unbound-Mac-Port`
- copies the files into `~/Applications/HX Edit Unbound/src`
- creates `~/Applications/HX Edit Unbound Beta.app` and opens it

## 4. Open it

1. Quit HX Edit if it's open.
2. Turn on the Floor and connect it.
3. Open **HX Edit Unbound Beta** from Applications or Spotlight.

The first launch takes a little longer while it prepares its private copy of HX Edit. To keep it in the Dock, right-click the pink icon while it's running and choose Options, then Keep in Dock.

## Phone and iPad

1. Put the phone or iPad on the same Wi-Fi as the Mac.
2. In the app, open the menu and choose Use on iPad or iPhone.
3. Scan the QR code. Add it to the Home Screen for a full-screen app.

The page reloads on its own after an update.

## Tuner

The Tuner button sends MIDI CC 68 to the Floor. If it doesn't turn on, check that the Floor's MIDI base channel is 1. For another channel, add `"floorMidiChannel": 2` (your channel) to `settings.json` in the `HX Edit NAM` folder (usually `~/Library/Application Support/HX Edit NAM`).

## Updating

Download the repo again and run `Install HX Edit Unbound Beta.command`. Or replace the files in `~/Claude/HX-Edit-Unbound-Mac-Port`; the app copies them at each launch.

## When something goes wrong

- The log is `~/Claude/HX-Edit-Unbound-Mac-Port/app.log`. It starts fresh at each launch.
- "Quit HX Edit first": HX Edit is still running. Quit it and open the app again.
- "Frida is missing": run the pip command from step 2.
- Two icons in the Dock: remove any old pinned icon, then keep the one that's running.
- Presets load slowly right after connecting: wait for the Floor to finish starting up.

## Uninstall

Delete `~/Applications/HX Edit Unbound Beta.app` and `~/Claude/HX-Edit-Unbound-Mac-Port`. To remove the base app too, run guitarland's `Desinstaller HX Edit Unbound.command`.
