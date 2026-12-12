#!/usr/bin/env bash
# HX Edit Unbound for Mac: Workbench live test (READ-ONLY). Nothing is written to HX Edit or the Floor.
PORT_DIR="$HOME/Claude/HX-Edit-Unbound-Mac-Port"
APP_DIR="$HOME/Applications/HX Edit Unbound"
LOG="$PORT_DIR/test.log"
exec > >(tee "$LOG") 2>&1
echo "=== Workbench live test $(date) ==="
if pgrep -xq "HX Edit"; then
  echo "!! Quit HX Edit first (HX Edit > Quit), then run this again."
  read -r -p "Press Enter to close"; exit 1
fi
if [ ! -x "$APP_DIR/.venv/bin/python3" ]; then
  echo "!! HX Edit Unbound is not installed yet. Run 'Build HX Edit Unbound.command' first."
  read -r -p "Press Enter to close"; exit 1
fi
cp -f "$PORT_DIR/workbench_macos.js" "$PORT_DIR/workbench_live_macos.py" "$PORT_DIR/start-workbench-live-macos.py" "$APP_DIR/src/"
cd "$APP_DIR/src"
export PYTHONPATH="$APP_DIR/src"
"$APP_DIR/.venv/bin/python3" start-workbench-live-macos.py
echo "=== finished $(date) ==="
read -r -p "Press Enter to close"
