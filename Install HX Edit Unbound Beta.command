#!/usr/bin/env bash
# Installs "HX Edit Unbound Beta.app" (the new look as its own Mac window, read-only for now) and opens it.
set -e
PORT_DIR="$HOME/Claude/HX-Edit-Unbound-Mac-Port"
APP_DIR="$HOME/Applications/HX Edit Unbound"
BUNDLE="$HOME/Applications/HX Edit Unbound Beta.app"
LOG="$PORT_DIR/install.log"
exec > >(tee "$LOG") 2>&1
echo "=== Install HX Edit Unbound Beta $(date) ==="
if [ ! -x "$APP_DIR/.venv/bin/python3" ]; then
  echo "!! Run 'Build HX Edit Unbound.command' first."; read -r -p "Press Enter to close"; exit 1
fi
for f in workbench_macos.js workbench_live_macos.py start-workbench-live-macos.py workbench_window_macos.m; do
  cp -f "$PORT_DIR/$f" "$APP_DIR/src/$f"
done
echo "OK  files copied"

rm -rf "$BUNDLE"
mkdir -p "$BUNDLE/Contents/MacOS" "$BUNDLE/Contents/Resources"
ICON_SRC="$HOME/Applications/HX Edit Unbound.app/Contents/Resources/AppIcon.icns"
[ -f "$ICON_SRC" ] && cp "$ICON_SRC" "$BUNDLE/Contents/Resources/AppIcon.icns"
cat > "$BUNDLE/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleExecutable</key><string>launch</string>
  <key>CFBundleIdentifier</key><string>com.hxeditunbound.beta</string>
  <key>CFBundleName</key><string>HX Edit Unbound Beta</string>
  <key>CFBundleDisplayName</key><string>HX Edit Unbound Beta</string>
  <key>CFBundleIconFile</key><string>AppIcon</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>0.2</string>
  <key>CFBundleVersion</key><string>1</string>
  <key>LSMinimumSystemVersion</key><string>11.0</string>
  <key>LSUIElement</key><true/>
</dict></plist>
PLIST
cat > "$BUNDLE/Contents/MacOS/launch" <<LAUNCH
#!/usr/bin/env bash
LOG="$PORT_DIR/app.log"
if pgrep -xq "HX Edit"; then
  /usr/bin/osascript -e 'display alert "HX Edit Unbound Beta" message "Quit HX Edit first, then open HX Edit Unbound Beta again."'
  exit 0
fi
# (the latest beta files from the port folder, so an update there needs no reinstall)
for f in workbench_macos.js workbench_live_macos.py start-workbench-live-macos.py workbench_window_macos.m; do
  [ -f "$PORT_DIR/\$f" ] && cp -f "$PORT_DIR/\$f" "$APP_DIR/src/\$f"
done
cd "$APP_DIR/src"
export PYTHONPATH="$APP_DIR/src"
"$APP_DIR/.venv/bin/python3" start-workbench-live-macos.py >"\$LOG" 2>&1
if grep -q "STOPPED:" "\$LOG"; then
  MSG="\$(grep "STOPPED:" "\$LOG" | tail -1 | cut -c1-300)"
  /usr/bin/osascript - "\$MSG" <<'OSA'
on run argv
  display alert "HX Edit Unbound Beta" message (item 1 of argv)
end run
OSA
fi
LAUNCH
chmod +x "$BUNDLE/Contents/MacOS/launch"
xattr -dr com.apple.quarantine "$BUNDLE" 2>/dev/null || true
codesign --force --deep --sign - "$BUNDLE" >/dev/null 2>&1 || true
echo "OK  $BUNDLE"
if pgrep -xq "HX Edit"; then
  echo "!! HX Edit is open. Quit it, then open 'HX Edit Unbound Beta' from Applications."
else
  echo "..  opening HX Edit Unbound Beta"
  open "$BUNDLE"
fi
echo "Done. You can close this window."
