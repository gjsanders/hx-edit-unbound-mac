"""The Workbench's NAM library and TONE3000 for Mac (the Windows build's library, Put on the Floor and TONE3000 views).

The library is the Windows build's own (nam_library.Library, under ~/Library/Application Support/HX Edit NAM/NAM Library
on the Mac). Put on the Floor converts a capture with the Floor tools' nam2ir.py (as the Mac NAM mode does) and hands
the file to HX Edit, whose own worker imports it into the lowest free User IR slot (workbench_macos.js loadCapture).
TONE3000 is the site itself in a pane of the app window (workbench_window_macos.m): what is downloaded there lands in
TONE_FOLDER and is added to the library here. Preview on slot 128 is not in the Mac beta.
"""
import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
import zipfile
from pathlib import Path
from urllib.parse import urlsplit

TONE_FOLDER = Path.home() / 'Library' / 'Application Support' / 'HX Edit Unbound' / 'TONE3000 Downloads'
TONE_HOSTS = ('www.tone3000.com', 'tone3000.com')
MAX_NAM = 16 * 1024 * 1024
# The Floor slot each capture was put in from this Mac ({slot: {id, name}}): kept so a capture still shows as on the
# Floor after a restart, as long as the Floor's own name for that slot is still the one it was given.
LINKS = Path(os.environ.get('LOCALAPPDATA', Path.home() / 'Library' / 'Application Support')) / 'HX Edit NAM' / 'mac-floor-slots.json'

FULL_SIZE = ('This capture has no A2-Lite part (it is an older A1 or Legacy capture). On TONE3000, pick a tone whose page '
             'lists A2-Lite under its captures, or download it again if it was retrained to A2.')


def plain_error(error):
    text = str(error).strip()
    if '3-channel' in text or 'A2 shape' in text or 'WaveNet' in text:
        return FULL_SIZE
    return text.splitlines()[-1][:200] if text else 'it could not be converted'


def tone_source(text):
    """A downloaded file's tone page on TONE3000 (its .source), or '' (another site, or none)."""
    where = urlsplit(str(text or '').strip())
    return where.geturl() if where.scheme == 'https' and where.netloc in TONE_HOSTS else ''


class MacNam:
    """The library, the converter and HX Edit's import, for one LiveSession (its lock, state and outbox)."""

    def __init__(self, session, converter, workspace, log=print):
        import nam_library
        self.session = session
        self.converter = Path(converter) if converter else None
        self.workspace = Path(workspace) if workspace else Path(tempfile.mkdtemp(prefix='hx-nam-'))
        self.log = log
        self.library = nam_library.Library()
        self.loading = None                 # {id, name, at, stage}: one capture at a time
        self.open = False                   # the library view's Floor session (the page's "levels" open library)
        self.text = ''
        self.tone_items = []                # what TONE3000 gave this session: [{id, name, new}]
        self.trial = None                   # the preview playing: {id, name, dsp, block, before, undoAt}
        self.waiting128, self.held128 = None, None   # a preview waiting for the player's answer about slot 128
        self.links = self._read_links()
        self._stop = threading.Event()
        threading.Thread(target=self._watch_tone, daemon=True).start()

    # ---- the library as the page draws it ------------------------------------------------------------------------
    def _read_links(self):
        try:
            found = json.loads(LINKS.read_text(encoding='utf-8'))
            return {int(k): v for k, v in found.items() if isinstance(v, dict)}
        except (OSError, ValueError):
            return {}

    def _save_links(self):
        try:
            LINKS.parent.mkdir(parents=True, exist_ok=True)
            LINKS.with_suffix('.tmp').write_text(json.dumps({str(k): v for k, v in self.links.items()}), encoding='utf-8')
            LINKS.with_suffix('.tmp').replace(LINKS)
        except OSError as error:
            self.log(f'Floor slots not remembered: {error}')

    def floor_slots(self, captures):
        """{capture id: [slots]} for the captures on the Floor: the slot this Mac put it in (while the Floor's name for
        it is unchanged), else the Floor slot named as the library names it for the Floor (nam_library.slot_names)."""
        import nam_library
        entries = self.library.entries()
        names = {}
        for identity, name in nam_library.slot_names(entries).items():
            names.setdefault(str(name).casefold(), identity)
        for identity, entry in entries.items():
            names.setdefault(str(entry.get('irName') or '').casefold(), identity)
        found = {}
        for capture in captures:
            slot, name = capture.get('slot'), str(capture.get('name') or '')
            if slot == 128:
                continue
            link = self.links.get(slot)
            identity = link.get('id') if link and link.get('name', '').casefold() == name.casefold() else names.get(name.casefold())
            if identity in entries:
                found.setdefault(identity, []).append(slot)
        return found

    def view(self, captures):
        import workbench
        problem = None
        try:
            view = workbench.library_view(self.library, workbench.library_problem(self.library))
        except Exception as error:                       # (a damaged catalog: said in plain words, never a crash)
            self.log(f'library: {error}')
            return {'rows': [], 'problem': {'kind': 'unreadable', 'folder': str(self.library.folder),
                                            'text': f'Your NAM library could not be read ({error}).'},
                    'pictures': {}, 'groups': [], 'gears': {}, 'instruments': {}}
        slots = self.floor_slots(captures)
        for row in view['rows']:
            row['irSlots'] = sorted(slots.get(row['id'], []))
            row['slotState'] = 'verified' if row['irSlots'] else 'unverified'
            row['rememberedSlots'] = []
            row['pendingSlots'] = []
        return view

    def capture_ids(self, captures):
        """The library id of each capture on the Floor that is in the library ({slot: id})."""
        return {slot: identity for identity, slots in self.floor_slots(captures).items() for slot in slots}

    def status(self, selected):
        busy = self.loading is not None
        text = self.text or ('' if selected else 'Select a block in the chain first to put a capture on it, or put it on '
                             'the Floor now and pick it from the Captures drawer later.')
        return {'type': 'session', 'kind': 'status',
                'data': {'navigation': True, 'busy': busy, 'trial': 1 if self.trial else None,
                         'can_install': not busy and not self.trial, 'can_audition': bool(selected) and not busy,
                         'replace': [[128, self.held128]] if self.held128 else [], 'text': text, 'levelPage': False}}

    # ---- the page's requests -------------------------------------------------------------------------------------
    def edit(self, value):
        """The library's own edits (workbench.checked_library), as the Windows launcher does them."""
        import workbench
        if isinstance(value, dict) and value.get('do') == 'view':
            return True
        edit = workbench.checked_library(value, self.library.entries())
        if edit is None:
            return False
        do, identity, choice = edit
        if do == 'gear':
            self.library.update(identity, gear=choice)
        elif do == 'instrument':
            self.library.set_instrument(identity, choice or None)
        elif do == 'icon':
            self.library.set_icon(identity, choice)
        elif do == 'iconDelete':
            self.library.remove_picture(choice)
        elif do == 'remove':
            self.library.remove(identity)
        elif do == 'openSource':
            subprocess.Popen(['/usr/bin/open', choice])
        return True

    def import_data(self, data, filename, source='file'):
        """A .nam the page uploaded (Import .nam files / a folder): kept in the library. (name, new) or ValueError."""
        import nam_library
        name = Path(str(filename)).name
        if not name.lower().endswith('.nam') or not data or len(data) > MAX_NAM:
            raise ValueError(f'{name or "That file"} is not a .nam capture.')
        nam_library.check_nam(data)
        identity, new = self.library.add_data(data, name, source=source)
        return identity, new

    def rename(self, identity, name):
        """A capture renamed in the library: its name, and the name it gets on the Floor (irName, made plain and at most
        31 characters, as HX Edit keeps it). The new Floor name, or ValueError."""
        import nam_library
        from nam_convert import ascii_name, keep_end
        name = ' '.join(str(name or '').split())[:200]
        if not name:
            raise ValueError('Type a name.')
        floor = keep_end(ascii_name(name))
        self.library.update(identity, name=name)
        with self.library.lock:
            entries = self.library._read(for_write=True)
            entries[identity]['irName'] = floor
            self.library._write(entries)
        self.library.changed()
        return nam_library.slot_names(self.library.entries()).get(identity) or floor

    def renamed(self, slot, name, old_name):
        """A Floor slot renamed: the link to its library capture follows the new name."""
        link = self.links.get(slot)
        if link:
            link['name'] = name
            self._save_links()
        elif old_name:
            for key, slots in self.floor_slots([{'slot': slot, 'name': old_name}]).items():
                self.links[slot] = {'id': key, 'name': name}
                self._save_links()

    def picture(self, value):
        import base64
        identity = value.get('id') if isinstance(value, dict) else None
        if identity not in self.library.entries():
            raise ValueError('That capture is not in the library.')
        data = base64.b64decode(str(value.get('data', '')), validate=True)
        if len(data) > 20 * 1024 * 1024:
            raise ValueError('That picture is too large.')
        # (the Windows pane shrinks a picture to a 256 px PNG before the library keeps it: macOS's sips does it here)
        with tempfile.TemporaryDirectory(prefix='picture-') as folder:
            source, made = Path(folder) / 'in', Path(folder) / 'out.png'
            source.write_bytes(data)
            done = subprocess.run(['/usr/bin/sips', '-s', 'format', 'png', '-Z', '256', str(source), '--out', str(made)],
                                  capture_output=True)
            if done.returncode or not made.is_file():
                raise ValueError('That file is not a picture macOS can open.')
            data = made.read_bytes()
        self.library.set_icon(identity, self.library.add_picture(data))

    def export(self, identity):
        """Export: a folder chosen in macOS's own dialog, then the capture's .nam copied there (in the background)."""
        if identity not in self.library.entries():
            return
        def run():
            chosen = subprocess.run(['/usr/bin/osascript', '-e',
                                     'POSIX path of (choose folder with prompt "Export the capture to:")'],
                                    capture_output=True, text=True)
            folder = chosen.stdout.strip()
            if chosen.returncode or not folder:
                return
            try:
                self.session.say(f'Exported to {self.library.export(identity, Path(folder))}')
            except (OSError, ValueError, KeyError) as error:
                self.session.say(f'Library: {error}')
        threading.Thread(target=run, daemon=True).start()

    def put_on_floor(self, identity, block, exclude, preview=False, replace=False, slot=None):
        """Put on the Floor: converted here, then imported by HX Edit (workbench_macos.js namImport) into the lowest
        free slot; with a block, the capture goes on it once it is there. preview: into slot 128 instead, on the block
        (which must be given), until End preview; replace: what slot 128 holds may be replaced."""
        import nam_library
        from nam_convert import ascii_name, convert_batch, keep_end
        entries = self.library.entries()
        if identity not in entries:
            return 'That capture is not in the library.'
        if self.loading:
            return 'Another capture is still going on the Floor. Wait for it, then try again.'
        if preview and not block:
            return 'Select a block in the chain first: the preview plays on it.'
        if preview and self.trial:
            return 'A preview is already playing. End it first.'
        if not self.converter or not self.converter.is_file():
            return 'The Floor tools (helix-lt-nam) are not installed, so captures cannot be converted for the Floor.'
        path = self.library.original_path(identity)
        if path is None:
            return 'This capture has no .nam file in the library.'
        name = nam_library.slot_names(entries).get(identity) or entries[identity].get('irName') or 'NAM'
        if preview:                      # (marked as ours, so the next preview replaces it without asking)
            name = keep_end(ascii_name(name), 27) + ' (P)'
        self.loading = {'id': identity, 'name': name, 'at': time.monotonic(), 'preview': preview, 'block': block}
        self.text = f'Converting {name} for the Floor…'
        def run():
            try:
                folder = Path(tempfile.mkdtemp(prefix='floor-', dir=self.workspace))
                source = folder / (str(name).replace('/', '-') + '.nam')
                shutil.copyfile(path, source)
                converted = convert_batch([str(source)], folder, self.converter)
                source.unlink(missing_ok=True)
            except Exception as error:
                self.loading, self.text = None, ''
                self.session.say(f'{name} was not put on the Floor: {plain_error(error)}', refresh=True)
                return
            self.text = (f'Loading {name} into slot 128 to preview it…' if preview else
                         f'Loading {name} into slot {slot} on the Floor…' if slot else f'Loading {name} into a free slot on the Floor…')
            command = {'action': 'namImport', 'file': converted[0], 'name': name, 'exclude': sorted(exclude)}
            if preview:
                command.update(slot=128, preview=True, replace=replace or self._ours_in_128())
                self.loading['file'] = converted[0]
            elif slot:                       # (a slot of the player's choosing: replaced only when they said so)
                command.update(slot=slot, replace=bool(replace))
            if block:
                command.update(dsp=block['dsp'], id=block['id'])
            self.session.command(command)
            self.session.refresh()
        threading.Thread(target=run, daemon=True).start()
        return None

    def _ours_in_128(self):
        mine = self.links.get(128, {}).get('name') if isinstance(self.links.get(128), dict) else None
        held = next((c.get('name') for c in self.session.captures if c.get('slot') == 128), None)
        held = held or next((i.get('name') for i in self.session.state.get('irs') or [] if i.get('slot') == 128), None)
        return bool(held is None or (mine and held == mine) or str(held).endswith(' (P)'))

    def replace_128(self):
        """The player answered "Replace it and preview": the preview waiting for slot 128 goes ahead."""
        job = self.waiting128
        self.waiting128, self.held128 = None, None
        if not job:
            return 'There is no preview waiting.'
        self.loading = dict(job, at=time.monotonic())
        self.text = f"Loading {job['name']} into slot 128 to preview it…"
        command = {'action': 'namImport', 'file': job['file'], 'name': job['name'], 'slot': 128, 'preview': True, 'replace': True}
        if job.get('block'):
            command.update(dsp=job['block']['dsp'], id=job['block']['id'])
        self.session.command(command)
        return None

    def end_preview(self):
        trial = self.trial
        if not trial:
            return 'No preview is playing.'
        self.text = 'Ending the preview…'
        self.session.command({'action': 'previewEnd', 'dsp': trial['dsp'], 'id': trial['block'], 'before': trial.get('before'),
                              'undoAt': trial.get('undoAt')})
        return None

    def preview_ended(self, payload):
        trial, self.trial, self.text = self.trial, None, ''
        if payload.get('error'):
            return f"The preview did not end: {payload['error']}. Use Undo to put the block back."
        if payload.get('kept'):
            return 'The preview ended. The block had already moved on, so it was left as it is.'
        return f"Preview ended: the block plays what it played before. {trial['name'] if trial else 'The preview'} stays in slot 128 until the next preview."

    def loaded(self, payload):
        """HX Edit's word on the import (workbenchNamLoaded): the slot and its name, or why not."""
        job, self.loading, self.text = self.loading, None, ''
        slot = payload.get('slot')
        if payload.get('held') and job and not job.get('preview'):
            return f"Slot {slot} holds {payload['held']}, so nothing was changed. Choose it again and confirm to replace it."
        if payload.get('held') and job:
            # (slot 128 holds something that is not one of our previews: the page asks before it is replaced)
            self.waiting128, self.held128 = job, str(payload['held'])[:40]
            return f'Slot 128 holds {self.held128}. Previews play from slot 128: answer the question to replace it, or leave it.'
        if payload.get('preview') and isinstance(slot, int) and not payload.get('error'):
            name = str(payload.get('name') or (job or {}).get('name') or 'the capture')
            self.links[128] = {'id': (job or {}).get('id'), 'name': name, 'preview': True}
            self._save_links()
            if not payload.get('placed'):
                return f'{name} is in slot 128, but HX Edit did not put it on the block.'
            block = (job or {}).get('block') or {}
            self.trial = {'id': (job or {}).get('id'), 'name': name, 'dsp': block.get('dsp'), 'block': block.get('id'),
                          'before': payload.get('before'), 'undoAt': payload.get('undoAt')}
            self.trial['id_block'] = block.get('id')
            return f'Previewing {name} on the selected block. End preview puts the block back; Put on the Floor keeps it.'
        if payload.get('error') or not isinstance(slot, int):
            return f"{(job or {}).get('name', 'The capture')} was not put on the Floor: {payload.get('error') or 'no slot'}."
        name = str(payload.get('name') or (job or {}).get('name') or f'IR {slot}')
        if job:
            if slot != 128:
                self.links[slot] = {'id': job['id'], 'name': name}
                self._save_links()
        if payload.get('placed'):
            return f'{name} is in slot {slot} on the Floor, on the selected block. Save the preset to keep it on that block.'
        return f'{name} is in slot {slot} on the Floor. Pick it from the Captures drawer to use it.'

    def timed_out(self):
        if self.loading and time.monotonic() - self.loading['at'] > 120:
            self.loading, self.text = None, ''
            return True
        return False

    # ---- TONE3000's downloads -----------------------------------------------------------------------------------
    def _watch_tone(self):
        try:
            TONE_FOLDER.mkdir(parents=True, exist_ok=True)
        except OSError:
            return
        done = TONE_FOLDER / 'Added to library'
        while not self._stop.wait(1.0):
            try:
                files = [f for f in TONE_FOLDER.iterdir() if f.is_file() and f.suffix.lower() in ('.nam', '.zip')
                         and f.with_name(f.name + '.source').is_file()]
            except OSError:
                continue
            for file in files:
                try:
                    source = tone_source(file.with_name(file.name + '.source').read_text(encoding='utf-8'))
                    added = self._take(file, source or 'tone3000')
                except Exception as error:
                    added = []
                    self.session.say(f'TONE3000: {file.name} was not added: {plain_error(error)}')
                try:
                    done.mkdir(exist_ok=True)
                    for moving in (file, file.with_name(file.name + '.source')):
                        target = done / moving.name
                        if target.exists():
                            target = done / f'{moving.stem} {int(time.time())}{moving.suffix}'
                        moving.replace(target)
                except OSError:
                    pass
                if added:
                    names = ', '.join(name for _, name, _ in added[:3]) + (f' and {len(added) - 3} more' if len(added) > 3 else '')
                    self.tone_items = ([{'id': i, 'name': n, 'new': new} for i, n, new in added] + self.tone_items)[:30]
                    self.session.say(f'Added to your NAM library: {names}. Use Put on the Floor here or in the Library.',
                                     refresh=True)

    def _take(self, file, source):
        """The captures in one download: a .nam, or each .nam in a .zip. [(id, name, new)]"""
        found = []
        if file.suffix.lower() == '.nam':
            data = file.read_bytes()
            identity, new = self.import_data(data, file.name, source=source)
            found.append((identity, self.library.entries()[identity].get('name', file.stem), new))
            return found
        with zipfile.ZipFile(file) as archive:
            for member in archive.infolist()[:200]:
                if member.is_dir() or not member.filename.lower().endswith('.nam') or member.file_size > MAX_NAM:
                    continue
                if Path(member.filename).name.startswith('.'):
                    continue
                try:
                    identity, new = self.import_data(archive.read(member), Path(member.filename).name, source=source)
                except ValueError:
                    continue
                found.append((identity, self.library.entries()[identity].get('name', Path(member.filename).stem), new))
        if not found:
            raise ValueError('there was no .nam capture in it')
        return found

    def close(self):
        self._stop.set()
