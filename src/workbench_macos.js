'use strict';

// The Workbench on macOS. Reads the preset; edits knobs, switches and bypass; selects blocks, recalls snapshots,
// runs HX Edit's own Undo and Redo; changes models; adds, moves and removes blocks; presets, save and rename; split,
// mixer and routing; controllers and footswitches; the Snapshot values grid. HX Edit 3.82 arm64 (the universal binary's arm64 slice, SHA-256
// 92d22d28...c119, checked by prepare_editor_macos before this ever runs).
//
// It reads the loaded preset from HX Edit's own editor (HelixEditorLibrarian, the class the Windows build reaches
// through its vtable) and sends it as focus_view.js does on Windows: {type: 'focusState', state}. Writes: ONLY one value
// of one block (a knob, a switch, bypass) through setEditBufferParam (slot 33), with the flags HX Edit's own sliders
// use (target_binding.js setValue): single 0x80000000, a drag begin/move/end 0x80000001/3/2 (one undo step), then the
// same value once more with 0x40000000 so HX Edit's own view shows it. Never a model, a place or a name.
//
// Mac offsets (symbol address - 0x100000000), from the binary's own symbols:
//   HelixEditorLibrarian vtable 0xa8c968 (address point +0x10)
//   HelixEditorLibrarian::getEditBufferParam(int, L6Variant const&, L6Variant const&, L6Variant&)  0x22f1b8
//   HelixEditorLibrarian::getEditBufferMetaTag(L6Variant const&, L6Variant&)                        0x22fdbc
//   HelixEditorLibrarian::isEditBufferModified()                                                  0x22c8cc
//   L6String vtable address point 0xa7c650, L6String::operator=(char const*) 0x1baac, ~L6String() 0x3610
//   L6Variant::~L6Variant() 0x7bcc
// L6Variant (16 bytes): u32 type at +0, value at +8; a string (type 10) is a pointer at +8 to an L6String
// {vtable, rep*}, rep {refcount u32, byte length u32 at +4, ..., char* at +0x10}: the same offsets as on Windows.
function installWorkbenchMac(options) {
  if (Process.arch !== 'arm64' || Process.platform !== 'darwin') throw new Error('Workbench (Mac) needs HX Edit arm64.');
  const base = Process.mainModule.base;
  const at = offset => base.add(offset);
  const LIBRARIAN_VTABLE = at(0xa8c968 + 0x10);
  const STRING_VTABLE = at(0xa7c650);
  const GET_PARAM = 0x22f1b8, GET_META = 0x22fdbc, IS_MODIFIED = 0x22c8cc, SET_PARAM = 0x22d094;
  // (editing step 3b) moveEditBufferItem slot 41, addEditBufferItem slot 43, removeEditBufferItem slot 45
  const MOVE = 0x230798, ADD = 0x231b9c, REMOVE = 0x232f7c;
  // (batch 4) copy slot 47, paste slot 50, canPaste slot 51, begin/endCompoundOperation slots 54/55, setEditBufferMetaTag 37
  const COPY = 0x233f58, PASTE = 0x234188, CAN_PASTE = 0x234834, BEGIN_OP = 0x234e30, END_OP = 0x234f54, SET_META = 0x22fcb8;
  // HelixEditorLibrarian::getDevicePresetIndex(int&, int&) (not virtual): the loaded preset's setlist and number
  const PRESET_INDEX = 0x246754;
  // L6HelixLibrarianWorker: HX Edit's own preset list loads with loadEditBufferFromDevice (HXPresetViewController) and
  // its Save dialog saves with saveEditBufferToDevice (HXSaveToLibraryDialogController::doSavePreset, after
  // setEditBufferMetaTag("name", ...)). Its constructor is hooked to find it (the other constructor symbol, 0x64ba3c,
  // is a 4-byte branch to this one: hooking it would overwrite the destructor right after it).
  // The worker's own end of an operation (its save, its load): dispatchOperationCompleted / Aborted
  const WORKER_DONE = [0x686bb8, 0x686914], WORKER_STARTED = 0x68682c;
  const WORKER_CTORS = [0x64b8a4], WORKER_LOAD = 0x673c0c, WORKER_SAVE = 0x672c24;
  // HX Edit's Presets list (HXLibrarianViewController's view, widget "plst", an HXLibrarianListBox)
  const LIBRARY_CTORS = [0x6a0fa4];                 // (0x6a1484 is a branch to it)
  const LIST_VTABLE = at(0xa98b78 + 0x10);
  const FIND_CHILD = 0x511fc8, LIST_COUNT = 0x2722a4, LIST_ITEM = 0x271ef4;
  // Setlists (HX Edit's chooser "setl", an XGTextMenuWidget; its items' text at +0): HXPresetViewController keeps the
  // setlist its list shows at +0xa0 and its worker at +0x518; choosing a setlist there sets +0xa0, then asks
  // requestPresetInfoSets(setlist, 0, 127) (OnWidgetNotify 0x6d7bfc). Nothing is loaded.
  const PRESETS_CTOR = 0x6d658c, MENU_VTABLES = [at(0xa942b0 + 0x10), at(0xa85d68 + 0x10)],   // XGTextMenuWidget, HX Edit's HXPopupMenu (its subclass)
   MENU_COUNT = 0x557080, MENU_ITEM = 0x557088;
  // Tempo mode (HXTempoViewController): setDeviceSetting("GlobalTempo", 0 per snapshot | 1 per preset | 2 global)
  // (IL6EditorLibrarian::setDeviceSetting(V, V), slot 17's wrapper) and getDeviceSetting slot 19; in Global the tempo
  // itself is the device setting "@tempo" (setTempoForCurrentRegion), otherwise the preset's "@tempo".
  const SET_DEVICE = 0x248320, GET_DEVICE = 0x22ac24;
  // Favorites: HX Edit's model catalog (HXModelCatalog, its constructor 0x6f39e0; 0x6f2d0c is a 4-byte branch to it)
  // keeps them at +0x68 (FavoriteObj*[]), live from +0x74 to +0x78; a FavoriteObj: its device index at +8, its name
  // (L6String) at +0x10, its model (ModelObj*, symbol L6String at +0x40) at +0x20. HX Edit's model picker puts one on
  // a block with "@favorite" = Variant{5, index}, on an empty place with addEditBufferItem(Variant{5, index}, cell).
  const CATALOG_CTOR = 0x6f39e0, CATALOG_FAVORITES = 0x6f85cc;
  const REQUEST_NAMES = 0x64bec8, SET_VAL = 0x51470c, GET_VAL = 0x514734;
  // (editing step 2) undoEditBuffer() slot 56, redoEditBuffer() slot 57, getCurrentUndoRedoOperation(bool) slot 58
  const UNDO = 0x234e08, REDO = 0x234e14, UNDO_OP = 0x234e20;

  const getParam = new NativeFunction(at(GET_PARAM), 'int', ['pointer', 'int', 'pointer', 'pointer', 'pointer']);
  const setParam = new NativeFunction(at(SET_PARAM), 'int', ['pointer', 'int', 'pointer', 'pointer', 'pointer', 'uint']);
  const undoEntry = new NativeFunction(at(UNDO), 'int', ['pointer']);
  const redoEntry = new NativeFunction(at(REDO), 'int', ['pointer']);
  const undoOperation = new NativeFunction(at(UNDO_OP), 'pointer', ['pointer', 'bool']);
  const moveEntry = new NativeFunction(at(MOVE), 'int', ['pointer', 'int', 'pointer', 'pointer', 'uint']);
  const addEntry = new NativeFunction(at(ADD), 'int', ['pointer', 'int', 'pointer', 'pointer', 'uint']);
  const removeEntry = new NativeFunction(at(REMOVE), 'int', ['pointer', 'int', 'pointer', 'uint']);
  const copyEntry = new NativeFunction(at(COPY), 'int', ['pointer', 'uint', 'int', 'pointer']);
  const pasteEntry = new NativeFunction(at(PASTE), 'int', ['pointer', 'uint', 'int', 'pointer', 'uint']);
  const canPasteEntry = new NativeFunction(at(CAN_PASTE), 'int', ['pointer', 'uint', 'int', 'pointer', 'uint']);
  const beginOp = new NativeFunction(at(BEGIN_OP), 'int', ['pointer', 'uint']);
  const endOp = new NativeFunction(at(END_OP), 'int', ['pointer', 'int']);
  const setMeta = new NativeFunction(at(SET_META), 'int', ['pointer', 'pointer', 'pointer']);
  const presetIndex = new NativeFunction(at(PRESET_INDEX), 'int', ['pointer', 'pointer', 'pointer']);
  const workerLoad = new NativeFunction(at(WORKER_LOAD), 'int', ['pointer', 'uint', 'uint']);
  const workerSave = new NativeFunction(at(WORKER_SAVE), 'int', ['pointer', 'uint', 'uint']);
  const findChild = new NativeFunction(at(FIND_CHILD), 'pointer', ['pointer', 'uint', 'bool']);
  const listCount = new NativeFunction(at(LIST_COUNT), 'uint', ['pointer']);
  const listItem = new NativeFunction(at(LIST_ITEM), 'pointer', ['pointer', 'uint']);
  // (a device setting goes to the Floor only with the write flag 0x80000000: IL6EditorLibrarian::setDeviceSetting, the
  // two-argument wrapper, passes 0 and HX Edit keeps the change to itself. HelixEditorLibrarian::setDeviceSetting
  // 0x229904, slot 18, sends it when bit 31 is set, as the edit buffer's writes do.)
  const SET_DEVICE_FLAGS = 0x229904;
  const setDeviceFlags = new NativeFunction(at(SET_DEVICE_FLAGS), 'int', ['pointer', 'pointer', 'pointer', 'uint']);
  const setDevice = (self, key, value) => setDeviceFlags(self, key, value, 0x80000000);
  const getDevice = new NativeFunction(at(GET_DEVICE), 'int', ['pointer', 'pointer', 'pointer']);
  const menuCount = new NativeFunction(at(MENU_COUNT), 'uint', ['pointer']);
  const menuItem = new NativeFunction(at(MENU_ITEM), 'pointer', ['pointer', 'uint']);
  const requestNames = new NativeFunction(at(REQUEST_NAMES), 'void', ['pointer', 'uint', 'uint', 'uint']);
  const setVal = new NativeFunction(at(SET_VAL), 'void', ['pointer', 'int', 'bool', 'bool']);
  const getVal = new NativeFunction(at(GET_VAL), 'int', ['pointer']);
  const operatorNew = new NativeFunction(Module.getGlobalExportByName('_Znwm'), 'pointer', ['size_t']);
  const getMeta = new NativeFunction(at(GET_META), 'int', ['pointer', 'pointer', 'pointer']);
  const assignString = new NativeFunction(at(0x1baac), 'pointer', ['pointer', 'pointer']);
  const destroyString = new NativeFunction(at(0x3610), 'pointer', ['pointer']);
  const destroyVariant = new NativeFunction(at(0x7bcc), 'pointer', ['pointer']);

  // Guards: the entries must be where this build has them (the vtable's slots point at them).
  const slot = index => LIBRARIAN_VTABLE.add(index * 8).readPointer();
  if (!slot(35).equals(at(GET_PARAM)) || !slot(38).equals(at(GET_META)) || !slot(24).equals(at(IS_MODIFIED)) ||
      !slot(33).equals(at(SET_PARAM)) || !slot(56).equals(at(UNDO)) || !slot(57).equals(at(REDO)) ||
      !slot(58).equals(at(UNDO_OP)) || !slot(41).equals(at(MOVE)) || !slot(43).equals(at(ADD)) ||
      !slot(45).equals(at(REMOVE)) || !slot(47).equals(at(COPY)) || !slot(50).equals(at(PASTE)) ||
      !slot(51).equals(at(CAN_PASTE)) || !slot(54).equals(at(BEGIN_OP)) || !slot(55).equals(at(END_OP)) ||
      !slot(37).equals(at(SET_META)) || !slot(17).equals(at(SET_DEVICE)) || !slot(18).equals(at(SET_DEVICE_FLAGS)) || !slot(19).equals(at(GET_DEVICE))) {
    throw new Error('Workbench (Mac): HX Edit\'s editor is not the expected 3.82 build.');
  }

  const library = Process.getModuleByName('tone-browser-macos.dylib');
  const dispatch = new NativeFunction(library.getExportByName('hx_nam_dispatch'), 'void', ['pointer']);
  const queue = [];
  const drain = new NativeCallback(() => { const job = queue.shift(); if (job) job(); }, 'void', []);
  const onMain = fn => { queue.push(fn); dispatch(drain); };

  const parameters = options.focusParameters || {};
  const namEngines = options.focusNamEngines || [];
  const trace = (stage, extra) => send({type: 'workbenchTrace', stage, ...(extra || {})});

  // HX Edit's editor: whichever HelixEditorLibrarian its own views ask for values (caught once, then let go).
  let editor = null;
  const hooks = [];
  const catchEditor = self => {
    if (editor || self.isNull()) return;
    try {
      if (self.readPointer().equals(LIBRARIAN_VTABLE)) {
        editor = self;
        trace('editor-found', {at: self.toString()});
        setTimeout(() => { while (hooks.length) hooks.pop().detach(); }, 0);
      }
    } catch (_) { /* not readable: not it */ }
  };
  for (const offset of [GET_PARAM, IS_MODIFIED, GET_META]) {
    hooks.push(Interceptor.attach(at(offset), { onEnter(args) { catchEditor(args[0]); } }));
  }

  let worker = null, libraryView = NULL;
  for (const offset of WORKER_CTORS) {
    Interceptor.attach(at(offset), { onEnter(args) { if (!worker) { worker = args[0]; trace('worker-found'); } } });
  }
  // One save at a time: HX Edit's worker runs a save in the background, and a second one sent meanwhile timed out on
  // the Floor (-8212, live 2026-12-09 21:46, ten saves in eleven seconds). saving: {since, name}; pendingRename: a name
  // asked while a save was running (the page asks Save, then the rename), saved once that save has ended.
  let saving = null, pendingRename = null;
  // (the operation our save started, by its number: only its own end ends the save)
  Interceptor.attach(at(WORKER_STARTED), { onEnter(args) { if (saving && saving.op === undefined) saving.op = args[1].toInt32(); } });
  for (const offset of WORKER_DONE) {
    Interceptor.attach(at(offset), { onEnter(args) {
      if (!saving || saving.op === undefined || args[1].toInt32() !== saving.op) return;
      const was = saving; saving = null;
      trace('save-ended', {ms: Date.now() - was.since, op: offset === WORKER_DONE[0] ? 'completed' : 'aborted'});
      if (!pendingRename) send({type: 'workbenchNotice', text: offset === WORKER_DONE[0] ? 'Saved to the Floor.' : 'The save was stopped.'});
    } });
  }
  let catalog = null;
  Interceptor.attach(at(CATALOG_CTOR), { onEnter(args) { if (!catalog) { catalog = args[0]; trace('catalog-found'); } } });
  Interceptor.attach(at(CATALOG_FAVORITES), { onEnter(args) { if (!catalog) catalog = args[0]; } });
  let presetsView = null;
  Interceptor.attach(at(PRESETS_CTOR), { onEnter(args) { presetsView = args[0]; trace('presets-view-found'); } });
  // HX Edit's IR list (the IR view controller the librarian holds at +0xa8, its list at +0x70: as nam_macos.js finds it)
  let irList = NULL, irCountSeen = -1;
  for (const offset of LIBRARY_CTORS) {
    Interceptor.attach(at(offset), {
      onEnter(args) { this.view = args[2]; this.instance = args[0]; },
      onLeave() {
        if (!this.view.isNull()) { libraryView = this.view; trace('library-found'); }
        try {
          const controller = this.instance.add(0xa8).readPointer();
          irList = controller.isNull() ? NULL : controller.add(0x70).readPointer();
        } catch (_) { irList = NULL; }
      },
    });
  }

  // Values passed in: our own L6String objects; never handed to ~L6Variant (it would free memory Frida owns).
  function stringVariant(text) {
    const object = Memory.alloc(16);
    object.writePointer(STRING_VTABLE);
    object.add(8).writePointer(NULL);
    assignString(object, Memory.allocUtf8String(text));
    const variant = Memory.alloc(16);
    variant.writeByteArray(new Uint8Array(16));
    variant.writeU32(10);
    variant.add(8).writePointer(object);
    return {variant, release: () => destroyString(object)};
  }
  function emptyVariant() {
    const variant = Memory.alloc(16);
    variant.writeByteArray(new Uint8Array(16));
    variant.writeU32(9);
    return variant;
  }
  function nativeString(object) {
    if (object.isNull()) return '';
    const rep = object.add(8).readPointer();
    if (rep.isNull()) return '';
    const length = rep.add(4).readU32();
    if (length > 4096) throw new Error('string too long');
    const data = rep.add(16).readPointer();
    return length && !data.isNull() ? data.readUtf8String(length) : '';
  }
  function decode(value) {
    const type = value.readU32();
    if (type === 4) return value.add(8).readS32();
    if (type === 1) return value.add(8).readU8();
    if (type === 5) return value.add(8).readU32();
    if (type === 8) return value.add(8).readFloat();
    if (type === 6 || type === 7) {
      const whole = (type === 6 ? value.add(8).readS64() : value.add(8).readU64()).toNumber();
      return Number.isSafeInteger(whole) && Math.abs(whole) < 1e9 ? whole : value.add(8).readDouble();
    }
    if (type === 10) return nativeString(value.add(8).readPointer());
    if (type === 11) return value.add(8).readU8() !== 0;
    return undefined;
  }
  let failures = 0;
  function read(dsp, group, key) {
    const g = stringVariant(group), k = stringVariant(key), out = emptyVariant();
    try {
      const result = getParam(editor, dsp, g.variant, k.variant, out);
      return result < 0 ? undefined : decode(out);
    } catch (error) {
      if (failures++ < 5) trace('read-failed', {group, key, error: String(error.message)});
      return undefined;
    } finally {
      try { destroyVariant(out); } catch (_) { /* nothing to free */ }
      g.release(); k.release();
    }
  }
  function meta(tag) {
    const t = stringVariant(tag), out = emptyVariant();
    try {
      const result = getMeta(editor, t.variant, out);
      return result < 0 ? undefined : decode(out);
    } catch (_) {
      return undefined;
    } finally {
      try { destroyVariant(out); } catch (_) { /* nothing to free */ }
      t.release();
    }
  }

  function loadedPreset() {
    const setlist = Memory.alloc(4), number = Memory.alloc(4);
    try { presetIndex(editor, setlist, number); } catch (_) { return null; }
    const s = setlist.readS32(), n = number.readS32();
    return s >= 0 && s <= 7 && n >= 0 && n <= 127 ? {setlist: s, number: n} : null;
  }
  const fourcc = text => [...text].reduce((value, char) => value * 256 + char.charCodeAt(0), 0);
  function listRows() {
    // HX Edit's own Presets list, top to bottom, as it stands (any setlist), or null. Read-only.
    if (libraryView.isNull()) return null;
    try {
      const list = findChild(libraryView, fourcc('plst'), 1);
      if (list.isNull() || !list.readPointer().equals(LIST_VTABLE)) return null;
      const count = listCount(list);
      if (count < 1 || count > 128) return null;
      const names = [];
      for (let i = 0; i < count; i++) {
        const row = listItem(list, i);
        if (row.isNull()) return null;
        let text = '';
        try { text = row.readUtf8String(); } catch (_) { text = row.readCString(64) || ''; }
        names.push(String(text));
      }
      return names;
    } catch (_) { return null; }
  }
  function setlistChooser() {
    if (libraryView.isNull()) return NULL;
    try {
      const menu = findChild(libraryView, fourcc('setl'), 1);
      if (menu.isNull()) { once('setlist-chooser-missing'); return NULL; }
      if (!MENU_VTABLES.some(v => menu.readPointer().equals(v))) { once('setlist-chooser-class', {vtable: menu.readPointer().sub(base).toString()}); return NULL; }
      return menu;
    } catch (_) { return NULL; }
  }
  function setlists() {
    // The Floor's setlists by the names HX Edit's chooser holds, and the one its list shows: {names, shown} or null.
    const menu = setlistChooser();
    if (menu.isNull()) return null;
    try {
      const count = Math.min(menuCount(menu), 8), names = [];
      for (let i = 0; i < count; i++) {
        const item = menuItem(menu, i);
        names.push(item.isNull() ? 'Setlist ' + (i + 1) : (item.readUtf8String() || 'Setlist ' + (i + 1)).trim().slice(0, 32));
      }
      if (!names.length) return null;
      let shown = null;
      try { shown = presetsView ? presetsView.add(0xa0).readS32() : getVal(menu); } catch (_) { shown = null; }
      return {names, shown: Number.isInteger(shown) && shown >= 0 && shown < names.length ? shown : null};
    } catch (error) { once('setlists-failed', {error: String(error.message)}); return null; }
  }
  let looking = null;
  const LOOK_SETTLE_MS = 500, LOOK_SAME_MS = 6000, LOOK_GIVE_UP_MS = 8000, LOOK_LATE_MS = 30000;
  function lookStep(look, names, now) {
    // focus_view.js focusLookStep: the other setlist's names once HX Edit's list has changed to them and stood still.
    if (!look || !(look.state === 'reading' || (look.state === 'failed' && look.watch))) return look;
    const usable = Array.isArray(names) && names.length >= 1 && names.length <= 128 && names.every(n => typeof n === 'string');
    const word = usable ? JSON.stringify(names) : null;
    const next = usable && word !== look.last ? {...look, last: word, lastAt: now} : look;
    if (usable && word === look.last && now - look.lastAt >= LOOK_SETTLE_MS && (look.same || word !== look.before)) {
      return {setlist: look.setlist, at: look.at, state: 'ok', names: names.map(n => n.trim().slice(0, 32))};
    }
    if (look.state === 'failed') return now - look.at > LOOK_LATE_MS ? {...next, watch: false} : next;
    if (!usable && now - look.at > LOOK_GIVE_UP_MS) return {...next, state: 'failed', watch: true};
    if (usable && now - look.at >= LOOK_SAME_MS) return {...next, state: 'failed', unchanged: word === look.before, watch: true};
    return next;
  }
  function lookAt(setlist) {
    // HX Edit's list shows another setlist, as its own chooser does (OnWidgetNotify): nothing is loaded.
    if (!presetsView) throw new Error('HX Edit\'s Presets list is not ready');
    const lists = setlists();
    if (!lists || !Number.isInteger(setlist) || setlist < 0 || setlist >= lists.names.length) throw new Error('no such setlist');
    const rows = listRows();
    // (HX Edit asks the Floor for that setlist's names: with the Floor's preset service not up yet, HX Edit only says
    // "Failed to get preset names" and the link is kept busy. Asked again once HX Edit's own list has its 128 rows.)
    if (!rows || rows.length !== 128) throw new Error('the Floor\'s presets are not ready yet');
    if (looking && looking.state === 'reading' && Date.now() - looking.at < LOOK_GIVE_UP_MS) throw new Error('still reading the other setlist');
    const before = JSON.stringify(rows);
    if (lists.shown === setlist) { looking = {setlist, at: Date.now(), before, last: '', lastAt: 0, same: true, state: 'reading'}; return; }
    const listWorker = presetsView.add(0x518).readPointer();
    if (listWorker.isNull()) throw new Error('HX Edit\'s librarian is not ready');
    const kind = presetsView.add(0x530).readU32();
    presetsView.add(0xa0).writeS32(setlist);
    requestNames(listWorker, setlist, 0, kind === 0x210006 ? 0x7d : 0x7f);
    try { const menu = setlistChooser(); if (!menu.isNull()) setVal(menu, setlist, 0, 1); } catch (_) { /* the chooser only shows it */ }
    looking = {setlist, at: Date.now(), before, last: '', lastAt: 0, same: false, state: 'reading'};
    trace('look', {setlist});
  }
  function presetNames(preset) {
    // HX Edit's own Presets list, top to bottom, only when it shows the loaded preset's setlist (its row for the
    // loaded preset carries that preset's name: focus_view.js focusPresetNames). Read-only.
    if (libraryView.isNull() || !preset) return null;
    try {
      const list = findChild(libraryView, fourcc('plst'), 1);
      if (list.isNull() || !list.readPointer().equals(LIST_VTABLE)) { once('preset-list-missing'); return null; }
      const count = listCount(list);
      if (count !== 128) { once('preset-list-rows', {count}); return null; }
      const names = [];
      for (let i = 0; i < count; i++) {
        const row = listItem(list, i);
        if (row.isNull()) return null;
        let text = '';
        try { text = row.readUtf8String(); } catch (_) { text = row.readCString(64) || ''; }
        names.push(String(text).trim().slice(0, 32));
      }
      once('preset-list-sample', {first: names.slice(0, 3), loaded: names[preset.number], name: preset.name});
      return names[preset.number] === String(preset.name || '').trim() ? names : null;
    } catch (error) {
      once('preset-list-failed', {error: String(error.message)});
      return null;
    }
  }
  function deviceSetting(key) {
    const k = stringVariant(key), out = emptyVariant();
    try { return getDevice(editor, k.variant, out) < 0 ? undefined : decode(out); }
    catch (_) { return undefined; }
    finally { try { destroyVariant(out); } catch (_) { /* nothing */ } k.release(); }
  }
  let tempoModeCache = {at: 0, value: null};
  function tempoMode() {
    // (a device setting: asked every 2 s, not with every reading)
    if (Date.now() - tempoModeCache.at > 2000) {
      const v = deviceSetting('GlobalTempo');
      const value = Number.isInteger(v) && v >= 0 && v <= 2 ? v : null;
      if (value !== tempoModeCache.value) trace('tempo-mode-read', {raw: v === undefined ? 'undefined' : v, value});
      tempoModeCache = {at: Date.now(), value};
    }
    return tempoModeCache.value;
  }
  function favorites() {
    if (!catalog) return [];
    try {
      const list = catalog.add(0x68).readPointer(), first = catalog.add(0x74).readU32(), last = catalog.add(0x78).readU32();
      if (list.isNull() || last < first || last - first > 256) return [];
      const found = [];
      for (let i = first; i < last; i++) {
        const fav = list.add(i * 8).readPointer();
        if (fav.isNull()) continue;
        const model = fav.add(0x20).readPointer();
        found.push({index: fav.add(8).readU32(), name: nativeString(fav.add(0x10)).trim().slice(0, 40),
                    model: model.isNull() ? null : nativeString(model.add(0x40))});
      }
      return found;
    } catch (error) { once('favorites-failed', {error: String(error.message)}); return []; }
  }
  function lookingState() {
    if (!looking) return null;
    const was = looking.state;
    looking = lookStep(looking, listRows(), Date.now());
    if (looking.state !== was) trace('look-' + looking.state, {setlist: looking.setlist, ms: Date.now() - looking.at});
    return {setlist: looking.setlist, state: looking.state, ...(looking.names ? {names: looking.names} : {})};
  }
  function readIrs() {
    // The Floor's IRs as HX Edit's IR list has them: [{slot, name}] of the used rows (a row's slot at +0x100, used when
    // +0x118 holds its data: nam_macos.js rowSlot / occupied). Read-only. [] until HX Edit has filled the list.
    const found = [];
    if (irList.isNull()) return found;
    try {
      if (!irList.readPointer().equals(LIST_VTABLE)) { once('ir-list-class'); return found; }
      const count = Math.min(listCount(irList), 128);
      for (let i = 0; i < count; i++) {
        const row = listItem(irList, i);
        if (row.isNull() || row.add(0x118).readPointer().isNull()) continue;
        const slot = row.add(0x100).readS32() + 1;
        if (slot < 1 || slot > 128) continue;
        let name = '';
        try { name = row.readUtf8String() || ''; } catch (_) { name = ''; }
        found.push({slot, name: name.slice(0, 64) || 'IR ' + slot});
      }
    } catch (error) { once('ir-list-failed', {error: String(error.message)}); }
    if (found.length !== irCountSeen) { irCountSeen = found.length; trace('ir-list', {count: found.length}); }
    return found;
  }
  function assignOf(block) {
    // What moves a block's controls and how its snapshots differ (focus_view.js focusAssign), from the preset's tree.
    const keys = parameters[block.model] || [];
    const tree = (group, key) => read(-1, group, key);
    const at_ = `dsp${block.dsp}.${block.id}`, kept = value => value !== undefined && value !== null;
    const controls = {};
    for (const key of keys) {
      const found = {};
      for (const [name, field] of [['controller', '@controller'], ['min', '@min'], ['max', '@max'], ['cc', '@cc'], ['snapshotOff', '@snapshot_disable']]) {
        const value = tree('controller', `${at_}.${key}.${field}`);
        if (kept(value)) found[name] = value;
      }
      if (Object.keys(found).length) controls[key] = found;
    }
    const footswitch = {};
    for (const [name, field] of [['index', '@fs_index'], ['label', '@fs_customlabel'], ['color', '@fs_customcolor'], ['ledColor', '@fs_ledcolor'],
                                 ['momentary', '@fs_momentary'], ['enabled', '@fs_enabled'], ['cc', '@cc']]) {
      const value = tree('footswitch', `${at_}.${field}`);
      if (kept(value)) footswitch[name] = value;
    }
    const snapshots = [];
    for (let s_ = 0; s_ < 8; s_++) {
      const values = {};
      for (const key of keys) { const value = tree('snapshot' + s_, `controllers.${at_}.${key}.@value`); if (kept(value)) values[key] = value; }
      const on = tree('snapshot' + s_, `blocks.${at_}`);
      snapshots.push({...(kept(on) ? {on} : {}), values});
    }
    return {dsp: block.dsp, id: block.id, controls, footswitch, snapshots};
  }

  // Every assignment of the preset, as HX Edit's own Controller Assign list shows them: each block's on/off footswitch
  // and each control a controller moves (an expression pedal, a footswitch, MIDI, snapshots). Read about once a second.
  let allAssignAt = 0, allAssignKey = '', allAssignLast = [], presetChangedAt = 0, presetSeen = '';
  function assignAll(blocks) {
    const key = blocks.map(b => b.dsp + b.id + b.model).join(',');
    if (key === allAssignKey && Date.now() - allAssignAt < 3000) return allAssignLast;
    if (key !== allAssignKey && Date.now() - presetChangedAt < 2500) return allAssignLast;   // (a preset is still coming in)
    const rows = [];
    for (const block of blocks) {
      if (!/^block\d{1,2}$|^input|^output|^split$|^join$/.test(block.id)) continue;
      const at_ = `dsp${block.dsp}.${block.id}`;
      const fs = read(-1, 'footswitch', `${at_}.@fs_index`);
      if (Number.isInteger(fs) && fs > 0) { const label = read(-1, 'footswitch', `${at_}.@fs_customlabel`), color = read(-1, 'footswitch', `${at_}.@fs_customcolor`); rows.push({dsp: block.dsp, id: block.id, model: block.model, key: '@enabled', fs, label: typeof label === 'string' ? label : '', color: Number.isInteger(color) ? color : 0}); }
      for (const k of parameters[block.model] || []) {
        const c = read(-1, 'controller', `${at_}.${k}.@controller`);
        if (Number.isInteger(c) && c > 0) {
          const row = {dsp: block.dsp, id: block.id, model: block.model, key: k, controller: c};
          // (a control a footswitch moves: that switch's label is the block's own footswitch label, as HX Edit's Customize)
          if (c >= 6 && c <= 16) {
            // (that switch's label: HX Edit keeps it with the control, in the controller tree: "@fs_label", the
            // control's name until it is customized; a custom one is "@fs_customlabel" once there is one)
            const custom = read(-1, 'controller', `${at_}.${k}.@fs_customlabel`), shown = read(-1, 'controller', `${at_}.${k}.@fs_label`);
            row.label = typeof custom === 'string' && custom ? custom : typeof shown === 'string' ? shown : '';
            row.labelAt = {where: 'controller', key: k};
            for (const field of ['@fs_customcolor', '@fs_ledcolor']) { const v = read(-1, 'controller', `${at_}.${k}.${field}`); if (Number.isInteger(v)) { row.color = v; row.colorAt = field; break; } }
            once('fs-control-color', {key: k, colorAt: row.colorAt || null, color: row.color});
          }
          rows.push(row);
        }
      }
    }
    allAssignAt = Date.now(); allAssignKey = key; allAssignLast = rows;
    return rows;
  }

  const cabSeen = new Set();
  const ENDS = ['inputA', 'inputB', 'split', 'join', 'outputA', 'outputB'];
  const PLACES = [...ENDS, ...Array.from({length: 16}, (_, i) => 'block' + i)];
  let reported = {};
  const once = (key, extra) => { if (!reported[key]) { reported[key] = true; trace(key, extra); } };

  function snapshot() {
    const blocks = [];
    for (const dsp of [0, 1]) {
      for (const id of PLACES) {
        const model = read(dsp, id, '@model');
        if (typeof model !== 'string' || !model) continue;
        const position = read(dsp, id, '@position'), path = read(dsp, id, '@path');
        const block = {dsp, id, model, position: Number.isInteger(position) ? position : null, path: path === 1 ? 1 : 0,
                       enabled: read(dsp, id, '@enabled') !== false};
        if (/^block/.test(id) && read(dsp, id, '@stereo') === true) block.stereo = true;
        // (an Amp+Cab block: its cab is a group of its own, named by the amp's "@cab")
        if (/^block/.test(id) && /^HD2_(Amp|Preamp)/.test(model) && !cabSeen.has(dsp + id + model)) { cabSeen.add(dsp + id + model); trace('cab-link', {dsp, id, model, type: read(dsp, id, '@type'), cab: read(dsp, id, '@cab')}); }
        if (/^block/.test(id) && /^HD2_Amp/.test(model)) { const cab = read(dsp, id, '@cab'); if (typeof cab === 'string' && /^cab\d{1,2}$/.test(cab)) { const cm = read(dsp, cab, '@model'); if (typeof cm === 'string' && cm) block.cab = {id: cab, model: cm}; } }
        if (id.startsWith('input')) { const r = read(dsp, id, '@input'); if (Number.isInteger(r)) block.input = r; }
        if (id.startsWith('output')) { const r = read(dsp, id, '@output'); if (Number.isInteger(r)) block.output = r; }
        if (id === 'split' || id === 'join') {
          const own = {};
          for (const key of parameters[model] || []) {
            const v = read(dsp, id, key);
            if (typeof v === 'number' || typeof v === 'boolean') own[key] = v;
          }
          block.values = own;
        }
        if (namEngines.includes(model) || /^HD2_ImpulseResponse\d{3,4}[A-Za-z]*$/.test(model)) {
          const s = read(dsp, id, 'Index');
          block.slot = Number.isInteger(s) ? s : null;
        }
        blocks.push(block);
      }
    }
    const cursorDsp = read(-1, 'global', '@cursor_dsp'), cursorGroup = read(-1, 'global', '@cursor_group');
    let selected = null, values = {};
    const chosen = blocks.find(b => b.dsp === cursorDsp && b.id === cursorGroup);
    if (chosen) {
      selected = {dsp: chosen.dsp, id: chosen.id};
      if (chosen.cab) { const own = {}; for (const key of parameters[chosen.cab.model] || []) { const v = read(chosen.dsp, chosen.cab.id, key); if (typeof v === 'number' || typeof v === 'boolean') own[key] = v; } chosen.cab.values = own; }
      for (const key of parameters[chosen.model] || []) {
        const v = read(chosen.dsp, chosen.id, key);
        if (typeof v === 'number' || typeof v === 'boolean') values[key] = v;
      }
    }
    const snapshots = [];
    for (let i = 0; i < 8; i++) {
      const name = read(-1, 'snapshot' + i, '@name');
      if (typeof name !== 'string') break;
      snapshots.push(name);
    }
    let current = read(-1, 'global', '@current_snapshot');
    const mode = tempoMode();
    const tempo = mode === 2 ? deviceSetting('@tempo') : read(-1, 'global', '@tempo');
    const topology = [0, 1].map(d => { const w = read(-1, 'global', '@topology' + d); return typeof w === 'string' ? w : null; });
    // The preset's name and number: tried several ways; the trace says which answered (first run only).
    const candidates = {metaName: meta('name'), metaTitle: meta('title'), globalName: read(-1, 'global', '@name'),
                        globalPreset: read(-1, 'global', '@preset')};
    once('preset-name-candidates', {candidates});
    const name = [candidates.metaName, candidates.globalName, candidates.metaTitle].find(v => typeof v === 'string' && v.trim());
    const loaded = loadedPreset();
    once('preset-index', {loaded});
    const preset = {setlist: loaded ? loaded.setlist : 0, number: loaded ? loaded.number : (Number.isInteger(candidates.globalPreset) ? candidates.globalPreset : 0),
                    name: name ? name.trim() : 'Preset (from HX Edit)'};
    let modified = null;
    try { modified = !!isModifiedCall(editor); } catch (_) { modified = null; }
    let assign = null;
    if (chosen && /^block\d{1,2}$|^input|^output|^split$|^join$/.test(chosen.id)) {
      try { assign = assignOf(chosen); } catch (error) { once('assign-failed', {error: String(error.message)}); }
    }
    return {
      blocks, selected, values, assign, assignAll: (() => { try { return assignAll(blocks); } catch (error) { once('assign-all-failed', {error: String(error.message)}); return null; } })(),
      preset, presets: loaded ? presetNames(preset) : null, modified, presetKnown: !!loaded, irs: readIrs(), setlists: setlists(), looking: lookingState(),
      tempoMode: mode, favorites: favorites(), clipboard: blockClipboard, copyJob: copyJob ? {stage: copyJob.stage, to: copyJob.to} : null, presetRenameReady: !!worker && !!loaded,
      gridEdit: gridJob ? {snapshot: gridJob.to, stage: gridJob.stage} : null,
      snapshots, snapshot: gridJob ? gridJob.from : (Number.isInteger(current) ? current : null),
      tempo: typeof tempo === 'number' && Number.isFinite(tempo) ? tempo : null,
      topology, ...undoState(),
    };
  }

  // HX Edit's Edit menu asks getCurrentUndoRedoOperation(false / true): a record there means Undo / Redo can run.
  // undoAt: the record Undo would take back (its address), which changes with every step; the page only compares it.
  function undoState() {
    try {
      const undoOp = undoOperation(editor, 0), redoOp = undoOperation(editor, 1);
      return {undo: !undoOp.isNull(), redo: !redoOp.isNull(), undoAt: undoOp.isNull() ? 0 : undoOp.and(0x7fffffff).toInt32()};
    } catch (_) { return {undo: null, redo: null, undoAt: null}; }
  }

  // ---- Writes (editing step 1) ----------------------------------------------------------------------------
  const FLAGS = {single: 0x80000000, begin: 0x80000001, move: 0x80000003, end: 0x80000002, refresh: 0x40000000};
  const FIXED = new Set(['@model', '@position', '@path', '@type', '@stereo', 'Index']);
  const placePattern = /^(?:block\d{1,2}|cab\d{1,2}|input[AB]|output[AB]|split|join)$/, keyPattern = /^@?[A-Za-z0-9_ ]{1,48}$/;
  let known = [], drag = null, writeReports = 6;
  const writes = [];
  const DRAG_IDLE_MS = 4000;
  function readTyped(dsp, group, key) {
    const g = stringVariant(group), k = stringVariant(key), out = emptyVariant();
    try {
      const result = getParam(editor, dsp, g.variant, k.variant, out);
      return result < 0 ? null : {type: out.readU32(), value: decode(out)};
    } finally {
      try { destroyVariant(out); } catch (_) { /* nothing to free */ }
      g.release(); k.release();
    }
  }
  function setValue(dsp, id, key, value, phase) {
    // (an IR block's IR, its "Index", is one of its own controls, as on Windows; a NAM block's slot never is)
    const irIndex = key === 'Index' && IR_MODEL.test(String(read(dsp, id, '@model')));
    if (![0, 1].includes(dsp) || !placePattern.test(id) || !keyPattern.test(key) || (FIXED.has(key) && !irIndex) || !(phase in FLAGS)) {
      throw new Error('unsupported value write');
    }
    const now = readTyped(dsp, id, key);
    if (!now) throw new Error('value not there');
    const fits = now.type === 11 ? typeof value === 'boolean' : [4, 5, 8].includes(now.type) && Number.isFinite(value);
    if (!fits) throw new Error('value does not fit the stored type ' + now.type);
    const g = stringVariant(id), k = stringVariant(key), v = emptyVariant();
    try {
      v.writeU32(now.type);
      if (now.type === 8) v.add(8).writeFloat(value);
      else if (now.type === 11) v.add(8).writeU8(value ? 1 : 0);
      else if (now.type === 4) v.add(8).writeS32(Math.round(value));
      else v.add(8).writeU32(Math.max(0, Math.round(value)));
      const result = setParam(editor, dsp, g.variant, k.variant, v, FLAGS[phase]);
      if (result < 0) throw new Error('HX Edit refused the write (' + result + ')');
    } finally {
      g.release(); k.release();          // (v holds a plain number: nothing to free)
    }
  }
  function finish(dsp, id, key, value) {
    // The value once more for HX Edit's own view, only when HX Edit itself has that block selected (focus_view.js finish).
    if (read(-1, 'global', '@cursor_dsp') !== dsp || read(-1, 'global', '@cursor_group') !== id) return;
    try { setValue(dsp, id, key, value, 'refresh'); } catch (error) { trace('refresh-failed', {error: String(error.message)}); }
  }
  function endDrag(why) {
    if (!drag) return;
    const open = drag; drag = null;
    try { setValue(open.dsp, open.id, open.key, open.value, 'end'); finish(open.dsp, open.id, open.key, open.value); }
    catch (error) { trace('drag-end-failed', {why, error: String(error.message)}); }
  }
  function write(command) {
    const block = known.find(item => item.dsp === command.dsp && item.id === command.id) ||
      known.filter(item => item.cab && item.dsp === command.dsp && item.cab.id === command.id).map(item => ({dsp: item.dsp, id: item.cab.id, model: item.cab.model}))[0];
    const allowed = block && (command.key === '@enabled' || (parameters[block.model] || []).includes(command.key));
    if (!allowed) { trace('write-skipped', {key: String(command.key).slice(0, 32)}); return; }
    const same = drag && drag.dsp === command.dsp && drag.id === command.id && drag.key === command.key;
    if (drag && !same) endDrag('another value');
    let phase = command.phase;
    if (phase === 'move' && !drag) phase = 'begin';
    if (phase === 'end' && !drag) phase = 'single';
    if (phase === 'begin' && same) phase = 'move';
    setValue(command.dsp, command.id, command.key, command.value, phase);
    if (phase === 'begin' || phase === 'move') drag = {dsp: command.dsp, id: command.id, key: command.key, value: command.value, at: Date.now()};
    else { drag = null; finish(command.dsp, command.id, command.key, command.value); }
    if (writeReports > 0) { writeReports--; trace('write', {key: command.key, phase}); }
  }
  function queueWrite(command) {
    const same = item => item.dsp === command.dsp && item.id === command.id && item.key === command.key;
    const lastItem = writes[writes.length - 1];
    if (command.phase === 'move' && lastItem && lastItem.action === 'set' && lastItem.phase === 'move' && same(lastItem)) writes[writes.length - 1] = command;
    else if (writes.length < 32) writes.push(command);
  }
  function writeGlobal(key, makeValue, flags) {
    // A value of the preset's "global" group (dsp -1): the snapshot on, or HX Edit's cursor. The kind it has is kept.
    const now = readTyped(-1, 'global', key);
    if (!now) throw new Error(key + ' not there');
    const g = stringVariant('global'), k = stringVariant(key);
    const made = makeValue(now.type);
    try {
      const result = setParam(editor, -1, g.variant, k.variant, made.variant, flags);
      if (result < 0) throw new Error('HX Edit refused ' + key + ' (' + result + ')');
    } finally {
      if (made.release) made.release();
      g.release(); k.release();
    }
  }
  function numberVariant(type, number) {
    const v = emptyVariant();
    v.writeU32(type); v.add(8).writeU32(number >>> 0);
    return {variant: v};
  }
  function select(dsp, id) {
    // As HX Edit's own chain drop selects (target_binding selectNode): "@cursor_dsp" then "@cursor_group", flags 0
    // (no undo step). Nothing of the preset changes.
    const block = known.find(item => item.dsp === dsp && item.id === id);
    if (!block) throw new Error('no such block');
    writeGlobal('@cursor_dsp', type => { if (![4, 5].includes(type)) throw new Error('unexpected cursor value'); return numberVariant(type, dsp); }, 0);
    writeGlobal('@cursor_group', () => stringVariant(id), 0);
  }
  function recall(index) {
    // As HX Edit's own snapshot control (target_binding recallSnapshot): "@current_snapshot", single-change flags.
    writeGlobal('@current_snapshot', type => {
      if (![1, 4, 5, 6, 7].includes(type)) throw new Error('unexpected snapshot value');
      return numberVariant(type, index);
    }, FLAGS.single);
  }
  // A block's model, as HX Edit's own block picker changes it (target_binding setModel): "@model" written with the
  // single-change flag, one undo step; HX Edit fills the new model's defaults itself. Only a block of the chain.
  // HX Edit answers -8611 when the DSP has no room for it (focus_view.js focusRefusal): said to the player.
  const SPLIT_MODELS = ['HD2_AppDSPFlowSplitY', 'HD2_AppDSPFlowSplitAB', 'HD2_AppDSPFlowSplitXOver', 'HD2_AppDSPFlowSplitDyn'];
  // Mono or stereo: HX Edit's own picker (HXModelSelectViewController::handleUIModelChange 0x6c3f7c) writes "@model"
  // with 0x300 beside its write flag when the model was picked from a Stereo folder (subcategory 5), 0 from Mono.
  const STEREO_FLAG = 0x300;
  // Amp+Cab: the same handleUIModelChange writes "@model" with 0x100 when the amp was picked from HX Edit's Amp+Cab
  // category (id 10, made by HXModelCatalog::init): HX Edit adds the amp's own cab (its "cablink") beside it.
  const AMPCAB_FLAG = 0x100;
  function setModel(dsp, id, symbol, flags = FLAGS.single, stereo = undefined, ampcab = false) {
    const split = id === 'split' && SPLIT_MODELS.includes(symbol);
    const cabOf = /^cab\d{1,2}$/.test(id) && /^HD2_Cab/.test(symbol);          // (the cab of an Amp+Cab block)
    if (![0, 1].includes(dsp) || !(split || cabOf || /^block\d{1,2}$/.test(id)) || !/^[A-Za-z0-9_]{3,64}$/.test(symbol)) {
      throw new Error('unsupported block or model');
    }
    // (the block as HX Edit has it now: a second ask before a reading showed the first would be a second undo step)
    const now = read(dsp, id, '@model');
    if (typeof now !== 'string' || !now) throw new Error('no block there');
    const wasStereo = read(dsp, id, '@stereo') === true;
    const hasCab = typeof read(dsp, id, '@cab') === 'string';
    if (now === symbol && (stereo === undefined || stereo === wasStereo) && (!ampcab || hasCab)) { trace('model-same', {to: symbol}); return; }
    const g = stringVariant(id), k = stringVariant('@model'), v = stringVariant(symbol);
    try {
      const result = setParam(editor, dsp, g.variant, k.variant, v.variant, (stereo ? (flags | STEREO_FLAG) : flags) | (ampcab ? AMPCAB_FLAG : 0));
      if (result === -8611) {
        send({type: 'workbenchNotice', text: `HX Edit refused it: not enough room on DSP ${dsp + 1} for that model. ` +
                                             `Remove or change a block on Path ${dsp + 1} first.`});
        trace('model-no-room', {to: symbol});
        return;
      }
      if (result < 0) throw new Error('HX Edit refused the model change (' + result + ')');
    } finally {
      v.release(); k.release(); g.release();
    }
    trace('model', {from: now, to: symbol});
  }
  // Blocks added, moved or removed as HX Edit itself does it (target_binding addModel / moveBlock / removeBlock): the
  // edit buffer's own entries, flags 0x80000000 (one undo step each). A place is Variant{5, (lane << 16) | place}.
  // Only blocks of the chain; never an input, an output, the split or the join.
  function heapStringVariant(text) {
    // A string HX Edit may replace or free itself (add's first argument is L6Variant&): its L6String is made with
    // HX Edit's own allocator, and the variant is ended with ~L6Variant, as HX Edit's own would be.
    const object = operatorNew(16);
    object.writePointer(STRING_VTABLE);
    object.add(8).writePointer(NULL);
    assignString(object, Memory.allocUtf8String(text));
    const variant = Memory.alloc(16);
    variant.writeByteArray(new Uint8Array(16));
    variant.writeU32(10);
    variant.add(8).writePointer(object);
    return {variant, release: () => destroyVariant(variant)};
  }
  function cellVariant(lane, place) {
    const v = emptyVariant();
    v.writeU32(5); v.add(8).writeU32(((lane << 16) | place) >>> 0);
    return v;
  }
  const chainBlock = /^block\d{1,2}$/;
  const roomWords = dsp => `HX Edit refused it: not enough room on DSP ${dsp + 1} for that block. Remove or change a block on Path ${dsp + 1} first.`;
  function occupied(dsp, lane, place) {
    return known.some(b => b.dsp === dsp && chainBlock.test(b.id) && b.position === place && b.path === lane);
  }
  function addBlock(dsp, lane, place, symbol, stereo = false, ampcab = false) {
    if (![0, 1].includes(dsp) || ![0, 1].includes(lane) || !Number.isInteger(place) || place < 0 || place > 7 ||
        !/^[A-Za-z0-9_]{3,64}$/.test(symbol)) throw new Error('unsupported place or model');
    if (occupied(dsp, lane, place)) throw new Error('that place is not empty');
    const value = heapStringVariant(symbol), cell = cellVariant(lane, place);
    const both = stereo || ampcab;
    const before = both ? blockCells(dsp).map(b => b.name) : [];
    let result = -1, made = null;
    if (both) beginOp(editor, FLAGS.single);
    try {
      result = addEntry(editor, dsp, value.variant, cell, stereo ? (0 | STEREO_FLAG) : ampcab ? 0 : FLAGS.single);
      // (Amp+Cab: the amp written again as an Amp+Cab pick, in the same undo step: HX Edit adds its cab)
      if (ampcab && result >= 0) {
        const mine = blockCells(dsp).find(b => !before.includes(b.name) && b.path === lane && b.position === place) || null;
        if (mine && typeof read(dsp, mine.name, '@cab') !== 'string') {
          const g = stringVariant(mine.name), k = stringVariant('@model'), v = stringVariant(symbol);
          try { trace('ampcab-set', {result: setParam(editor, dsp, g.variant, k.variant, v.variant, AMPCAB_FLAG), cab: read(dsp, mine.name, '@cab')}); }
          finally { v.release(); k.release(); g.release(); }
        }
      }
      // (stereo: if the add itself left it mono, the model is written again as a stereo pick, in the same undo step)
      if (stereo && result >= 0) {
        made = blockCells(dsp).find(b => !before.includes(b.name) && b.path === lane && b.position === place) || null;
        if (made && read(dsp, made.name, '@stereo') !== true) {
          const g = stringVariant(made.name), k = stringVariant('@model'), v = stringVariant(symbol);
          try { setParam(editor, dsp, g.variant, k.variant, v.variant, STEREO_FLAG); }
          finally { v.release(); k.release(); g.release(); }
        }
      }
    } finally {
      if (both) endOp(editor, result);
      value.release();
    }
    if (result === -8611) { send({type: 'workbenchNotice', text: roomWords(dsp)}); return; }
    if (result < 0) throw new Error('HX Edit refused to add the block (' + result + ')');
    if (stereo && made && read(dsp, made.name, '@stereo') !== true) send({type: 'workbenchNotice', text: 'HX Edit added it in mono: this model has no stereo version here.'});
    trace('added', {dsp, lane, place, model: symbol, stereo: !!stereo});
  }
  function removeBlock(dsp, id) {
    if (![0, 1].includes(dsp) || !chainBlock.test(id)) throw new Error('unsupported block');
    if (typeof read(dsp, id, '@model') !== 'string') throw new Error('no block there');
    const name = stringVariant(id);
    try {
      const result = removeEntry(editor, dsp, name.variant, FLAGS.single);
      if (result < 0) throw new Error('HX Edit refused to remove the block (' + result + ')');
    } finally {
      name.release();
    }
    trace('removed', {dsp, id});
  }
  function moveBlock(dsp, id, lane, place) {
    if (![0, 1].includes(dsp) || !chainBlock.test(id) || ![0, 1].includes(lane) || !Number.isInteger(place) || place < 0 || place > 7) {
      throw new Error('unsupported block or place');
    }
    if (occupied(dsp, lane, place)) throw new Error('that place is not empty');
    const name = stringVariant(id), cell = cellVariant(lane, place);
    try {
      const result = moveEntry(editor, dsp, name.variant, cell, FLAGS.single);
      if (result < 0) throw new Error('HX Edit refused to move the block (' + result + ')');
    } finally {
      name.release();
    }
    trace('moved', {dsp, id, lane, place});
  }
  // ---- Batch 4: presets, other-path moves, split and mixer, controllers, snapshot values, save and rename ----
  function needWorker() { if (!worker) throw new Error('HX Edit\'s librarian is not ready yet'); }
  let lastLoad = null;
  function loadPreset(setlist, number) {
    needWorker();
    // (a double-click asks twice: the same load again within 1.5 s is the same request)
    if (lastLoad && lastLoad.setlist === setlist && lastLoad.number === number && Date.now() - lastLoad.at < 1500) return;
    lastLoad = {setlist, number, at: Date.now()};
    const result = workerLoad(worker, setlist, number);
    if (result < 0) throw new Error('HX Edit did not load that preset (' + result + ')');
    trace('preset-load', {setlist, number});
  }
  function savePreset(name) {
    // HX Edit's own Save to the loaded preset's place (its Save dialog: the name, then saveEditBufferToDevice).
    needWorker();
    if (saving && Date.now() - saving.since < 15000) {
      if (typeof name === 'string') { pendingRename = name; trace('rename-after-save', {}); }
      else send({type: 'workbenchNotice', text: 'Still saving to the Floor. One moment.'});
      return;
    }
    const loaded = loadedPreset();
    if (!loaded) throw new Error('the loaded preset\'s place is not known');
    if (typeof name === 'string') {
      const tag = stringVariant('name'), value = stringVariant(name);
      try {
        const r = setMeta(editor, tag.variant, value.variant);
        if (r < 0) throw new Error('HX Edit refused the name (' + r + ')');
      } finally { tag.release(); value.release(); }
    }
    saving = {since: Date.now()};
    const result = workerSave(worker, loaded.setlist, loaded.number);
    if (result < 0) { saving = null; throw new Error('HX Edit did not save (' + result + ')'); }
    send({type: 'workbenchNotice', text: `Saving to the Floor (setlist ${loaded.setlist + 1}, preset ${String(loaded.number).padStart(3, '0')})\u2026`});
    trace('saved', {setlist: loaded.setlist, number: loaded.number, renamed: typeof name === 'string'});
  }
  function renameSnapshot(index, name) {
    if (!Number.isInteger(index) || index < 0 || index > 7 || typeof name !== 'string' || !/^[\x20-\x7e]{1,10}$/.test(name)) {
      throw new Error('unsupported snapshot name');
    }
    const group = 'snapshot' + index;
    if (read(-1, group, '@name') === name) return;
    for (const flags of [FLAGS.single, FLAGS.refresh]) {
      const g = stringVariant(group), k = stringVariant('@name'), v = stringVariant(name);
      try {
        const r = setParam(editor, -1, g.variant, k.variant, v.variant, flags);
        if (r < 0) throw new Error('HX Edit refused the snapshot\'s name (' + r + ')');
      } finally { g.release(); k.release(); v.release(); }
    }
  }
  function writeTree(group, key, value, kind) {
    // The Bypass and controllers tab (target_binding writeTree): dsp -1, "controller" or "footswitch", flags 0.
    if (!['controller', 'footswitch'].includes(group) || !/^[A-Za-z0-9_ .@+-]{1,120}$/.test(key) || !['enum', 'float', 'bool', 'text'].includes(kind)) {
      throw new Error('unsupported tree value');
    }
    let type = {enum: 1, float: 8, bool: 11, text: 10}[kind];
    if (kind !== 'enum') { const now = readTyped(-1, group, key); if (now && [4, 5, 8, 10, 11].includes(now.type)) type = now.type; }
    const g = stringVariant(group), k = stringVariant(key);
    let v;
    if (type === 10) {
      if (typeof value !== 'string' || value.length > 32) throw new Error('unsupported text');
      v = stringVariant(value);
    } else {
      const raw = emptyVariant(); raw.writeU32(type);
      if (type === 8) { if (!Number.isFinite(value)) throw new Error('unsupported number'); raw.add(8).writeFloat(value); }
      else if (type === 11) raw.add(8).writeU8(value ? 1 : 0);
      else { if (!Number.isInteger(value)) throw new Error('unsupported whole number'); raw.add(8).writeS32(value); }
      v = {variant: raw};
    }
    try {
      const r = setParam(editor, -1, g.variant, k.variant, v.variant, 0);
      if (r < 0) throw new Error('HX Edit refused to change ' + key + ' (' + r + ')');
    } finally { g.release(); k.release(); if (v.release) v.release(); }
  }
  function assign(command) {
    const at_ = `dsp${command.dsp}.${command.id}`, fields = {
      fsIndex: ['footswitch', `${at_}.@fs_index`, 'enum'], fsColor: ['footswitch', `${at_}.@fs_customcolor`, 'enum'],
      fsLabel: ['footswitch', `${at_}.@fs_customlabel`, 'text'], fsMomentary: ['footswitch', `${at_}.@fs_momentary`, 'bool'],
      fsCc: ['footswitch', `${at_}.@cc`, 'enum'], cc: ['controller', `${at_}.${command.key}.@cc`, 'enum'],
      controller: ['controller', `${at_}.${command.key}.@controller`, 'enum'], min: ['controller', `${at_}.${command.key}.@min`, 'float'],
      max: ['controller', `${at_}.${command.key}.@max`, 'float']};
    if (command.field === 'fsLabel' && command.where === 'controller' && command.key) {
      // (a footswitch moving a control: its label as HX Edit's Customize writes it, the custom one, else the shown one)
      try { writeTree('controller', `${at_}.${command.key}.@fs_customlabel`, command.value, 'text'); }
      catch (error) { trace('fs-customlabel-refused', {key: command.key, error: String(error.message)}); writeTree('controller', `${at_}.${command.key}.@fs_label`, command.value, 'text'); }
      return;
    }
    if (command.field === 'fsColor' && command.where === 'controller' && command.key) {
      // (a footswitch moving a control: its Switch LED, as HX Edit's controller page sets it)
      try { writeTree('controller', `${at_}.${command.key}.@fs_customcolor`, command.value, 'enum'); }
      catch (error) { trace('fs-customcolor-refused', {key: command.key, error: String(error.message)}); writeTree('controller', `${at_}.${command.key}.@fs_ledcolor`, command.value, 'enum'); }
      return;
    }
    if (command.field === 'fsLabel' && command.where === 'footswitch') {
      fields.fsLabel = ['footswitch', command.key ? `${at_}.${command.key}.@fs_customlabel` : `${at_}.@fs_customlabel`, 'text'];
    }
    const field = fields[command.field];
    if (!field) throw new Error('unsupported field');
    writeTree(field[0], field[1], command.value, field[2]);
  }
  function setEndpoint(command) {
    // An input's source or an output's destination: its own value, single-change flags (one undo step).
    if (!['@input', '@output'].includes(command.key) || !/^(input|output)[AB]$/.test(command.id)) throw new Error('unsupported endpoint');
    setValue(command.dsp, command.id, command.key, command.value, 'single');
    finish(command.dsp, command.id, command.key, command.value);
  }
  function moveSplit(dsp, which, gap) {
    if (!['split', 'join'].includes(which) || !Number.isInteger(gap) || gap < 0 || gap > 8) throw new Error('unsupported split, mixer or gap');
    const name = stringVariant(which), cell = cellVariant(0, gap);
    cell.add(8).writeU32(gap >>> 0);
    try {
      const r = moveEntry(editor, dsp, name.variant, cell, FLAGS.single);
      if (r < 0) throw new Error('HX Edit refused to move the ' + (which === 'join' ? 'mixer' : 'split') + ' (' + r + ')');
    } finally { name.release(); }
  }
  function route(command) {
    // Lane B's own input or output instead of the split or the mixer (HX Edit's Create Input / Create Output: a
    // removal of the node), or the node back (Restore Split / Restore Merge: an add at place 0 or 8 of lane A).
    if (!['split', 'join'].includes(command.id)) throw new Error('unsupported routing item');
    if (command.back) {
      const name = heapStringVariant(command.id), cell = emptyVariant();
      cell.writeU32(5); cell.add(8).writeU32(command.id === 'split' ? 0 : 8);
      try {
        const r = addEntry(editor, command.dsp, name.variant, cell, FLAGS.single);
        if (r < 0) throw new Error('HX Edit refused to put it back (' + r + ')');
      } finally { name.release(); }
    } else {
      const name = stringVariant(command.id);
      try {
        const r = removeEntry(editor, command.dsp, name.variant, FLAGS.single);
        if (r < 0) throw new Error('HX Edit refused to change lane B\'s routing (' + r + ')');
      } finally { name.release(); }
    }
  }
  function blockCells(dsp) {
    const found = [];
    for (let k = 0; k < 32; k++) {
      const name = 'block' + k;
      if (typeof read(dsp, name, '@model') !== 'string') continue;
      const lane = read(dsp, name, '@path'), place = read(dsp, name, '@position');
      if (Number.isInteger(lane) && Number.isInteger(place)) found.push({name, path: lane, position: place});
    }
    return found;
  }
  function moveAcross(fromDsp, id, toDsp, lane, place) {
    // As HX Edit's own drag between the paths (target_binding moveAcross): copied to the drag's store (2), pasted on
    // the other path with 0x100 (which takes it from its own path), any leftover removed; paste and removal as ONE
    // undo step (begin/endCompoundOperation). Nothing changes when the paste is refused.
    if (![0, 1].includes(fromDsp) || ![0, 1].includes(toDsp) || fromDsp === toDsp || !chainBlock.test(id) ||
        ![0, 1].includes(lane) || !Number.isInteger(place) || place < 0 || place > 7) throw new Error('unsupported block or place');
    const name = stringVariant(id), cell = cellVariant(lane, place);
    try {
      let r = copyEntry(editor, 2, fromDsp, name.variant);
      if (r < 0) throw new Error('copying the block was refused (' + r + ')');
      let via = null;
      r = canPasteEntry(editor, 2, toDsp, cell, 0);
      if (r < 0 && lane === 1) {
        const taken = blockCells(toDsp).map(b => b.path + ':' + b.position);
        for (const p of [place, 0, 1, 2, 3, 4, 5, 6, 7]) {
          if (taken.includes('0:' + p)) continue;
          cell.add(8).writeU32(p >>> 0);
          if (canPasteEntry(editor, 2, toDsp, cell, 0) >= 0) { via = p; r = 0; break; }
        }
      }
      if (r === -8611) { send({type: 'workbenchNotice', text: roomWords(toDsp)}); return; }
      if (r < 0) throw new Error('the other path refused the block (' + r + ')');
      const model = read(fromDsp, id, '@model'), before = via === null ? [] : blockCells(toDsp).map(b => b.name);
      beginOp(editor, FLAGS.single);
      try {
        r = pasteEntry(editor, 2, toDsp, cell, 0x100);
        const left = r >= 0 ? read(fromDsp, id, '@model') : null;
        if (left && model && left === model) r = removeEntry(editor, fromDsp, name.variant, 0);
      } finally {
        endOp(editor, r);
      }
      if (r === -8611) { send({type: 'workbenchNotice', text: roomWords(toDsp)}); return; }
      if (r < 0) throw new Error('HX Edit refused the move (' + r + ')');
      if (via !== null) {
        // Pasted on lane A for lane B: moved down there (as a drag within that path), once HX Edit shows it.
        const made = blockCells(toDsp).find(b => !before.includes(b.name) && b.path === 0 && b.position === via);
        if (made) downFollow = {dsp: toDsp, id: made.name, lane, place, at: Date.now()};
      }
    } finally { name.release(); }
  }
  const IR_MODEL = /^HD2_ImpulseResponse\d{3,4}[A-Za-z]*$/;
  function setIndex(dsp, id, slot, flags) {
    // An IR block's IR (its "Index", as HX Edit's IR picker writes it). Only an IR block; the kind HX Edit keeps.
    const model = read(dsp, id, '@model');
    if (typeof model !== 'string' || !(IR_MODEL.test(model) || namEngines.includes(model))) throw new Error('not an IR or NAM block');
    if (!Number.isInteger(slot) || slot < 1 || slot > 128) throw new Error('unsupported IR slot');
    const now = readTyped(dsp, id, 'Index');
    if (!now || ![4, 5, 8].includes(now.type)) throw new Error('unexpected IR value');
    const g = stringVariant(id), k = stringVariant('Index'), v = emptyVariant();
    try {
      v.writeU32(now.type);
      if (now.type === 8) v.add(8).writeFloat(slot); else v.add(8).writeU32(slot);
      const r = setParam(editor, dsp, g.variant, k.variant, v, flags);
      if (r < 0) throw new Error('HX Edit refused the IR (' + r + ')');
    } finally { g.release(); k.release(); }
  }
  function refreshIndex(dsp, id, slot) {
    if (read(-1, 'global', '@cursor_dsp') !== dsp || read(-1, 'global', '@cursor_group') !== id) return;
    try { setIndex(dsp, id, slot, FLAGS.refresh); } catch (error) { trace('refresh-failed', {error: String(error.message)}); }
  }
  function addIrBlock(dsp, lane, place, symbol, slot) {
    // An IR block with its IR as ONE undo step (target_binding addCapture): the add and its Index inside one compound
    // operation, as HX Edit's own drop does. Left on another IR between the two, an Undo would leave it half done.
    if (!IR_MODEL.test(symbol) && !namEngines.includes(symbol)) throw new Error('not an IR or NAM block');
    if (occupied(dsp, lane, place)) throw new Error('that place is not empty');
    const before = blockCells(dsp).map(b => b.name);
    const value = heapStringVariant(symbol), cell = cellVariant(lane, place);
    let r = -1, made = null;
    beginOp(editor, FLAGS.single);
    try {
      r = addEntry(editor, dsp, value.variant, cell, 0);
      if (r >= 0) {
        made = blockCells(dsp).find(b => !before.includes(b.name) && b.path === lane && b.position === place) || null;
        if (made) setIndex(dsp, made.name, slot, 0);
      }
    } finally {
      endOp(editor, r);
      value.release();
    }
    if (r === -8611) { send({type: 'workbenchNotice', text: roomWords(dsp)}); return; }
    if (r < 0) throw new Error('HX Edit refused to add the IR block (' + r + ')');
    if (made) refreshIndex(dsp, made.name, slot);
    trace('added-ir', {dsp, lane, place, slot, found: !!made});
  }
  function setTempo(bpm) {
    // The preset's tempo, "@tempo" of "global", as HX Edit's own tempo box writes it (one undo step), then once more
    // for HX Edit's own views. HX Edit decides where it goes (per snapshot, per preset or global: its own setting).
    if (!Number.isFinite(bpm) || bpm < 30 || bpm > 240) throw new Error('tempo out of range');
    if (tempoMode() === 2) {
      // Global: the device's tempo, as HX Edit's own tempo box writes it in that mode
      const k = stringVariant('@tempo'), v = emptyVariant();
      v.writeU32(8); v.add(8).writeFloat(bpm);
      try { if (setDevice(editor, k.variant, v) < 0) throw new Error('HX Edit refused the tempo'); } finally { k.release(); }
      return;
    }
    for (const flags of [FLAGS.single, FLAGS.refresh]) {
      writeGlobal('@tempo', type => {
        const v = emptyVariant(); v.writeU32(type);
        if (type === 8) v.add(8).writeFloat(bpm);
        else throw new Error('unexpected tempo value ' + type);
        return {variant: v};
      }, flags);
    }
  }
  function setTempoMode(mode) {
    if (![0, 1, 2].includes(mode)) throw new Error('unsupported tempo mode');
    // (exactly as HX Edit's own tempo menu writes it: HXTempoViewController::OnWidgetNotify 0x6382e4, "GlobalTempo" as
    // an int through the two-argument setDeviceSetting, flags 0)
    const k = stringVariant('GlobalTempo'), v = emptyVariant();
    v.writeU32(4); v.add(8).writeS32(mode);
    let r;
    try { r = setDeviceFlags(editor, k.variant, v, 0); if (r < 0) throw new Error('HX Edit refused the tempo mode (' + r + ')'); } finally { k.release(); }
    const back = deviceSetting('GlobalTempo');
    tempoModeCache = {at: 0, value: tempoModeCache.value};
    trace('tempo-mode', {mode, result: r, readBack: back === undefined ? 'undefined' : back});
  }
  // ---- Copy and paste of blocks: HX Edit's own (HXSignalFlowViewController copySFVItem / pasteSFVItem): the block to
  // clipboard store 1, then pasted on an empty place from store 1 with flags 0x80000000 (one undo step).
  let blockClipboard = null;
  function copyBlock(dsp, id) {
    if (!chainBlock.test(id)) throw new Error('only a block of the chain can be copied');
    const model = read(dsp, id, '@model');
    if (typeof model !== 'string') throw new Error('no block there');
    const name = stringVariant(id);
    try { const r = copyEntry(editor, 1, dsp, name.variant); if (r < 0) throw new Error('HX Edit refused to copy it (' + r + ')'); }
    finally { name.release(); }
    blockClipboard = {model};
    send({type: 'workbenchNotice', text: 'Copied. Pick an empty place and paste (\u2318V).'});
  }
  function pasteBlock(dsp, lane, place) {
    if (!blockClipboard) throw new Error('nothing copied yet');
    if (occupied(dsp, lane, place)) throw new Error('that place is not empty');
    const cell = cellVariant(lane, place);
    let r = canPasteEntry(editor, 1, dsp, cell, 0);
    if (r === -8611) { send({type: 'workbenchNotice', text: roomWords(dsp)}); return; }
    if (r < 0) throw new Error('HX Edit cannot paste it there (' + r + ')');
    r = pasteEntry(editor, 1, dsp, cell, FLAGS.single);
    if (r === -8611) { send({type: 'workbenchNotice', text: roomWords(dsp)}); return; }
    if (r < 0) throw new Error('HX Edit refused the paste (' + r + ')');
    trace('pasted', {dsp, lane, place});
  }
  // ---- Favorites (HXModelSelectViewController::handleUIFavoriteChange)
  function putFavorite(command) {
    const index = command.index;
    if (!Number.isInteger(index) || index < 0 || index > 255 || !favorites().some(f => f.index === index)) throw new Error('no such favorite');
    const fav = emptyVariant(); fav.writeU32(5); fav.add(8).writeU32(index);
    if (command.id) {
      if (!chainBlock.test(command.id)) throw new Error('only a block of the chain');
      const g = stringVariant(command.id), k = stringVariant('@favorite');
      try {
        const r = setParam(editor, command.dsp, g.variant, k.variant, fav, FLAGS.single);
        if (r === -8611) { send({type: 'workbenchNotice', text: roomWords(command.dsp)}); return; }
        if (r < 0) throw new Error('HX Edit refused the favorite (' + r + ')');
      } finally { g.release(); k.release(); }
    } else {
      if (occupied(command.dsp, command.lane, command.place)) throw new Error('that place is not empty');
      const cell = cellVariant(command.lane, command.place);
      try {
        const r = addEntry(editor, command.dsp, fav, cell, FLAGS.single);
        if (r === -8611) { send({type: 'workbenchNotice', text: roomWords(command.dsp)}); return; }
        if (r < 0) throw new Error('HX Edit refused the favorite (' + r + ')');
      } finally { try { destroyVariant(fav); } catch (_) { /* nothing */ } }
    }
    trace('favorite', {index});
  }
  // ---- Copy a preset to another place: the copy loaded (as HX Edit's list loads it), then saved there (as its Save
  // dialog saves to a place). The preset there is replaced; the page asked the player first.
  let copyJob = null;
  function copyPreset(from, to) {
    needWorker();
    const ok = p => p && Number.isInteger(p.setlist) && p.setlist >= 0 && p.setlist <= 7 && Number.isInteger(p.number) && p.number >= 0 && p.number <= 127;
    if (!ok(from) || !ok(to)) throw new Error('unsupported preset place');
    if (from.setlist === to.setlist && from.number === to.number) throw new Error('that is the same place');
    if (saving || copyJob) throw new Error('busy saving: try again in a moment');
    const loaded = loadedPreset();
    copyJob = {from, to, stage: loaded && loaded.setlist === from.setlist && loaded.number === from.number ? 'loaded' : 'loading', at: Date.now()};
    if (copyJob.stage === 'loading') { lastLoad = null; loadPreset(from.setlist, from.number); }
  }
  function copyStep() {
    const job = copyJob, waited = Date.now() - job.at;
    if (job.stage === 'loading') {
      const loaded = loadedPreset();
      if (loaded && loaded.setlist === job.from.setlist && loaded.number === job.from.number && waited > 1200) { job.stage = 'loaded'; job.at = Date.now(); }
      else if (waited > 8000) { copyJob = null; send({type: 'workbenchNotice', text: 'HX Edit did not load the copied preset: nothing was pasted.'}); }
      return;
    }
    if (job.stage === 'loaded') {
      saving = {since: Date.now()};
      const r = workerSave(worker, job.to.setlist, job.to.number);
      if (r < 0) { saving = null; copyJob = null; send({type: 'workbenchNotice', text: 'HX Edit did not paste it (' + r + ').'}); return; }
      send({type: 'workbenchNotice', text: `Pasting into setlist ${job.to.setlist + 1}, preset ${String(job.to.number).padStart(3, '0')}\u2026`});
      job.stage = 'saving'; job.at = Date.now();
      return;
    }
    if (job.stage === 'saving' && (!saving || waited > 15000)) copyJob = null;
  }
  // A NAM capture put on the Floor (the NAM library's Put on the Floor, TONE3000's downloads): the launcher converts the
  // .nam to the Floor's User IR form (nam2ir.py, as the Mac NAM mode does) and it is imported here into the lowest free
  // User IR slot (1-127; 128 stays for previews) by HX Edit's own worker, as its IR list's Import does
  // (L6HelixLibrarianWorker::importIRs 0x66421c, an L6Array<L6String> of one path). The import runs in the background:
  // namStep waits for the slot's row to fill, then (asked for a block) puts the capture on it.
  const isModifiedCall = new NativeFunction(at(IS_MODIFIED), 'bool', ['pointer']);   // (slot 24 isEditBufferModified)
  const importIRs = new NativeFunction(at(0x66421c), 'void', ['pointer', 'uint', 'pointer']);
  const clearIRs = new NativeFunction(at(0x663080), 'void', ['pointer', 'pointer']);       // (one slot: clearOne)
  const UINT_ARRAY_VTABLE = at(0xa82300 + 0x10);
  const STRING_ARRAY_VTABLE = at(0xa7c8c8 + 0x10);
  let namLoad = null;
  function irRowAt(slot) {
    if (irList.isNull() || !irList.readPointer().equals(LIST_VTABLE) || slot < 1 || slot > listCount(irList)) return null;
    const row = listItem(irList, slot - 1);
    return row.isNull() || row.add(0x100).readS32() + 1 !== slot ? null : row;
  }
  const rowUsed = row => !row.add(0x118).readPointer().isNull();
  function loadCapture(c) {
    needWorker();
    if (namLoad) throw new Error('another capture is still loading');
    if (typeof c.file !== 'string' || !c.file.startsWith('/') || !/\.wav$/i.test(c.file)) throw new Error('no converted capture');
    if (irList.isNull()) throw new Error("HX Edit has not read the Floor's IR list yet. Open it once (Unbound > Switch to Classic HX Edit, its IR tab, then Back to HX Edit Unbound) and try again");
    const job = {name: String(c.name || ''), dsp: c.dsp, id: c.id, preview: c.preview === true, file: c.file, at: Date.now()};
    if (Number.isInteger(c.slot) && c.slot >= 1 && c.slot <= 128) {
      // A given slot: 128 for a preview, or one the player chose. Something there is replaced only when the launcher
      // says so (ours, or the player answered "Replace it"); otherwise its name goes back for the question.
      const fixed = c.slot, row = irRowAt(fixed);
      if (!row) throw new Error('slot ' + fixed + ' is not in HX Edit\'s IR list');
      if (rowUsed(row)) {
        let held = '';
        try { held = row.readUtf8String() || ''; } catch (_) { held = ''; }
        if (!c.replace) { send({type: 'workbenchNamLoaded', slot: fixed, held: held || 'something', preview: job.preview}); return; }
        clearOne(fixed);
        namLoad = Object.assign(job, {slot: fixed, stage: 'clearing'});
        return;
      }
      namLoad = Object.assign(job, {slot: fixed, stage: 'import'});
      namStep();
      return;
    }
    const skip = new Set(Array.isArray(c.exclude) ? c.exclude : []);
    let slot = 0;
    for (let s = 1; s <= 127 && !slot; s++) {
      const row = irRowAt(s);
      if (row && !rowUsed(row) && !skip.has(s)) slot = s;
    }
    if (!slot) throw new Error('every User IR slot (1 to 127) is taken: clear one in the IRs drawer first');
    importInto(slot, c.file);
    namLoad = Object.assign(job, {slot, stage: 'loading', at: Date.now()});
    send({type: 'workbenchNamLoading', slot});
    trace('nam-import', {slot});
  }
  function importInto(slot, file) {
    const text = Memory.alloc(16);
    text.writePointer(STRING_VTABLE);
    assignString(text, Memory.allocUtf8String(file));
    const array = Memory.alloc(40);
    array.writePointer(STRING_ARRAY_VTABLE);
    array.add(8).writeU32(1);
    array.add(0x10).writePointer(text);
    array.add(0x18).writeU32(1);
    array.add(0x20).writeU32(1);
    try { importIRs(worker, slot - 1, array); }
    finally { destroyString(text); }
  }
  // Save as favorite, as HX Edit's own Save Favorite dialog does it (HXSaveFavoriteDialogController::doSaveFavorite
  // 0x7898d0): L6HelixLibrarianWorker::saveFavoriteToDevice(int index, int dsp, L6String& group, L6String& name, bool 1)
  // 0x67170c. The dialog's index is its count of favorites (+0x10c, fillFavoriteList) when the list is in device order:
  // the new one goes after the last, so no favorite is ever written over. The Floor's favorites come back by themselves.
  const saveFavoriteToDevice = new NativeFunction(at(0x67170c), 'void', ['pointer', 'int', 'int', 'pointer', 'pointer', 'bool']);
  function saveFavorite(dsp, id, name) {
    needWorker();
    if (![0, 1].includes(dsp) || !/^block\d{1,2}$/.test(id) || typeof read(dsp, id, '@model') !== 'string') throw new Error('no block there');
    const title = String(name || '').replace(/[^\x20-\x7e]/g, '').trim().slice(0, 16);
    if (!title) throw new Error('a favorite needs a name');
    const list = favorites();
    if (list.some(f => f.name.toLowerCase() === title.toLowerCase())) {
      send({type: 'workbenchNotice', text: 'There is already a favorite named ' + title + '. Pick another name.'});
      return;
    }
    const index = list.reduce((n, f) => Math.max(n, f.index + 1), list.length);
    const group = Memory.alloc(16), label = Memory.alloc(16);
    group.writePointer(STRING_VTABLE); label.writePointer(STRING_VTABLE);
    assignString(group, Memory.allocUtf8String(id));
    assignString(label, Memory.allocUtf8String(title));
    try { saveFavoriteToDevice(worker, index, dsp, group, label, 1); }
    finally { destroyString(group); destroyString(label); }
    send({type: 'workbenchNotice', text: 'Saved ' + title + ' to your favorites on the Floor.'});
    trace('favorite-saved', {index, dsp, id});
  }
  function clearOne(slot) {
    const index = Memory.alloc(4); index.writeU32(slot - 1);
    const array = Memory.alloc(40);
    array.writePointer(UINT_ARRAY_VTABLE);
    array.add(8).writeU32(1);
    array.add(0x10).writePointer(index);
    array.add(0x18).writeU32(1);
    array.add(0x20).writeU32(1);
    clearIRs(worker, array);
  }
  function namStep() {
    const job = namLoad, row = irRowAt(job.slot), waited = Date.now() - job.at;
    if (job.stage === 'clearing') {
      if (row && !rowUsed(row)) { job.stage = 'import'; }
      else if (waited > 15000) throw new Error('HX Edit did not clear slot ' + job.slot);
      else return;
    }
    if (job.stage === 'import') {
      importInto(job.slot, job.file);
      job.stage = 'loading'; job.at = Date.now();
      send({type: 'workbenchNamLoading', slot: job.slot});
      trace('nam-import', {slot: job.slot, preview: job.preview});
      return;
    }
    if (row && rowUsed(row) && waited >= 300) {
      let name = '';
      try { name = row.readUtf8String() || ''; } catch (_) { name = ''; }
      namLoad = null;
      let placed = false, before = null, undoAt = null;
      if ([0, 1].includes(job.dsp) && typeof job.id === 'string' && chainBlock.test(job.id)) {
        // (a preview remembers what the block played, so End preview puts it back)
        const model = read(job.dsp, job.id, '@model'), index = read(job.dsp, job.id, 'Index');
        before = {model: typeof model === 'string' ? model : null, slot: Number.isInteger(index) ? index : null};
        try { putCapture(job.dsp, job.id, job.slot); placed = true; undoAt = undoState().undoAt; }
        catch (error) { trace('nam-place-failed', {error: String(error.message)}); }
      }
      send({type: 'workbenchNamLoaded', slot: job.slot, name: name || job.name, placed, preview: job.preview, before, undoAt});
    } else if (waited > 60000) {
      namLoad = null;
      send({type: 'workbenchNamLoaded', slot: job.slot, error: 'HX Edit did not finish loading it in a minute'});
    }
  }
  // A User IR slot renamed (a capture or an IR on the Floor), as HX Edit's own IR list renames one: its worker's
  // renameIR(slot index, L6String) (0x6605cc; HXIRViewController::OnWidgetNotify calls it with the row's +0x100 index).
  // The Floor keeps what the slot holds; only its name changes, so presets using the slot are not touched.
  const renameIR = new NativeFunction(at(0x6605cc), 'void', ['pointer', 'uint', 'pointer']);
  let renameJob = null;
  function renameSlot(slot, name) {
    needWorker();
    if (renameJob || namLoad) throw new Error('the Floor is still busy with the last change');
    if (!Number.isInteger(slot) || slot < 1 || slot > 128 || typeof name !== 'string' || !/^[\x20-\x7e]{1,31}$/.test(name)) throw new Error('that name cannot be used');
    if (irList.isNull()) throw new Error("HX Edit has not read the Floor's IR list yet. Open it once (Unbound > Switch to Classic HX Edit, its IR tab, then Back to HX Edit Unbound) and try again");
    const row = irRowAt(slot);
    if (!row || !rowUsed(row)) throw new Error('slot ' + slot + ' is empty');
    const text = Memory.alloc(16);
    text.writePointer(STRING_VTABLE);
    assignString(text, Memory.allocUtf8String(name));
    try { renameIR(worker, slot - 1, text); }
    finally { destroyString(text); }
    renameJob = {slot, name, at: Date.now()};
    trace('ir-rename', {slot});
  }
  function renameStep() {
    const job = renameJob, row = irRowAt(job.slot);
    let now = '';
    try { now = row ? row.readUtf8String() || '' : ''; } catch (_) { now = ''; }
    if (now === job.name) { renameJob = null; send({type: 'workbenchIrRenamed', slot: job.slot, name: now}); }
    else if (Date.now() - job.at > 15000) { renameJob = null; send({type: 'workbenchIrRenamed', slot: job.slot, error: 'HX Edit did not finish renaming it'}); }
  }
  // User IR slots cleared (the Floor slots view's Clear), one at a time as HX Edit's own IR list clears a selected row:
  // its worker's clearIRs with an L6Array<unsigned int> of one slot index (0x663080; the array as nam_macos.js makes it).
  // Never a slot a block of the loaded preset uses (the launcher checks first; checked again here).
  let clearJob = null;
  function clearSlots(slots) {
    needWorker();
    if (clearJob || renameJob || namLoad) throw new Error('the Floor is still busy with the last change');
    if (!Array.isArray(slots) || !slots.length || slots.some(s => !Number.isInteger(s) || s < 1 || s > 128)) throw new Error('no slots to clear');
    if (irList.isNull()) throw new Error("HX Edit has not read the Floor's IR list yet. Open it once (Unbound > Switch to Classic HX Edit, its IR tab, then Back to HX Edit Unbound) and try again");
    const inUse = new Set((known || []).map(b => b.slot).filter(Number.isInteger));
    if (slots.some(s => inUse.has(s))) throw new Error('a block of this preset uses one of those slots');
    clearJob = {left: slots.slice(), done: [], current: 0, at: 0};
    clearStep();
  }
  function clearStep() {
    const job = clearJob;
    if (job.current) {
      const row = irRowAt(job.current);
      if (row && rowUsed(row)) {
        if (Date.now() - job.at > 15000) throw new Error('HX Edit did not finish clearing slot ' + job.current);
        return;
      }
      job.done.push(job.current); job.current = 0;
    }
    while (job.left.length) {
      const slot = job.left.shift(), row = irRowAt(slot);
      if (!row || !rowUsed(row)) { job.done.push(slot); continue; }
      const index = Memory.alloc(4); index.writeU32(slot - 1);
      const array = Memory.alloc(40);
      array.writePointer(UINT_ARRAY_VTABLE);
      array.add(8).writeU32(1);
      array.add(0x10).writePointer(index);
      array.add(0x18).writeU32(1);
      array.add(0x20).writeU32(1);
      clearIRs(worker, array);
      job.current = slot; job.at = Date.now(); job.keep = [index, array];
      return;
    }
    clearJob = null;
    send({type: 'workbenchIrCleared', cleared: job.done});
  }
  // End preview: the block plays what it played before. HX Edit's own Undo when the preview is still its last step
  // (nothing else was changed since), else the block's capture or model put back as it was.
  function endPreview(c) {
    const model = read(c.dsp, c.id, '@model');
    if (typeof model !== 'string' || !namEngines.includes(model) || read(c.dsp, c.id, 'Index') !== 128) {
      send({type: 'workbenchPreviewEnded', kept: true}); return;           // (the block has moved on by itself)
    }
    const before = c.before || {};
    if (Number.isInteger(c.undoAt) && c.undoAt && undoState().undoAt === c.undoAt) {
      if (undoEntry(editor) < 0) throw new Error('HX Edit did not undo the preview');
    } else if (before.model && namEngines.includes(before.model) && Number.isInteger(before.slot)) {
      setIndex(c.dsp, c.id, before.slot, FLAGS.single); refreshIndex(c.dsp, c.id, before.slot);
    } else if (before.model) {
      setModel(c.dsp, c.id, before.model);
    }
    send({type: 'workbenchPreviewEnded'});
  }
  // Read a setlist's presets for "Used by": each one loaded in turn (HX Edit's own load), its IR and NAM slots read once
  // it has settled, then the preset that was open loaded again. Never with unsaved changes (a load would drop them).
  const requestIRInfo = new NativeFunction(at(0x65f9c0), 'void', ['pointer', 'uint', 'uint']);
  let scanJob = null;
  function slotsNow() {
    const found = [];
    for (const dsp of [0, 1]) for (let b = 0; b <= 15; b++) {
      const id = 'block' + b, model = read(dsp, id, '@model');
      if (typeof model !== 'string' || !(namEngines.includes(model) || IR_MODEL.test(model))) continue;
      const s = read(dsp, id, 'Index');
      if (Number.isInteger(s) && s >= 1 && s <= 128) found.push(s);
    }
    return [...new Set(found)].sort((a, b) => a - b);
  }
  function scanSetlist(c) {
    needWorker();
    if (scanJob) throw new Error('a setlist is already being read');
    if (saving || copyJob || namLoad) throw new Error('HX Edit is busy: try again in a moment');
    let modified = false;
    try { modified = !!isModifiedCall(editor); } catch (_) { modified = false; }
    if (modified) throw new Error('save or undo the changes to this preset first (reading the setlist loads other presets)');
    const numbers = (Array.isArray(c.numbers) ? c.numbers : []).filter(n => Number.isInteger(n) && n >= 0 && n <= 127);
    if (!Number.isInteger(c.setlist) || c.setlist < 0 || c.setlist > 7 || !numbers.length) throw new Error('no presets to read');
    scanJob = {setlist: c.setlist, numbers, i: 0, back: loadedPreset(), stage: 'load', at: 0, sig: '', done: 0};
    trace('scan-start', {setlist: c.setlist, count: numbers.length});
  }
  function scanStep() {
    const job = scanJob, waited = Date.now() - job.at;
    if (job.stage === 'load') {
      if (job.i >= job.numbers.length) {
        job.stage = 'back'; job.at = Date.now();
        if (job.back) { lastLoad = null; loadPreset(job.back.setlist, job.back.number); }
        return;
      }
      lastLoad = null;
      loadPreset(job.setlist, job.numbers[job.i]);
      job.stage = 'wait'; job.at = Date.now(); job.sig = '';
      return;
    }
    if (job.stage === 'wait') {
      const loaded = loadedPreset(), n = job.numbers[job.i];
      if (!(loaded && loaded.setlist === job.setlist && loaded.number === n)) {
        if (waited > 8000) { job.i++; job.stage = 'load'; }
        return;
      }
      // (settled: the same slots on two readings at least 400 ms apart, and 900 ms after the load)
      const slots = slotsNow(), sig = JSON.stringify(slots);
      if (waited < 900 || sig !== job.sig) { job.sig = sig; return; }
      const name = String(meta('name') || '').trim().slice(0, 32);
      send({type: 'workbenchScanned', setlist: job.setlist, number: n, name, slots, done: job.i + 1, of: job.numbers.length});
      job.i++; job.stage = 'load';
      return;
    }
    if (job.stage === 'back' && (waited > 1500 || !job.back)) {
      scanJob = null;
      send({type: 'workbenchScanned', finished: true});
    }
  }
  function cancelScan() {
    if (!scanJob) return;
    scanJob.numbers = scanJob.numbers.slice(0, scanJob.i);
    scanJob.stage = 'load';
  }
  // Check Floor slots: HX Edit reads every User IR slot's name back from the Floor (its IR list's own refresh,
  // requestIRInfoSets 0..127); the launcher compares once the list has settled.
  function checkSlots() {
    needWorker();
    if (irList.isNull()) throw new Error("HX Edit has not read the Floor's IR list yet. Open it once (Unbound > Switch to Classic HX Edit, its IR tab, then Back to HX Edit Unbound) and try again");
    requestIRInfo(worker, 0, 127);
    trace('check-slots', {});
  }
  // TONE3000's pane in the app window (workbench_window_macos.m hx_workbench_tool): placed where the page's TONE3000
  // view asks, hidden when a menu opens over it or the view closes.
  let toolCall = undefined;
  function placeTool(c) {
    if (toolCall === undefined) {
      const helper = Process.findModuleByName('workbench-window-macos.dylib');
      const found = helper && helper.findExportByName('hx_workbench_tool');
      toolCall = found ? new NativeFunction(found, 'void', ['int', 'double', 'double', 'double', 'double']) : null;
    }
    if (!toolCall) throw new Error('the TONE3000 pane is not in this build: quit and open HX Edit Unbound Beta again');
    const n = v => Number.isFinite(v) ? v : 0;
    toolCall([0, 1, 2, 3].includes(c.mode) ? c.mode : 1, n(c.x), n(c.y), n(c.w), n(c.h));
  }
  function putCapture(dsp, id, slot) {
    // A capture on a block of the chain (focus_view.js swap 'capture'): a NAM block changes slot; another block becomes
    // a NAM block with that capture, its model and slot as ONE undo step (left on slot 1, a plain IR, between the two,
    // the Floor would play that IR: tone_view drop-replace).
    if (!chainBlock.test(id)) throw new Error('only a block of the chain');
    const model = read(dsp, id, '@model');
    if (typeof model !== 'string') throw new Error('no block there');
    if (namEngines.includes(model)) {
      if (read(dsp, id, 'Index') === slot) return;
      setIndex(dsp, id, slot, FLAGS.single);
    } else {
      let ok = false;
      beginOp(editor, FLAGS.single);
      try {
        setModel(dsp, id, namEngines[0], 0);
        ok = read(dsp, id, '@model') === namEngines[0];
        if (ok) setIndex(dsp, id, slot, 0);
      } finally { endOp(editor, ok ? 0 : -1); }
      if (!ok) return;                                   // (no room: setModel has said so)
    }
    refreshIndex(dsp, id, slot);
    trace('capture', {dsp, id, slot});
  }
  let downFollow = null;
  function followDown() {
    if (!downFollow || Date.now() - downFollow.at < 600) return;
    const f = downFollow; downFollow = null;
    try { if (!occupied(f.dsp, f.lane, f.place)) moveBlock(f.dsp, f.id, f.lane, f.place); }
    catch (error) { trace('move-down-failed', {error: String(error.message)}); }
  }
  // The Snapshot values grid (focus_view.js snapValue / gridStep): the snapshot that is on is written at once;
  // another is recalled, written once HX Edit shows it on, and the one that was on is recalled back.
  let gridJob = null;
  function snapValue(command) {
    const now = read(-1, 'global', '@current_snapshot');
    if (!Number.isInteger(now)) throw new Error('the snapshot on is not known');
    if (command.snapshot === now) {
      setValue(command.dsp, command.id, command.key, command.value, 'single');
      finish(command.dsp, command.id, command.key, command.value);
      return;
    }
    recall(command.snapshot);
    gridJob = {stage: 'landing', from: now, to: command.snapshot, dsp: command.dsp, id: command.id, key: command.key,
               value: command.value, at: Date.now()};
  }
  function gridStep() {
    const job = gridJob, on = read(-1, 'global', '@current_snapshot'), waited = Date.now() - job.at;
    if (job.stage === 'landing') {
      if (on === job.to && waited >= 150) {
        setValue(job.dsp, job.id, job.key, job.value, 'single');
        job.stage = 'written'; job.at = Date.now();
      } else if (waited > 5000) { recall(job.from); gridJob = null; send({type: 'workbenchNotice', text: 'HX Edit did not switch snapshots: nothing was changed.'}); }
    } else if (job.stage === 'written') {
      const value = read(job.dsp, job.id, job.key);
      const landed = typeof job.value === 'boolean' ? (value === job.value || (typeof value === 'number' && (value !== 0) === job.value))
                                                    : typeof value === 'number' && Math.abs(value - job.value) <= Math.max(1e-4, Math.abs(job.value) * 1e-5);
      if ((landed && waited >= 150) || waited > 3000) { recall(job.from); job.stage = 'back'; job.at = Date.now(); }
    } else if (job.stage === 'back') {
      if (on === job.from || waited > 3000) gridJob = null;
    }
  }

  function run(command) {
    if (command.action === 'set') return write(command);
    if (drag) endDrag('another action');
    if (command.action === 'select') select(command.dsp, command.id);
    else if (command.action === 'snapshot') recall(command.index);
    else if (command.action === 'model') setModel(command.dsp, command.id, command.symbol, FLAGS.single, typeof command.stereo === 'boolean' ? command.stereo : undefined, command.ampcab === true);
    else if (command.action === 'add' && command.symbol) {
      if (Number.isInteger(command.slot)) addIrBlock(command.dsp, command.lane, command.place, command.symbol, command.slot);
      else addBlock(command.dsp, command.lane, command.place, command.symbol, command.stereo === true, command.ampcab === true);
    }
    else if (command.action === 'capture') putCapture(command.dsp, command.id, command.slot);
    else if (command.action === 'saveFavorite') saveFavorite(command.dsp, command.id, command.name);
    else if (command.action === 'add' && Number.isInteger(command.slot) && !command.symbol) addIrBlock(command.dsp, command.lane, command.place, namEngines[0], command.slot);
    else if (command.action === 'classic') showClassic();
    else if (command.action === 'namImport') loadCapture(command);
    else if (command.action === 'irRename') renameSlot(command.slot, command.name);
    else if (command.action === 'irClear') clearSlots(command.slots);
    else if (command.action === 'previewEnd') endPreview(command);
    else if (command.action === 'scanSetlist') scanSetlist(command);
    else if (command.action === 'scanCancel') cancelScan();
    else if (command.action === 'checkSlots') checkSlots();
    else if (command.action === 'tool') placeTool(command);
    else if (command.action === 'tempo') setTempo(command.value);
    else if (command.action === 'tempoMode') setTempoMode(command.mode);
    else if (command.action === 'blockCopy') copyBlock(command.dsp, command.id);
    else if (command.action === 'blockPaste') pasteBlock(command.dsp, command.lane, command.place);
    else if (command.action === 'favorite') putFavorite(command);
    else if (command.action === 'presetCopy') copyPreset(command.from, command.to);
    else if (command.action === 'ir') { setIndex(command.dsp, command.id, command.slot, FLAGS.single); refreshIndex(command.dsp, command.id, command.slot); }
    else if (command.action === 'remove') removeBlock(command.dsp, command.id);
    else if (command.action === 'move') {
      if (command.to !== undefined && command.to !== command.dsp) moveAcross(command.dsp, command.id, command.to, command.lane, command.place);
      else moveBlock(command.dsp, command.id, command.lane, command.place);
    }
    else if (command.action === 'preset') { const loaded = loadedPreset(); if (!loaded) throw new Error('the loaded setlist is not known'); loadPreset(loaded.setlist, command.number); }
    else if (command.action === 'presetIn') loadPreset(command.setlist, command.number);
    else if (command.action === 'look') lookAt(command.setlist);
    else if (command.action === 'save') savePreset();
    else if (command.action === 'presetRename') savePreset(command.name);
    else if (command.action === 'rename') renameSnapshot(command.index, command.name);
    else if (command.action === 'assign') assign(command);
    else if (command.action === 'endpoint') setEndpoint(command);
    else if (command.action === 'moveSplit') moveSplit(command.dsp, command.id, command.place);
    else if (command.action === 'route') route(command);
    else if (command.action === 'splitType') setModel(command.dsp, 'split', command.symbol);
    else if (command.action === 'snapValue') snapValue(command);
    else if (command.action === 'undo') { if (undoEntry(editor) < 0) throw new Error('undo was refused'); }
    else if (command.action === 'redo') { if (redoEntry(editor) < 0) throw new Error('redo was refused'); }
    trace('did', {action: command.action});
  }
  function runWrites() {
    if (gridJob) { try { gridStep(); } catch (error) { gridJob = null; trace('grid-failed', {error: String(error.message)}); } }
    followDown();
    if (scanJob) { try { scanStep(); } catch (error) { scanJob = null; send({type: 'workbenchScanned', finished: true, error: String(error.message)}); } }
    if (clearJob) { try { clearStep(); } catch (error) { const job = clearJob; clearJob = null; send({type: 'workbenchIrCleared', cleared: job.done, error: String(error.message)}); } }
    if (renameJob) { try { renameStep(); } catch (error) { const job = renameJob; renameJob = null; send({type: 'workbenchIrRenamed', slot: job.slot, error: String(error.message)}); } }
    if (namLoad) { try { namStep(); } catch (error) { const job = namLoad; namLoad = null; send({type: 'workbenchNamLoaded', slot: job.slot, error: String(error.message)}); } }
    if (copyJob) { try { copyStep(); } catch (error) { copyJob = null; send({type: 'workbenchNotice', text: 'Paste stopped: ' + String(error.message)}); } }
    if (pendingRename && (!saving || Date.now() - saving.since >= 15000)) {
      const name = pendingRename; pendingRename = null; saving = null;
      try { savePreset(name); } catch (error) { send({type: 'workbenchNotice', text: 'HX Edit did not rename it: ' + String(error.message)}); }
    }
    while (writes.length && !gridJob) {
      const command = writes.shift();
      try { run(command); }
      catch (error) {
        trace('write-failed', {action: command.action, key: command.key, error: String(error.message)});
        if (command.action !== 'set') send({type: 'workbenchNotice', text: 'HX Edit did not do that: ' + String(error.message)});
        drag = null;
      }
    }
    if (drag && Date.now() - drag.at > DRAG_IDLE_MS) endDrag('idle');
  }
  function listen() {
    recv('workbenchCommand', message => {
      const c = message.payload || {};
      if (c.action === 'set' && [0, 1].includes(c.dsp) && typeof c.id === 'string' && c.id.length < 16 && typeof c.key === 'string' &&
          c.key.length < 49 && ['single', 'begin', 'move', 'end'].includes(c.phase) && (typeof c.value === 'boolean' || Number.isFinite(c.value))) {
        queueWrite({action: 'set', dsp: c.dsp, id: c.id, key: c.key, value: c.value, phase: c.phase});
        if (editor) onMain(runWrites);
      } else if (writes.length < 32 && (
          (c.action === 'select' && [0, 1].includes(c.dsp) && typeof c.id === 'string' && placePattern.test(c.id)) ||
          (c.action === 'snapshot' && Number.isInteger(c.index) && c.index >= 0 && c.index <= 7) ||
          (c.action === 'model' && [0, 1].includes(c.dsp) && typeof c.id === 'string' && placePattern.test(c.id) &&
           typeof c.symbol === 'string' && /^[A-Za-z0-9_]{3,64}$/.test(c.symbol)) ||
          (c.action === 'add' && [0, 1].includes(c.dsp) && [0, 1].includes(c.lane) && Number.isInteger(c.place) &&
           ((typeof c.symbol === 'string' && /^[A-Za-z0-9_]{3,64}$/.test(c.symbol)) || (c.symbol === undefined && Number.isInteger(c.slot)))) ||
          (c.action === 'remove' && [0, 1].includes(c.dsp) && typeof c.id === 'string' && /^block\d{1,2}$/.test(c.id)) ||
          (c.action === 'move' && [0, 1].includes(c.dsp) && typeof c.id === 'string' && /^block\d{1,2}$/.test(c.id) &&
           [0, 1].includes(c.lane) && Number.isInteger(c.place)) ||
          c.action === 'undo' || c.action === 'redo')) {
        writes.push({action: c.action, dsp: c.dsp, id: c.id, index: c.index, symbol: c.symbol, lane: c.lane, place: c.place, to: c.to, slot: c.slot,
                     stereo: typeof c.stereo === 'boolean' ? c.stereo : undefined});
        if (editor) onMain(runWrites);
      } else if (writes.length < 32 && ['preset', 'presetIn', 'save', 'presetRename', 'rename', 'assign', 'endpoint', 'moveSplit',
                                         'route', 'splitType', 'snapValue', 'ir', 'look', 'capture', 'classic', 'tempo', 'tempoMode', 'blockCopy',
                                         'blockPaste', 'favorite', 'presetCopy', 'namImport', 'tool', 'irRename', 'irClear', 'previewEnd', 'scanSetlist', 'scanCancel', 'checkSlots'].includes(c.action)) {
        writes.push(Object.assign({}, c));
        if (editor) onMain(runWrites);
      }
      listen();
    });
  }
  listen();

  let last = '', busy = false, started = Date.now(), restUntil = 0, slowReported = 0;
  function tick() {
    if (busy || (Date.now() < restUntil && !writes.length)) return;
    if (!editor) {
      if (Date.now() - started > 15000) once('editor-not-found');
      return;
    }
    busy = true;
    onMain(() => {
      const began = Date.now();
      try {
        runWrites();
        const state = snapshot();
        known = state.blocks;
        const took = Date.now() - began;
        const shape = state.blocks.map(b => b.dsp + b.id + b.model).join(',');
        if (shape !== presetSeen) { presetSeen = shape; presetChangedAt = Date.now(); }
        if (took > 80 && Date.now() - slowReported > 10000) { slowReported = Date.now(); trace('slow-read', {ms: took, blocks: state.blocks.length}); }
        restUntil = Date.now() + Math.min(1600, took * 4);     // (a slow read: HX Edit is busy, a preset loading: wait longer)
        once('first-read', {ms: Date.now() - began, blocks: state.blocks.length, selected: !!state.selected,
                            snapshots: state.snapshots.length});
        const text = JSON.stringify(state);
        if (text !== last) { last = text; send({type: 'focusState', state}); }
      } catch (error) {
        trace('snapshot-failed', {error: String(error.message)});
      } finally {
        busy = false;
      }
    });
  }
  setInterval(tick, 400);

  function showClassic() {
    // HX Edit's own window forward (the Classic layout: HX Edit exactly as Line 6 made it)
    const helper = Process.findModuleByName('workbench-window-macos.dylib');
    if (!helper) throw new Error('the app window is not loaded');
    new NativeFunction(helper.getExportByName('hx_workbench_show_hxedit'), 'void', [])();
  }
  // The app's own window (workbench_window_macos.m), opened by the launcher once the page is being served.
  rpc.exports = {
    openWindow(url) {
      const helper = Process.findModuleByName('workbench-window-macos.dylib');
      if (!helper) throw new Error('workbench-window-macos.dylib is not loaded');
      const open = new NativeFunction(helper.getExportByName('hx_workbench_open'), 'void', ['pointer']);
      const text = Memory.allocUtf8String(String(url));
      onMain(() => { try { open(text); trace('window-opened'); } catch (error) { trace('window-failed', {error: String(error.message)}); } });
      return true;
    },
  };
  trace('installed');
}
