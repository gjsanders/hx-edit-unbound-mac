"""HX Edit Unbound Workbench for Mac (beta: reads the preset, edits the selected block's knobs and switches).

Starts a private, re-signed copy of HX Edit 3.82 (prepare_editor_macos: the original in /Applications is never
changed) with Frida Gadget and workbench_macos.js, which reads the loaded preset and nothing else. The Workbench page
opens in the browser and follows HX Edit: presets, blocks, the selected block's controls, snapshots, tempo.

Needs: Apple Silicon, HX Edit 3.82 in /Applications/Line6, the venv's frida==17.5.2, Xcode Command Line Tools (clang).
"""
import importlib.util
import json
import os
import platform
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import webbrowser
from pathlib import Path
from threading import Event

ROOT = Path(__file__).resolve().parent
BUILD = ROOT / 'build' / 'live'
# The Windows build keeps its settings (layout, pins, Real gear names, scenes) under %LOCALAPPDATA%\HX Edit NAM;
# on the Mac the same file lives under ~/Library/Application Support (nam_catalog.SETTINGS reads this at import).
os.environ.setdefault('LOCALAPPDATA', str(Path.home() / 'Library' / 'Application Support'))
INSTALL = ROOT.parent                       # (~/Applications/HX Edit Unbound: its helix-lt-nam has the Floor's tools)


# Files of the Mac port that the app's own launch script does not copy yet (it copies the four it started with): taken
# from the port folder here, before they are imported.
PORT = Path.home() / 'Claude' / 'HX-Edit-Unbound-Mac-Port'
PORT_EXTRA = ('workbench_nam_macos.py', 'mobile_remote.html', 'qrcode.js', 'remote_icons/icon-180.png',
              'remote_icons/icon-192.png', 'remote_icons/icon-512.png')


def take_port_files():
    for name in PORT_EXTRA:
        source, target = PORT / name, ROOT / name
        try:
            if source.is_file() and (not target.is_file() or source.read_bytes() != target.read_bytes()):
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, target)
        except OSError as error:
            print(f'{name} not copied: {error}', flush=True)


take_port_files()


def log(text):
    print(time.strftime('%H:%M:%S ') + str(text), flush=True)


def load(name, filename):
    spec = importlib.util.spec_from_file_location(name, ROOT / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def check():
    if sys.platform != 'darwin' or platform.machine() != 'arm64':
        raise RuntimeError('This test build needs a Mac with Apple Silicon.')
    try:
        import frida
        log(f'frida {frida.__version__}')
    except ImportError:
        raise RuntimeError('Frida is missing. Run in Terminal:  ~/Applications/"HX Edit Unbound"/.venv/bin/pip install frida==17.5.2')
    if subprocess.run(['/usr/bin/xcode-select', '-p'], capture_output=True).returncode != 0:
        subprocess.run(['/usr/bin/xcode-select', '--install'])
        raise RuntimeError('Apple\'s Command Line Tools are needed once. Accept the install window, then run this again.')


def build_parts():
    """The two native parts, built once into src/build/live: the AppKit helper (tone_browser_macos.m: its
    hx_nam_dispatch runs the reader on HX Edit's main thread) and Frida Gadget (checked against its SHA-256)."""
    BUILD.mkdir(parents=True, exist_ok=True)
    helper = BUILD / 'tone-browser-macos.dylib'
    source = ROOT / 'tone_browser_macos.m'
    if not helper.is_file() or helper.stat().st_mtime < source.stat().st_mtime:
        log('building the AppKit helper')
        subprocess.run(['/usr/bin/clang', '-arch', 'arm64', '-mmacosx-version-min=11.0', '-fobjc-arc',
                        '-framework', 'Cocoa', '-framework', 'WebKit', '-dynamiclib', str(source), '-o', str(helper)],
                       check=True)
        subprocess.run(['/usr/bin/codesign', '--force', '--sign', '-', str(helper)], check=True)
    window = BUILD / 'workbench-window-macos.dylib'
    source = ROOT / 'workbench_window_macos.m'
    if not window.is_file() or window.stat().st_mtime < source.stat().st_mtime:
        # (built beside the one in use: a build that fails keeps the last window that worked, said in the log)
        log('building the Workbench window')
        fresh = window.with_name('workbench-window-macos.new.dylib')
        built = subprocess.run(['/usr/bin/clang', '-arch', 'arm64', '-mmacosx-version-min=11.0', '-fobjc-arc',
                                '-framework', 'Cocoa', '-framework', 'WebKit', '-dynamiclib', str(source), '-o', str(fresh)],
                               capture_output=True, text=True)
        if built.returncode == 0:
            subprocess.run(['/usr/bin/codesign', '--force', '--sign', '-', str(fresh)], check=True)
            fresh.replace(window)
        elif window.is_file():
            log('the new Workbench window did not build; using the last one. ' + built.stderr.strip()[-1500:])
        else:
            raise RuntimeError('The Workbench window did not build: ' + built.stderr.strip()[-1500:])
    gadget = BUILD / 'gadget.dylib'
    if not gadget.is_file():
        log('fetching Frida Gadget 17.5.2')
        builder = load('build_macos', 'build-macos.py')
        with tempfile.TemporaryDirectory() as work:
            builder.add_gadget(gadget, Path(work))
    return helper, window, gadget


def allow_local_page(editor):
    """The private copy may show the local Workbench page (http://127.0.0.1) in its window: App Transport Security's
    local-networking exception in its Info.plist, then signed again (ad hoc, as prepare_editor signs it)."""
    import plistlib
    app = editor.parent.parent.parent
    info = app / 'Contents' / 'Info.plist'
    plist = plistlib.loads(info.read_bytes())
    plist.setdefault('NSAppTransportSecurity', {})['NSAllowsLocalNetworking'] = True
    # (the Workbench's tuner listens to an audio input, the Helix's USB input: macOS asks once for the microphone)
    plist['NSMicrophoneUsageDescription'] = 'The tuner in HX Edit Unbound listens to your Helix\'s USB input (or a microphone).'
    # One Dock icon: the private copy takes the launcher's own identity and icon (HX Edit Unbound Beta.app, the pink HX),
    # so the Dock shows it on that icon instead of a second one beside it.
    beta = Path.home() / 'Applications' / 'HX Edit Unbound Beta.app'
    try:
        own = plistlib.loads((beta / 'Contents' / 'Info.plist').read_bytes())
        icon = beta / 'Contents' / 'Resources' / (str(own.get('CFBundleIconFile') or 'AppIcon').removesuffix('.icns') + '.icns')
        if own.get('CFBundleIdentifier'):
            plist['CFBundleIdentifier'] = own['CFBundleIdentifier']
        if icon.is_file():
            shutil.copyfile(icon, app / 'Contents' / 'Resources' / 'UnboundIcon.icns')
            plist['CFBundleIconFile'] = 'UnboundIcon'
            plist.pop('CFBundleIconName', None)          # (an icon from the asset catalog would win over it)
        plist['CFBundleName'] = plist['CFBundleDisplayName'] = 'HX Edit Unbound'
    except (OSError, ValueError) as error:
        print(f'Dock icon kept as it was: {error}', flush=True)
    info.write_bytes(plistlib.dumps(plist))
    subprocess.run(['/usr/bin/codesign', '--force', '--sign', '-', str(app)], check=True, capture_output=True)


def into_launcher(editor):
    """One Dock icon, the one clicked: the private copy is put inside the launcher's own bundle (HX Edit Unbound
    Beta.app), next to its launch script, and run from there, so macOS shows it as that app, on its icon (kept in the
    Dock or not). The bundle keeps its script as the main executable and stays an agent (LSUIElement), so the script
    shows nothing; HX Edit Unbound makes itself a regular app when it starts (workbench_window_macos.m)."""
    import plistlib
    beta = Path.home() / 'Applications' / 'HX Edit Unbound Beta.app'
    launch = beta / 'Contents' / 'MacOS' / 'launch'
    app = editor.parent.parent.parent
    if not launch.is_file():
        return editor
    try:
        own = plistlib.loads((beta / 'Contents' / 'Info.plist').read_bytes())
        subprocess.run(['/usr/bin/rsync', '-a', '--delete', '--exclude', '/Contents/MacOS/launch', '--exclude', '/Contents/Resources/AppIcon.icns',
                        '--exclude', '/Contents/_CodeSignature', str(app) + '/', str(beta) + '/'], check=True, capture_output=True)
        plist = plistlib.loads((app / 'Contents' / 'Info.plist').read_bytes())
        plist.update({'CFBundleExecutable': 'launch', 'LSUIElement': True,
                      'CFBundleIdentifier': own.get('CFBundleIdentifier') or plist.get('CFBundleIdentifier')})
        (beta / 'Contents' / 'Info.plist').write_bytes(plistlib.dumps(plist))
        subprocess.run(['/usr/bin/codesign', '--force', '--sign', '-', str(beta / 'Contents' / 'MacOS' / editor.name)], check=True, capture_output=True)
        subprocess.run(['/usr/bin/codesign', '--force', '--sign', '-', str(beta)], check=True, capture_output=True)
        moved = beta / 'Contents' / 'MacOS' / editor.name
        if moved.is_file():
            log('HX Edit Unbound runs from its own app (one Dock icon)')
            return moved
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        detail = getattr(error, 'stderr', b'') or b''
        log(f'kept the private copy where it was: {error} {detail[-300:].decode("utf-8", "replace") if isinstance(detail, bytes) else ""}')
    return editor


def main():
    check()
    app_mode = '--browser' not in sys.argv
    helper, window, gadget_source = build_parts()
    launcher = load('start_hx_edit_nam_macos', 'start-hx-edit-nam-macos.py')
    import frida
    from workbench_live_macos import LiveWorkbench

    with launcher.single_instance(), tempfile.TemporaryDirectory(prefix='hx-workbench-') as work:
        workspace = Path(work)
        log('preparing a private copy of HX Edit (the original is not changed)')
        editor = launcher.working_editor(None, workspace)
        allow_local_page(editor)
        editor = into_launcher(editor)
        resources = editor.parent.parent / 'Resources'
        # The NAM captures on the Floor (HX Unbound firmware), read over USB before HX Edit takes the Floor, as the
        # Mac NAM mode reads them (nam_inventory_macos.scan_profiles). Without the Floor or its tools: none.
        profiles = {}
        tools = INSTALL / 'helix-lt-nam' / 'tools'
        if tools.is_dir():
            try:
                from nam_inventory_macos import scan_profiles
                started = time.monotonic()
                profiles = scan_profiles(tools, editor.with_name('libusb-1.0.0.dylib'))
                log(f'NAM captures on the Floor: {len(profiles)} ({time.monotonic() - started:.1f} s)')
            except Exception as error:
                log(f'NAM captures not read: {error}')
        else:
            log('NAM captures not read: the Floor tools (helix-lt-nam) are not installed')
        live = LiveWorkbench(resources, log=log, captures=profiles, converter=tools / 'nam2ir.py', workspace=workspace)
        log(f'Workbench page: {live.url}')

        with socket.socket() as probe:
            probe.bind(('127.0.0.1', 0))
            address, port = probe.getsockname()
        token = secrets.token_hex(32)
        gadget = workspace / 'gadget.dylib'
        shutil.copyfile(gadget_source, gadget)
        gadget.with_suffix('.config').write_text(json.dumps({'interaction': {
            'type': 'listen', 'address': address, 'port': port, 'token': token}}), encoding='utf-8')

        manager = frida.get_device_manager()
        endpoint = f'{address}:{port}'
        process = subprocess.Popen([str(editor)], cwd=editor.parent,
                                   env={**os.environ, 'DYLD_INSERT_LIBRARIES': f'{helper}:{window}:{gadget}'})
        device = None
        opened = Event()
        try:
            device = manager.add_remote_device(endpoint, token=token)
            deadline = time.monotonic() + 10
            while True:
                try:
                    session = device.attach(process.pid)
                    break
                except (frida.ServerNotRunningError, frida.TransportError):
                    if process.poll() is not None or time.monotonic() >= deadline:
                        raise RuntimeError('Could not attach to HX Edit.')
                    time.sleep(0.1)
            ready, errors = Event(), []

            def receive(event, _data):
                if event['type'] == 'error':
                    errors.append(event.get('stack') or event.get('description'))
                    log('script error: ' + str(errors[-1]))
                    ready.set()
                    return
                payload = event.get('payload') or {}
                if payload.get('type') == 'ready':
                    ready.set()
                elif live.receive(payload) and payload.get('type') == 'focusState' and not opened.is_set():
                    opened.set()
                    log('first preset read')
                    if not app_mode:
                        webbrowser.open(live.url)

            script = session.create_script(
                "new NativeFunction(Module.getGlobalExportByName('unsetenv'), 'int', ['pointer'])"
                "(Memory.allocUtf8String('DYLD_INSERT_LIBRARIES'));\n"
                + (ROOT / 'workbench_macos.js').read_text(encoding='utf-8')
                + f"\ninstallWorkbenchMac({json.dumps(live.options)});\nsend({{type: 'ready'}});")
            script.on('message', receive)
            script.load()
            live.attach(script)
            if not ready.wait(5) or errors:
                raise RuntimeError(errors[0] if errors else 'The Workbench reader did not start.')
            device.resume(process.pid)
            log('HX Edit is running. Connect your Floor and open a preset in HX Edit.')
            if app_mode:
                time.sleep(2)                       # (HX Edit's menus and first window are up)
                script.exports_sync.open_window(live.url + '?app=1')
                log('Workbench window opened')
            else:
                opened.wait(20)
                if not opened.is_set():
                    log('no preset read yet; opening the Workbench anyway')
                    webbrowser.open(live.url)
            code = process.wait()
            log(f'HX Edit closed ({code})')
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(3)
                except subprocess.TimeoutExpired:
                    process.kill()
            if device is not None:
                manager.remove_remote_device(endpoint)
            live.close()


if __name__ == '__main__':
    try:
        main()
    except Exception as error:
        log(f'STOPPED: {error}')
        sys.exit(1)
