# HX Edit Unbound for Mac

**The Workbench from [HX Edit Unbound](https://github.com/guitarland/Line-6-Hx-Edit-Unbound-Install), running as a real Mac app for a Helix Floor with HX Unbound.**

![Workbench](docs/screenshots/workbench.png)

> A test build. It runs on Apple Silicon Macs with HX Edit 3.82 and has been tested on one Helix Floor. Edits go to the Floor live, only Save writes a preset, and it never touches firmware.

## How it works

- It starts a private copy of HX Edit 3.82 in the background. The HX Edit in your Applications folder is never changed.
- HX Edit stays hidden. Everything happens in the Unbound window, including HX Edit's own popups.
- One app, one pink icon in the Dock. Keep it in the Dock and it opens like any other app.
- Your phone and iPad can edit the same preset over Wi-Fi.

## What it adds

### Workbench, Classic+ and Rig stage

Three ways to see the same preset. Click a block's LED to turn it on or off in any view. Drag blocks between paths, change the split and merge, and edit snapshots from the top bar.

![Classic+](docs/screenshots/classic.png)

![Rig stage](docs/screenshots/rig-stage.png)

### Block menu

Click ⋯ on a block, right-click it, or hold it on a phone. Copy, paste a copy into another spot, turn it on or off, assign a footswitch, save as a favorite, replace with a favorite, move it, or remove it. ⌘C and ⌘V work too.

![Block menu](docs/screenshots/block-menu.png)

### Amp+Cab

Add an amp with its matching cab in one go, like on the Floor. Switch between AMP and CAB to edit the cab's mic, distance and cuts.

![Amp+Cab](docs/screenshots/amp-cab.png)

### Type exact values

Click any value to type it. This works on knobs, snapshot values and controller ranges, on every device.

![Typing a value](docs/screenshots/type-values.png)

### Controller assignments

Every footswitch, pedal, MIDI and snapshot assignment in the preset, in one list. Rename footswitch labels and pick the LED color from a row of dots. A switch that moves two knobs shares one label.

![Assignments](docs/screenshots/assignments.png)

### Favorites

All your HX Edit favorites, in every view. Save any block as a new favorite from the block menu.

![Favorites](docs/screenshots/favorites.png)

### Focus Mode

One block, big. Eight knobs in two rows, pages with arrows, and the On switch kept apart from the knobs.

![Focus](docs/screenshots/focus.png)

### Phone and iPad

Scan the QR code from the menu (Use on iPad or iPhone). The phone shows one path at a time with up and down arrows, four knobs per page with left and right arrows, and no swipe so turning a knob never changes the page. Power buttons on every block.

![Phone QR](docs/screenshots/phone-qr.png)

| Editor | Focus |
|---|---|
| ![Phone editor](docs/screenshots/phone.png) | ![Phone focus](docs/screenshots/phone-focus.png) |

![iPad](docs/screenshots/ipad.png)

### Tuner

The Tuner button turns on the Floor's tuner over MIDI. On the Mac it also opens a tuner in the window.

![Tuner](docs/screenshots/tuner.png)

### HX Edit popups, inside Unbound

Save prompts, notices and errors from HX Edit show up in the Unbound window. HX Edit never jumps in front.

![HX Edit popup](docs/screenshots/hx-alerts.png)

### Also

- Presets, setlists, rename and save, preset copy and paste
- IRs, the no-IR notice handled for you
- NAM captures and TONE3000: rename, clear, assign to a slot, Stereo tab, "Used by"
- Stereo and mono DSP costs
- Tempo with a mode icon (global, per preset, per snapshot)
- Real gear names
- Stage remote at `/m`

## Get started

Follow the [Mac setup guide](docs/MAC-SETUP.md).

## Documents

- [Mac setup guide](docs/MAC-SETUP.md)
- [What each file does](docs/FILES.md)
- [HX Edit 3.82 offsets used](docs/FINDINGS.md)

## Attribution

Built on [guitarland/Line-6-Hx-Edit-Unbound-Install](https://github.com/guitarland/Line-6-Hx-Edit-Unbound-Install). No Line 6 files are included. You need your own copy of HX Edit 3.82.

Line 6, Helix and HX Edit are trademarks of Yamaha Guitar Group. This project is not affiliated with or endorsed by Line 6.
