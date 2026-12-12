"""The Workbench on macOS with HX Edit's live preset (editing step 1: the selected block's knobs and switches).

workbench_macos.js (inside HX Edit, through Frida) sends {type: 'focusState', state} whenever the loaded preset, the
selected block or its values change. This module keeps the latest state and serves the Workbench page
(workbench.html, with workbench_demo's browser bridge) at http://127.0.0.1:<port>/, where the page polls /api/live.

What the page may change so far: the selected block (as HX Edit's chain selects), the snapshot on, HX Edit's own
Undo / Redo, and one value of one block (a knob, a switch, bypass), checked here exactly as the
Windows build checks it (focus_view.FocusView.checked_set: a control of that block's model, kept inside its range),
then written by workbench_macos.js. Anything else is answered with a notice: do it in HX Edit's own window.
"""
from __future__ import annotations

import ast
import copy
import re
import inspect
import json
import os
import textwrap
import threading
import time
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import focus_view
import nam_catalog
import workbench
import workbench_demo

ROOT = Path(__file__).resolve().parent
READ_ONLY = 'Not in the Mac beta yet: make this change in HX Edit (Unbound > Switch to Classic HX Edit).'
# What the page may ask that changes only the page itself (its own look and layout), answered with nothing.
PAGE_ONLY = {'options', 'workbench', 'ready', 'shown', 'trace', 'focus', 'editor', 'view', 'drawer'}

POLLER = r"""
<style>.demo-tools { display: none !important; }
  /* (the picker's kind tabs, Guitar | Bass, Mono | Stereo | Legacy: never squeezed out of sight in a narrow window) */
  .phead { flex-wrap: wrap; row-gap: 6px; min-height: 54px; padding: 8px 0; box-sizing: border-box; }
  .pgrid { grid-template-rows: auto minmax(0, 1fr) !important; }   /* (the head grows when it wraps; the cards start below it) */
  .seg2 { flex: 0 1 auto; max-width: 100%; overflow-x: auto; scrollbar-width: none; }
  .seg2::-webkit-scrollbar { display: none; }
  .seg2 button { flex: 0 0 auto; }
  /* (tempo: click to type it or tap it, as HX Edit's own tempo box) */
  #tempo { cursor: pointer; } #tempo:hover { border-color: #687344; }
  .hx-tempo { position: fixed; z-index: 13000; width: 220px; padding: 12px; border-radius: 10px; background: #17191e;
    border: 1px solid #343946; box-shadow: 0 10px 30px rgb(0 0 0 / .45); color: #e8eaee; font: 13px -apple-system, 'Segoe UI', sans-serif; }
  .hx-tempo label { display: block; color: #9aa2b4; font-size: 11px; margin-bottom: 6px; }
  .hx-tempo .row { display: flex; gap: 6px; }
  .hx-tempo input { flex: 1; min-width: 0; height: 32px; padding: 0 8px; border-radius: 6px; border: 1px solid #343946;
    background: #0e1014; color: #f5f6f7; font: 600 15px -apple-system, sans-serif; }
  .hx-tempo button { height: 32px; padding: 0 12px; border-radius: 6px; border: 1px solid #343946; background: #20232a; color: #f5f6f7; font-weight: 600; }
  .hx-tempo button:hover { border-color: #687344; } .hx-tempo .tap { width: 100%; margin-top: 8px; height: 40px; }
  .hx-tempo .modes { display: grid; grid-template-columns: repeat(3, 1fr); gap: 4px; margin-top: 8px; }
  .hx-tempo .modes button { height: 30px; padding: 0 4px; font-size: 11px; font-weight: 600; color: #b7bdc8; }
  .hx-tempo .modes button.on { background: #2c3240; color: #fff; border-color: #687344; }
  .hx-menu { position: fixed; z-index: 13000; min-width: 200px; padding: 5px; border-radius: 8px; background: #17191e;
    border: 1px solid #343946; box-shadow: 0 10px 30px rgb(0 0 0 / .45); font: 13px -apple-system, 'Segoe UI', sans-serif; }
  .hx-menu button { display: block; width: 100%; text-align: left; padding: 7px 10px; border-radius: 5px; color: #e8eaee; }
  .hx-menu button:hover:not(:disabled) { background: #2c3240; } .hx-menu button:disabled { color: #5f6573; }
  .ecols .hx-favrow { display: flex; align-items: center; gap: 10px; width: 100%; text-align: left; color: #f0c040; font-weight: 600; }
  .ecols .hx-favrow small { margin-left: auto; color: #8d93a0; font-weight: 500; } .ecols .hx-favrow .hx-star { width: 12px; text-align: center; }
  .hx-bmenu { min-width: 230px; } .hx-bmenu .mh { padding: 6px 10px 5px; font-weight: 650; color: #fff; border-bottom: 1px solid #2c3039; margin-bottom: 4px; }
  .hx-bmenu button { display: flex; justify-content: space-between; align-items: center; gap: 14px; }
  .hx-bmenu button.danger { color: #ff8a7a; } .hx-bmenu kbd { font: 12px -apple-system, sans-serif; color: #8d93a0; }
  .hx-bmenu hr { border: 0; border-top: 1px solid #2c3039; margin: 4px 2px; }
  .tile .hx-kebab { position: absolute; top: 5px; right: 5px; width: 26px; height: 22px; border-radius: 6px; display: flex; align-items: center;
    justify-content: center; gap: 2.5px; z-index: 4; cursor: pointer; opacity: 0; transition: opacity .12s; background: rgb(0 0 0 / .35); }
  .tile .hx-kebab i { width: 3.5px; height: 3.5px; border-radius: 50%; background: #e8eaee; }
  .tile:hover .hx-kebab, .tile.on .hx-kebab, .tile .hx-kebab:focus-visible { opacity: 1; } .tile .hx-kebab:hover { background: rgb(255 255 255 / .18); }
  @media (hover: none) { .tile .hx-kebab { opacity: .85; } }
  .lay-stage .tile.gear .hx-kebab { top: auto; bottom: 34px; }
  .board img, .hx-pchain img { -webkit-user-drag: none; -webkit-touch-callout: none; }
  /* the block actions' pickers on a Mac or an iPad: a dialog in the middle (a phone has them as a sheet from below) */
  .hx-sheet-shade { position: fixed; inset: 0; z-index: 14000; background: rgb(0 0 0 / .5); display: grid; place-items: center; }
  .hx-sheet { width: min(520px, calc(100vw - 32px)); background: #17191e; border: 1px solid #343946; border-radius: 14px; padding: 14px;
    display: grid; gap: 8px; max-height: 80vh; overflow-y: auto; font: 14px -apple-system, 'Segoe UI', sans-serif; color: #e8eaee; box-shadow: 0 20px 60px rgb(0 0 0 / .5); }
  .hx-sheet .sh { font-size: 16px; font-weight: 650; text-align: center; padding: 2px 0 6px; }
  .hx-sheet > button { height: 40px; border-radius: 10px; background: #20232a; border: 1px solid #2c3039; color: #f0f1f4; font-size: 14px; font-weight: 600; cursor: pointer; }
  .hx-sheet > button:hover { background: #2a2e37; } .hx-sheet > button.danger { color: #ff8a7a; } .hx-sheet > button.quiet { background: transparent; color: #9aa2b4; }
  .hx-sheet .ml { font-size: 11.5px; color: #8d93a0; letter-spacing: .04em; margin-top: 4px; }
  .hx-sheet .mg { display: grid; grid-template-columns: repeat(8, minmax(0, 1fr)); gap: 4px; } .hx-sheet .mg.fs { grid-template-columns: repeat(6, minmax(0, 1fr)); }
  .hx-sheet .mg button { height: 40px; border-radius: 8px; font-size: 11px; text-align: center; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; padding: 0 2px; cursor: pointer; }
  .hx-sheet .mg .full { background: rgb(var(--c, 140 140 160) / .25); border: 1px solid rgb(var(--c, 140 140 160) / .6); color: #e8eaee; }
  .hx-sheet .mg .full.me { outline: 2px solid #fff; } .hx-sheet .mg .free { background: transparent; border: 1px dashed #4a5060; color: #cfd3da; font-size: 13px; font-weight: 600; }
  .hx-sheet .mg .free:hover { border-color: #9aa2b4; } .hx-sheet .mg .none { background: transparent; border: 0; }
  .hx-sheet p { margin: 4px 0 0; color: #8d93a0; font-size: 12.5px; text-align: center; }
  .hx-sheet .hx-favname { height: 42px; border-radius: 10px; border: 1px solid #4a5060; background: #0e1014; color: #fff; padding: 0 12px; font: 600 16px -apple-system, 'Segoe UI', sans-serif; }
  .pcats .hx-favbtn { display: flex; gap: 8px; align-items: center; width: 100%; padding: 6px 10px; margin-bottom: 6px; border-radius: 6px;
    color: #f0d36b; font-weight: 600; } .pcats .hx-favbtn:hover { background: #20232a; }
  .hx-favs { position: fixed; z-index: 13000; inset: 70px 40px 40px auto; width: min(420px, calc(100vw - 80px)); display: grid;
    grid-template-rows: auto auto minmax(0, 1fr); gap: 8px; padding: 14px; border-radius: 10px; background: #17191e; border: 1px solid #343946;
    box-shadow: 0 10px 30px rgb(0 0 0 / .5); color: #e8eaee; font: 13px -apple-system, 'Segoe UI', sans-serif; }
  .hx-favs h3 { margin: 0; font-size: 15px; } .hx-favs input { height: 30px; padding: 0 8px; border-radius: 6px; border: 1px solid #343946; background: #0e1014; color: #fff; }
  .hx-favs .list { overflow: auto; display: grid; gap: 4px; align-content: start; }
  .hx-favs .list button { text-align: left; padding: 8px 10px; border-radius: 6px; background: #20232a; color: #e8eaee; }
  .hx-favs .list button:hover { background: #2c3240; } .hx-favs .list small { color: #8d93a0; margin-left: 6px; }
  .hx-tempo small { display: block; margin-top: 8px; color: #8d93a0; font-size: 11px; line-height: 1.4; }
  .t3v > .tray { display: grid !important; grid-template-rows: auto !important; overflow-y: auto; }   /* (the demo hides it) */
  .t3v .tray > :not(.hx-t3) { display: none !important; }
  .hx-t3 { display: grid; gap: 10px; align-content: start; font: 13px -apple-system, 'Segoe UI', sans-serif; color: #e8eaee; }
  .hx-t3 > b { font-size: 16px; font-weight: 600; } .hx-t3 p { margin: 0; color: #9aa2b4; line-height: 1.45; } .hx-t3 .dim { color: #6b7180; }
  .hx-t3 .row { display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: 8px; align-items: center; padding: 8px 10px;
    border-radius: 8px; background: #1d2026; } .hx-t3 .row span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .hx-t3 .row button { height: 28px; padding: 0 10px; border-radius: 6px; border: 1px solid #343946; background: #2a3040; color: #fff; font-weight: 600; }
  .hx-t3 .row button:hover { border-color: #687344; } .hx-t3 .row button:disabled { opacity: .45; }
  .hx-t3 .acts { display: flex; gap: 6px; } .hx-t3 .row button.alt { background: #20232a; }
  .hx-scan { display: grid; gap: 6px; margin: 8px 10px 0; } .hx-scan small { color: #8d93a0; font-size: 11.5px; line-height: 1.4; }
  .hx-scan button { justify-self: start; height: 28px; padding: 0 10px; border-radius: 6px; border: 1px solid #343946; background: #20232a; color: #e8eaee; font-weight: 600; }
  .hx-scan button:hover { border-color: #687344; } .hx-t3 .link { justify-self: start; color: #9fb25a; padding: 0; }
  .hx-shade { position: fixed; inset: 0; z-index: 14000; background: rgb(0 0 0 / .45); display: grid; place-items: center; }
  .hx-rename { width: min(420px, calc(100vw - 40px)); box-sizing: border-box; display: grid; grid-template-columns: minmax(0, 1fr); white-space: normal; gap: 10px; padding: 18px; border-radius: 12px; background: #17191e;
    border: 1px solid #343946; box-shadow: 0 16px 40px rgb(0 0 0 / .5); color: #e8eaee; font: 13px -apple-system, 'Segoe UI', sans-serif; }
  .hx-rename > div { position: static; display: block; white-space: normal; min-width: 0; }
  .hx-rename .t { margin: 0; font-size: 15px; font-weight: 600; } .hx-rename .hx-note { margin: 0; color: #8d93a0; font-size: 12px; line-height: 1.45; white-space: normal !important; overflow-wrap: anywhere; text-overflow: clip !important; overflow: visible !important; }
  .hx-rename > .btns { display: flex; }
  .hx-menu button.danger { color: #ff8a7a; }
  .hx-slots { width: min(560px, calc(100vw - 20px)) !important; max-height: calc(100dvh - 40px); }
  .hx-slots .sg { display: grid; grid-template-columns: repeat(auto-fill, minmax(58px, 1fr)); gap: 4px; overflow-y: auto; max-height: 52vh; padding: 2px; }
  .hx-slots .sg button { height: 44px; border-radius: 7px; display: grid; align-content: center; justify-items: start; padding: 0 6px; min-width: 0; text-align: left;
    border: 1px dashed #3a3f4b; background: transparent; color: #cfd3da; }
  .hx-slots .sg button i { font-style: normal; font-size: 12px; font-weight: 700; } .hx-slots .sg button span { font-size: 9.5px; color: #c8ccd6; width: 100%;
    overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .hx-slots .sg .u { border-style: solid; } .hx-slots .sg .cap { background: rgb(176 112 224 / .2); border-color: rgb(176 112 224 / .55); }
  .hx-slots .sg .ir { background: rgb(226 72 140 / .16); border-color: rgb(226 72 140 / .5); }
  .hx-slots .sg .me { outline: 2px solid #f0c94a; outline-offset: -2px; }
  .hx-slots .sg .f:hover, .hx-slots .sg .u:hover { border-color: #9fb25a; }
  .hx-slots .sk { display: flex; gap: 6px; align-items: center; flex-wrap: wrap; } .hx-slots .k { width: 12px; height: 12px; border-radius: 3px; display: inline-block; margin-left: 6px; }
  .hx-slots .k.f { border: 1px dashed #6a7080; } .hx-slots .k.cap { background: rgb(176 112 224 / .5); } .hx-slots .k.ir { background: rgb(226 72 140 / .45); }
  .hx-slots .k.me { outline: 2px solid #f0c94a; outline-offset: -2px; }
  .hx-rename .hx-qr { justify-self: center; padding: 10px; border-radius: 12px; background: #fff; line-height: 0; }
  .hx-rename .hx-qr img { width: 196px; height: 196px; image-rendering: pixelated; }
  .hx-rename input[readonly] { font: 600 13px ui-monospace, Menlo, monospace; }
  .hx-rename input:not([type]) { width: 100%; box-sizing: border-box; height: 34px; padding: 0 10px; border-radius: 7px; border: 1px solid #343946; background: #0e1014; color: #fff; font: 600 14px -apple-system, sans-serif; }
  .hx-rename .fl { display: flex; gap: 8px; align-items: center; color: #cfd3da; } .hx-rename .fl[hidden] { display: none; }
  .hx-rename .btns { display: flex; justify-content: flex-end; gap: 8px; }
  .hx-rename .btns button { height: 32px; padding: 0 14px; border-radius: 7px; border: 1px solid #343946; background: #20232a; color: #f5f6f7; font-weight: 600; }
  .hx-rename .btns .go { background: #5b4bb0; border-color: #6f5ed0; }
  .tile.hx-st::before { content: 'STEREO'; position: absolute; top: 6px; right: 6px; padding: 0 4px; border-radius: 3px; z-index: 2;
    background: rgb(255 255 255 / .14); color: #e8eaee; font: 700 9px/1.6 -apple-system, 'Segoe UI', sans-serif; letter-spacing: .04em; }
  .hx-tmode { height: 34px; display: inline-flex; align-items: center; gap: 6px; padding: 0 10px; margin-right: 6px; border-radius: 8px;
    background: #1b1e24; border: 1px solid #343946; color: #cfd3da; font: 600 12px -apple-system, 'Segoe UI', sans-serif; cursor: pointer; }
  .hx-tmode[hidden] { display: none; } .hx-tmode:hover { border-color: #687344; color: #fff; }
  .hx-tmode svg { width: 15px; height: 15px; fill: none; stroke: currentColor; stroke-width: 1.4; stroke-linecap: round; stroke-linejoin: round; }
  .tile.hx-no-ir { outline: 2px solid #f0b429; outline-offset: -2px; }
  /* the tile's light is its on/off switch */
  .tile .led.hx-pow { cursor: pointer; z-index: 3; width: 10px; height: 10px; top: 9px; left: 9px; }
  .tile .led.hx-pow::before { content: ''; position: absolute; inset: -9px; border-radius: 50%; }
  .tile .led.hx-pow:hover { outline: 2px solid rgb(255 255 255 / .55); outline-offset: 3px; }
  .tile .led.hx-pow.off:hover { outline-color: rgb(255 255 255 / .35); }
  /* Classic+ and the rig stage hide the light; there it comes back as the switch only */
  .lay-classicplus .tile .led.hx-pow, .lay-stage .tile.gear .led.hx-pow { display: block; position: absolute; }
  .lay-classicplus .tile .led.hx-pow { top: 6px; left: 6px; }
  .lay-stage .tile.gear .strip .led.hx-pow { display: inline-block; position: relative; top: auto; left: auto; vertical-align: 0; margin: 0 7px 0 0; width: 8px; height: 8px; }
  .lay-stage .tile.gear .strip:has(.hx-pow)::before { display: none; }
  .tile.hx-no-ir::after { content: 'No IR'; position: absolute; top: 6px; right: 6px; padding: 1px 6px; border-radius: 4px;
    background: #f0b429; color: #17191e; font: 700 10px/1.5 -apple-system, 'Segoe UI', sans-serif; letter-spacing: .02em; }
</style>
<script>
(() => {
  let version = -1, failed = 0, shown = null, marking = false;
  // An IR block whose IR slot is empty on the Floor gets a "No IR" badge (HX Edit warns about it only at a save). Only
  // once HX Edit's IR list has been read (state.irs not empty): before that nothing is marked.
  const IR_MODEL = /^HD2_ImpulseResponse\d{3,4}[A-Za-z]*$/;
  function markIrs() {
    marking = false;
    const s = shown, used = new Set(((s && s.irs) || []).map(i => i.slot)), known = used.size > 0;
    document.querySelectorAll('.tile.hx-no-ir').forEach(t => { t.classList.remove('hx-no-ir'); if (t.dataset.hxTitle) { t.title = t.dataset.hxTitle; delete t.dataset.hxTitle; } });
    document.querySelectorAll('.tile.hx-st').forEach(t => t.classList.remove('hx-st'));
    for (const b of (s && s.blocks) || []) {
      if (!b.stereo) continue;
      const tile = document.querySelector('button.tile[data-dsp="' + b.dsp + '"][data-id="' + b.id + '"]');
      if (tile) tile.classList.add('hx-st');
    }
    if (!s || !known) return;
    for (const b of s.blocks || []) {
      if (!IR_MODEL.test(String(b.model)) || !Number.isInteger(b.slot) || used.has(b.slot)) continue;
      const tile = document.querySelector('button.tile[data-dsp="' + b.dsp + '"][data-id="' + b.id + '"]');
      if (!tile) continue;
      tile.classList.add('hx-no-ir');
      tile.dataset.hxTitle = tile.title;
      tile.title = 'No IR in slot ' + b.slot + ' on the Floor: pick one from the IRs drawer';
    }
  }
  const scheduleMark = () => { if (!marking) { marking = true; requestAnimationFrame(markIrs); requestAnimationFrame(showTempoMode); } };
  // Which tempo the Floor follows now (its Tempo setting: per snapshot, per preset or global), beside the tempo box
  const TEMPO_MODES = [
    ['Snapshot', 'Per snapshot: each snapshot keeps its own tempo', '<svg viewBox="0 0 16 16"><rect x="2" y="4.5" width="12" height="9" rx="2"/><path d="M5.5 4.5 6.6 2.5h2.8l1.1 2"/><circle cx="8" cy="9" r="2.3"/></svg>'],
    ['Preset', 'Per preset: one tempo for the whole preset', '<svg viewBox="0 0 16 16"><path d="M4 1.8h5.2L12.5 5v9.2H4z"/><path d="M9 1.8V5h3.5"/><path d="M6 8.5h4.5M6 11h4.5"/></svg>'],
    ['Global', 'Global: one tempo for every preset', '<svg viewBox="0 0 16 16"><circle cx="8" cy="8" r="6"/><path d="M2 8h12M8 2c2 2 2 10 0 12M8 2c-2 2-2 10 0 12"/></svg>']];
  let tempoModeShown = -2, tempoModePending = null;
  function showTempoMode() {
    const box = document.getElementById('tempo');
    if (!box) return;
    let chip = document.getElementById('hxTempoMode');
    if (!chip) {
      chip = document.createElement('button'); chip.id = 'hxTempoMode'; chip.className = 'hx-tmode'; chip.type = 'button';
      chip.onclick = event => { event.stopPropagation(); box.click(); };
      box.before(chip);
    }
    // (a mode just clicked shows at once; HX Edit's reading takes over once it agrees, or after 5 s)
    let mode = shown && Number.isInteger(shown.tempoMode) ? shown.tempoMode : null;
    if (tempoModePending) {
      if (mode === tempoModePending.mode || Date.now() - tempoModePending.at > 5000) tempoModePending = null;
      else mode = tempoModePending.mode;
    }
    chip.hidden = box.hidden || mode === null;
    if (mode === tempoModeShown) return;
    tempoModeShown = mode;
    if (mode === null) return;
    const [label, words, icon] = TEMPO_MODES[mode];
    chip.innerHTML = icon + '<span></span>'; chip.lastChild.textContent = label;
    chip.title = 'Tempo: ' + words + '. Click to change it.';
  }
  window.hxTempoModePicked = mode => { tempoModePending = {mode, at: Date.now()}; tempoModeShown = -2; showTempoMode(); setTimeout(showTempoMode, 5200); };
  const label = () => document.querySelector('.demo-label');
  // TONE3000's tray on the Mac: what was downloaded on the site this session (each one already in the NAM library),
  // with Put on the Floor. The preview tray of the Windows build is hidden (no preview in the Mac beta).
  let toneItems = [], toneShown = '', toneTrial = null, toneBusy = false, toneHeld = '', scanNow = null, usageNow = [];
  fetch('/api/boot').then(r => r.json()).then(ms => { const u = ms.find(m => m.type === 'usage'); if (u) usageNow = u.usage || []; }).catch(() => {});
  // "Used by" for every preset of a setlist: read once, each preset opened in turn (Floor slots view)
  function drawScan() {
    const head = [...document.querySelectorAll('h5')].find(h => h.textContent.trim() === 'Used by');
    const old = document.querySelector('.hx-scan');
    if (!head) { if (old) old.remove(); return; }
    let box = old;
    if (!box) {
      box = document.createElement('div'); box.className = 'hx-scan';
      let last = head;
      while (last.nextElementSibling && last.nextElementSibling.tagName === 'BUTTON') last = last.nextElementSibling;
      last.after(box);
    }
    const key = JSON.stringify(scanNow);
    if (box.dataset.key === key) return;
    box.dataset.key = key; box.replaceChildren();
    const ask = (name, value) => window.chrome.webview.postMessage(JSON.stringify({name, value}));
    const b = document.createElement('button');
    if (scanNow) {
      b.textContent = 'Stop reading'; b.onclick = () => ask('scanSetlist', {stop: true});
      const p = document.createElement('small'); p.textContent = 'Setlist ' + (scanNow.setlist + 1) + ': ' + scanNow.done + ' of ' + scanNow.of;
      box.append(p, b);
      return;
    }
    b.textContent = 'Read a setlist…';
    b.title = 'Open every preset of a setlist once, so "Used by" knows which slots each one uses';
    b.onclick = event => {
      event.stopPropagation();
      document.querySelectorAll('.hx-menu').forEach(m => m.remove());
      const names = (shown && shown.setlists && shown.setlists.names) || [];
      const menu = document.createElement('div'); menu.className = 'hx-menu';
      const r = b.getBoundingClientRect();
      menu.style.left = r.left + 'px'; menu.style.top = (r.bottom + 4) + 'px';
      if (!names.length) { const x = document.createElement('button'); x.disabled = true; x.textContent = 'Open the Presets list once first'; menu.append(x); }
      names.forEach((name, i) => {
        const x = document.createElement('button'); x.textContent = (i + 1) + '  ' + name;
        x.onclick = () => {
          menu.remove();
          if (!confirm('Read all 128 presets of "' + name + '"?\n\nEach preset is opened in turn on the Floor (it switches presets, about two minutes), then the preset you have open now comes back. Nothing is changed or saved. Unsaved changes must be saved first.')) return;
          ask('scanSetlist', {setlist: i});
        };
        menu.append(x);
      });
      document.body.append(menu);
      setTimeout(() => document.addEventListener('click', () => menu.remove(), {once: true}), 0);
    };
    const hint = document.createElement('small'); hint.textContent = 'Only presets opened here are known. Read a whole setlist once:';
    box.append(hint, b);
  }
  new MutationObserver(() => { if ([...document.querySelectorAll('h5')].some(h => h.textContent.trim() === 'Used by') && !document.querySelector('.hx-scan')) drawScan(); })
    .observe(document.documentElement, {childList: true, subtree: true});
  function drawToneList(force) {
    const tray = document.querySelector('.t3v .tray');
    if (!tray) { toneShown = ''; return; }
    let box = tray.querySelector('.hx-t3');
    const key = JSON.stringify([toneItems, toneTrial, toneBusy, toneHeld]);
    if (box && key === toneShown && !force) return;
    toneShown = key;
    if (!box) { box = document.createElement('div'); box.className = 'hx-t3'; tray.prepend(box); }
    box.replaceChildren();
    const h = document.createElement('b'); h.textContent = 'From TONE3000';
    const note = document.createElement('p');
    note.textContent = 'Sign in on the site, open a tone and use its Download button. Each .nam goes into your NAM library on this Mac. Select a block in the chain first to preview one on it.';
    box.append(h, note);
    const ask = (name, value) => window.chrome.webview.postMessage(JSON.stringify({name, value}));
    if (toneHeld) {
      const q = document.createElement('div'); q.className = 'row';
      const w = document.createElement('span'); w.textContent = 'Slot 128 holds ' + toneHeld + '. Replace it to preview?'; w.style.whiteSpace = 'normal';
      const go = document.createElement('button'); go.textContent = 'Replace it and preview';
      go.onclick = () => { if (confirm('Replace what is in slot 128 (' + toneHeld + ')? It is taken off the Floor for good.')) ask('levels', {do: 'replace', arg: 128}); };
      q.append(w, go); box.append(q);
    }
    if (!toneItems.length) {
      const empty = document.createElement('p'); empty.className = 'dim'; empty.textContent = 'Nothing downloaded yet.'; box.append(empty);
    }
    for (const item of toneItems) {
      const row = document.createElement('div'); row.className = 'row';
      const name = document.createElement('span'); name.textContent = item.name;
      const put = document.createElement('button'); put.textContent = 'Put on the Floor';
      put.title = 'Load it into the lowest free slot of the Floor (and onto the selected block, if one is selected)';
      put.onclick = () => ask('levels', {do: 'load', arg: item.id});
      const playing = toneTrial === item.id, hear = document.createElement('button');
      hear.className = 'alt'; hear.textContent = playing ? 'End preview' : 'Preview';
      hear.title = playing ? 'Put the block back as it was' : 'Hear it on the selected block from slot 128. Nothing is kept until you put it on the Floor.';
      hear.disabled = toneBusy || (!!toneTrial && !playing);
      hear.onclick = () => ask('levels', playing ? {do: 'end'} : {do: 'pick', arg: item.id});
      put.disabled = toneBusy || playing;
      const acts = document.createElement('span'); acts.className = 'acts'; acts.append(hear, put);
      row.append(name, acts); box.append(row);
    }
    const home = document.createElement('button'); home.className = 'link'; home.textContent = 'TONE3000 home page';
    home.onclick = () => ask('tray', {do: 'source'});
    box.append(home);
  }
  new MutationObserver(() => { const tray = document.querySelector('.t3v .tray'); if (tray && !tray.querySelector('.hx-t3')) drawToneList(true); })
    .observe(document.documentElement, {childList: true, subtree: true});
  async function poll() {
    try {
      const response = await fetch('/api/live?since=' + version, {cache: 'no-store'});
      const reply = await response.json();
      failed = 0;
      if (reply.version !== version) {
        version = reply.version;
        for (const message of reply.messages || []) {
          if (message.type === 'hxTone') { toneItems = message.items || []; toneTrial = message.trial || null; toneBusy = !!message.busy; toneHeld = message.held || ''; drawToneList(); continue; }
          if (message.type === 'hxScan') { scanNow = message.scan || null; drawScan(); continue; }
          if (message.type === 'usage') usageNow = Array.isArray(message.usage) ? message.usage : [];
          if (message.type === 'state') shown = message.state;
          if (message.type === 'catalog') window.__hxCatalog = message.catalog;
          if (window.workbenchReceive) window.workbenchReceive(message);
        }
        scheduleMark();
      }
      const l = label();
      if (l) l.textContent = reply.connected ? 'LIVE FROM HX EDIT · BETA'
                                             : 'WAITING FOR HX EDIT… (open a preset in HX Edit)';
    } catch (_) {
      failed++;
      const l = label();
      if (l && failed > 3) l.textContent = 'HX EDIT UNBOUND HAS STOPPED · close this tab';
    }
    setTimeout(poll, 300);
  }
  document.addEventListener('DOMContentLoaded', () => {
    setTimeout(poll, 300);
    // Tempo: the top bar's tempo opens a box to type it (30-240) or tap it; the preset's tempo is written as HX Edit's
    // own tempo box writes it. Which tempo it is (per snapshot, per preset, global) stays HX Edit's own setting.
    const tempoBox = document.getElementById('tempo');
    if (tempoBox) {
      let pop = null, taps = [];
      const close = () => { if (pop) { pop.remove(); pop = null; taps = []; } };
      const sendTempo = bpm => {
        if (!Number.isFinite(bpm)) return;
        bpm = Math.round(Math.min(240, Math.max(30, bpm)) * 10) / 10;
        window.chrome.webview.postMessage(JSON.stringify({name: 'tempo', value: bpm}));
        const v = document.getElementById('tempoValue'); if (v) v.textContent = bpm.toFixed(1);
        return bpm;
      };
      tempoBox.title = 'Tempo: click to type it or tap it';
      tempoBox.addEventListener('click', event => {
        event.stopPropagation();
        if (pop) { close(); return; }
        const r = tempoBox.getBoundingClientRect();
        pop = document.createElement('div'); pop.className = 'hx-tempo';
        pop.style.top = (r.bottom + 6) + 'px'; pop.style.left = Math.max(8, r.right - 220) + 'px';
        const now = parseFloat((document.getElementById('tempoValue') || {}).textContent) || 120;
        pop.innerHTML = '<label>Tempo (BPM)</label><div class="row"><input type="number" min="30" max="240" step="0.1"><button class="set">Set</button></div>' +
                        '<button class="tap">Tap</button><div class="modes"><button data-m="0">Per Snapshot</button><button data-m="1">Per Preset</button><button data-m="2">Global</button></div>';
        const markMode = m => pop && pop.querySelectorAll('.modes button').forEach(b => b.classList.toggle('on', Number(b.dataset.m) === m));
        markMode(shown && shown.tempoMode);
        pop.querySelectorAll('.modes button').forEach(b => b.onclick = e => {
          e.stopPropagation(); const m = Number(b.dataset.m);
          window.chrome.webview.postMessage(JSON.stringify({name: 'tempoMode', value: m})); markMode(m); window.hxTempoModePicked(m);
        });
        const input = pop.querySelector('input'); input.value = now.toFixed(1);
        pop.querySelector('.set').onclick = () => { sendTempo(parseFloat(input.value)); close(); };
        input.onkeydown = e => { if (e.key === 'Enter') { sendTempo(parseFloat(input.value)); close(); } if (e.key === 'Escape') close(); };
        pop.querySelector('.tap').onclick = e => {
          e.stopPropagation();
          const t = performance.now();
          if (taps.length && t - taps[taps.length - 1] > 2000) taps = [];
          taps.push(t); taps = taps.slice(-6);
          if (taps.length >= 2) {
            const gaps = taps.slice(1).map((v, i) => v - taps[i]), avg = gaps.reduce((a, b) => a + b, 0) / gaps.length;
            const bpm = sendTempo(60000 / avg); if (bpm) input.value = bpm.toFixed(1);
          }
        };
        pop.addEventListener('click', e => e.stopPropagation());
        document.body.append(pop); input.focus(); input.select();
      });
      document.addEventListener('click', close);
    }
    fetch('/api/boot').then(r => r.json()).then(ms => { const c = ms.find(m => m.type === 'catalog'); if (c) window.__hxCatalog = c.catalog; }).catch(() => {});
    const post = (name, value) => window.chrome.webview.postMessage(JSON.stringify({name, value}));
    const say = text => window.workbenchReceive && window.workbenchReceive({type: 'notice', text});
    const placeOfPicker = () => {
      // The picker opened on an empty place shows "Path N · lane A|B · place M": that place, else null
      const panel = document.querySelector('.insp.pick');
      const m = panel && /Path (\d) · lane ([AB]) · place (\d)/.exec(panel.textContent || '');
      if (m) return {dsp: Number(m[1]) - 1, lane: m[2] === 'B' ? 1 : 0, place: Number(m[3]) - 1};
      // (Classic+'s Edit tab: its picker is for the empty place the page is picking for)
      try { if (picking && typeof picking === 'object' && Number.isInteger(picking.place)) return {dsp: picking.dsp, lane: picking.lane, place: picking.place}; } catch (_) {}
      return null;
    };
    const selectedBlock = () => shown && shown.selected && /^block/.test(shown.selected.id) ? shown.selected : null;
    const firstFreeAfter = sel => {
      const b = (shown.blocks || []).find(x => x.dsp === sel.dsp && x.id === sel.id); if (!b) return null;
      const taken = p => (shown.blocks || []).some(x => x.dsp === b.dsp && /^block/.test(x.id) && x.path === b.path && x.position === p);
      for (let p = b.position + 1; p <= 7; p++) if (!taken(p)) return {dsp: b.dsp, lane: b.path, place: p};
      for (let p = b.position - 1; p >= 0; p--) if (!taken(p)) return {dsp: b.dsp, lane: b.path, place: p};
      return null;
    };
    // Cmd+C / Cmd+V: a block of the chain, as HX Edit's own (outside text boxes)
    window.addEventListener('keydown', event => {
      if (!(event.metaKey || event.ctrlKey) || event.shiftKey || event.altKey) return;
      const t = event.target; if (t && (t.tagName === 'INPUT' || t.tagName === 'TEXTAREA' || t.isContentEditable)) return;
      const key = String(event.key).toLowerCase();
      if (key === 'c') {
        const sel = selectedBlock(); if (!sel) return;
        event.preventDefault(); post('blockCopy', {dsp: sel.dsp, id: sel.id});
      } else if (key === 'v') {
        event.preventDefault();
        const where = placeOfPicker() || (selectedBlock() && firstFreeAfter(selectedBlock()));
        if (!where) { say('Paste needs an empty place: click a + first.'); return; }
        post('blockPaste', where);
      }
    }, true);
    // Presets list: right-click a preset for Copy / Paste here (the copy is saved into that place, replacing it)
    let copied = null, menu = null;
    const closeMenu = () => { if (menu) { menu.remove(); menu = null; } };
    document.addEventListener('click', closeMenu);
    document.addEventListener('contextmenu', event => {
      const row = event.target.closest && event.target.closest('button.prow');
      if (!row || !shown) return;
      event.preventDefault(); closeMenu();
      const number = parseInt((row.querySelector('.num') || {}).textContent, 10);
      const setlist = shown.looking && shown.looking.state === 'ok' ? shown.looking.setlist : (shown.preset || {}).setlist;
      if (!Number.isInteger(number) || !Number.isInteger(setlist)) return;
      const label = String(number).padStart(3, '0') + ' ' + ((row.textContent || '').replace(/^\s*\d+/, '').trim());
      menu = document.createElement('div'); menu.className = 'hx-menu';
      menu.style.left = Math.min(event.clientX, innerWidth - 220) + 'px'; menu.style.top = Math.min(event.clientY, innerHeight - 100) + 'px';
      const copyB = document.createElement('button'); copyB.textContent = 'Copy ' + label;
      copyB.onclick = () => { copied = {setlist, number, label}; closeMenu(); say('Copied ' + label + '. Right-click another preset to paste it there.'); };
      const pasteB = document.createElement('button');
      pasteB.textContent = copied ? 'Paste ' + copied.label + ' here' : 'Paste here'; pasteB.disabled = !copied || (copied.setlist === setlist && copied.number === number);
      pasteB.onclick = () => {
        closeMenu();
        if (!confirm('Replace "' + label + '" on the Floor with a copy of "' + copied.label + '"?\n\nThe copy is loaded and saved into that place. If the copy is the preset you are editing, its unsaved changes are saved there too.')) return;
        post('presetCopy', {from: {setlist: copied.setlist, number: copied.number}, to: {setlist, number}});
      };
      menu.append(copyB, pasteB); document.body.append(menu);
    });
    // Rename: a capture or an IR on the Floor (right-click it in the Captures or IRs drawer), or a capture of the library
    // (its Rename… button). The Floor keeps what the slot holds; only its name changes.
    const renameBox = (title, current, note, floorLine) => new Promise(done => {
      const shade = document.createElement('div'); shade.className = 'hx-shade';
      const box = document.createElement('div'); box.className = 'hx-rename';
      box.innerHTML = '<div class="t"></div><input maxlength="60"><div class="hx-note"></div><label class="fl" hidden><input type="checkbox" checked> <span></span></label><div class="btns"><button class="no">Cancel</button><button class="go">Rename</button></div>';
      box.querySelector('.t').textContent = title;
      const input = box.querySelector('input:not([type])'); input.value = current;
      box.querySelector('.hx-note').textContent = note;
      const fl = box.querySelector('.fl'), check = fl.querySelector('input');
      if (floorLine) { fl.hidden = false; fl.querySelector('span').textContent = floorLine; }
      const end = ok => { shade.remove(); done(ok && input.value.trim() ? {name: input.value.trim(), floor: !!floorLine && check.checked} : null); };
      box.querySelector('.no').onclick = () => end(false); box.querySelector('.go').onclick = () => end(true);
      input.onkeydown = e => { if (e.key === 'Enter') end(true); if (e.key === 'Escape') end(false); e.stopPropagation(); };
      shade.onclick = e => { if (e.target === shade) end(false); };
      shade.append(box); document.body.append(shade); input.focus(); input.select();
    });
    const FLOOR_NOTE = 'Up to 31 plain characters on the Floor. A longer name is shortened in the middle.';
    window.hxRenameCapture = async row => {
      const slots = row.irSlots || [];
      const got = await renameBox('Rename capture', row.name, 'The name in your library on this Mac.',
        slots.length ? 'Also rename it on the Floor (slot ' + slots[0] + ')' : '');
      if (got) post('libRename', {id: row.id, name: got.name, floor: got.floor});
    };
    // A capture or an IR on the Floor (the Captures and IRs drawers): right-click, or hold it on a touch screen
    const slotOfRow = row => { const m = row && /\((?:IR )?slot (\d+)\)\s*$/i.exec(row.title || ''); return m ? Number(m[1]) : null; };
    const usersOf = slot => usageNow.filter(u => (u.slots || []).includes(slot)).map(u => String(u.preset).padStart(3, '0') + ' ' + (u.name || ''));
    function slotMenu(row, x, y) {
      const slot = slotOfRow(row);
      if (!slot) return;
      closeMenu();
      const name = (row.querySelector('b') || {}).textContent || '';
      menu = document.createElement('div'); menu.className = 'hx-menu';
      menu.style.left = Math.max(8, Math.min(x, innerWidth - 230)) + 'px'; menu.style.top = Math.max(8, Math.min(y, innerHeight - 110)) + 'px';
      const b = document.createElement('button'); b.textContent = 'Rename on the Floor…';
      b.onclick = async () => {
        closeMenu();
        const got = await renameBox('Rename slot ' + slot + ' on the Floor', name, FLOOR_NOTE + ' Presets using this slot keep working.');
        if (got) post('irRename', {slot, name: got.name});
      };
      const c = document.createElement('button'); c.textContent = 'Clear from the Floor…'; c.className = 'danger';
      c.onclick = () => {
        closeMenu();
        const users = usersOf(slot);
        const who = users.length ? '\n\nPresets known to use slot ' + slot + ' (they will play nothing there):\n' + users.slice(0, 8).join('\n') + (users.length > 8 ? '\n…and ' + (users.length - 8) + ' more' : '')
          : '\n\nNo preset opened in this editor uses it. (Library > Floor slots > Read a setlist checks them all.)';
        if (confirm('Clear slot ' + slot + ' (' + name + ') from the Floor?\n\nIt is taken off the Floor for good. A capture that is in your library can be put back later.' + who)) post('clear', {slots: [slot]});
      };
      menu.append(b, c); document.body.append(menu);
      setTimeout(() => document.addEventListener('click', closeMenu, {once: true}), 0);
    }
    document.addEventListener('contextmenu', event => {
      const row = event.target.closest && event.target.closest('button.caprow');
      if (!slotOfRow(row)) return;
      event.preventDefault(); slotMenu(row, event.clientX, event.clientY);
    });
    let holdTimer = null, held = false;
    document.addEventListener('pointerdown', event => {
      const row = event.pointerType !== 'mouse' && event.target.closest && event.target.closest('button.caprow');
      if (!slotOfRow(row)) return;
      held = false; clearTimeout(holdTimer);
      holdTimer = setTimeout(() => { held = true; slotMenu(row, event.clientX, event.clientY); }, 480);
    });
    for (const e of ['pointerup', 'pointercancel', 'pointermove']) document.addEventListener(e, ev => { if (e !== 'pointermove' || Math.abs(ev.movementX) + Math.abs(ev.movementY) > 6) clearTimeout(holdTimer); });
    document.addEventListener('click', event => { if (held && event.target.closest && event.target.closest('button.caprow')) { event.stopPropagation(); event.preventDefault(); held = false; } }, true);
    // Put a capture of the library into a slot of your choosing (an empty one, or one to replace)
    window.hxSlotPicker = row => {
      document.querySelectorAll('.hx-shade').forEach(x => x.remove());
      const shade = document.createElement('div'); shade.className = 'hx-shade';
      const box = document.createElement('div'); box.className = 'hx-rename hx-slots';
      const t = document.createElement('div'); t.className = 't'; t.textContent = 'Put ' + row.name + ' in slot…';
      const note = document.createElement('div'); note.className = 'hx-note';
      note.textContent = 'Tap an empty slot, or a used one to replace what is in it. Slot 128 is kept for previews.';
      const grid = document.createElement('div'); grid.className = 'sg';
      const used = new Map();
      for (const c of (shown && shown.captures) || []) used.set(c.slot, {name: c.name, kind: 'cap'});
      for (const i of (shown && shown.irs) || []) if (!used.has(i.slot)) used.set(i.slot, {name: i.name, kind: 'ir'});
      for (let slot = 1; slot <= 127; slot++) {
        const u = used.get(slot), b = document.createElement('button');
        b.className = u ? 'u ' + u.kind : 'f'; b.title = 'Slot ' + slot + (u ? ': ' + u.name : ' (empty)');
        const n = document.createElement('i'); n.textContent = slot; b.append(n);
        if (u) { const w = document.createElement('span'); w.textContent = u.name; b.append(w); }
        if ((row.irSlots || []).includes(slot)) b.classList.add('me');
        b.onclick = () => {
          if (u) {
            const users = usersOf(slot);
            if (!confirm('Replace ' + u.name + ' in slot ' + slot + ' with ' + row.name + '?\n\nWhat is there now is taken off the Floor for good.' + (users.length ? '\n\nPresets known to use slot ' + slot + ' will play ' + row.name + ' instead:\n' + users.slice(0, 8).join('\n') : ''))) return;
          }
          shade.remove();
          post('levels', {do: 'load', arg: row.id, slot, replace: !!u});
        };
        grid.append(b);
      }
      const key = document.createElement('div'); key.className = 'hx-note sk';
      key.innerHTML = '<span class="k f"></span>empty <span class="k cap"></span>capture <span class="k ir"></span>IR <span class="k me"></span>this capture';
      const btns = document.createElement('div'); btns.className = 'btns';
      const no = document.createElement('button'); no.className = 'no'; no.textContent = 'Cancel'; no.onclick = () => shade.remove(); btns.append(no);
      box.append(t, note, grid, key, btns); shade.append(box); document.body.append(shade);
      shade.onclick = e => { if (e.target === shade) shade.remove(); };
    };
    // A phone's chain: each path's blocks four to a row, wrapping, lane B under lane A, the input and output as chips,
    // and "+" for the next empty place. Built from the Workbench's own chain (kept off screen): a tap there is a tap on
    // the real tile or place, so selecting, adding and the panel below work exactly as they do on the Mac.
    const phone = matchMedia('(max-width: 700px), (max-height: 500px) and (pointer: coarse)');
    let pchainKey = '', pchainQueued = false;
    let phonePath = 0, phoneSel = '';
    function showPhonePath() {
      // A phone shows one path (one DSP) at a time; it follows the selected block to its path.
      const groups = [...document.querySelectorAll('.hx-pchain > .pgrp')];
      const at = groups.findIndex(g => g.dataset.sel);
      const sel = at >= 0 ? groups[at].dataset.sel : '';
      if (sel !== phoneSel) { phoneSel = sel; if (at >= 0) phonePath = at; }
      phonePath = Math.min(Math.max(0, phonePath), Math.max(0, groups.length - 1));
      groups.forEach((g, i) => {
        g.hidden = i !== phonePath;
        g.querySelectorAll('.pnav button').forEach(b => { b.disabled = (Number(b.dataset.dir) < 0 ? i <= 0 : i >= groups.length - 1); });
      });
    }
    function drawPhoneChain() {
      pchainQueued = false;
      const app = document.querySelector('.app'), board = document.querySelector('.app > .board');
      if (!app || !board) return;
      let box = document.querySelector('.hx-pchain');
      if (!box) { box = document.createElement('div'); box.className = 'hx-pchain'; board.after(box); }
      if (!phone.matches) return;
      const paths = [...board.querySelectorAll('.path')];
      const key = paths.map(p => p.innerText + '|' + [...p.querySelectorAll('.tile')].map(t => t.className + t.dataset.id + t.dataset.lane + t.dataset.place + (t.querySelector('img') || {}).src).join(',')).join('#');
      if (key === pchainKey) return;
      pchainKey = key;
      const keep = box.scrollTop;
      box.replaceChildren();
      const groups = [];
      for (const path of paths) {
        const grp = document.createElement('div'); grp.className = 'pgrp'; box.append(grp); groups.push(grp);
        if (path.querySelector('.tile.on')) grp.dataset.sel = (path.querySelector('.tile.on').dataset.id || '') + '|' + paths.indexOf(path);
        const tag = path.querySelector('.tag'), head = document.createElement('div'); head.className = 'ph';
        const name = document.createElement('b'); name.textContent = tag ? (tag.querySelector('b') || tag).textContent.trim() : 'Path';
        const sub = document.createElement('span'); sub.textContent = tag && tag.querySelector('small') ? tag.querySelector('small').textContent.trim() : '';
        head.append(name, sub);
        const meter = tag && tag.querySelector('.meter'); if (meter) head.append(meter.cloneNode(true));
        const ios = document.createElement('span'); ios.className = 'io';
        for (const t of path.querySelectorAll('.tile.io')) {
          const chip = document.createElement('button'); chip.className = t.classList.contains('on') ? 'on' : '';
          chip.textContent = (t.title || '').replace(/^(Input|Output): /, (m, w) => w === 'Input' ? 'In: ' : 'Out: ');
          chip.onclick = () => t.click(); ios.append(chip);
        }
        head.append(ios); grp.append(head);
        if (paths.length > 1) {      // (up and down: the other path, one at a time)
          const nav = document.createElement('span'); nav.className = 'pnav';
          for (const [dir, d, label] of [[-1, 'M3 9l4-4 4 4', 'Path above'], [1, 'M3 5l4 4 4-4', 'Path below']]) {
            const b = document.createElement('button'); b.type = 'button'; b.setAttribute('aria-label', label); b.dataset.dir = dir;
            b.innerHTML = '<svg viewBox="0 0 14 14"><path d="' + d + '"/></svg>';
            b.onclick = () => { phonePath = Math.min(paths.length - 1, Math.max(0, phonePath + dir)); showPhonePath(); };
            nav.append(b);
          }
          head.append(nav);
        }
        for (const lane of [0, 1]) {
          const tiles = [...path.querySelectorAll('.tile:not(.io)')].filter(t => Number(t.dataset.lane) === lane)
            .sort((a, b) => Number(a.dataset.place) - Number(b.dataset.place));
          const spots = [...path.querySelectorAll('.slot.spot:not(.offered)')].filter(t => Number(t.dataset.lane) === lane)
            .sort((a, b) => Number(a.dataset.place) - Number(b.dataset.place));
          if (lane === 1 && !tiles.length) continue;
          if (lane === 1) { const lt = document.createElement('div'); lt.className = 'lane-tag'; lt.textContent = 'LANE B'; grp.append(lt); }
          const row = document.createElement('div'); row.className = 'lane' + (lane ? ' b' : '');
          for (const t of tiles) {
            const x = document.createElement('button');
            x.className = 'pt' + (t.classList.contains('on') ? ' on' : '') + (t.classList.contains('off') ? ' off' : '');
            x.style.setProperty('--c', t.style.getPropertyValue('--c') || '120 120 140');
            const led = document.createElement('span'); led.className = 'led';
            const sw = t.querySelector('.led.hx-pow');
            if (sw) {      // (the light is the block's on/off switch, as on the Mac)
              led.classList.add('hx-pow'); led.title = sw.title; led.setAttribute('role', 'switch');
              led.setAttribute('aria-checked', t.classList.contains('off') ? 'false' : 'true');
              led.addEventListener('pointerdown', e => e.stopPropagation());
              led.onclick = e => { e.stopPropagation(); e.preventDefault(); sw.click(); };
            }
            const pic = t.querySelector('.pic'); const strip = t.querySelector('.strip');
            const label = document.createElement('b'); label.textContent = strip ? (strip.firstChild ? strip.firstChild.textContent : strip.textContent) : '';
            x.append(led);
            if (pic) { const c = pic.cloneNode(true); c.classList.add('pic'); x.append(c); } else x.append(document.createElement('span'));
            x.append(label);
            if (t.classList.contains('hx-st')) { const st = document.createElement('span'); st.className = 'st'; st.textContent = 'ST'; x.append(st); }
            x.title = t.title;
            // (tap: select it, as on the Mac; hold: its actions, moving it included)
            let held = null, fired = false;
            x.addEventListener('pointerdown', () => { fired = false; held = setTimeout(() => { fired = true; blockActions(t); }, 450); });
            for (const e of ['pointerup', 'pointerleave', 'pointercancel']) x.addEventListener(e, () => clearTimeout(held));
            x.addEventListener('contextmenu', e => e.preventDefault());
            x.onclick = () => { if (!fired) t.click(); };
            row.append(x);
          }
          // (the next empty place after the last block, else the first empty one)
          const last = tiles.length ? Number(tiles[tiles.length - 1].dataset.place) : -1;
          const spot = spots.find(s => Number(s.dataset.place) > last) || spots[0];
          if (spot) {
            const add = document.createElement('button'); add.className = 'pt add'; add.innerHTML = '+<small>Add</small>';
            add.title = spot.title; add.onclick = () => spot.click(); row.append(add);
          }
          grp.append(row);
        }
      }
      showPhonePath();
      box.scrollTop = keep;
    }
    // A block's actions on a phone (hold it): on or off, move it to an empty place, remove it
    function sheetBox(title) {
      document.querySelectorAll('.hx-sheet-shade').forEach(x => x.remove());
      const shade = document.createElement('div'); shade.className = 'hx-sheet-shade';
      const sheet = document.createElement('div'); sheet.className = 'hx-sheet';
      const h = document.createElement('div'); h.className = 'sh'; h.textContent = title;
      sheet.append(h); shade.append(sheet); document.body.append(shade);
      shade.onclick = e => { if (e.target === shade) shade.remove(); };
      return {shade, sheet};
    }
    // A block's actions: the phone's hold, a right-click on the Mac or iPad, or the tile's ⋯ button. The same list
    // everywhere: copy, paste a copy, on/off, its footswitch, a favorite in its place, move, its controls, remove.
    function blockItems(tile) {
      const dsp = Number(tile.dataset.dsp), id = tile.dataset.id, off = tile.classList.contains('off');
      const name = (tile.querySelector('.strip') || {}).firstChild ? tile.querySelector('.strip').firstChild.textContent : 'Block';
      const st = shown || {}, rows = st.assignAll || [];
      const fsRow = rows.find(r => r.dsp === dsp && r.id === id && r.key === '@enabled');
      const items = [
        {label: 'Copy', hint: '\u2318C', fn: () => { post('blockCopy', {dsp, id}); say('Copied ' + name + '. Pick an empty place to paste it (\u2318V, or Paste a copy here\u2026).'); }},
      ];
      if (st.clipboard) items.push({label: 'Paste a copy into\u2026', fn: () => movePicker(null, (d, lane, place) => post('blockPaste', {dsp: d, lane, place}), 'Paste the copied block into\u2026')});
      items.push({label: off ? 'Turn on' : 'Turn off (bypass)', fn: () => post('set', {dsp, id, key: '@enabled', value: off, phase: 'single'})});
      items.push({label: 'Footswitch' + (fsRow ? ': FS ' + fsRow.fs : '') + '\u2026', fn: () => fsPicker(dsp, id, name, fsRow ? fsRow.fs : null)});
      items.push({label: 'Save as favorite\u2026', fn: () => saveFavPicker(dsp, id, name)});
      if ((st.favorites || []).length) items.push({label: 'Replace with a favorite\u2026', fn: () => favPicker(dsp, id, name)});
      items.push({label: 'Move to\u2026', fn: () => movePicker(tile)});
      items.push({label: 'Bypass and controllers', fn: () => { try { panelTab = 'bypass'; shownPanel = ''; } catch (_) {} tile.click(); }});
      items.push({sep: true});
      items.push({label: 'Remove', danger: true, fn: () => { if (confirm('Remove ' + name + ' from the chain? Undo brings it back.')) post('remove', {dsp, id}); }});
      return {name, items};
    }
    function blockActions(tile) {
      const {name, items} = blockItems(tile);
      const {shade, sheet} = sheetBox(name);
      for (const it of items) {
        if (it.sep) continue;
        const b = document.createElement('button'); b.textContent = it.label; if (it.danger) b.className = 'danger';
        b.onclick = () => { shade.remove(); it.fn(); }; sheet.append(b);
      }
      const c = document.createElement('button'); c.className = 'quiet'; c.textContent = 'Cancel'; c.onclick = () => shade.remove(); sheet.append(c);
    }
    function blockMenu(tile, x, y) {
      closeMenu();
      const {name, items} = blockItems(tile);
      menu = document.createElement('div'); menu.className = 'hx-menu hx-bmenu';
      const h = document.createElement('div'); h.className = 'mh'; h.textContent = name; menu.append(h);
      for (const it of items) {
        if (it.sep) { const hr = document.createElement('hr'); menu.append(hr); continue; }
        const b = document.createElement('button'); if (it.danger) b.className = 'danger';
        b.textContent = it.label;
        if (it.hint) { const k = document.createElement('kbd'); k.textContent = it.hint; b.append(k); }
        b.onclick = e => { e.stopPropagation(); closeMenu(); it.fn(); };
        menu.append(b);
      }
      document.body.append(menu);
      const r = menu.getBoundingClientRect();
      menu.style.left = Math.max(8, Math.min(x, innerWidth - r.width - 8)) + 'px';
      menu.style.top = Math.max(8, Math.min(y, innerHeight - r.height - 8)) + 'px';
      setTimeout(() => document.addEventListener('click', closeMenu, {once: true}), 0);
    }
    window.hxBlockMenu = blockMenu;
    function fsPicker(dsp, id, name, now) {
      const {shade, sheet} = sheetBox('Footswitch for ' + name);
      const grid = document.createElement('div'); grid.className = 'mg fs';
      for (let n = 1; n <= 12; n++) {
        const b = document.createElement('button'); b.className = n === now ? 'full me' : 'free'; b.textContent = 'FS ' + n;
        b.onclick = () => { shade.remove(); post('assign', {dsp, id, field: 'fsIndex', value: n}); say(name + ' is on footswitch ' + n + '.'); };
        grid.append(b);
      }
      sheet.append(grid);
      const row = ((shown && shown.assignAll) || []).find(r => r.dsp === dsp && r.id === id && r.key === '@enabled');
      const lab = document.createElement('input'); lab.className = 'hx-favname'; lab.maxLength = 16; lab.placeholder = 'Switch label (' + name.slice(0, 16) + ')';
      lab.value = row && row.label ? row.label : ''; lab.setAttribute('aria-label', 'Switch label');
      const keep = document.createElement('button'); keep.textContent = 'Save label';
      lab.onkeydown = e => { e.stopPropagation(); if (e.key === 'Enter') { e.preventDefault(); keep.click(); } };
      keep.onclick = () => { shade.remove(); post('assign', {dsp, id, field: 'fsLabel', value: lab.value.replace(/[^\x20-\x7e]/g, '').slice(0, 16)}); };
      if (row) sheet.append(lab, keep);
      const note = document.createElement('p'); note.textContent = row ? 'The label shows on the Floor\u2019s scribble strip. Colour and latching are in Bypass and controllers.' : 'Pick a switch; its label, colour and latching are then in Bypass and controllers.'; sheet.append(note);
      const c = document.createElement('button'); c.className = 'quiet'; c.textContent = 'Cancel'; c.onclick = () => shade.remove(); sheet.append(c);
    }
    function saveFavPicker(dsp, id, name) {
      const {shade, sheet} = sheetBox('Save ' + name + ' as a favorite');
      const input = document.createElement('input'); input.className = 'hx-favname'; input.maxLength = 16;
      input.value = name.replace(/[^\x20-\x7e]/g, '').slice(0, 16); input.setAttribute('aria-label', 'Favorite name');
      const note = document.createElement('p'); note.textContent = 'Saved on the Floor with its settings, after your other favorites. Up to 16 characters.';
      const go = document.createElement('button'); go.textContent = 'Save favorite';
      const save = () => {
        const title = input.value.trim();
        if (!title) { input.focus(); return; }
        if (((shown && shown.favorites) || []).some(f => f.name.toLowerCase() === title.toLowerCase())) { note.textContent = 'There is already a favorite with that name. Pick another one.'; input.focus(); return; }
        shade.remove(); post('saveFavorite', {dsp, id, name: title});
      };
      go.onclick = save;
      input.onkeydown = e => { e.stopPropagation(); if (e.key === 'Enter') { e.preventDefault(); save(); } if (e.key === 'Escape') shade.remove(); };
      const c = document.createElement('button'); c.className = 'quiet'; c.textContent = 'Cancel'; c.onclick = () => shade.remove();
      sheet.append(input, note, go, c);
      setTimeout(() => { input.focus(); input.select(); }, 30);
    }
    function favPicker(dsp, id, name) {
      const {shade, sheet} = sheetBox('Replace ' + name + ' with a favorite');
      for (const f of (shown && shown.favorites) || []) {
        const b = document.createElement('button'); b.textContent = f.name;
        b.onclick = () => { shade.remove(); post('favorite', {index: f.index, dsp, id}); };
        sheet.append(b);
      }
      const c = document.createElement('button'); c.className = 'quiet'; c.textContent = 'Cancel'; c.onclick = () => shade.remove(); sheet.append(c);
    }
    // (a right-click on a block of the chain: this menu, never the browser's own one for its picture)
    document.addEventListener('contextmenu', event => {
      const tile = event.target.closest && event.target.closest('.board .tile:not(.io)');
      if (!tile || !tile.dataset.id || !/^block/.test(tile.dataset.id)) {
        if (event.target.closest && event.target.closest('.board img, .hx-pchain img')) event.preventDefault();
        return;
      }
      event.preventDefault(); blockMenu(tile, event.clientX, event.clientY);
    });
    // (the tile's own ⋯ button)
    const kebabs = () => {
      for (const tile of document.querySelectorAll('.board .tile:not(.io)')) {
        if (!/^block/.test(tile.dataset.id || '') || tile.querySelector(':scope > .hx-kebab')) continue;
        const k = document.createElement('span'); k.className = 'hx-kebab'; k.setAttribute('role', 'button'); k.setAttribute('aria-label', 'Block actions'); k.title = 'Copy, footswitch, favorite, move…';
        k.innerHTML = '<i></i><i></i><i></i>';
        k.onpointerdown = e => e.stopPropagation();
        k.onclick = e => { e.stopPropagation(); e.preventDefault(); const r = k.getBoundingClientRect(); blockMenu(tile, r.left, r.bottom + 4); };
        tile.append(k);
      }
    };
    new MutationObserver(() => requestAnimationFrame(kebabs)).observe(document.documentElement, {childList: true, subtree: true});
    function movePicker(tile, pick, heading) {
      const dsp = tile ? Number(tile.dataset.dsp) : -1, id = tile ? tile.dataset.id : '';
      const name = tile && (tile.querySelector('.strip') || {}).firstChild ? tile.querySelector('.strip').firstChild.textContent : 'Block';
      const {shade, sheet} = sheetBox(heading || 'Move ' + name + ' to…');
      const board = document.querySelector('.app > .board');
      [...board.querySelectorAll('.path')].forEach(path => {
        const spots = [...path.querySelectorAll('.slot.spot')];
        if (!spots.length) return;
        const pd = Number(spots[0].dataset.dsp);
        for (const lane of [0, 1]) {
          const cells = [];
          for (let place = 0; place < 8; place++) {
            const t = path.querySelector('.tile:not(.io)[data-lane="' + lane + '"][data-place="' + place + '"]');
            const spot = spots.find(s => Number(s.dataset.lane) === lane && Number(s.dataset.place) === place);
            cells.push({place, t, spot});
          }
          if (lane === 1 && !cells.some(c => c.t) && !cells.some(c => c.spot)) continue;
          const label = document.createElement('div'); label.className = 'ml'; label.textContent = 'Path ' + (pd + 1) + (lane ? ' · lane B' : '');
          const grid = document.createElement('div'); grid.className = 'mg';
          for (const c of cells) {
            const b = document.createElement('button');
            if (c.t) {
              b.className = 'full' + (c.t === tile ? ' me' : '');
              b.style.setProperty('--c', c.t.style.getPropertyValue('--c'));
              b.textContent = c.t.querySelector('.strip') && c.t.querySelector('.strip').firstChild ? c.t.querySelector('.strip').firstChild.textContent : '';
              b.disabled = true;
            } else if (c.spot) {
              b.className = 'free'; b.textContent = String(c.place + 1);
              b.onclick = () => { shade.remove(); if (pick) pick(pd, lane, c.place); else post('move', {dsp, id, lane, place: c.place, ...(pd !== dsp ? {to: pd} : {})}); };
            } else { b.disabled = true; b.className = 'none'; }
            grid.append(b);
          }
          sheet.append(label, grid);
        }
      });
      const note = document.createElement('p'); note.textContent = (phone.matches ? 'Tap' : 'Click') + ' an empty place (numbered). Undo puts it back.'; sheet.append(note);
      const cancel = document.createElement('button'); cancel.className = 'quiet'; cancel.textContent = 'Cancel'; cancel.onclick = () => shade.remove(); sheet.append(cancel);
    }
    const queueChain = () => { if (!pchainQueued) { pchainQueued = true; requestAnimationFrame(drawPhoneChain); } };
    new MutationObserver(queueChain).observe(document.documentElement, {childList: true, subtree: true, attributes: true, attributeFilter: ['class', 'src']});
    phone.addEventListener('change', () => { pchainKey = ''; queueChain(); });
    // (a phone: the drawers open over the work area, just under the top bar, whatever its height)
    const placeDrawers = () => { const top = document.getElementById('top'); if (top) document.documentElement.style.setProperty('--hx-top', top.getBoundingClientRect().bottom + 'px'); };
    new ResizeObserver(placeDrawers).observe(document.body); setInterval(placeDrawers, 1000);
    // Use on iPad: the address to type in Safari (the Mac's own window only; an iPad is told to use the Mac)
    window.hxIpad = async () => {
      let url = null;
      try { url = (await (await fetch('/api/ipad', {cache: 'no-store'})).json()).url; } catch (_) { url = null; }
      const shade = document.createElement('div'); shade.className = 'hx-shade';
      const box = document.createElement('div'); box.className = 'hx-rename';
      box.innerHTML = '<div class="t">Use on iPad or iPhone</div><div class="hx-qr"></div><div class="hx-note"></div><input readonly><div class="hx-note"></div><div class="btns"><button class="no">Close</button><button class="go">Copy address</button></div>';
      const [first, second] = box.querySelectorAll('.hx-note'), input = box.querySelector('input');
      if (url) {
        first.textContent = 'Point the iPad\'s or iPhone\'s camera at the code and tap the link (same Wi-Fi as this Mac). Or type the address in Safari:';
        input.value = url;
        second.textContent = 'Then tap Share > Add to Home Screen to open it like an app. Keep this Mac and HX Edit Unbound open. Can\'t connect? Allow Python in System Settings > Network > Firewall.';
        const qrBox = box.querySelector('.hx-qr');
        const drawQr = () => { try { const q = qrcode(0, 'M'); q.addData(url); q.make(); const img = new Image(); img.src = q.createDataURL(6, 2); img.alt = url; qrBox.replaceChildren(img); } catch (_) { qrBox.remove(); } };
        if (window.qrcode) drawQr(); else { const sc = document.createElement('script'); sc.src = '/qrcode.js'; sc.onload = drawQr; sc.onerror = () => qrBox.remove(); document.head.append(sc); }
      } else {
        first.textContent = 'This Mac is not on a network right now. Connect it to Wi-Fi, then try again.';
        input.hidden = true; box.querySelector('.go').hidden = true;
      }
      const end = () => shade.remove();
      box.querySelector('.no').onclick = end;
      box.querySelector('.go').onclick = () => { input.select(); try { navigator.clipboard.writeText(url); } catch (_) { document.execCommand('copy'); } box.querySelector('.go').textContent = 'Copied'; };
      shade.onclick = e => { if (e.target === shade) end(); };
      shade.append(box); document.body.append(shade);
    };
    // Favorites: a button over the picker's categories; one picked goes on the block (or the empty place) the picker is for
    let favs = null;
    const closeFavs = () => { if (favs) { favs.remove(); favs = null; } };
    const openFavs = () => {
      closeFavs();
      const list = (shown && shown.favorites) || [];
      const where = placeOfPicker(), sel = where ? null : selectedBlock();
      favs = document.createElement('div'); favs.className = 'hx-favs';
      favs.innerHTML = '<h3>Favorites</h3><input placeholder="Search favorites"><div class="list"></div>';
      const box = favs.querySelector('.list'), search = favs.querySelector('input');
      const fill = () => {
        box.replaceChildren();
        const q = search.value.trim().toLowerCase();
        const found = list.filter(f => !q || f.name.toLowerCase().includes(q));
        if (!found.length) { const p = document.createElement('p'); p.textContent = list.length ? 'No favorite matches.' : 'No favorites on the Floor yet (or HX Edit has not read them: open its model list once).'; box.append(p); }
        for (const f of found) {
          const b = document.createElement('button'); b.textContent = f.name;
          const model = window.__hxCatalog && f.model && window.__hxCatalog.models && window.__hxCatalog.models[f.model];
          if (model) { const sm = document.createElement('small'); sm.textContent = model.name; b.append(sm); }
          b.onclick = () => { closeFavs(); post('favorite', where ? {index: f.index, ...where} : sel ? {index: f.index, dsp: sel.dsp, id: sel.id} : {index: f.index}); };
          box.append(b);
        }
      };
      search.oninput = fill; fill();
      favs.addEventListener('click', e => e.stopPropagation());
      document.body.append(favs); search.focus();
    };
    document.addEventListener('click', closeFavs);
    new MutationObserver(() => {
      const cats = document.querySelector('.insp.pick .pcats > div');
      if (cats && !cats.querySelector('.hx-favbtn')) {
        const b = document.createElement('button'); b.className = 'hx-favbtn'; b.innerHTML = '&#9733; Favorites';
        b.onclick = e => { e.stopPropagation(); openFavs(); };
        cats.prepend(b);
      }
      // (Classic+'s Edit tab: Favorites first in its list of categories, as in HX Edit)
      const rows = document.querySelector('.ecols .ebox.cats .erows');
      if (rows && !rows.querySelector('.hx-favrow')) {
        const r = document.createElement('button'); r.type = 'button'; r.className = 'erow hx-favrow';
        const n = ((shown && shown.favorites) || []).length;
        r.innerHTML = '<span class="hx-star">&#9733;</span> Favorites' + (n ? ' <small>' + n + '</small>' : '');
        r.onclick = e => { e.stopPropagation(); openFavs(); };
        rows.prepend(r);
      }
    }).observe(document.body, {childList: true, subtree: true});
    // (Editor | Focus: Focus Mode is its own page in this window, as it is its own pane on Windows)
    const hostView = window.chrome && window.chrome.webview;
    if (hostView && !hostView.hxWrapped) {
      const send = hostView.postMessage.bind(hostView);
      hostView.postMessage = raw => {
        let request = null;
        try { request = typeof raw === 'string' ? JSON.parse(raw) : raw; } catch (_) { request = null; }
        if (request && request.name === 'menu' && request.value === 'focus') { location.href = '/focus' + location.search; return; }
        send(raw);
      };
      hostView.hxWrapped = true;
    }
    // (the page redraws its chain on its own too: the badges follow)
    new MutationObserver(() => { if (shown && (!document.querySelector('.tile.hx-no-ir') || ((shown.blocks || []).some(b => b.stereo) && !document.querySelector('.tile.hx-st')))) scheduleMark(); })
      .observe(document.body, {childList: true, subtree: true});
  });
  // Cmd+S in the Workbench: its own Save button (one save at a time, workbench_macos.js), never HX Edit's menu Save,
  // which repeated quickly timed the Floor out (-8212). A held key's repeats are ignored.
  window.addEventListener('keydown', event => {
    const key = String(event.key).toLowerCase();
    if ((event.metaKey || event.ctrlKey) && !event.shiftKey && !event.altKey && key === 's') {
      event.preventDefault(); event.stopImmediatePropagation();
      if (event.repeat) return;
      const button = document.getElementById('save');
      if (button && !button.disabled) button.click();
    }
  }, true);
})();
</script>
"""


APP_STYLE = '<style>.demo-banner { display: none !important; } .app { height: 100% !important; margin-top: 0 !important; }</style>'


REFUSED = {'model': 'That model cannot go on this block.', 'add': 'That cannot be added there.', 'move': 'That place is not free.',
           'remove': 'Only blocks of the chain can be removed.', 'preset': 'That preset is not in the loaded setlist\'s list.',
           'rename': 'That name cannot be used (snapshots: 10 characters, presets: 16, plain letters and numbers).',
           'assign': 'That assignment is not one HX Edit offers.', 'moveSplit': 'The split or mixer cannot go there.',
           'route': 'That routing change is not possible on this path.', 'endpoint': 'That input or output is not available.',
           'splitType': 'That split type is already set.', 'setlist': 'That setlist is not in HX Edit\'s list yet.',
           'capture': 'That capture is not on the Floor, or this block cannot take one.', 'ir': 'That IR is not on the Floor (or is already on this block).'}


FOCUS_PHONE = '''<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="apple-mobile-web-app-capable" content="yes"><meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
<link rel="manifest" href="/manifest.webmanifest"><link rel="apple-touch-icon" href="/remote_icons/icon-180.png">
<style>
/* Focus Mode on a phone: the bar compact, the chain wrapping, the scene smaller, the knobs in reach */
@media (max-width: 700px), (max-height: 500px) and (pointer: coarse) {
  .app { height: 100dvh; padding: env(safe-area-inset-top) env(safe-area-inset-right) 0 env(safe-area-inset-left); }
  .bar { padding: 6px 10px 6px; }
  .bar .row1 { padding-right: 0; height: auto; flex-wrap: wrap; gap: 6px; }
  .bar-left { gap: 6px; flex-wrap: wrap; min-width: 0; flex: 1 1 auto; }
  .switch { min-width: 0; max-width: 100%; } .snap { min-width: 0; }
  .dsp, .views, #floorToggle, #lookButton { display: none !important; }
  .bar { position: relative; }
  .bar-left { flex: 1 1 100%; } .snap { max-width: calc(100% - 228px); }
  .bar-right { position: absolute; top: 50px; right: 10px; z-index: 6; }
  .viewsw { position: absolute; top: 50px; right: 92px; padding: 2px; }
  .viewsw button { height: 30px; min-width: 58px; padding: 0 10px; }
  .chain { display: block; margin-top: 6px; max-height: 128px; overflow-y: auto; overscroll-behavior: contain; }
  .run { display: grid; grid-template-columns: repeat(8, minmax(0, 1fr)); gap: 6px 4px; } .run::before { display: none; }
  .run.hx-hide, .chain > .mark { display: none !important; }
  .blk { width: auto; min-width: 0; } .blk .nm { max-width: 100%; font-size: 9px; } .blk .pic { width: 36px; height: 36px; } .blk .pic img { width: 28px; height: 28px; }
  .hx-dspnav { display: flex; align-items: center; gap: 6px; margin-top: 8px; }
  .hx-dspnav .t { flex: 1; font: 600 12px/1 -apple-system, sans-serif; letter-spacing: .06em; color: #c9c7c1; }
  .hx-dspnav .t i { font-style: normal; font-weight: 500; letter-spacing: 0; color: #8b8984; margin-left: 6px; }
  .hx-dspnav button { width: 44px; height: 30px; border-radius: 9px; display: grid; place-items: center; color: #e8e6e1;
    background: rgb(255 255 255 / .08); box-shadow: inset 0 0 0 1px rgb(255 255 255 / .14); }
  .hx-dspnav button:disabled { opacity: .3; }
  .hx-dspnav svg { width: 14px; height: 14px; fill: none; stroke: currentColor; stroke-width: 2.2; stroke-linecap: round; stroke-linejoin: round; }
  .app { grid-template-rows: auto 132px minmax(0, 1fr); }
  .title { left: 14px !important; bottom: 12px !important; max-width: 56% !important; } .title .model { font-size: 22px !important; } .title .cat { font-size: 12px !important; } .title .capture { font-size: 15px !important; }
  #gear { width: 40% !important; height: calc(100% - 20px) !important; left: auto !important; right: 12px !important; top: 10px !important; transform: none; }
  #gear canvas { object-position: 100% 100%; } #gear .shadow, #gear .halo { display: none; }
  .floor, .hint { display: none !important; }
  .deck { padding: 14px 6px calc(env(safe-area-inset-bottom) + 18px); min-height: 0; flex-direction: column; justify-content: flex-start; gap: 14px; overflow-y: auto; max-height: none; }
  .bypass { position: static; translate: none; grid-auto-flow: column; align-items: center; gap: 12px; margin-bottom: 14px; padding-bottom: 14px;
    border-bottom: 1px solid rgb(255 255 255 / .08); width: 100%; justify-content: center; }
  .stomp { width: 56px; height: 56px; }
  .app { grid-template-rows: auto 116px minmax(0, 1fr) !important; }
  #controls:not(.hx-paged) { display: grid !important; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 14px 0 !important; --k: 66px !important; padding: 0 6px; }
  #controls:not(.hx-paged) > .ctl { width: auto !important; }
  .controls, .controls.m, .controls.s { --k: 80px; gap: 22px 0; width: 100%; }
  .ctl { width: 33.3%; } .ctl .val, .ctl .nm, .controls.s .ctl .val, .controls.s .ctl .nm { font-size: 15px; }
  .picker, .look { width: 100% !important; }
}
@media (max-height: 500px) and (pointer: coarse) and (orientation: landscape) {
  .app { grid-template-columns: minmax(0, 42%) minmax(0, 1fr); grid-template-rows: auto minmax(0, 1fr) !important; }
  .bar { grid-column: 1 / -1; }
  .bar-left { flex: 1 1 auto; } .snap { max-width: none; } .bar .row1 { padding-right: 230px; flex-wrap: nowrap; }
  .bar-right { top: 8px; } .viewsw { top: 8px; }
  .chain { display: flex; flex-wrap: nowrap; overflow-x: auto; max-height: none; } .run { display: flex; flex-wrap: nowrap; } .blk { width: 50px; } .hx-dspnav { display: none; }
  .run.hx-hide { display: flex !important; } .chain > .mark { display: block !important; }
  #gear { width: 60% !important; height: 70% !important; right: 6% !important; top: 10% !important; } #gear canvas { object-position: 50% 100%; } .ctl { width: auto; } .controls, .controls.m, .controls.s { --k: 66px; }
  .scene { grid-column: 1; grid-row: 2; } .title { max-width: 40% !important; } .deck { grid-column: 2; grid-row: 2; max-height: none; justify-content: flex-start; }
}
/* on a phone or an iPad: each block's light is its on/off switch */
.blk { position: relative; }
.blk .hx-pw { position: absolute; top: -5px; left: -5px; width: 22px; height: 22px; display: grid; place-items: center; z-index: 2; }
.blk .hx-pw::after { content: ''; width: 9px; height: 9px; border-radius: 50%; background: #3a3a40; box-shadow: 0 0 0 2px #000; }
.blk .hx-pw.on::after { background: rgb(var(--c)); box-shadow: 0 0 0 2px #000, 0 0 6px rgb(var(--c)); }
</style>
<script>
(() => {
  // A phone held upright shows one DSP's chain at a time, with arrows to the other.
  const upright = matchMedia('(max-width: 700px)');
  let pick = null, seen = '';
  const icon = d => '<svg viewBox="0 0 14 14"><path d="' + d + '"/></svg>';
  window.hxDspNav = () => {
    const chain = document.getElementById('chain'); if (!chain) return;
    const runs = [...chain.querySelectorAll(':scope > .run')];
    let nav = document.getElementById('hxDspNav');
    if (!nav) {
      nav = document.createElement('div'); nav.id = 'hxDspNav'; nav.className = 'hx-dspnav';
      nav.innerHTML = '<span class="t"></span><button class="up" type="button" aria-label="Show DSP 1">' + icon('M3 9l4-4 4 4') +
        '</button><button class="dn" type="button" aria-label="Show DSP 2">' + icon('M3 5l4 4 4-4') + '</button>';
      chain.before(nav);
      nav.querySelector('.up').onclick = () => { pick = Math.max(0, (pick || 0) - 1); hxDspNav(); };
      nav.querySelector('.dn').onclick = () => { pick = Math.min(runs.length - 1, (pick || 0) + 1); hxDspNav(); };
    }
    const sel = runs.findIndex(r => r.querySelector('.blk.sel')), key = sel + ':' + ((chain.querySelector('.blk.sel') || {}).title || '');
    if (key !== seen) { seen = key; if (sel >= 0) pick = sel; }
    if (pick === null || pick >= runs.length) pick = Math.max(0, sel);
    const one = upright.matches && runs.length > 0;
    runs.forEach((r, i) => r.classList.toggle('hx-hide', one && i !== pick));
    nav.hidden = !one;
    nav.querySelector('.t').innerHTML = 'DSP ' + (pick + 1) + (runs.length > 1 ? '<i>' + (pick + 1) + ' of ' + runs.length + '</i>' : '');
    nav.querySelector('.up').disabled = pick <= 0;
    nav.querySelector('.dn').disabled = pick >= runs.length - 1;
    chain.scrollTop = 0;
  };
  upright.addEventListener('change', () => window.hxDspNav());
})();
</script>'''


# Focus Mode's chain on a phone or an iPad: a tap on a block's light turns it on or off; the phone's DSP arrows after each draw.
FOCUS_CHAIN = (
    ("      item.querySelector('.nm').textContent = taken ? taken.name : m.name;\n",
     "      item.querySelector('.nm').textContent = taken ? taken.name : m.name;\n"
     "      if (item.tagName === 'BUTTON' && m.bypass === true) {\n"
     "        const pw = document.createElement('span'); pw.className = 'hx-pw' + (b.enabled ? ' on' : '');\n"
     "        pw.setAttribute('role', 'switch'); pw.setAttribute('aria-checked', b.enabled ? 'true' : 'false'); pw.title = b.enabled ? 'Turn off' : 'Turn on';\n"
     "        pw.onclick = event => { event.stopPropagation(); ask('set', {dsp: b.dsp, id: b.id, key: '@enabled', value: !b.enabled, phase: 'single'}); };\n"
     "        item.append(pw);\n"
     "      }\n"),
    ("    chain.append(run);\n  });\n}\n",
     "    chain.append(run);\n  });\n  if (window.hxDspNav) window.hxDspNav();\n}\n"),
)


SERVER_BUILD = str(int(time.time() * 1000))

# HX Edit's Controller Assign list, for the whole preset (the Bypass and controllers tab's "All assignments")
ASSIGN_LIST = r'''<style>
.hx-allbtn { justify-self: start; margin: 0 0 10px; height: 32px; padding: 0 12px; border-radius: 8px; border: 1px solid #3a3f4b; background: #1d2027;
  color: #e8eaee; font: 600 13px -apple-system, 'Segoe UI', sans-serif; display: inline-flex; align-items: center; gap: 8px; cursor: pointer; }
.hx-allbtn:hover { border-color: #687087; }
.hx-allbtn svg { width: 15px; height: 15px; fill: none; stroke: currentColor; stroke-width: 1.6; stroke-linecap: round; }
.hx-all-shade { position: fixed; inset: 0; z-index: 2147482000; background: rgb(0 0 0 / .55); display: grid; place-items: center; padding: 16px; }
.hx-all { width: min(980px, 100%); max-height: min(86vh, 900px); display: grid; grid-template-rows: auto auto minmax(0, 1fr) auto; border-radius: 14px;
  background: #14161b; border: 1px solid #343946; box-shadow: 0 24px 70px rgb(0 0 0 / .6); color: #e8eaee; font: 14px -apple-system, 'Segoe UI', sans-serif; overflow: hidden; }
.hx-all header { display: flex; align-items: center; gap: 10px; padding: 14px 16px 8px; }
.hx-all header h3 { margin: 0; font-size: 17px; font-weight: 650; flex: 1; }
.hx-all header button { height: 32px; padding: 0 12px; border-radius: 8px; border: 1px solid #3a3f4b; background: #22262e; color: #e8eaee; font: inherit; cursor: pointer; }
.hx-all .filt { display: flex; gap: 6px; padding: 0 16px 10px; flex-wrap: wrap; }
.hx-all .filt button { height: 28px; padding: 0 11px; border-radius: 14px; border: 1px solid #3a3f4b; background: transparent; color: #aab0bd; font: 600 12px inherit; cursor: pointer; }
.hx-all .filt button.on { background: #e8eaee; color: #111; border-color: #e8eaee; }
.hx-all .rows { overflow-y: auto; -webkit-overflow-scrolling: touch; border-top: 1px solid #2a2e37; }
.hx-all table { width: 100%; border-collapse: collapse; }
.hx-all th { position: sticky; top: 0; background: #0d0f13; text-align: left; font-weight: 600; font-size: 13px; padding: 10px 14px; cursor: pointer; white-space: nowrap; user-select: none; }
.hx-all th i { font-style: normal; color: #8a90a0; margin-left: 4px; }
.hx-all td { padding: 11px 14px; border-top: 1px solid #22262e; color: rgb(var(--c)); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; max-width: 0; }
.hx-all tr.row { cursor: pointer; } .hx-all tr.row:hover td { background: rgb(var(--c) / .08); } .hx-all tr.row.sel td { background: rgb(var(--c) / .14); }
.hx-all .empty { padding: 30px 16px; color: #8a90a0; text-align: center; }
.hx-all td.hx-ledcol { max-width: none; width: 56px; text-align: center; padding-top: 6px; padding-bottom: 6px; } .hx-all th.hx-ledcol { cursor: default; width: 56px; text-align: center; }
.hx-swatch { width: 22px; height: 22px; border-radius: 6px; border: 0; padding: 0; cursor: pointer; display: inline-grid; place-items: center; background: transparent; }
.hx-swatch::after { content: ''; width: 14px; height: 14px; border-radius: 4px; box-shadow: inset 0 0 0 1.5px rgb(255 255 255 / .55); }
.hx-swatch:hover, .hx-swatch:focus-visible { background: rgb(255 255 255 / .1); outline: none; }
.hx-swatch[data-c="1"]::after { background: #ffffff; box-shadow: none; } .hx-swatch[data-c="2"]::after { background: #e5392f; box-shadow: none; }
.hx-swatch[data-c="3"]::after { background: #f2682c; box-shadow: none; } .hx-swatch[data-c="4"]::after { background: #f0a243; box-shadow: none; }
.hx-swatch[data-c="5"]::after { background: #ead85a; box-shadow: none; } .hx-swatch[data-c="6"]::after { background: #7cf05c; box-shadow: none; }
.hx-swatch[data-c="7"]::after { background: #6ff2f0; box-shadow: none; } .hx-swatch[data-c="8"]::after { background: #3f8fe6; box-shadow: none; }
.hx-swatch[data-c="9"]::after { background: #a650dc; box-shadow: none; } .hx-swatch[data-c="10"]::after { background: #e04a98; box-shadow: none; }
.hx-swatch[data-c="11"]::after { background: linear-gradient(135deg, transparent 45%, rgb(255 255 255 / .6) 45%, rgb(255 255 255 / .6) 55%, transparent 55%); }
.hx-swpop { position: fixed; z-index: 2147482500; display: grid; grid-template-columns: repeat(6, 26px); gap: 4px; padding: 8px; border-radius: 10px;
  background: #1c1f26; border: 1px solid #3a3f4b; box-shadow: 0 14px 40px rgb(0 0 0 / .55); }
.hx-swpop .hx-swatch { width: 26px; height: 26px; } .hx-swpop .hx-swatch.now { box-shadow: 0 0 0 2px #fff; }
.hx-all td.lab { max-width: none; width: 170px; padding-top: 6px; padding-bottom: 6px; } .hx-all th.lab { cursor: default; width: 170px; }
.hx-all td.lab input { width: 100%; box-sizing: border-box; height: 30px; border-radius: 7px; border: 1px solid #343946; background: #0e1014; color: #fff;
  padding: 0 8px; font: 600 13px -apple-system, 'Segoe UI', sans-serif; } .hx-all td.lab input:focus { border-color: #8a93a8; outline: none; }
.hx-all footer { padding: 10px 16px; color: #8a90a0; font-size: 12px; border-top: 1px solid #2a2e37; }
@media (max-width: 700px) { .hx-all-shade { padding: 0; align-items: end; } .hx-all { max-height: 88vh; border-radius: 16px 16px 0 0; }
  .hx-all th, .hx-all td { padding: 10px 8px; font-size: 13px; } }
</style>
<script>
(() => {
  // HX Edit's own Controller Assign list: every on/off footswitch and every controller of the preset, sortable by
  // block, parameter or source. A row picks its block and opens its Bypass and controllers tab.
  let sortBy = 'block', up = true, only = 'all', box = null, shownKey = '';
  const icon = '<svg viewBox="0 0 16 16"><path d="M2 4h12M2 8h12M2 12h8"/></svg>';
  const blockOf = r => (state.blocks || []).find(b => b.dsp === r.dsp && b.id === r.id) || {dsp: r.dsp, id: r.id, model: r.model};
  const paramName = r => {
    if (r.key === '@enabled') return 'Bypass';
    const p = (model(blockOf(r)).params || []).find(x => x.id === r.key);
    return p ? p.name : r.key.replace(/^@/, '');
  };
  const source = r => r.key === '@enabled' ? 'Footswitch ' + r.fs : controllerName(r.controller);
  const kind = r => r.key === '@enabled' ? 'fs' : r.controller === 19 ? 'snap' : r.controller >= 6 && r.controller <= 16 ? 'fs' : r.controller === 18 ? 'midi' : 'exp';
  const order = r => r.key === '@enabled' ? 1000 + r.fs : r.controller >= 6 && r.controller <= 16 ? 1000 + r.controller - 5 : r.controller === 19 ? 3000 : 2000 + r.controller;
  // The Floor's LED colours as dots (HelixControls.json footswitchLED order), as HX Edit's own menu shows them
  const SWATCH = ['auto', '#ffffff', '#e5392f', '#f2682c', '#f0a243', '#ead85a', '#7cf05c', '#6ff2f0', '#3f8fe6', '#a650dc', '#e04a98', 'off'];
  function swatches(anchor, now, pick) {
    document.querySelectorAll('.hx-swpop').forEach(x => x.remove());
    const pop = document.createElement('div'); pop.className = 'hx-swpop'; pop.setAttribute('role', 'listbox');
    (catalog.ledColors || []).forEach((name, i) => {
      const b = document.createElement('button'); b.type = 'button'; b.className = 'hx-swatch' + (i === now ? ' now' : ''); b.dataset.c = i;
      b.title = name; b.setAttribute('aria-label', name); b.setAttribute('role', 'option'); b.setAttribute('aria-selected', i === now ? 'true' : 'false');
      b.onclick = e => { e.stopPropagation(); pop.remove(); pick(i); };
      pop.append(b);
    });
    document.body.append(pop);
    const r = anchor.getBoundingClientRect(), w = pop.offsetWidth, h = pop.offsetHeight;
    pop.style.left = Math.max(8, Math.min(r.left + r.width / 2 - w / 2, innerWidth - w - 8)) + 'px';
    pop.style.top = (r.bottom + h + 8 > innerHeight ? r.top - h - 6 : r.bottom + 6) + 'px';
    setTimeout(() => document.addEventListener('click', () => pop.remove(), {once: true}), 0);
  }
  function rows() {
    let list = (state.assignAll || []).map(r => ({...r, block: title(blockOf(r)), param: paramName(r), src: source(r), kind: kind(r), ord: order(r)}));
    if (only !== 'all') list = list.filter(r => r.kind === only);
    const cmp = {block: (a, b) => a.block.localeCompare(b.block) || a.ord - b.ord,
                 param: (a, b) => a.param.localeCompare(b.param) || a.block.localeCompare(b.block),
                 source: (a, b) => a.ord - b.ord || a.block.localeCompare(b.block)}[sortBy];
    list.sort(cmp); if (!up) list.reverse();
    return list;
  }
  function draw() {
    if (!box || !document.body.contains(box)) { clearInterval(timer); return; }
    const list = rows(), sel = state.selected || {};
    const key = JSON.stringify([list.map(r => [r.dsp, r.id, r.key, r.src, r.block, r.label, r.color]), sortBy, up, only, sel]);
    if (key === shownKey || (document.activeElement && box.contains(document.activeElement) && /^(INPUT|SELECT)$/.test(document.activeElement.tagName))) return;
    shownKey = key;
    const head = h => '<th data-s="' + h[0] + '">' + h[1] + (sortBy === h[0] ? '<i>' + (up ? '▲' : '▼') + '</i>' : '') + '</th>';
    const wrap = box.querySelector('.rows');
    if (!list.length) { wrap.innerHTML = '<div class="empty">' + ((state.assignAll || []).length ? 'Nothing of this kind in this preset.' : 'Nothing is assigned in this preset yet (or HX Edit is still reading it).') + '</div>'; }
    else {
      const t = document.createElement('table');
      t.innerHTML = '<tr>' + [['block', 'Block'], ['param', 'Parameter'], ['source', 'Source']].map(head).join('') + '<th class="lab">Switch label</th><th class="hx-ledcol">LED</th></tr>';
      for (const r of list) {
        const tr = document.createElement('tr'); tr.className = 'row' + (sel.dsp === r.dsp && sel.id === r.id ? ' sel' : '');
        tr.style.setProperty('--c', tint(blockOf(r)).join(' '));
        for (const text of [r.block, r.param, r.src]) { const td = document.createElement('td'); td.textContent = text; td.title = text; tr.append(td); }
        const lab = document.createElement('td'); lab.className = 'lab';
        if (r.key === '@enabled' || typeof r.label === 'string') {
          const input = document.createElement('input'); input.maxLength = 16; input.value = r.label || ''; input.placeholder = r.block.slice(0, 16);
          input.setAttribute('aria-label', 'Label for ' + r.src); input.title = 'The name on the Floor\u2019s scribble strip';
          const save = () => { const v = input.value.replace(/[^\x20-\x7e]/g, '').slice(0, 16); if (v === (r.label || '')) return;
            // (one footswitch moving several controls: one label for all of them, as HX Edit's Customize does)
            const same = r.labelAt && r.labelAt.where === 'controller'
              ? (state.assignAll || []).filter(x => x.dsp === r.dsp && x.id === r.id && x.controller === r.controller && x.labelAt) : [r];
            for (const x of same) { x.label = v; ask('assign', {dsp: x.dsp, id: x.id, field: 'fsLabel', value: v, ...(x.labelAt ? {where: x.labelAt.where, labelKey: x.labelAt.key} : {})}); }
            shownKey = ''; };
          input.onclick = e => e.stopPropagation(); input.onchange = save;
          input.onkeydown = e => { e.stopPropagation(); if (e.key === 'Enter') { e.preventDefault(); input.blur(); } if (e.key === 'Escape') { input.value = r.label || ''; input.blur(); } };
          lab.append(input);
        }
        tr.append(lab);
        const led = document.createElement('td'); led.className = 'hx-ledcol';
        if (r.key === '@enabled' || r.colorAt) {
          const dot = document.createElement('button'); dot.type = 'button'; dot.className = 'hx-swatch';
          const paint = v => { dot.dataset.c = v; dot.title = (catalog.ledColors || [])[v] || ''; dot.setAttribute('aria-label', 'Switch LED: ' + dot.title); };
          paint(r.color || 0);
          dot.onclick = e => {
            e.stopPropagation();
            swatches(dot, r.color || 0, v => {
              const same = r.colorAt ? (state.assignAll || []).filter(x => x.dsp === r.dsp && x.id === r.id && x.controller === r.controller && x.colorAt) : [r];
              for (const x of same) { x.color = v; ask('assign', {dsp: x.dsp, id: x.id, field: 'fsColor', value: v, ...(x.colorAt ? {where: 'controller', labelKey: x.key} : {})}); }
              r.color = v; paint(v); shownKey = '';
            });
          };
          led.append(dot);
        }
        tr.append(led);
        tr.onclick = () => { panelTab = 'bypass'; shownPanel = ''; ask('select', {dsp: r.dsp, id: r.id}); close(); };
        t.append(tr);
      }
      t.querySelectorAll('th').forEach(th => th.onclick = () => { const s = th.dataset.s; if (sortBy === s) up = !up; else { sortBy = s; up = true; } draw(); });
      wrap.replaceChildren(t);
    }
    box.querySelectorAll('.filt button').forEach(b => b.classList.toggle('on', b.dataset.k === only));
  }
  let timer = null;
  function close() { const s = document.querySelector('.hx-all-shade'); if (s) s.remove(); box = null; clearInterval(timer); document.removeEventListener('keydown', esc, true); }
  const esc = e => { if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); close(); } };
  window.hxOpenAssignments = () => {
    close();
    const shade = document.createElement('div'); shade.className = 'hx-all-shade';
    box = document.createElement('div'); box.className = 'hx-all'; box.setAttribute('role', 'dialog'); box.setAttribute('aria-label', 'Controller assignments');
    box.innerHTML = '<header><h3>Controller assignments</h3><button type="button" class="x">Close</button></header>' +
      '<div class="filt">' + [['all', 'All'], ['fs', 'Footswitches'], ['exp', 'Pedals'], ['midi', 'MIDI'], ['snap', 'Snapshots']]
        .map(([k, t]) => '<button type="button" data-k="' + k + '">' + t + '</button>').join('') + '</div>' +
      '<div class="rows"></div><footer>Tap a row to open that block’s Bypass and controllers. Type in Switch label to rename a footswitch on the Floor.</footer>';
    shade.append(box); document.body.append(shade);
    shade.onclick = e => { if (e.target === shade) close(); };
    box.querySelector('.x').onclick = close;
    box.querySelectorAll('.filt button').forEach(b => b.onclick = () => { only = b.dataset.k; draw(); });
    shownKey = ''; draw(); timer = setInterval(draw, 700);
    document.addEventListener('keydown', esc, true);
  };
  window.hxAssignButton = () => {
    const b = document.createElement('button'); b.type = 'button'; b.className = 'hx-allbtn';
    b.innerHTML = icon + 'All assignments in this preset'; b.title = 'Every footswitch and controller of the preset, as HX Edit’s Controller Assign list';
    b.onclick = () => hxOpenAssignments();
    return b;
  };
})();
</script>
'''

# Amp+Cab blocks: the amp or its cab in the panel (AMP_CAB), as HX Edit's two headers
AMP_CAB = r'''<style>
.hx-acbar { display: flex; gap: 6px; flex-wrap: wrap; order: 9; margin: 0 0 6px auto; align-self: center; }
@media (max-width: 700px) { .hx-acbar { order: -1; width: 100%; margin: 0 0 6px; } .hx-acbar button { flex: 1; min-width: 0; } }
.hx-acbar button { display: inline-flex; align-items: center; gap: 8px; height: 34px; padding: 0 12px; border-radius: 8px; border: 1px solid #343946;
  background: #1a1d23; color: #aab0bd; font: 600 13px -apple-system, 'Segoe UI', sans-serif; cursor: pointer; max-width: 100%; }
.hx-acbar button b { font-weight: 500; color: #7d8494; font-size: 11.5px; text-transform: uppercase; letter-spacing: .05em; }
.hx-acbar button span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.hx-acbar button.on { background: rgb(var(--c, 221 17 17) / .16); border-color: rgb(var(--c, 221 17 17) / .7); color: #fff; }
.tile .hx-cabtag { position: absolute; left: 6px; bottom: 34px; font: 700 9px/1.5 -apple-system, sans-serif; letter-spacing: .04em; padding: 0 4px;
  border-radius: 3px; background: rgb(0 0 0 / .45); color: #e8eaee; pointer-events: none; }
</style>
<script>
(() => {
  // An Amp+Cab block is two models in one block, as in HX Edit: the amp, and its cab (a group of its own, "cabN").
  // The panel shows either, with a switch at its top; the cab's controls, and a cab of another model, as for any block.
  let cabOn = false, cabFor = '';
  const ownerKey = b => b ? b.dsp + ':' + b.id + ':' + b.model : '';
  window.hxCabSwap = block => {
    if (!block || !block.cab || !block.cab.id) { cabOn = false; return block; }
    if (ownerKey(block) !== cabFor) { cabFor = ownerKey(block); cabOn = false; }
    if (!cabOn) return block;
    return {...block, id: block.cab.id, model: block.cab.model, cabOf: block.id, stereo: false, slot: undefined, cab: undefined, isCab: true};
  };
  const realCurrent = () => (state.blocks || []).find(b => state.selected && b.dsp === state.selected.dsp && b.id === state.selected.id);
  if (typeof valueOf === 'function') {
    const own = valueOf;
    valueOf = function (key) {
      const b = cabOn ? realCurrent() : null;
      if (b && b.cab && b.cab.values && key in b.cab.values) {
        const mine = held.get(key);
        if (mine && (mine.until === 0 || Date.now() < mine.until)) return mine.value;
        return b.cab.values[key];
      }
      return own(key);
    };
  }
  window.hxAmpCabBar = () => {
    const b = realCurrent();
    if (!b || !b.cab) return null;
    const bar = document.createElement('div'); bar.className = 'hx-acbar'; bar.setAttribute('role', 'tablist');
    for (const [isCab, label, symbol] of [[false, 'Amp', b.model], [true, 'Cab', b.cab.model]]) {
      const t = document.createElement('button'); t.type = 'button'; t.className = cabOn === isCab ? 'on' : '';
      t.setAttribute('role', 'tab'); t.setAttribute('aria-selected', cabOn === isCab ? 'true' : 'false');
      t.innerHTML = '<b></b><span></span>'; t.querySelector('b').textContent = label;
      t.querySelector('span').textContent = (catalog.models[symbol] || {}).name || symbol;
      t.onclick = () => { if (cabOn === isCab) return; cabOn = isCab; if (isCab) panelTab = 'controls'; picking = false; shownPanel = ''; drawPanel(); };
      bar.append(t);
    }
    return bar;
  };
  // (the chain: an Amp+Cab block says so on its tile)
  const tag = () => {
    for (const tile of document.querySelectorAll('.board .tile:not(.io)')) {
      const b = (state.blocks || []).find(x => String(x.dsp) === tile.dataset.dsp && x.id === tile.dataset.id);
      const has = tile.querySelector(':scope > .hx-cabtag');
      if (b && b.cab && !has) { const t = document.createElement('span'); t.className = 'hx-cabtag'; t.textContent = '+CAB'; t.title = (catalog.models[b.cab.model] || {}).name || ''; tile.append(t); }
      else if (!(b && b.cab) && has) has.remove();
    }
  };
  new MutationObserver(() => requestAnimationFrame(tag)).observe(document.documentElement, {childList: true, subtree: true});
})();
</script>
'''

# HX Edit's own alerts, asked in HX Edit Unbound's page (workbench_window_macos.m sends them; the Mac only)
NATIVE_ALERTS = r'''<style>
.hx-nshade { position: fixed; inset: 0; z-index: 2147483600; background: rgb(0 0 0 / .5); display: grid; place-items: center; padding: 20px; }
.hx-nalert { width: min(440px, 100%); background: #1a1c22; border: 1px solid #3a3f4b; border-radius: 16px; padding: 22px 22px 18px;
  box-shadow: 0 26px 80px rgb(0 0 0 / .6); color: #e8eaee; font: 14px/1.45 -apple-system, 'Segoe UI', sans-serif; display: grid; gap: 10px; }
.hx-nalert .from { display: flex; align-items: center; gap: 10px; font-size: 12px; color: #9aa0ad; letter-spacing: .02em; }
.hx-nalert .from i { width: 26px; height: 26px; border-radius: 7px; display: grid; place-items: center; background: rgb(240 180 41 / .16); color: #f0b429; font-style: normal; font-weight: 800; }
.hx-nalert h3 { margin: 2px 0 0; font-size: 16px; font-weight: 650; color: #fff; }
.hx-nalert p { margin: 0; color: #c9ccd4; white-space: pre-wrap; overflow-wrap: anywhere; }
.hx-nalert .btns { display: flex; gap: 8px; justify-content: flex-end; flex-wrap: wrap; margin-top: 8px; }
.hx-nalert button { min-width: 92px; height: 36px; padding: 0 16px; border-radius: 9px; border: 1px solid #3a3f4b; background: #252931; color: #e8eaee;
  font: 600 14px -apple-system, 'Segoe UI', sans-serif; cursor: pointer; }
.hx-nalert button.main { background: #e8eaee; color: #111; border-color: #e8eaee; }
.hx-nalert button:focus-visible { outline: 2px solid #9ab4ff; outline-offset: 2px; }
</style>
<script>
(() => {
  // HX Edit's own alerts (its window stays hidden): asked here, the answer goes back to HX Edit's alert.
  let open = null;
  const answer = (id, index, notice) => {
    if (!notice) try { window.webkit.messageHandlers.hxAlert.postMessage({id, button: index}); } catch (_) {}
    close(id);
  };
  const close = id => { if (open && (id === undefined || open.id === id)) { open.shade.remove(); open = null; } };
  window.hxNativeAlertGone = id => close(id);
  window.hxNativeAlert = a => {
    if (!a || !window.webkit || !window.webkit.messageHandlers || !window.webkit.messageHandlers.hxAlert) return false;
    close();
    const shade = document.createElement('div'); shade.className = 'hx-nshade';
    const box = document.createElement('div'); box.className = 'hx-nalert'; box.setAttribute('role', 'alertdialog'); box.setAttribute('aria-modal', 'true');
    const from = document.createElement('div'); from.className = 'from'; from.innerHTML = '<i>!</i><span>From HX Edit</span>';
    const texts = (a.texts || []).filter(t => t && t !== a.title);
    const h = document.createElement('h3'); h.textContent = texts.length > 1 ? texts[0] : (a.title || 'HX Edit');
    box.append(from, h);
    for (const t of texts.length > 1 ? texts.slice(1) : texts) { const p = document.createElement('p'); p.textContent = t; box.append(p); }
    box.setAttribute('aria-label', h.textContent);
    const row = document.createElement('div'); row.className = 'btns';
    const buttons = (a.buttons || []).map((label, i) => {
      const b = document.createElement('button'); b.type = 'button'; b.textContent = label;
      if (i === a.preferred) b.className = 'main';
      b.onclick = () => answer(a.id, i, a.notice);   // (a notice was answered already: OK only closes it)
      return b;
    });
    // (the preferred answer last, on the right, as on a Mac)
    const pref = buttons[a.preferred] || buttons[0];
    for (const b of buttons) if (b !== pref) row.append(b);
    if (pref) row.append(pref);
    box.append(row); shade.append(box); document.body.append(shade);
    shade.addEventListener('keydown', e => {
      e.stopPropagation();
      if (e.key === 'Escape') { const c = (a.buttons || []).findIndex(l => /^(cancel|no|don.t save|close)$/i.test(l)); if (c >= 0) { e.preventDefault(); answer(a.id, c, a.notice); } else if (a.notice) close(a.id); }
    });
    open = {id: a.id, shade};
    setTimeout(() => (pref || box).focus(), 20);
    return true;
  };
})();
</script>
'''

# Typing a value into any knob, slider, snapshot value or controller range end (every device)
TYPE_VALUES = r'''<script>
(() => {
  // Any knob or slider takes a typed value: a click (a tap) on the value under it opens a small box over it, with the
  // number in the units it shows (500 ms, 1.2 s, -12.0 dB, 72 %). Enter or Done sets it, Esc leaves it as it was.
  const style = document.createElement('style');
  style.textContent = `
  .hx-typeable { cursor: text; border-radius: 5px; }
  @media (hover: hover) { .hx-typeable:hover { box-shadow: 0 0 0 1px rgb(255 255 255 / .28); background: rgb(255 255 255 / .06); } }
  .hx-numbox { position: fixed; z-index: 2147483000; display: grid; grid-template-columns: minmax(0, 1fr) auto auto; gap: 6px; align-items: center;
    padding: 8px; border-radius: 12px; background: #1c1f26; border: 1px solid #4a5060; box-shadow: 0 14px 40px rgb(0 0 0 / .6);
    font: 500 13px -apple-system, 'Segoe UI', sans-serif; color: #e8eaee; }
  .hx-numbox input { min-width: 0; height: 36px; padding: 0 10px; border-radius: 8px; border: 1px solid #5a6172; background: #0e1014; color: #fff;
    font: 600 16px -apple-system, 'Segoe UI', sans-serif; font-variant-numeric: tabular-nums; outline: none; }
  .hx-numbox input:focus { border-color: #9aa3b8; }
  .hx-numbox.bad input { border-color: #e5484d; animation: hxshake .25s; }
  @keyframes hxshake { 25% { translate: -4px 0; } 75% { translate: 4px 0; } }
  .hx-numbox button { height: 36px; min-width: 40px; padding: 0 10px; border-radius: 8px; border: 1px solid #4a5060; background: #2a2f3a; color: #fff;
    font: 600 15px -apple-system, 'Segoe UI', sans-serif; }
  .hx-numbox button.ok { background: #e8eaee; color: #111; border-color: #e8eaee; }
  .hx-numbox small { grid-column: 1 / -1; color: #9aa0ad; font-size: 11.5px; }`;
  document.head.append(style);
  const unitOf = format => String(format || '').replace(/%%/g, '\u0001').replace(/%\+?(?:\.\d+)?[fd]/g, '').replace(/\u0001/g, '%').trim().toLowerCase();
  // The control's own value for a number typed as it is shown (the inverse of pane_controls.js shown()); null when it
  // is not a number, or the control is a list of names.
  window.hxFromShown = (p, typed) => {
    if (typeof p.min !== 'number' || typeof p.max !== 'number' || positions(p)) return null;
    const m = String(typed).trim().replace(',', '.').match(/^([+-]?(?:\d+\.?\d*|\.\d+))\s*([a-z%µ]*)/i);
    if (!m) return null;
    const n = parseFloat(m[1]), unit = m[2].toLowerCase(), rules = catalog.controls[p.display] || {};
    let scale = 1;
    if (Array.isArray(rules.format)) {
      const ranges = rules.format.filter(r => r && typeof r === 'object');
      const unitOfRange = r => unitOf(r.formatUnits || r.format);
      const showing = String(shown(p, valueOf(p.id))).replace(/^[^a-z%µ]*/i, '').trim().toLowerCase(), now = ranges.find(r => unitOfRange(r) === showing);
      const fits = r => { const d = n / (r.unitsMultiplier || 1); return d >= r.lowerBound && d < r.upperBound; };
      const range = (unit && ranges.find(r => unitOfRange(r) === unit)) || (now && fits(now) ? now : ranges.find(fits)) || now || ranges[0];
      if (range) scale = range.unitsMultiplier || 1;
    }
    const d = n / scale;
    let v = rules.minimumValue !== undefined && p.max > p.min
      ? p.min + (d - rules.minimumValue) / (rules.maximumValue - rules.minimumValue) * (p.max - p.min)
      : d / (rules.dspToDisplayScale || 1);
    if (!Number.isFinite(v)) return null;
    v = Math.min(p.max, Math.max(p.min, v));
    return p.kind === 'steps' || p.whole === true ? Math.round(v) : v;
  };
  window.hxEditValue = (target, p, value, commit) => {
    document.querySelectorAll('.hx-numbox').forEach(b => b.remove());
    const r = target.getBoundingClientRect(), box = document.createElement('div'); box.className = 'hx-numbox';
    const input = document.createElement('input');
    Object.assign(input, {type: 'text', inputMode: 'decimal', enterKeyHint: 'done', autocomplete: 'off', spellcheck: false, value: shown(p, value)});
    input.setAttribute('aria-label', p.name + ': type a value');
    box.append(input);
    const keep = b => { b.type = 'button'; b.onpointerdown = e => e.preventDefault(); return b; };
    if (/^-/.test(shown(p, p.min))) {          // (iPhone's number pad has no minus)
      const sign = keep(document.createElement('button')); sign.textContent = '+/−'; sign.title = 'Change the sign';
      sign.onclick = () => { const t = input.value.trim(); input.value = /^-/.test(t) ? t.slice(1) : '-' + t.replace(/^\+/, ''); input.focus(); };
      box.append(sign);
    } else box.append(document.createElement('span'));
    const ok = keep(document.createElement('button')); ok.className = 'ok'; ok.textContent = 'Set'; box.append(ok);
    const hint = document.createElement('small'); hint.textContent = p.name + ': ' + shown(p, p.min) + ' to ' + shown(p, p.max); box.append(hint);
    document.body.append(box);
    const W = Math.min(innerWidth - 16, Math.max(220, r.width + 60));
    box.style.width = W + 'px';
    box.style.left = Math.min(innerWidth - W - 8, Math.max(8, r.left + r.width / 2 - W / 2)) + 'px';
    box.style.top = Math.min(innerHeight - box.offsetHeight - 8, Math.max(8, r.top - 10)) + 'px';
    let done = false;
    const finish = set => {
      if (done) return;
      if (set) {
        const v = hxFromShown(p, input.value);
        if (v === null && set === 'enter') { box.classList.remove('bad'); void box.offsetWidth; box.classList.add('bad'); return; }
        done = true; box.remove();
        if (v !== null) commit(v);
        return;
      }
      done = true; box.remove();
    };
    ok.onclick = () => finish('enter');
    input.onkeydown = e => { e.stopPropagation(); if (e.key === 'Enter') { e.preventDefault(); finish('enter'); } else if (e.key === 'Escape') { e.preventDefault(); finish(false); } };
    input.onblur = () => setTimeout(() => { if (!box.contains(document.activeElement)) finish(true); }, 0);
    for (const ev of ['pointerdown', 'click', 'dblclick', 'wheel']) box.addEventListener(ev, e => e.stopPropagation());
    input.focus(); input.select();
  };
  const typeable = p => typeof p.min === 'number' && typeof p.max === 'number' && p.kind !== 'switch' && !positions(p);
  window.hxTypeable = typeable;
  if (typeof wireControl === 'function') {
    const wire = wireControl;
    wireControl = function (el, p, block, redraw) {
      wire(el, p, block, redraw);
      const val = el.querySelector('.val');
      if (!val || el.querySelector('.lever') || !typeable(p)) return;
      val.classList.add('hx-typeable'); val.title = 'Click to type a value';
      val.onpointerdown = e => e.stopPropagation();
      val.onclick = e => {
        e.stopPropagation();
        if (synced(p)) return;           // (following the tempo: the dial picks the note)
        hxEditValue(val, p, valueOf(p.id), v => { setValue(block, p.id, v, 'single'); redraw(); });
      };
    };
  }
})();
</script>
'''

# A phone upright: four controls a page, arrows between pages (the Workbench's editor and Focus Mode)
PHONE_PAGER = r'''<style>
/* A phone held upright: a block's controls four at a time, as on the Helix, with arrows to the next four (no swipe:
   a knob turned with a thumb must never turn the page) */
.knobs.hx-paged { display: grid !important; grid-template-columns: 36px repeat(4, minmax(0, 1fr)) 36px; gap: 4px 0 !important; padding: 10px 0 4px !important;
  align-content: start; align-items: start; }
/* (the editor's arrows at the sides of the four knobs, the page dots under them: no room is lost under the knobs) */
.knobs.hx-paged > :not(.hx-pager) { grid-row: 1; }
.knobs.hx-paged > .hx-pager { display: contents; }
.knobs.hx-paged > .hx-pager .prev { grid-column: 1; grid-row: 1; }
.knobs.hx-paged > .hx-pager .next { grid-column: 6; grid-row: 1; }
.knobs.hx-paged > .hx-pager button { width: 34px; height: 74px; margin-top: 4px; border-radius: 10px; }
.knobs.hx-paged > .hx-pager .mid { grid-column: 1 / -1; grid-row: 2; gap: 0; } .knobs.hx-paged > .hx-pager .mid span { display: none; }
.knobs.hx-paged > .hx-pg-off, #controls.hx-paged > .hx-pg-off { display: none !important; }
.knobs.hx-paged > * { width: auto !important; min-width: 0; }
.knobs.hx-paged .knob .dial, .knobs.hx-paged.s .knob .dial { width: 68px !important; height: 68px !important; }
.knobs.hx-paged .knob.listc select { font-size: 12px; padding: 0 4px; }
#controls.hx-paged { display: grid !important; grid-template-columns: 36px repeat(4, minmax(0, 1fr)) 36px; gap: 12px 0 !important; --k: 66px !important;
  width: 100%; align-items: start; }
#controls.hx-paged > * { width: auto !important; min-width: 0; }
#controls.hx-paged .ctl .val, #controls.hx-paged .ctl .nm { font-size: 14px !important; }
/* (Focus Mode's arrows at the sides of its four knobs, the page dots under them, as in the editor) */
#controls.hx-paged > .hx-pager { display: contents; }
#controls.hx-paged > .hx-pager .prev { grid-column: 1; grid-row: 1 / span 2; align-self: center; }
#controls.hx-paged > .hx-pager .next { grid-column: 6; grid-row: 1 / span 2; align-self: center; }
#controls.hx-paged > .hx-pager button { width: 34px; height: 120px; border-radius: 10px; }
#controls.hx-paged > .hx-pager .mid { grid-column: 1 / -1; grid-row: 3; gap: 0; }
#controls.hx-paged > :not(.hx-pager) { grid-column: auto; } #controls.hx-paged > .hx-pager .mid span { display: none; }
.hx-pager { display: flex; align-items: center; justify-content: space-between; gap: 10px; padding: 8px 6px 4px; width: 100%; box-sizing: border-box;
  grid-column: 1 / -1; position: static; }
.hx-pager[hidden] { display: none !important; }
.hx-pager button { width: 64px; height: 46px; border-radius: 12px; display: grid; place-items: center; color: #eef0f3;
  background: rgb(255 255 255 / .08); border: 1px solid rgb(255 255 255 / .16); }
.hx-pager button:active { background: rgb(255 255 255 / .18); }
.hx-pager button:disabled { opacity: .28; }
.hx-pager svg { width: 18px; height: 18px; fill: none; stroke: currentColor; stroke-width: 2.4; stroke-linecap: round; stroke-linejoin: round; }
.hx-pager .mid { display: grid; justify-items: center; gap: 7px; font: 600 12px -apple-system, 'Segoe UI', sans-serif; color: #9a9ea8; letter-spacing: .02em; }
.hx-pager .dots { display: flex; gap: 7px; } .hx-pager .dots i { width: 7px; height: 7px; border-radius: 50%; background: rgb(255 255 255 / .22); }
.hx-pager .dots i.on { background: #fff; }
</style>
<script>
(() => {
  const phone = matchMedia('(max-width: 700px)'), pages = new Map();
  let queued = false;
  const icon = d => '<svg viewBox="0 0 18 18"><path d="' + d + '"/></svg>';
  function apply() {
    queued = false;
    for (const box of document.querySelectorAll('.insp .knobs, #controls')) {
      // (the arrows sit inside the controls' own box, on a row of their own: a box laid out by the page puts nothing over them)
      const items = [...box.children].filter(c => !c.classList.contains('hx-pager'));
      let pager = box.querySelector(':scope > .hx-pager');
      if (!(phone.matches && items.length > (box.id === 'controls' ? 8 : 4) && box.offsetParent !== null)) {
        items.forEach(i => i.classList.remove('hx-pg-off')); box.classList.remove('hx-paged');
        if (pager) pager.hidden = true;
        continue;
      }
      const key = items.map(i => i.dataset.id || ((i.querySelector('.nm') || {}).textContent) || '').join('|');
      const per = box.id === 'controls' ? 8 : 4;      // (Focus Mode: two rows of four)
      const count = Math.ceil(items.length / per), page = Math.min(pages.get(key) || 0, count - 1);
      items.forEach((it, i) => it.classList.toggle('hx-pg-off', Math.floor(i / per) !== page));
      box.classList.add('hx-paged');
      if (!pager) {
        pager = document.createElement('div'); pager.className = 'hx-pager';
        pager.innerHTML = '<button type="button" class="prev" aria-label="Previous controls">' + icon('M11 4l-5 5 5 5') + '</button>' +
          '<div class="mid"><div class="dots"></div><span></span></div>' +
          '<button type="button" class="next" aria-label="Next controls">' + icon('M7 4l5 5-5 5') + '</button>';
        const go = d => { const k = pager.dataset.key, n = Number(pager.dataset.count); pages.set(k, Math.min(n - 1, Math.max(0, (pages.get(k) || 0) + d))); apply(); };
        pager.querySelector('.prev').onclick = () => go(-1);
        pager.querySelector('.next').onclick = () => go(1);
        box.append(pager);
      }
      if (box.lastElementChild !== pager) box.append(pager);
      pager.hidden = false; pager.dataset.key = key; pager.dataset.count = count;
      pager.querySelector('.dots').innerHTML = Array.from({length: count}, (_, i) => '<i' + (i === page ? ' class="on"' : '') + '></i>').join('');
      pager.querySelector('.mid span').textContent = 'Page ' + (page + 1) + ' of ' + count;
      pager.querySelector('.prev').disabled = page <= 0;
      pager.querySelector('.next').disabled = page >= count - 1;
    }
  }
  const later = () => { if (!queued) { queued = true; requestAnimationFrame(apply); } };
  new MutationObserver(list => {
    if (list.every(m => m.target.closest && m.target.closest('.hx-pager'))) return;
    later();
  }).observe(document.body, {childList: true, subtree: true});
  phone.addEventListener('change', later);
  addEventListener('resize', later);
  later();
  // Classic+ keeps its preset list open beside the chain and the rig stage lays the panel over its scene: a phone has
  // no room for either, so a phone always shows the Workbench layout (the Mac keeps its own choice).
  if (typeof setLayout === 'function' && typeof workbenchLayoutOf === 'function') {
    const set = setLayout;
    setLayout = function (name, mine) {
      if (mine) ask('layout', workbenchLayoutOf(name));
      const wanted = workbenchLayoutOf(name);
      return set(phone.matches ? 'workbench' : wanted, false);
    };
    const fit = () => { try { if (phone.matches && layout !== 'workbench') set('workbench', false);
                              else if (!phone.matches && options && options.layout && layout !== workbenchLayoutOf(options.layout)) set(options.layout, false); } catch (_) {} };
    phone.addEventListener('change', fit); fit(); setTimeout(fit, 1500);
  }
})();
</script>
<script>
(() => {
  // A page on a phone or an iPad keeps itself current: when the Mac app has been started again (an update), it reloads.
  let build = null;
  const check = () => fetch('/api/build', {cache: 'no-store', credentials: 'same-origin'}).then(r => r.ok ? r.json() : null).then(j => {
    if (!j || !j.build) return;
    if (build === null) build = j.build; else if (j.build !== build && !document.querySelector('.hx-numbox')) location.reload();
  }).catch(() => {});
  check(); setInterval(check, 8000);
  document.addEventListener('visibilitychange', () => { if (!document.hidden) check(); });
})();
</script>
'''

# Focus Mode's model list, on every device: Favorites first among its kinds, as in HX Edit and the Workbench's pickers.
FOCUS_FAVORITES = (
    ("    for (const group of [...lists, {name: 'NAM', tint: [176, 112, 224]}]) {\n",
     "    for (const group of [{name: 'Favorites', tint: [240, 192, 64]}, ...lists, {name: 'NAM', tint: [176, 112, 224]}]) {\n"),
    ("  } else if (picking === 'capture' || pickedKind === 'NAM') {\n",
     "  } else if (picking === 'model' && pickedKind === 'Favorites') {\n"
     "    const favs = state.favorites || [];\n"
     "    rows.append(...favs.map(f => { const m = f.model && catalog.models[f.model];\n"
     "      return row(f.name, m ? m.pictures : [], m ? m.name : '', false, () => { ask('favorite', {index: f.index, dsp: block.dsp, id: block.id}); closePicker(); }); }));\n"
     "    if (!favs.length) rows.innerHTML = '<p>No favorites on the Floor yet, or HX Edit has not read them yet.</p>';\n"
     "  } else if (picking === 'capture' || pickedKind === 'NAM') {\n"),
)


FOCUS_BRIDGE = r"""
<script>
(() => {
  // Focus Mode's host in the Mac app's window: requests go to the same local server as the Workbench's, and what HX
  // Edit shows comes back through /api/live. "exit" (Editor, Esc) goes back to the Workbench page.
  const listeners = new Set();
  const deliver = messages => (messages || []).forEach(data => listeners.forEach(callback => callback({data})));
  let queue = Promise.resolve();
  window.chrome = window.chrome || {};
  window.chrome.webview = {
    addEventListener(type, callback) { if (type === 'message') listeners.add(callback); },
    postMessage(raw) {
      let request;
      try { request = typeof raw === 'string' ? JSON.parse(raw) : raw; } catch (_) { return; }
      if (request && request.name === 'exit') { location.href = '/' + location.search; return; }
      queue = queue.then(() => fetch('/api/action', {method: 'POST', headers: {'Content-Type': 'application/json'},
                                                     body: JSON.stringify(request)}))
        .then(response => response.json()).then(deliver).catch(() => {});
    }
  };
  let version = -1;
  async function poll() {
    try {
      const reply = await (await fetch('/api/live?since=' + version, {cache: 'no-store'})).json();
      if (reply.version !== version) { version = reply.version; deliver(reply.messages); }
    } catch (_) { /* the app is closing */ }
    setTimeout(poll, 300);
  }
  addEventListener('keydown', event => {
    const key = String(event.key).toLowerCase();
    if ((event.metaKey || event.ctrlKey) && key === 's') event.preventDefault();
  }, true);
  addEventListener('DOMContentLoaded', async () => {
    try { deliver(await (await fetch('/api/boot')).json()); } catch (_) { /* nothing yet */ }
    deliver([{type: 'shown', shown: true}]);
    poll();
  });
})();
</script>
"""

# The page's own choices kept in settings.json from one launch to the next, as on Windows (nam_catalog settings).
EXTRA_REFUSED = {'blockCopy': 'Select a block of the chain to copy.', 'blockPaste': 'Paste needs an empty place: click a + first.',
                 'favorite': 'That favorite cannot go there.', 'presetCopy': 'That paste is not possible.'}
SETTING_ACTIONS = {'layout', 'scenePin', 'pin', 'prefs', 'look', 'lookSave', 'menu', 'menuBar'}


def _demo_rewordings():
    """The demo's own changes to the page's words and rules (workbench_demo.offline_page: source.replace("a", "b")
    with plain strings), read from its code, so the live page can take every one of them back."""
    tree = ast.parse(textwrap.dedent(inspect.getsource(workbench_demo.offline_page)))
    pairs = []
    for node in ast.walk(tree):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == 'replace'
                and isinstance(node.func.value, ast.Name) and node.func.value.id == 'source' and len(node.args) >= 2
                and all(isinstance(a, ast.Constant) and isinstance(a.value, str) for a in node.args[:2])):
            pairs.append((node.args[0].value, node.args[1].value))
    return pairs


DEMO_REWORDINGS = _demo_rewordings()


def live_page(source):
    """workbench.html with the demo's browser bridge (its chrome.webview over HTTP) and nothing else of the demo: its
    rewordings taken back, its Focus button and TONE3000 stand-ins turned off."""
    page = workbench_demo.offline_page(source)
    for old, new in reversed(DEMO_REWORDINGS):
        if new != old and new in page:
            page = page.replace(new, old)
    for demo, live in (("if (focusButton) { focusButton.disabled = true; focusButton.title = 'Focus Mode nécessite HX Edit'; }", ""),
                       ("if (!web || web.dataset.offlineTone === 'ready') return;", "return;"),
                       # (TONE3000 is the site itself, in the app window's own pane over the view: workbench_window_macos.m)
                       ("const OLD_PAGES = new Set();", "const OLD_PAGES = new Set(['tone']);"),
                       # (an Amp+Cab block: the amp, or its cab, in the panel: AMP_CAB)
                       ("function drawPanel() {\n  const panel = $('insp'), block = current();",
                        "function drawPanel() {\n  const panel = $('insp'), block = window.hxCabSwap ? hxCabSwap(current()) : current();"),
                       ("    const ctl = el('div', 'ctl'), tabs = el('div', 'tabs'), knobs = el('div', 'knobs' + (list.length > 9 ? ' s' : ''));\n",
                        "    const ctl = el('div', 'ctl'), tabs = el('div', 'tabs'), knobs = el('div', 'knobs' + (list.length > 9 ? ' s' : ''));\n"
                        "    { const bar = window.hxAmpCabBar && hxAmpCabBar(); if (bar) tabs.append(bar); }\n"),
                       ("  const name = model(block).category;\n  return (catalog.lists || []).some(group => group.name === name) ? name",
                        "  const name = block.cab && (catalog.lists || []).some(g => g.name === 'Amp+Cab') ? 'Amp+Cab' : model(block).category;\n  return (catalog.lists || []).some(group => group.name === name) ? name"),
                       # (Tuner: the Floor's own tuner (MIDI CC 68), from any device; the Mac also shows its on-screen one)
                       ("$('tuner').onclick = tuner.toggle;",
                        "$('tuner').onclick = () => { ask('floorTuner', {}); if (/^(127\\.0\\.0\\.1|localhost)$/.test(location.hostname)) tuner.toggle(); };"),
                       # (the whole preset's assignments, as HX Edit's Controller Assign list: ASSIGN_LIST)
                       ("  const fs = a.footswitch, strip = el('div', 'strip')",
                        "  if (window.hxAssignButton) box.append(hxAssignButton());\n  const fs = a.footswitch, strip = el('div', 'strip')"),
                       # (a snapshot's value and a controller's range end take a typed value too: TYPE_VALUES)
                       ("        cell.append(slide, label);\n",
                        "        if (window.hxTypeable && hxTypeable(p)) { label.className = 'hx-typeable'; label.title = 'Click to type a value';"
                        " label.onclick = () => hxEditValue(label, p, v, x => change(s, p.id, x)); }\n        cell.append(slide, label);\n"),
                       ("      cell.append(slide, shownAt);\n",
                        "      if (window.hxTypeable && hxTypeable(p)) { shownAt.className = 'hx-typeable'; shownAt.title = 'Click to type a value';"
                        " shownAt.onclick = () => hxEditValue(shownAt, p, ownValueAt(p, now), x => assign(field, turn(p, x), p.id)); }\n      cell.append(slide, shownAt);\n"),
                       # (the tile's light turns the block on or off with one click, without selecting it)
                       ("const led = el('span', 'led' + (block.enabled ? '' : ' off'));",
                        "const led = el('span', 'led' + (block.enabled ? '' : ' off'));"
                        " if (real.id && real.id !== 'pending') { led.classList.add('hx-pow');"
                        " led.title = real.enabled ? 'Turn off' : 'Turn on'; led.setAttribute('role', 'switch');"
                        " led.setAttribute('aria-checked', real.enabled ? 'true' : 'false');"
                        " led.onpointerdown = event => event.stopPropagation();"
                        " led.onclick = event => { event.stopPropagation(); event.preventDefault();"
                        " ask('set', {dsp: real.dsp, id: real.id, key: '@enabled', value: !real.enabled, phase: 'single'}); }; }"),
                       # (on the rig stage the switch is the dot in the gear's name label)
                       ("if (pv) button.append(el('span', 'pvtag', 'PREVIEW'));",
                        "if (layout === 'stage' && led.classList.contains('hx-pow')) strip.prepend(led);"
                        " if (pv) button.append(el('span', 'pvtag', 'PREVIEW'));")):
        if page.count(demo) != 1:
            raise ValueError('The demo page changed: ' + demo[:40])
        page = page.replace(demo, live)
    return page


# Which presets use which Floor slots (the Floor slots view's "Used by", and its warning before a Clear): each preset's
# IR and NAM slots as it was last seen saved in this editor. Only presets opened here are known.
USAGE = Path(os.environ.get('LOCALAPPDATA', Path.home() / 'Library' / 'Application Support')) / 'HX Edit NAM' / 'mac-slot-usage.json'


def load_usage():
    try:
        found = json.loads(USAGE.read_text(encoding='utf-8'))
        return {k: v for k, v in found.items() if isinstance(v, dict) and isinstance(v.get('slots'), list)}
    except (OSError, ValueError):
        return {}


def usage_rows(usage):
    rows = []
    for key, entry in usage.items():
        try:
            setlist, number = (int(x) for x in key.split(':'))
        except ValueError:
            continue
        rows.append({'setlist': setlist, 'preset': number, 'name': str(entry.get('name') or '')[:48],
                     'slots': [x for x in entry['slots'] if isinstance(x, int) and 1 <= x <= 128]})
    return sorted(rows, key=lambda r: (r['setlist'], r['preset']))


def placeholder_state() -> dict:
    return {'blocks': [], 'selected': None, 'values': {},
            'preset': {'setlist': 0, 'number': 0, 'name': 'Waiting for HX Edit…'},
            'presets': None, 'snapshots': [], 'snapshot': None, 'tempo': None, 'topology': ['A', 'A'],
            'captures': [], 'irs': [], 'versionCaptures': [], 'undoAt': 0, 'redo': False, 'readOnly': True}


class _Checks(focus_view.FocusView):
    """FocusView's own checks (the Windows build's), over the state the page was drawn from and the catalog: no pane,
    no worker thread (FocusView.__init__ is not run)."""
    def __init__(self, state, catalog):
        self.state, self._catalog = state, catalog

    def catalog(self):
        return self._catalog


# The page's requests that FocusView checks, and its check for each (None: refused).
CHECKS = {'set': 'checked_set', 'model': 'checked_model', 'snapshot': 'checked_snapshot', 'preset': 'checked_preset',
          'rename': 'checked_rename', 'assign': 'checked_assign', 'snapValue': 'checked_snap_value',
          'moveSplit': 'checked_split', 'splitType': 'checked_split_type', 'endpoint': 'checked_endpoint',
          'route': 'checked_route', 'remove': 'checked_remove', 'move': 'checked_move', 'add': 'checked_add',
          'ir': 'checked_ir', 'setlist': 'checked_look', 'capture': 'checked_capture'}


class LiveSession(workbench_demo.DemoSession):
    """DemoSession's catalog and page plumbing, with HX Edit's preset instead of the demo's, and no edits."""

    def __init__(self, catalog: dict):
        super().__init__(catalog)
        self.state = placeholder_state()
        self.version = 0
        self.connected = False
        self._last_notice = 0.0
        self.notices = []                 # HX Edit's refusals for the page (workbenchNotice), sent with the next poll
        self.send_command = None          # set by the launcher once HX Edit's script is loaded
        self.captures = []                # the NAM captures on the Floor: [{slot, name, icon}] (read over USB at launch)
        self.nam = None                   # workbench_nam_macos.MacNam: the NAM library, Put on the Floor, TONE3000
        self.outbox = []                  # messages for the page sent with the next poll (the library changing, its status)
        self.history = []                 # [(version, message)]: what every page gets once (live_messages)
        self.client = threading.local()   # per request: remote (an iPad over Wi-Fi), set by LiveHandler
        self._shown_selected = None
        self.scan = None                  # a setlist being read for "Used by": {setlist, done, of}
        self.irs_raw = None
        self.usage = load_usage()          # {"setlist:number": {name, slots}}: the slots each preset opened here plays

    def live(self, state: dict):
        if not isinstance(state, dict):
            return
        merged = placeholder_state()
        merged.update({k: v for k, v in state.items() if v is not None or k in ('selected', 'snapshot')})
        # (the captures' slots are the IR store's too: the IRs drawer lists only the plain IRs, as on Windows)
        capture_slots = {c['slot'] for c in self.captures}
        merged['captures'] = copy.deepcopy(self.captures)
        if self.nam:
            merged['previewing'] = bool(self.nam.trial)
            held = next((i for i in merged.get('irs') or [] if isinstance(i, dict) and i.get('slot') == 128), None)
            if held:
                merged['slot128'] = {'name': held.get('name')}
        if self.nam:
            try:
                ids = self.nam.capture_ids(self.captures)
                for capture in merged['captures']:
                    if capture['slot'] in ids:
                        capture['id'] = ids[capture['slot']]
            except Exception:
                pass
        self.irs_raw = {i.get('slot'): str(i.get('name') or '') for i in merged.get('irs') or [] if isinstance(i, dict)} \
            if merged.get('irs') else getattr(self, 'irs_raw', None)
        merged['irs'] = [i for i in merged.get('irs') or [] if isinstance(i, dict) and i.get('slot') not in capture_slots]
        with self._lock:
            self.state = merged
            self.connected = True
            self.version += 1
            selected = json.dumps(merged.get('selected'), sort_keys=True)
            if self.nam and self.nam.open and selected != self._shown_selected:
                self.outbox.append(self.nam.status(self._selected_block()))
            self._shown_selected = selected
            self._note_usage(merged)
            if self.nam and self.nam.timed_out():
                self.notices.append('The capture did not finish loading. Try Put on the Floor again.')

    def _dsp_cost(self, dsp: int, extra=None, moving=None, exclude=None) -> float:
        loads, stereo = self.catalog.get('loads', {}), self.catalog.get('loadsStereo', {})
        total = 0.0
        for block in self.state.get('blocks') or []:
            if not str(block.get('id', '')).startswith('block') or block.get('dsp') != dsp or block is exclude:
                continue
            model = block.get('model')
            total += float(stereo.get(model, loads.get(model, 0.0)) if block.get('stereo') else loads.get(model, 0.0))
        return total

    def _dsp_state(self) -> list[dict]:
        # (each DSP's use by HX Edit's own figures for the blocks there, rounded as the Floor's meter shows it)
        out = []
        for dsp in (0, 1):
            used = round(self._dsp_cost(dsp), 1)
            out.append({'used': used, 'budget': 75, 'level': 'over' if used > 75 else ''})
        return out

    def notice_from_editor(self, text):
        with self._lock:
            self.notices.append(str(text)[:240])
            self.version += 1

    def live_messages(self, since: int) -> dict:
        with self._lock:
            if since == self.version:
                return {'version': self.version, 'connected': self.connected, 'messages': []}
            notices, self.notices = self.notices, []
            outbox, self.outbox = self.outbox, []
            # (each word once for every page that polls, the Mac's window and an iPad alike: kept with the version it
            # came at; a page that has just opened gets none of the old ones)
            for message in outbox + [{'type': 'notice', 'text': text} for text in notices]:
                self.history.append((self.version, message))
            del self.history[:-200]
            fresh = [m for v, m in self.history if v > since] if since >= 0 else \
                [m for v, m in self.history if m.get('type') in ('hxTone', 'hxScan', 'usage', 'library', 'session')][-8:]
            return {'version': self.version, 'connected': self.connected,
                    'messages': [{'type': 'state', 'state': copy.deepcopy(self.state)}, {'type': 'dsp', 'dsp': self._dsp_state()}] + fresh}

    def _note_usage(self, state):
        """The loaded preset's slots, kept while it is as saved (not modified), so "Used by" knows it next time."""
        preset = state.get('preset') or {}
        if not state.get('presetKnown') or state.get('modified') is not False or not isinstance(preset.get('number'), int):
            return
        key = f"{preset.get('setlist', 0)}:{preset['number']}"
        slots = sorted({b['slot'] for b in state.get('blocks') or [] if isinstance(b.get('slot'), int) and 1 <= b['slot'] <= 128})
        entry = {'name': str(preset.get('name') or ''), 'slots': slots}
        if self.usage.get(key) == entry:
            return
        self.usage[key] = entry
        try:
            USAGE.parent.mkdir(parents=True, exist_ok=True)
            USAGE.with_suffix('.tmp').write_text(json.dumps(self.usage), encoding='utf-8')
            USAGE.with_suffix('.tmp').replace(USAGE)
        except OSError:
            pass
        self.outbox[:] = [m for m in self.outbox if m.get('type') != 'usage']
        self.outbox.append({'type': 'usage', 'usage': usage_rows(self.usage)})

    # ---- the NAM library and TONE3000 (workbench_nam_macos) ------------------------------------------------------
    def _selected_block(self):
        selected = self.state.get('selected')
        if not isinstance(selected, dict) or not str(selected.get('id', '')).startswith('block'):
            return None
        found = any(b.get('dsp') == selected.get('dsp') and b.get('id') == selected.get('id') for b in self.state.get('blocks') or [])
        return {'dsp': selected['dsp'], 'id': selected['id']} if found else None

    def _library_messages(self, status=False):
        if not self.nam:
            return []
        found = [{'type': 'library', 'library': self.nam.view(self.captures)}]
        if status or self.nam.open:
            found.append(self.nam.status(self._selected_block()))
        with self._lock:                  # (TONE3000's list: drawn by the poller, so it comes with the next poll)
            self.outbox[:] = [m for m in self.outbox if m.get('type') != 'hxTone']
            self.outbox.append({'type': 'hxTone', 'items': copy.deepcopy(self.nam.tone_items),
                                'trial': (self.nam.trial or {}).get('id'), 'busy': bool(self.nam.loading),
                                'held': self.nam.held128})
            self.version += 1
        return found

    def say(self, text, refresh=False):
        """A word for the page from the library's background work (MacNam), with the library again when it changed."""
        with self._lock:
            if refresh:
                found = self._library_messages()
                self.outbox.extend(found)
            self.notices.append(str(text)[:300])
            self.version += 1

    def refresh(self):
        with self._lock:
            found = self._library_messages()
            self.outbox.extend(found)
            self.version += 1

    def command(self, command):
        if self.send_command:
            self.send_command(command)

    def preview_ended(self, payload):
        if self.nam:
            self.say(self.nam.preview_ended(payload), refresh=True)

    def nam_loaded(self, payload):
        if not self.nam:
            return
        text = self.nam.loaded(payload)
        slot, name = payload.get('slot'), payload.get('name')
        if not payload.get('error') and isinstance(slot, int) and 1 <= slot <= 127:
            import capture_icons
            try:
                icon = capture_icons.pick(str(name))
            except Exception:
                icon = ''
            self.captures = [c for c in self.captures if c['slot'] != slot] + [{'slot': slot, 'name': str(name), 'icon': icon}]
            self.captures.sort(key=lambda c: c['slot'])
            with self._lock:
                self.state['captures'] = copy.deepcopy(self.captures)
                self.state['irs'] = [i for i in self.state.get('irs') or [] if i.get('slot') != slot]
                self.version += 1
        self.say(text, refresh=True)

    def _nam_request(self, name, value):
        nam = self.nam
        if nam is None:
            return self._notice('The NAM library is not available in this build.')
        if name == 'library':
            try:
                changed = nam.edit(value)
            except (OSError, ValueError, KeyError) as error:
                return self._notice(f'Library: {error}')
            return self._library_messages() if changed else []
        if name == 'choose':
            if isinstance(value, dict) and value.get('kind') == 'export':
                nam.export(value.get('id'))
            return []
        if name == 'levels':
            do = value.get('do') if isinstance(value, dict) else None
            if do == 'open':
                if value.get('page') != 'library':
                    return [{'type': 'session', 'kind': 'closed'}] + self._notice('Levels is not in the Mac beta yet.')
                nam.open = True
                return self._library_messages(status=True)
            if do == 'close':
                nam.open = False
                return []
            chosen = value.get('slot')
            if do == 'load' and isinstance(value.get('arg'), str) and chosen is not None:
                if isinstance(chosen, bool) or not isinstance(chosen, int) or not 1 <= chosen <= 127:
                    return self._notice('Choose a slot from 1 to 127 (128 is kept for previews).')
                with self._lock:
                    block = self._selected_block()
                    taken = {c['slot'] for c in self.captures} | {i.get('slot') for i in self.state.get('irs') or []}
                    here = {b.get('slot') for b in self.state.get('blocks') or [] if isinstance(b.get('slot'), int)}
                if chosen in taken and value.get('replace') is not True:
                    return self._notice(f'Slot {chosen} is in use. Choose it again and confirm to replace it.')
                if chosen in here and value.get('replace') is True:
                    block = None                     # (the preset already plays that slot: it now plays the new capture)
                problem = nam.put_on_floor(value['arg'], block, set(), slot=chosen, replace=chosen in taken)
                return self._notice(problem) if problem else self._library_messages(status=True)
            if do in ('load', 'use') and isinstance(value.get('arg'), str):
                with self._lock:
                    block = self._selected_block()
                    on_floor = {c['slot'] for c in self.captures}
                    slots = nam.floor_slots(self.captures).get(value['arg'], [])
                if do == 'use' or slots:
                    if not slots:
                        return self._notice('That capture is not on the Floor yet: use Put on the Floor.')
                    if not block:
                        return self._notice('Select a block in the chain first, then Use on the selected block.')
                    return self._send({'action': 'capture', 'dsp': block['dsp'], 'id': block['id'], 'slot': slots[0]})
                problem = nam.put_on_floor(value['arg'], block, on_floor)
                return self._notice(problem) if problem else self._library_messages(status=True)
            if do == 'pick' and isinstance(value.get('arg'), str):
                with self._lock:
                    block = self._selected_block()
                    on_floor = {c['slot'] for c in self.captures}
                problem = nam.put_on_floor(value['arg'], block, on_floor, preview=True)
                return self._notice(problem) if problem else self._library_messages(status=True)
            if do == 'end':
                problem = nam.end_preview()
                return self._notice(problem) if problem else self._library_messages(status=True)
            if do == 'replace' and value.get('arg') == 128:
                problem = nam.replace_128()
                return self._notice(problem) if problem else self._library_messages(status=True)
            if do in ('replace', 'listen', 'listenStop'):
                return self._notice('That is not in the Mac beta yet.')
            return self._notice('That is not in the Mac beta yet.')
        if name == 'tray':
            if isinstance(value, dict) and value.get('do') == 'source':
                return self._send({'action': 'tool', 'mode': 3})
            if isinstance(value, dict) and value.get('do') == 'end':
                problem = nam.end_preview()
                return self._notice(problem) if problem else self._library_messages(status=True)
            return self._notice('Preview is not in the Mac beta yet: the tray lists what you downloaded.')
        return []

    def _floor_name(self, text):
        from nam_convert import ascii_name, keep_end
        return keep_end(ascii_name(' '.join(str(text or '').split()))) if str(text or '').strip() else ''

    def _rename(self, name, value):
        """Rename a capture or an IR on the Floor (irRename {slot, name}: HX Edit's own IR rename), or a capture of the
        library (libRename {id, name, floor}: there, and on the Floor too when asked and it is there)."""
        if not isinstance(value, dict):
            return []
        if name == 'irRename':
            slot = value.get('slot')
            with self._lock:
                used = {c['slot'] for c in self.captures} | {i.get('slot') for i in self.state.get('irs') or []}
            if isinstance(slot, bool) or not isinstance(slot, int) or slot not in used:
                return self._notice('That slot is empty on the Floor.')
            floor = self._floor_name(value.get('name'))
            if not floor:
                return self._notice('Type a name (plain letters and numbers, up to 31 characters).')
            return self._send({'action': 'irRename', 'slot': slot, 'name': floor})
        if not self.nam or value.get('id') not in self.nam.library.entries():
            return self._notice('That capture is not in the library.')
        with self._lock:
            slots = self.nam.floor_slots(self.captures).get(value['id'], [])
        try:
            floor = self.nam.rename(value['id'], value.get('name'))
        except (OSError, ValueError, KeyError) as error:
            return self._notice(f'Rename: {error}')
        for slot in slots[:1] if value.get('floor') else []:
            self.nam.links[slot] = {'id': value['id'], 'name': self._capture_name(slot)}
            self._send({'action': 'irRename', 'slot': slot, 'name': floor})
        return self._library_messages()

    def _scan(self, value):
        """Read a setlist's presets for "Used by" ({setlist}), or stop it ({stop: true})."""
        if isinstance(value, dict) and value.get('stop'):
            return self._send({'action': 'scanCancel'})
        setlist = value.get('setlist') if isinstance(value, dict) else None
        if isinstance(setlist, bool) or not isinstance(setlist, int) or not 0 <= setlist <= 7:
            return []
        if self.nam and (self.nam.trial or self.nam.loading):
            return self._notice('End the preview or wait for the capture first.')
        self.scan = {'setlist': setlist, 'done': 0, 'of': 128}
        self.outbox.append({'type': 'hxScan', 'scan': dict(self.scan)})
        return self._send({'action': 'scanSetlist', 'setlist': setlist, 'numbers': list(range(128))}) + \
            self._notice(f'Reading setlist {setlist + 1}: each preset is opened in turn on the Floor. About two minutes.')

    def scanned(self, payload):
        with self._lock:
            if payload.get('finished'):
                done = (self.scan or {}).get('done', 0)
                self.scan = None
                self.outbox.append({'type': 'hxScan', 'scan': None})
                self.notices.append(f"Stopped reading presets: {payload['error']}." if payload.get('error')
                                    else f'Read {done} presets. "Used by" knows them now.')
                self.version += 1
                return
            setlist, number, slots = payload.get('setlist'), payload.get('number'), payload.get('slots')
            if not (isinstance(setlist, int) and isinstance(number, int) and isinstance(slots, list)):
                return
            self.usage[f'{setlist}:{number}'] = {'name': str(payload.get('name') or '')[:32],
                                                  'slots': [x for x in slots if isinstance(x, int)]}
            self.scan = {'setlist': setlist, 'done': payload.get('done', 0), 'of': payload.get('of', 128)}
            self.outbox[:] = [m for m in self.outbox if m.get('type') not in ('usage', 'hxScan')]
            self.outbox.extend([{'type': 'usage', 'usage': usage_rows(self.usage)}, {'type': 'hxScan', 'scan': dict(self.scan)}])
            self.version += 1
            if payload.get('done', 0) % 16 == 0 or payload.get('done') == payload.get('of'):
                try:
                    USAGE.parent.mkdir(parents=True, exist_ok=True)
                    USAGE.with_suffix('.tmp').write_text(json.dumps(self.usage), encoding='utf-8')
                    USAGE.with_suffix('.tmp').replace(USAGE)
                except OSError:
                    pass

    def _check_slots(self):
        """Check Floor slots: HX Edit reads every slot's name back from the Floor; a few seconds later the captures
        are compared with what it found (gone: taken off the list; renamed: the new name)."""
        before = {c['slot']: c['name'] for c in self.captures}
        self._send({'action': 'checkSlots'})
        def compare():
            time.sleep(5)
            fresh = self._read_irs_raw()
            if fresh is None:
                self.say('Check Floor slots: HX Edit did not answer. Try again in a moment.')
                return
            gone = sorted(slot for slot in before if slot not in fresh)
            renamed = sorted(slot for slot in before if slot in fresh and fresh[slot] != before[slot])
            with self._lock:
                self.captures = [dict(c, name=fresh.get(c['slot'], c['name'])) for c in self.captures if c['slot'] not in gone]
                self.state['captures'] = copy.deepcopy(self.captures)
                self.version += 1
            words = [f'Checked all 128 slots: {len(fresh)} in use.']
            if gone:
                words.append(f"Empty now: slot{'s' if len(gone) > 1 else ''} {', '.join(map(str, gone))}.")
            if renamed:
                words.append(f"Renamed on the Floor: slot{'s' if len(renamed) > 1 else ''} {', '.join(map(str, renamed))}.")
            if not gone and not renamed:
                words.append('Everything matches.')
            self.say(' '.join(words), refresh=True)
        threading.Thread(target=compare, daemon=True).start()
        return self._notice('Checking every slot on the Floor…')

    def _read_irs_raw(self):
        """Every used slot as HX Edit's IR list has it now ({slot: name}), captures included, from the last reading."""
        raw = getattr(self, 'irs_raw', None)
        return dict(raw) if isinstance(raw, dict) else None

    def _clear(self, value):
        """The Floor slots view's Clear ({slots}), asked of the player on the page first: only slots shown in use, none a
        block of the loaded preset uses (workbench.checked_clear's rules). HX Edit clears them one by one."""
        slots = value.get('slots') if isinstance(value, dict) else None
        if (not isinstance(slots, list) or not 1 <= len(slots) <= 128 or len(set(map(repr, slots))) != len(slots)
                or any(isinstance(x, bool) or not isinstance(x, int) or not 1 <= x <= 128 for x in slots)):
            return []
        with self._lock:
            used = {c['slot'] for c in self.captures} | {i.get('slot') for i in self.state.get('irs') or []}
            here = {b.get('slot') for b in self.state.get('blocks') or [] if isinstance(b.get('slot'), int)}
            if set(slots) & here:
                return self._notice('A block of this preset uses one of those slots. Change that block first, then clear it.')
            if not set(slots) <= used:
                return self._notice('One of those slots is already empty.')
            self.state['clearing'] = sorted(slots)
            self.version += 1
        return self._send({'action': 'irClear', 'slots': sorted(slots)})

    def ir_cleared(self, payload):
        cleared = [x for x in payload.get('cleared') or [] if isinstance(x, int)]
        with self._lock:
            self.captures = [c for c in self.captures if c['slot'] not in cleared]
            self.state['captures'] = copy.deepcopy(self.captures)
            self.state['irs'] = [i for i in self.state.get('irs') or [] if i.get('slot') not in cleared]
            self.state['clearing'] = []
            self.version += 1
        if self.nam:
            for slot in cleared:
                self.nam.links.pop(slot, None)
            self.nam._save_links()
        words = (f"Cleared slot{'s' if len(cleared) != 1 else ''} {', '.join(map(str, cleared))} on the Floor." if cleared else '')
        if payload.get('error'):
            words = (words + ' ' if words else '') + f"Stopped: {payload['error']}."
        self.say(words or 'Nothing was cleared.', refresh=True)

    def _capture_name(self, slot):
        return next((c['name'] for c in self.captures if c['slot'] == slot), '')

    def ir_renamed(self, payload):
        slot, new = payload.get('slot'), payload.get('name')
        if payload.get('error') or not isinstance(slot, int) or not isinstance(new, str):
            self.say(f"Slot {slot} was not renamed: {payload.get('error') or 'no answer from HX Edit'}.")
            return
        old = self._capture_name(slot)
        with self._lock:
            for capture in self.captures:
                if capture['slot'] == slot:
                    capture['name'] = new
            self.state['captures'] = copy.deepcopy(self.captures)
            for ir in self.state.get('irs') or []:
                if ir.get('slot') == slot:
                    ir['name'] = new
            self.version += 1
        if self.nam:
            self.nam.renamed(slot, new, old)
        self.say(f'Slot {slot} is now called {new} on the Floor.', refresh=True)

    def _tool_request(self, name, value):
        """TONE3000's pane: placed over the page's TONE3000 view (workbench_window_macos.m hx_workbench_tool)."""
        rect = value if isinstance(value, dict) else {}
        number = lambda key: rect.get(key) if isinstance(rect.get(key), (int, float)) and not isinstance(rect.get(key), bool) else None
        box = {key: number(key) for key in ('x', 'y', 'w', 'h')}
        if getattr(self.client, 'remote', False):
            return [{'type': 'session', 'kind': 'toolFailed', 'data': {'text': 'TONE3000 opens in the Mac\'s own window. Use it there, then put captures on the Floor from here.'}}] if name == 'tool' else []
        if name == 'toolClose':
            return self._send({'action': 'tool', 'mode': 2})
        if name == 'tool' and rect.get('name') != 'tone':
            return [{'type': 'session', 'kind': 'toolFailed', 'data': {'text': 'That tool is not in the Mac beta yet.'}}]
        if name in ('tool', 'toolPlace', 'toolDock', 'toolFront'):
            if name == 'toolFront' or None in box.values():
                return [{'type': 'session', 'kind': 'toolOpen'}] if name == 'toolFront' else []
            mode = 1 if rect.get('hide') else 0
            self._send({'action': 'tool', 'mode': mode, **box})
            if name == 'tool':
                return [{'type': 'session', 'kind': 'toolOpen'}] + self._library_messages()
        return []

    @staticmethod
    def options() -> dict:
        settings = nam_catalog.load_settings()
        return {'layout': workbench.layout_of(settings), 'realNames': nam_catalog.real_names_on(),
                'scenePin': workbench.scene_pin_of(settings), 'menuRow': False, 'menuBar': False, 'level': False}

    def boot_messages(self) -> list[dict]:
        settings = nam_catalog.load_settings()
        self.look = focus_view.look_view(settings)
        found = [m for m in super().boot_messages() if m.get('type') not in ('options', 'look', 'library')]
        return found + self._library_messages() + [{'type': 'usage', 'usage': usage_rows(self.usage)},
                                                   {'type': 'look', 'look': copy.deepcopy(self.look)},
                        {'type': 'options', 'options': self.options()},
                        {'type': 'pins', 'pins': workbench.pinned(settings)},
                        {'type': 'prefs', 'prefs': workbench.prefs(settings)}]

    def _setting(self, name, value) -> list[dict]:
        """The page's own choices, kept in settings.json (the Windows launcher's handling of the same requests)."""
        settings = nam_catalog.load_settings()
        if name == 'layout':
            choice = workbench.checked_layout(value)
            if choice:
                nam_catalog.save_setting(workbench.LAYOUT, choice)
            return [{'type': 'options', 'options': self.options()}]
        if name == 'scenePin':
            choice = workbench.checked_scene_pin(value)
            if choice is not None:
                nam_catalog.save_setting(workbench.SCENE_PIN, choice)
            return [{'type': 'options', 'options': self.options()}]
        if name == 'pin':
            pins = workbench.pins_after(settings, value)
            if pins is not None:
                nam_catalog.save_setting(workbench.PINS, pins)
            return [{'type': 'pins', 'pins': workbench.pinned(nam_catalog.load_settings())}]
        if name == 'prefs':
            prefs = workbench.prefs_after(settings, value)
            if prefs is not None:
                nam_catalog.save_setting(workbench.PREFS, prefs)
            return [{'type': 'prefs', 'prefs': workbench.prefs(nam_catalog.load_settings())}]
        if name == 'look':
            with self._lock:
                changed = _Checks(self.state, self.catalog).changed_look(value, settings)
            for key, kept in changed.items():
                nam_catalog.save_setting(key, kept)
            if not changed:
                return self._notice('That scene cannot be used for this preset.')
            self.look = focus_view.look_view(nam_catalog.load_settings())
            return [{'type': 'look', 'look': copy.deepcopy(self.look)}]
        if name == 'lookSave':
            return self._notice('Sending pictures to the Floor is not in the Mac beta yet.')
        if name == 'menuBar':
            return []
        # menu
        if value == 'realNames':
            nam_catalog.save_setting(nam_catalog.REAL_NAMES_KEY, not nam_catalog.real_names_on())
            return [{'type': 'options', 'options': self.options()},
                    {'type': 'notice', 'text': 'Real gear names: ' + ('on' if nam_catalog.real_names_on() else 'off') +
                                               '. Quit and open HX Edit Unbound Beta again to see it.'}]
        if value == 'classic':
            return self._send({'action': 'classic'})
        if value == 'checkSlots':
            return self._check_slots()
        if value == 'focus':
            return []                      # (the page goes to /focus itself)
        return self._notice('Not in the Mac beta yet: use HX Edit\'s own window (Unbound > Switch to Classic HX Edit).')

    def handle(self, request: object) -> list[dict]:
        name = request.get('name') if isinstance(request, dict) else None
        if name in PAGE_ONLY:
            return []
        if name == 'floor':        # (the page asks for the Floor look's art packs at load: none in this build)
            return [{'type': 'floor', 'floor': {'demo': True, 'packs': [], 'choice': None}}]
        value = request.get('value')
        if name in SETTING_ACTIONS:
            return self._setting(name, value)
        if name == 'clear':
            return self._clear(value)
        if name == 'scanSetlist':
            return self._scan(value)

        if name in ('irRename', 'libRename'):
            return self._rename(name, value)
        if name in ('library', 'choose', 'levels', 'tray'):
            return self._nam_request(name, value)
        if name in ('tool', 'toolPlace', 'toolClose', 'toolDock', 'toolFront'):
            return self._tool_request(name, value)
        if name == 'tempoMode':
            return self._send({'action': 'tempoMode', 'mode': value}) if value in (0, 1, 2) and not isinstance(value, bool) else []
        if name in ('blockCopy', 'blockPaste', 'favorite', 'presetCopy'):
            with self._lock:
                command = self._checked_extra(name, value)
            return self._send(command) if command else self._notice(EXTRA_REFUSED[name])
        if name == 'tempo':
            ok = isinstance(value, (int, float)) and not isinstance(value, bool) and value == value and 30 <= value <= 240
            return self._send({'action': 'tempo', 'value': round(float(value), 1)}) if ok else self._notice('Tempo: 30 to 240 BPM.')
        if name in ('undo', 'redo', 'save'):
            return self._send({'action': name})
        if name == 'select':
            with self._lock:
                command = self._checked_simple('select', value)
            return self._send(command)
        if name == 'floorTuner':
            return self._floor_tuner()
        if name == 'assign' and isinstance(value, dict) and value.get('field') in ('fsLabel', 'fsColor') and value.get('where') in ('footswitch', 'controller'):
            with self._lock:
                checks = _Checks(self.state, self.catalog)
                command = checks.checked_assign({k: v for k, v in value.items() if k not in ('where', 'labelKey')})
                block = checks._block(value)
            key = value.get('labelKey') or ''
            model = (self.catalog.get('models') or {}).get((block or {}).get('model')) or {}
            if command and (not key or key in {p.get('id') for p in model.get('params') or []}):
                return self._send({**command, 'where': value['where'], **({'key': key} if key else {})})
            return self._notice('That switch cannot be changed there.')
        if name == 'saveFavorite' and isinstance(value, dict):
            title = str(value.get('name') or '').strip()
            block = _Checks(self.state, self.catalog)._block(value)
            if not block or not str(block.get('id', '')).startswith('block') or not 1 <= len(title) <= 16 \
                    or not all(32 <= ord(ch) < 127 for ch in title):
                return self._notice('A favorite needs a block of the chain and a name of 1 to 16 plain letters, digits or signs.')
            return self._send({'action': 'saveFavorite', 'dsp': block['dsp'], 'id': block['id'], 'name': title})
        if name in ('model', 'add') and isinstance(value, dict) and value.get('ampcab') is True:
            with self._lock:
                command = self._ampcab_pick(name, value)
            return self._send(command) if command else self._notice('That amp has no cab of its own to add with it.')
        if name in ('set', 'model') and isinstance(value, dict) and re.fullmatch(r'cab\d{1,2}', str(value.get('id', ''))):
            with self._lock:
                command = self._cab_request(name, value)
            return self._send(command) if command else ([] if name == 'set' else self._notice('That is not a cab HX Edit offers.'))
        if name in ('model', 'add') and isinstance(value, dict) and isinstance(value.get('stereo'), bool):
            with self._lock:
                command = self._stereo_pick(name, value)
            if command:
                return self._send(command)
        if name in CHECKS:
            with self._lock:
                command = getattr(_Checks(self.state, self.catalog), CHECKS[name])(value)
            if command is None:
                return [] if name in ('set', 'snapValue') else self._notice(REFUSED.get(name, 'HX Edit cannot do that here.'))
            return self._send(command)
        now = time.monotonic()
        if now - self._last_notice < 5:
            return []
        self._last_notice = now
        return self._notice(READ_ONLY)

    def _floor_tuner(self):
        """The Floor's own tuner on or off: MIDI CC 68 to it over USB, as its Command Center and MIDI in do (any value
        toggles it), on its base channel (1 unless changed in Global Settings > MIDI/Tempo)."""
        try:
            sent = floor_midi_cc(68, 127, channel=int(nam_catalog.load_settings().get('floorMidiChannel', 1)))
        except Exception as error:                                   # (no CoreMIDI, nothing to send to)
            return self._notice('The Floor\'s tuner could not be reached: ' + str(error)[:160])
        return [] if sent else self._notice('The Floor is not listed as a MIDI device on this Mac. Is its USB cable in?')

    def _ampcab_pick(self, name, value):
        """An amp picked from the Amp+Cab category: added, or a block changed, as an amp with its own cab."""
        links = self.catalog.get('cablinks') or {}
        if value.get('symbol') not in links:
            return None
        checks = _Checks(self.state, self.catalog)
        plain = {k: v for k, v in value.items() if k not in ('ampcab', 'stereo')}
        if name == 'add':
            command = checks.checked_add(plain)
        else:
            block = checks._block(plain)
            if not block or not str(block.get('id', '')).startswith('block'):
                return None
            command = checks.checked_model(plain) if plain.get('symbol') != block.get('model') else \
                {'action': 'model', 'dsp': block['dsp'], 'id': block['id'], 'symbol': plain['symbol']}
        if command:
            command['ampcab'] = True
        return command

    def _cab_request(self, name, value):
        """A control or the model of an Amp+Cab block's cab ("cabN", named by its amp's "@cab"), or None."""
        dsp = value.get('dsp')
        owner = next((b for b in self.state.get('blocks') or [] if isinstance(b, dict) and b.get('dsp') == dsp
                      and isinstance(b.get('cab'), dict) and b['cab'].get('id') == value.get('id')), None)
        if not owner:
            return None
        cab = owner['cab']
        if name == 'model':
            symbol = value.get('symbol')
            cabs = {m for g in self.catalog.get('lists') or [] if g.get('name') == 'Cab' for f in g['folders'] for m in f['models']}
            if symbol not in cabs or symbol == cab.get('model'):
                return None
            return {'action': 'model', 'dsp': dsp, 'id': cab['id'], 'symbol': symbol}
        model = (self.catalog.get('models') or {}).get(cab.get('model')) or {}
        key, val, phase = value.get('key'), value.get('value'), value.get('phase')
        if key not in {p.get('id') for p in model.get('params') or []} or phase not in ('single', 'begin', 'move', 'end'):
            return None
        if isinstance(val, bool) or not isinstance(val, (int, float)) or val != val:
            return None
        return {'action': 'set', 'dsp': dsp, 'id': cab['id'], 'key': key, 'value': val, 'phase': phase}

    def _stereo_pick(self, name, value):
        """A model picked from a Stereo folder (stereo True) or from the Mono folder of a category that has one (False)."""
        stereo_models = {m for g in self.catalog.get('lists') or [] for f in g['folders'] if f.get('stereo') for m in f['models']}
        if value['stereo'] and value.get('symbol') not in stereo_models:
            return None
        checks = _Checks(self.state, self.catalog)
        if name == 'add':
            command = checks.checked_add({k: v for k, v in value.items() if k != 'stereo'})
            if command and value['stereo']:
                command['stereo'] = True
            return command
        block = checks._block(value)
        if not block or not str(block.get('id', '')).startswith('block'):
            return None
        if value.get('symbol') == block.get('model') and bool(block.get('stereo')) == value['stereo']:
            return None
        command = checks.checked_model(value) if value.get('symbol') != block.get('model') else \
            {'action': 'model', 'dsp': block['dsp'], 'id': block['id'], 'symbol': value['symbol']}
        if command:
            command['stereo'] = value['stereo']
        return command

    def _send(self, command):
        if command and self.send_command:
            self.send_command(command)
        return []

    def _checked_extra(self, name, value):
        """Copy and paste (blocks, presets) and favorites, checked against the state the page was drawn from."""
        if not isinstance(value, dict):
            return None
        blocks = self.state.get('blocks') or []
        whole = lambda n: isinstance(n, int) and not isinstance(n, bool)
        def chain_block(v):
            return any(b.get('dsp') == v.get('dsp') and b.get('id') == v.get('id') and str(b.get('id', '')).startswith('block') for b in blocks)
        def empty_place(v):
            if not (v.get('dsp') in (0, 1) and v.get('lane') in (0, 1) and whole(v.get('place')) and 0 <= v['place'] <= 7):
                return False
            return not any(b.get('dsp') == v['dsp'] and str(b.get('id', '')).startswith('block') and b.get('path') == v['lane']
                           and b.get('position') == v['place'] for b in blocks)
        if name == 'blockCopy':
            return {'action': 'blockCopy', 'dsp': value['dsp'], 'id': value['id']} if chain_block(value) else None
        if name == 'blockPaste':
            return {'action': 'blockPaste', 'dsp': value['dsp'], 'lane': value['lane'], 'place': value['place']} if empty_place(value) else None
        if name == 'favorite':
            index = value.get('index')
            if not whole(index) or not any(f.get('index') == index for f in self.state.get('favorites') or []):
                return None
            if value.get('id') is not None:
                return {'action': 'favorite', 'index': index, 'dsp': value.get('dsp'), 'id': value['id']} if chain_block(value) else None
            return {'action': 'favorite', 'index': index, **{k: value[k] for k in ('dsp', 'lane', 'place')}} if empty_place(value) else None
        if name == 'presetCopy':
            src, dst = value.get('from'), value.get('to')
            ok = lambda p: isinstance(p, dict) and whole(p.get('setlist')) and whole(p.get('number')) and 0 <= p['setlist'] <= 7 and 0 <= p['number'] <= 127
            if not (ok(src) and ok(dst)) or (src['setlist'], src['number']) == (dst['setlist'], dst['number']):
                return None
            return {'action': 'presetCopy', 'from': {'setlist': src['setlist'], 'number': src['number']},
                    'to': {'setlist': dst['setlist'], 'number': dst['number']}}
        return None

    def _checked_simple(self, name, value):
        """Selecting a block the preset has, recalling one of its snapshots, or HX Edit's own Undo / Redo."""
        if name in ('undo', 'redo'):
            return {'action': name}
        if name == 'snapshot':
            return focus_view.FocusView.checked_snapshot(_Checks(self.state, self.catalog), value)
        if isinstance(value, dict) and value.get('dsp') in (0, 1) and isinstance(value.get('id'), str):
            found = any(b.get('dsp') == value['dsp'] and b.get('id') == value['id'] for b in self.state.get('blocks') or [])
            if found:
                return {'action': 'select', 'dsp': value['dsp'], 'id': value['id']}
        return None

    def import_document(self, document: object) -> list[dict]:
        return self._notice(READ_ONLY)

    def import_native_data(self, data: bytes, filename: str) -> list[dict]:
        return self._notice(READ_ONLY)

    def import_nam_data(self, data: bytes, filename: str) -> list[dict]:
        if not self.nam:
            return self._notice('The NAM library is not available in this build.')
        try:
            _, new = self.nam.import_data(data, filename)
        except (OSError, ValueError) as error:
            return self._notice(f'{Path(str(filename)).name}: {error}')
        return self._library_messages() + ([] if new else self._notice(f'{Path(str(filename)).name} is already in your library.'))

    def import_demo_picture(self, value: object) -> list[dict]:
        if not self.nam:
            return []
        try:
            self.nam.picture(value)
        except (OSError, ValueError, KeyError) as error:
            return self._notice(f'Picture: {error}')
        return self._library_messages()

    def export_nam_data(self, identity: str):
        return None


IPAD_KEY_SETTING = 'macRemoteKey'


def remote_key():
    """The key an iPad's Safari needs (in the address once, then a cookie): made once, kept in settings.json."""
    import secrets
    key = nam_catalog.load_settings().get(IPAD_KEY_SETTING)
    if not (isinstance(key, str) and len(key) == 12 and key.isalnum()):
        key = secrets.token_hex(6)
        nam_catalog.save_setting(IPAD_KEY_SETTING, key)
    return key


def lan_address():
    """This Mac's address on the local network (no packet is sent), or None."""
    import socket
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect(('192.168.0.1', 9))
            address = probe.getsockname()[0]
        return None if address.startswith('127.') else address
    except OSError:
        return None


# A phone: the same Workbench, every tool in it, laid out for one hand: the top bar on three rows (the preset; undo,
# tempo, Editor | Focus; the snapshots), the chain scrolling sideways, the block's panel under it scrolling up and down,
# the rail as a tab bar at the bottom, drawers and pickers over the whole width.
PHONE_STYLE = '''<style>
@media (max-width: 700px), (max-height: 500px) and (pointer: coarse) {
  html, body { overflow: hidden; }
  .app { height: 100dvh !important; grid-template-columns: minmax(0, 1fr) !important; grid-template-rows: auto auto minmax(0, 1fr) auto !important;
    padding: env(safe-area-inset-top) 0 0 !important; }
  .app > * { grid-column: 1 !important; }
  .app > .top { grid-row: 1 !important; flex-wrap: wrap; gap: 6px; row-gap: 6px; padding: 6px 8px 8px !important; }
  .top .logo { width: 40px; height: 40px; order: 0; } .top .logo button { width: 40px; }
  .top .now { order: 1; flex: 0 0 calc(100% - 100px); min-width: 0; } .top #save { order: 2; width: 38px; height: 38px; }
  .top .pair { margin-left: 2px; }
  .top .grow { display: none; }
  .top .pair { order: 3; } .top #hxTempoMode { order: 4; margin: 0; } .top #tempo { order: 5; } .top .view { order: 6; margin-left: auto; }
  .top .snaps { order: 20; flex: 1 1 100%; margin: 0 !important; }
  .top .snaps button { flex: 1 0 auto; height: 34px; }
  .preset strong { font-size: 16px; } .preset strong span { max-width: none !important; } .preset small { font-size: 11px; }
  .now .step { width: 30px; height: 40px; } .now .pencil { display: none; }
  .view button { padding: 0 12px; height: 34px; }
  .app > .board { position: fixed !important; left: -6000px !important; top: 0 !important; width: 1100px !important; height: 700px !important;
    visibility: hidden !important; pointer-events: none !important; }
  .hx-pchain { display: grid !important; grid-row: 2 !important; grid-column: 1 !important; gap: 10px; padding: 8px 10px 10px; max-height: 44vh;
    overflow-y: auto; border-bottom: 1px solid var(--line); background: linear-gradient(180deg, #13151a, var(--bg)); -webkit-overflow-scrolling: touch; }
  .app.full > .hx-pchain { display: none !important; }
  .hx-pchain { max-height: 30vh; }
  /* (the selected block's card on one or two short lines, so its controls get the room) */
  .insp > .card { grid-template-columns: minmax(0, 1fr) !important; padding: 8px 12px !important; gap: 6px !important; }
  .insp > .card > .pic { display: none !important; }
  .insp > .card h4 { font-size: 16px !important; margin: 0; } .insp > .card p { font-size: 12px; margin: 0; }
  .insp > .card .btnrow .btn { height: 34px; min-height: 34px; padding-top: 0; padding-bottom: 0; }
  /* (each part of the panel as tall as it is: a NAM block's capture card under its knobs, never over them) */
  .app > .insp, .app > .insp.nam { grid-template-rows: none !important; grid-auto-rows: max-content !important; }
  .insp > .capt { border-left: 0 !important; border-top: 1px solid var(--line); overflow: visible; padding: 10px 14px; }
  .insp > .ctl { padding-top: 0 !important; row-gap: 0 !important; } .insp .tabs { min-height: 40px !important; }
  .knobs.hx-paged { padding-top: 8px !important; row-gap: 6px !important; } .knobs.hx-paged .hx-pager { padding-top: 2px; }
  .hx-pchain > .pgrp { display: grid; gap: 10px; } .hx-pchain > .pgrp[hidden] { display: none; }
  .hx-pchain .pnav { display: inline-flex; gap: 6px; margin-left: 6px; }
  .hx-pchain .pnav button { width: 32px; height: 28px; border-radius: 8px; display: grid; place-items: center; color: var(--ink, #e8eaee);
    background: rgb(255 255 255 / .07); border: 1px solid var(--line, #343946); }
  .hx-pchain .pnav button:disabled { opacity: .3; }
  .hx-pchain .pnav svg { width: 14px; height: 14px; fill: none; stroke: currentColor; stroke-width: 2.2; stroke-linecap: round; stroke-linejoin: round; }
  .app > .insp, .app > .tool { grid-row: 3 !important; grid-template-columns: minmax(0, 1fr) !important; grid-template-rows: auto auto !important;
    align-content: start; overflow-y: auto; min-height: 0; -webkit-overflow-scrolling: touch; }
  .insp > .ctl, .insp > div:not(.card) { grid-template-rows: auto auto !important; min-height: 0; }
  .insp > .card { grid-template-columns: 56px minmax(0, 1fr); align-items: center; column-gap: 12px; }
  .insp > .card > .btnrow { grid-column: 1 / -1; }
  .insp > .card > .pic { width: 56px !important; height: 56px !important; }
  .app > .insp > *, .app > .tool > * { min-width: 0; }
  .insp > .card, .tool > .card { border-right: 0; border-bottom: 1px solid var(--line); padding: 10px 14px; gap: 8px; }
  .insp > .card .pic, .tool > .card .pic { width: 64px; height: 64px; margin: 0; }
  .card h4 { font-size: 19px; } .card .hint { display: none; }
  .knobs { gap: 14px 0; padding: 10px 0 16px; overflow: visible; align-content: start; }
  .knobs { column-gap: 0 !important; } .knobs .knob, .knobs.s .knob, .knobs .sw { width: calc(25% - 1px) !important; flex: 0 0 auto; } .knobs .knob .dial, .knobs.s .knob .dial { width: 74px; height: 74px; } .knobs .knob.listc { width: calc(50% - 1px) !important; }
  .hx-pchain .ph { flex-wrap: nowrap; gap: 6px; min-width: 0; } .hx-pchain .ph .meter { display: none; }
  .hx-pchain .ph > span:not(.io):not(.pnav) { white-space: nowrap; font-size: 11px; }
  .hx-pchain .ph .io { gap: 4px; min-width: 0; } .hx-pchain .ph .io button { height: 26px; padding: 0 7px; font-size: 11px; white-space: nowrap; }
  .hx-pchain .pnav { margin-left: 2px; gap: 4px; flex: none; }
  .ctl { padding: 0 10px !important; } .ctl > .tabs, .insp .tabs { display: flex; gap: 2px; overflow-x: auto; white-space: nowrap; scrollbar-width: none; min-height: 44px; }
  .insp .tabs::-webkit-scrollbar { display: none; } .insp .tabs button { flex: 0 0 auto; white-space: nowrap; padding: 0 10px; }
  .insp .room { display: none; }
  .lib2 { grid-template-columns: minmax(0, 1fr) !important; grid-template-rows: auto auto auto; height: auto !important; }
  .lf { flex-direction: row !important; flex-wrap: nowrap; overflow-x: auto; overflow-y: hidden; gap: 6px !important; padding: 8px 10px !important;
    border-right: 0 !important; border-bottom: 1px solid var(--line); scrollbar-width: none; align-items: center; }
  .lf::-webkit-scrollbar { display: none; }
  .lf > :not(button) { display: none !important; }
  .lf > button { flex: 0 0 auto; width: auto !important; white-space: nowrap; height: 34px; padding: 0 12px !important; border-radius: 17px;
    border: 1px solid var(--line); display: inline-flex !important; gap: 6px; align-items: center; }
  .fs { grid-template-columns: minmax(0, 1fr) !important; grid-template-rows: auto auto auto; height: auto !important; }
  .lib2 > .lm2 { padding: 10px 10px 0 !important; } .lm2 .head .search { width: 100% !important; }
  .lib2 > :last-child { border-left: 0 !important; border-top: 1px solid var(--line); }
  .insp.nam, .insp.pick, .insp.pick.endpoint { grid-template-columns: minmax(0, 1fr) !important; grid-template-rows: auto auto auto !important; }
  .drawer { position: fixed !important; left: 0; right: 0; top: var(--hx-top, 140px); bottom: calc(env(safe-area-inset-bottom) + 58px);
    width: auto !important; z-index: 12; background: var(--panel); border-right: 0; border-top: 1px solid var(--line); box-shadow: 0 -10px 30px rgb(0 0 0 / .4); }
  .vw { grid-row: 2 / 4 !important; grid-template-rows: auto minmax(0, 1fr); }
  .vhead { padding: 8px 12px; gap: 8px; flex-wrap: wrap; white-space: normal; } .vhead h2 { font-size: 18px; } .vhead .sub { display: none; }
  .vbody { overflow: auto; }
  .rail { grid-row: 4 !important; display: flex !important; gap: 0; overflow-x: auto; padding: 2px 4px calc(env(safe-area-inset-bottom) + 2px) !important;
    border-right: 0 !important; border-top: 1px solid var(--line); scrollbar-width: none; align-items: stretch; }
  .rail::-webkit-scrollbar { display: none; }
  .rail > * { flex: 0 0 auto; } .rail button { min-width: 62px; padding: 6px 4px 4px !important; font-size: 10px; min-height: 52px !important; }
  .rail > :not(button) { display: none; }
  .drop, .menu { max-width: calc(100vw - 16px); }
  .hx-tempo { left: 8px !important; right: 8px; width: auto; }
  .tile.hx-st::before { content: 'ST'; }
}
.hx-pchain { display: none; }
.hx-pchain .ph { display: flex; align-items: center; gap: 8px; font-size: 12px; color: var(--dim); padding: 0 2px; }
.hx-pchain .ph b { color: var(--ink); font-size: 13px; font-weight: 650; } .hx-pchain .ph .meter { width: 54px; flex: none; }
.hx-pchain .ph .io { margin-left: auto; display: flex; gap: 6px; }
.hx-pchain .ph .io button { height: 26px; padding: 0 9px; border-radius: 13px; border: 1px solid var(--line); background: var(--raise); color: var(--dim); font-size: 11.5px;
  max-width: 120px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.hx-pchain .ph .io button.on { color: var(--ink); border-color: #8a93a6; }
.hx-pchain .lane { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 6px; }
.hx-pchain .lane.b { padding-left: 10px; border-left: 2px solid #343946; margin-left: 2px; }
.hx-pchain .lane-tag { font-size: 10.5px; color: var(--faint); letter-spacing: .06em; margin: 0 2px -2px; }
.hx-pchain .pt { position: relative; height: 70px; border-radius: 10px; background: var(--raise); border: 1px solid var(--line); display: grid;
  grid-template-rows: minmax(0, 1fr) auto; justify-items: center; align-items: center; padding: 4px 4px 5px; min-width: 0; overflow: hidden;
  box-shadow: inset 0 -2px 0 rgb(var(--c) / .9); }
.hx-pchain .pt.on { border-color: rgb(var(--c)); box-shadow: inset 0 -2px 0 rgb(var(--c)), 0 0 0 1px rgb(var(--c)), 0 0 14px rgb(var(--c) / .35); }
.hx-pchain .pt.off { opacity: .5; box-shadow: none; }
.hx-pchain .pt .led { position: absolute; top: 6px; left: 6px; width: 7px; height: 7px; border-radius: 50%; background: rgb(var(--c)); box-shadow: 0 0 6px rgb(var(--c)); }
.hx-pchain .pt.off .led { background: #444a55; box-shadow: none; }
.hx-pchain .pt .led.hx-pow { width: 10px; height: 10px; top: 7px; left: 7px; z-index: 2; }
.hx-pchain .pt .led.hx-pow::before { content: ''; position: absolute; inset: -11px; border-radius: 50%; }
.hx-pchain .pt .pic { width: 36px; height: 32px; object-fit: contain; pointer-events: none; }
.hx-pchain .pt .pic svg, .hx-pchain .pt .pic img { width: 100%; height: 100%; object-fit: contain; }
.hx-pchain .pt b { font-size: 10.5px; font-weight: 600; width: 100%; text-align: center; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--ink); }
.hx-pchain .pt .st { position: absolute; top: 4px; right: 4px; font: 700 8px/1.5 -apple-system, sans-serif; padding: 0 3px; border-radius: 3px; background: rgb(255 255 255 / .14); }
.hx-pchain .pt.add { background: transparent; border-style: dashed; color: var(--dim); box-shadow: none; grid-template-rows: auto; font-size: 22px; font-weight: 300; }
.hx-pchain .pt.add small { display: block; font-size: 10px; }
.hx-pchain .pt { -webkit-touch-callout: none; touch-action: manipulation; }
.hx-sheet-shade { position: fixed; inset: 0; z-index: 14000; background: rgb(0 0 0 / .5); display: grid; align-items: end; }
.hx-sheet { background: #17191e; border-top: 1px solid #343946; border-radius: 18px 18px 0 0; padding: 14px 14px calc(env(safe-area-inset-bottom) + 12px);
  display: grid; gap: 8px; max-height: 80vh; overflow-y: auto; font: 14px -apple-system, 'Segoe UI', sans-serif; color: #e8eaee; }
.hx-sheet .sh { font-size: 16px; font-weight: 650; text-align: center; padding: 2px 0 6px; }
.hx-sheet > button { height: 48px; border-radius: 12px; background: #20232a; border: 1px solid #2c3039; color: #f0f1f4; font-size: 15px; font-weight: 600; }
.hx-sheet > button.danger { color: #ff8a7a; } .hx-sheet > button.quiet { background: transparent; color: #9aa2b4; }
.hx-sheet .ml { font-size: 11.5px; color: #8d93a0; letter-spacing: .04em; margin-top: 4px; }
.hx-sheet .mg { display: grid; grid-template-columns: repeat(8, minmax(0, 1fr)); gap: 4px; }
.hx-sheet .mg button { height: 40px; border-radius: 8px; font-size: 10px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; padding: 0 2px; }
.hx-sheet .mg .full { background: rgb(var(--c) / .25); border: 1px solid rgb(var(--c) / .6); color: #e8eaee; }
.hx-sheet .mg .full.me { outline: 2px solid #fff; } .hx-sheet .mg .free { background: transparent; border: 1px dashed #4a5060; color: #cfd3da; font-size: 13px; font-weight: 600; }
.hx-sheet .mg .none { background: transparent; border: 0; }
.hx-sheet p { margin: 4px 0 0; color: #8d93a0; font-size: 12.5px; text-align: center; }
@media (max-width: 700px) { .app:has(.insp.pick) .hx-pchain { max-height: 24vh; } }
/* a phone on its side: the top bar on two rows (the snapshots on the second), the chain on the left, the block's
   panel on the right, the tabs at the bottom */
@media (max-height: 500px) and (pointer: coarse) and (orientation: landscape) {
  .app { grid-template-columns: minmax(0, 44%) minmax(0, 1fr) !important; grid-template-rows: auto minmax(0, 1fr) auto !important;
    padding: 0 env(safe-area-inset-right) 0 env(safe-area-inset-left) !important; }
  .app > .top { grid-column: 1 / -1 !important; padding: 4px 8px 6px !important; }
  .top .now { flex: 1 1 0 !important; } .top .logo { width: 36px; height: 36px; }
  .top .snaps button { height: 30px; }
  .hx-pchain { grid-column: 1 !important; grid-row: 2 !important; max-height: none !important; border-bottom: 0; border-right: 1px solid var(--line); }
  .hx-pchain .lane { grid-template-columns: repeat(4, minmax(0, 1fr)); } .hx-pchain .pt { height: 60px; }
  .app > .insp, .app > .tool { grid-column: 2 !important; grid-row: 2 !important; }
  .vw { grid-column: 1 / -1 !important; grid-row: 2 !important; }
  .rail { grid-column: 1 / -1 !important; grid-row: 3 !important; } .rail button { min-height: 44px !important; flex-direction: row; }
  .drawer { bottom: calc(env(safe-area-inset-bottom) + 48px); }
}
</style>'''


IPAD_STYLE = ('<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">'
              '<meta name="apple-mobile-web-app-capable" content="yes"><meta name="mobile-web-app-capable" content="yes">'
              '<meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">'
              '<meta name="apple-mobile-web-app-title" content="HX Unbound"><meta name="theme-color" content="#0e1014">'
              '<link rel="manifest" href="/manifest.webmanifest"><link rel="apple-touch-icon" href="/remote_icons/icon-180.png">'
              '<style>html, body { -webkit-user-select: none; user-select: none; -webkit-touch-callout: none; overscroll-behavior: none; }'
              ' input, textarea { -webkit-user-select: text; user-select: text; }'
              ' .knob, .tile, .dial, [class*="knob"] { touch-action: none; } .demo-banner { display: none !important; }'
              ' .app { height: 100% !important; height: 100dvh !important; margin-top: 0 !important; box-sizing: border-box;'
              '  padding: env(safe-area-inset-top) env(safe-area-inset-right) env(safe-area-inset-bottom) env(safe-area-inset-left); }'
              ' html, body { height: 100%; height: 100dvh; overflow: hidden; }'
              ' .rail button, .icon, .view button, .snaps button { min-height: 40px; }'
              # (a tablet's width, portrait especially: the top bar on two rows, the snapshots on their own, scrolling)
              ' @media (max-width: 1100px) {'
              '  .app { grid-template-rows: auto auto minmax(0, 1fr) !important; }'
              '  .top { flex-wrap: wrap; row-gap: 6px; padding: 6px 12px 8px 0 !important; }'
              '  .top .logo { height: 46px; }'
              '  .top .snaps { order: 20; flex: 1 1 100%; margin-left: 12px; overflow-x: auto; scrollbar-width: none; }'
              '  .top .snaps::-webkit-scrollbar { display: none; } .top .snaps button { flex: 1 0 auto; max-width: none; }'
              '  .preset strong span { max-width: 220px; } .preset small { white-space: nowrap; }'
              '  .top { gap: 10px; } .hx-tmode span { display: none; } .hx-tmode { padding: 0 9px; margin-right: 0; }'
              '  .view button { padding: 0 10px; }'
              ' }'
              ' @media (max-width: 900px) { .preset strong span { max-width: 150px; } .preset strong { font-size: 17px; } }'
              '</style>' + PHONE_STYLE)


class LiveHandler(workbench_demo.DemoHandler):
    def _allowed(self):
        """The Mac itself always; another device (an iPad on the same Wi-Fi) with the key, once in the address
        (?key=...), then by its cookie."""
        host = self.client_address[0]
        local = host in ('127.0.0.1', '::1', '::ffff:127.0.0.1')
        self.server.session.client.remote = not local
        if local:
            return True
        key = remote_key()
        query = parse_qs(urlparse(self.path).query).get('key', [''])[0]
        cookie = self.headers.get('Cookie') or ''
        if query == key:
            self._set_cookie = f'hxkey={key}; Path=/; Max-Age=31536000; SameSite=Strict'
            return True
        return f'hxkey={key}' in cookie.replace(' ', '').split(';')

    def end_headers(self):
        cookie = getattr(self, '_set_cookie', None)
        if cookie:
            self.send_header('Set-Cookie', cookie)
            self._set_cookie = None
        super().end_headers()

    def do_POST(self):
        if not self._allowed():
            self._send(403, b'Not allowed', 'text/plain; charset=utf-8')
            return
        super().do_POST()

    def do_GET(self):
        if not self._allowed():
            self._send(403, 'Open the address shown in HX Edit Unbound on your Mac (menu > Use on iPad).'.encode('utf-8'),
                       'text/plain; charset=utf-8')
            return
        parsed = urlparse(self.path)
        if parsed.path in ('/m', '/m/'):
            self._send(200, (ROOT / 'mobile_remote.html').read_bytes(), 'text/html; charset=utf-8')
            return
        if parsed.path == '/manifest.webmanifest':
            # (Add to Home Screen: opens straight in the app, with the key, so a home-screen app is let in too)
            key = remote_key()
            manifest = {'name': 'HX Edit Unbound', 'short_name': 'HX Unbound', 'start_url': f'/?key={key}', 'scope': '/',
                        'display': 'standalone', 'orientation': 'any', 'background_color': '#0e1014', 'theme_color': '#0e1014',
                        'icons': [{'src': f'/remote_icons/icon-{n}.png', 'sizes': f'{n}x{n}', 'type': 'image/png'} for n in (192, 512)]}
            self._send(200, json.dumps(manifest).encode('utf-8'), 'application/manifest+json')
            return
        if parsed.path == '/api/ipad':
            if self.server.session.client.remote:
                self._json(403, {})
                return
            address, port = lan_address(), self.server.server_address[1]
            self._json(200, {'url': f'http://{address}:{port}/?key={remote_key()}' if address else None})
            return
        if parsed.path in ('/', '/workbench.html'):
            source = (ROOT / 'workbench.html').read_text(encoding='utf-8')
            page = live_page(source).replace('</body>', POLLER + ASSIGN_LIST + AMP_CAB + NATIVE_ALERTS + '</body>', 1)
            page = page.replace('<script src="pane_controls.js"></script>', '<script src="pane_controls.js"></script>' + TYPE_VALUES, 1)
            if 'app=1' in parsed.query:            # (the app's own window: no banner, the page fills it)
                page = page.replace('</head>', APP_STYLE + '</head>', 1)
            elif self.server.session.client.remote:   # (an iPad over Wi-Fi: touch, its width, no banner)
                page = page.replace('</head>', IPAD_STYLE + '</head>', 1)
                page = page.replace('</body>', PHONE_PAGER + '</body>', 1)
            # (the demo's own Save and Cmd+S download its preset as JSON: here Save goes to HX Edit, as on Windows)
            for demo, live in (("const saveButton = document.getElementById('save');", "const saveButton = null;"),
                               ("String(event.key).toLowerCase() === 's') {", "String(event.key).toLowerCase() === 's' && false) {"),
                               ("'Choix de fichier indisponible dans cette vue.'", "'Not in the Mac beta yet.'"),
                               ("  line.append(put, hear);\n  box.append(line);",
                                "  const inSlot = el('button', 'btn', 'Choose slot…'); inSlot.disabled = busy || trial;\n"
                                "  inSlot.title = 'Put it in a slot you choose: an empty one, or one to replace';\n"
                                "  inSlot.onclick = () => window.hxSlotPicker && window.hxSlotPicker(row);\n"
                                "  line.append(put, hear, inSlot);\n  box.append(line);"),
                               ("() => ask('menu', 'checkSlots')));",
                                "() => ask('menu', 'checkSlots')),\n    el('hr'), item('Use on iPad or iPhone', 'Scan a code: this Workbench on an iPad or a phone (same Wi-Fi)', '', () => window.hxIpad && window.hxIpad()),\n    ...(location.search.includes('app=1') ? [] : [item('Stage remote', 'Big buttons for playing live: presets, snapshots, blocks on and off, tempo', '', () => { location.href = '/m' + location.search; })]));"),
                               # (Mono | Stereo: a pick from HX Edit's Stereo folder adds or makes the block stereo)
                               ("function pickModel(block, symbol) {\n  if (block.isPlace) { startAdding(catalog.models[symbol] ? catalog.models[symbol].name : symbol, (catalog.models[symbol] || {}).pictures); chainAsk('add', {dsp: block.dsp, lane: block.lane, place: block.place, symbol}); drawPanel(); }\n  else if (symbol !== block.model && !workbenchSwapRepeat(swapAsked, block, {symbol}, Date.now())) {\n    swapAsked = {dsp: block.dsp, id: block.id, symbol, at: Date.now()};\n    ask('model', {dsp: block.dsp, id: block.id, symbol});",
                                "function hxStereoPick(symbol) {\n  const group = (catalog.lists || []).find(g => g.name === pickedCategory), folders = group ? group.folders : [];\n  const folder = folders.find(f => f.name === pickedTab);\n  if (folder && folder.stereo) return true;\n  return folders.some(f => f.stereo && f.models.includes(symbol)) ? false : undefined;\n}\n"
                                "function pickModel(block, symbol) {\n  const stereo = hxStereoPick(symbol), more = stereo === undefined ? {} : {stereo};\n  if (pickedCategory === 'Amp+Cab') { more.ampcab = true; delete more.stereo; }\n"
                                "  if (block.isPlace) { startAdding(catalog.models[symbol] ? catalog.models[symbol].name : symbol, (catalog.models[symbol] || {}).pictures); chainAsk('add', {dsp: block.dsp, lane: block.lane, place: block.place, symbol, ...more}); drawPanel(); }\n"
                                "  else if ((symbol !== block.model || (stereo !== undefined && stereo !== !!block.stereo) || (more.ampcab && !block.cab)) && !workbenchSwapRepeat(swapAsked, block, {symbol, ...more}, Date.now())) {\n    swapAsked = {dsp: block.dsp, id: block.id, symbol, ...more, at: Date.now()};\n    ask('model', {dsp: block.dsp, id: block.id, symbol, ...more});"),
                               ("const costOf = key => {\n  const symbol = String(key).split('#')[0], declared",
                                "const costOf = key => {\n  if (/~ac$/.test(String(key))) { const a = String(key).slice(0, -3), c = ((catalog && catalog.cablinks) || {})[a]; return (costOf(a) || 0) + (c ? (costOf(c) || 0) : 0); }\n  if (/~st$/.test(String(key))) { const st = Number((catalog && catalog.loadsStereo || {})[String(key).slice(0, -3)]); if (Number.isFinite(st) && st > 0) return st; key = String(key).slice(0, -3); }\n  const symbol = String(key).split('#')[0], declared"),
                               ("const admitOf = symbol => { const declared",
                                "const admitOf = symbol => { if (/~st$|~ac$/.test(String(symbol))) return costOf(symbol); const declared"),
                               ("  return c && /^[0-9a-f]{64}$/.test(String(c.id || '')) ? block.model + '#' + c.id : block.model;",
                                "  return c && /^[0-9a-f]{64}$/.test(String(c.id || '')) ? block.model + '#' + c.id : block.model + (block.cab ? '~ac' : block.stereo ? '~st' : '');"),
                               ("    const m = catalog.models[item.symbol], cost = costOf(item.symbol), need = admitOf(item.symbol);\n    inUse = item.symbol === block.model;",
                                "    const ac = pickedCategory === 'Amp+Cab', st = !ac && typeof hxStereoPick === 'function' ? hxStereoPick(item.symbol) : undefined, key = item.symbol + (ac ? '~ac' : st ? '~st' : '');\n"
                                "    const m = catalog.models[item.symbol], cost = costOf(key), need = admitOf(key);\n    inUse = item.symbol === block.model && (st === undefined || st === !!block.stereo) && ac === !!block.cab;"),
                               ("    const own = folders.find(f => f.models.includes(block.model));",
                                "    const own = (block.stereo && folders.find(f => f.stereo && f.models.includes(block.model))) || folders.find(f => !f.stereo && f.models.includes(block.model)) || folders.find(f => f.models.includes(block.model));"),
                               ("  foot.append(sp, exp, remove);\n  side.append(hero, body, foot);",
                                "  const ren = el('button', 'btn', 'Rename…'); ren.onclick = () => window.hxRenameCapture && window.hxRenameCapture(row);\n"
                                "  foot.append(sp, ren, exp, remove);\n  side.append(hero, body, foot);"),
                               ("if (choice.kind === 'export' && /^[0-9a-f]{64}$/.test(String(choice.id || ''))) {",
                                "if (choice.kind === 'export') { send('/api/action', request); return true; }\n        if (false) {")):
                if page.count(demo) != 1:
                    raise ValueError('The demo page changed: ' + demo[:40])
                page = page.replace(demo, live)
            # (the demo's own words for the Floor's IRs, back to the Floor's)
            for demo, live in (("all.length + ' in the demo'", "all.length + ' on the Floor'"),
                               ("Demo IR slots: drag one onto the chain", "The Floor's IRs: drag one onto the chain"),
                               ("No demo IR slots are loaded yet.", "No IRs listed yet. Open HX Edit's IR list once (Unbound > Switch to Classic HX Edit).")):
                page = page.replace(demo, live)
            page = page.replace('DÉMO HORS LIGNE · AUCUN AUDIO · AUCUNE CONNEXION NI SAUVEGARDE FLOOR',
                                'WAITING FOR HX EDIT…')
            self._send(200, page.encode('utf-8'), 'text/html; charset=utf-8')
        elif parsed.path == '/focus':
            source = (ROOT / 'focus_view.html').read_text(encoding='utf-8')
            marker = '<script src="pane_controls.js"></script>'
            if source.count(marker) != 1:
                raise ValueError('focus_view.html changed: no pane_controls.js script')
            page = source.replace(marker, FOCUS_BRIDGE + marker + TYPE_VALUES, 1).replace('</body>', NATIVE_ALERTS + '</body>', 1)
            for old, new in FOCUS_FAVORITES:
                if page.count(old) == 1:
                    page = page.replace(old, new, 1)
            if self.server.session.client.remote:      # (an iPad or a phone: its own size, and a switch on each block)
                for old, new in FOCUS_CHAIN:
                    if page.count(old) != 1:
                        raise ValueError('focus_view.html changed: ' + old[:40])
                    page = page.replace(old, new, 1)
                page = page.replace('</head>', FOCUS_PHONE + '</head>', 1)
                page = page.replace('</body>', PHONE_PAGER + '</body>', 1)
            self._send(200, page.encode('utf-8'), 'text/html; charset=utf-8')
        elif parsed.path == '/api/build':        # (a phone's page reloads itself when the Mac app was started again)
            self._json(200, {'build': SERVER_BUILD})
        elif parsed.path == '/api/live':
            try:
                since = int((parsed.query.split('since=', 1)[1:] or ['-1'])[0].split('&')[0])
            except ValueError:
                since = -1
            self._json(200, self.server.session.live_messages(since))
        else:
            super().do_GET()


class LiveServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address, session: LiveSession, asset_folders: dict[str, Path]):
        self.session = session
        self.asset_folders = asset_folders
        super().__init__(address, LiveHandler)


def add_stereo_folders(catalog, resources):
    """HX Edit's picker has a Stereo folder in most categories: the Mono folder's models again (use_subcategory), added
    as stereo blocks. focus_view.catalog leaves those out (a model listed twice); here each comes back as its own folder
    marked stereo, in HX Edit's order, after the Mono one. A category whose Stereo folder has models of its own keeps
    them, with the repeated ones added."""
    import msgpack
    try:
        tree = focus_view._clean(msgpack.unpackb((Path(resources) / 'HX_ModelCatalog.bin').read_bytes()))
    except Exception:
        return catalog
    models = catalog.get('models') or {}
    # (what a stereo block costs: HelixModelDefs.bin's load_stereo, where it differs from the mono load)
    try:
        defs = focus_view._clean(msgpack.unpackb((Path(resources) / 'HelixModelDefs.bin').read_bytes()))
        catalog['loadsStereo'] = {d['symbolicID']: float(d['load_stereo']) for d in defs
                                  if isinstance(d, dict) and d.get('symbolicID') in models
                                  and isinstance(d.get('load_stereo'), (int, float)) and isinstance(d.get('load'), (int, float))
                                  and abs(float(d['load_stereo']) - float(d['load'])) > 1e-6}
    except Exception:
        catalog['loadsStereo'] = {}
    for category in tree.get('categories') or []:
        group = next((g for g in catalog.get('lists') or [] if g.get('name') == category.get('name')), None)
        if not group:
            continue
        for folder in category.get('subcategories') or []:
            if str(folder.get('name') or '') != 'Stereo':
                continue
            symbols = [e['id'] for e in folder.get('models') or []
                       if isinstance(e, dict) and e.get('id') in models and not e.get('hidden')]
            if not symbols:
                continue
            shelf = next((f for f in group['folders'] if f.get('name') == 'Stereo'), None)
            if shelf is None:
                at = next((i + 1 for i, f in enumerate(group['folders']) if f.get('name') == 'Mono'), len(group['folders']))
                group['folders'].insert(at, {'name': 'Stereo', 'models': symbols, 'stereo': True})
            else:
                shelf['stereo'] = True
                shelf['models'] = symbols + [m for m in shelf['models'] if m not in symbols]
    return catalog



def add_ampcab_category(catalog, resources):
    """HX Edit's picker has an Amp+Cab category (id 10) that HXModelCatalog::init makes itself: the Amp category's
    amps again, each added with its own cab ("cablink" in HelixModelDefs.bin) as one block. Here it comes back after
    Amp, its folders marked ampcab; catalog['cablinks'] ({amp: cab}) gives the page the cab's DSP cost too."""
    import msgpack
    try:
        defs = focus_view._clean(msgpack.unpackb((Path(resources) / 'HelixModelDefs.bin').read_bytes()))
    except Exception:
        return catalog
    models = catalog.get('models') or {}
    links = {d['symbolicID']: d['cablink'] for d in defs if isinstance(d, dict) and isinstance(d.get('cablink'), str)
             and d.get('symbolicID') in models and d['cablink'] in models}
    catalog['cablinks'] = links
    lists = catalog.get('lists') or []
    at = next((i for i, g in enumerate(lists) if g.get('name') == 'Amp'), None)
    if at is None or any(g.get('name') == 'Amp+Cab' for g in lists):
        return catalog
    amp = lists[at]
    folders = [{'name': f.get('name', ''), 'models': [m for m in f['models'] if m in links], 'ampcab': True} for f in amp['folders']]
    folders = [f for f in folders if f['models']]
    if folders:
        lists.insert(at, {'name': 'Amp+Cab', 'tint': list(amp.get('tint') or []), 'folders': folders})
    return catalog



_MIDI = {}


def floor_midi_cc(cc, value, channel=1):
    """A control change to the Helix over its USB MIDI port (CoreMIDI, through ctypes): True when it was sent."""
    import ctypes
    from ctypes import byref, c_char_p, c_uint16, c_uint32, c_uint64, c_ulong, c_void_p, c_ubyte
    if 'cm' not in _MIDI:
        cm = ctypes.cdll.LoadLibrary('/System/Library/Frameworks/CoreMIDI.framework/CoreMIDI')
        cf = ctypes.cdll.LoadLibrary('/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation')
        cf.CFStringCreateWithCString.restype = c_void_p
        cf.CFStringCreateWithCString.argtypes = [c_void_p, c_char_p, c_uint32]
        cf.CFStringGetCString.argtypes = [c_void_p, c_char_p, ctypes.c_long, c_uint32]
        cf.CFRelease.argtypes = [c_void_p]
        cm.MIDIClientCreate.argtypes = [c_void_p, c_void_p, c_void_p, ctypes.POINTER(c_uint32)]
        cm.MIDIOutputPortCreate.argtypes = [c_uint32, c_void_p, ctypes.POINTER(c_uint32)]
        cm.MIDIGetNumberOfDestinations.restype = c_ulong
        cm.MIDIGetDestination.restype = c_uint32
        cm.MIDIGetDestination.argtypes = [c_ulong]
        cm.MIDIObjectGetStringProperty.argtypes = [c_uint32, c_void_p, ctypes.POINTER(c_void_p)]
        cm.MIDISend.argtypes = [c_uint32, c_uint32, c_void_p]
        utf8 = 0x08000100
        name = cf.CFStringCreateWithCString(None, b'HX Edit Unbound', utf8)
        client, port = c_uint32(0), c_uint32(0)
        if cm.MIDIClientCreate(name, None, None, byref(client)) or cm.MIDIOutputPortCreate(client.value, name, byref(port)):
            raise RuntimeError('CoreMIDI did not start')
        _MIDI.update(cm=cm, cf=cf, port=port.value, utf8=utf8,
                     display=c_void_p.in_dll(cm, 'kMIDIPropertyDisplayName').value)
    cm, cf = _MIDI['cm'], _MIDI['cf']
    target = None
    for i in range(cm.MIDIGetNumberOfDestinations()):
        dest, text = cm.MIDIGetDestination(i), c_void_p()
        if cm.MIDIObjectGetStringProperty(dest, _MIDI['display'], byref(text)) or not text.value:
            continue
        buffer = ctypes.create_string_buffer(256)
        cf.CFStringGetCString(text.value, buffer, 256, _MIDI['utf8'])
        cf.CFRelease(text.value)
        label = buffer.value.decode('utf-8', 'replace')
        if 'helix' in label.lower() or label.lower().startswith('hx'):
            target = dest
            break
    if target is None:
        return False

    class Packet(ctypes.Structure):
        _pack_ = 4
        _fields_ = [('timeStamp', c_uint64), ('length', c_uint16), ('data', c_ubyte * 256)]

    class PacketList(ctypes.Structure):
        _pack_ = 4
        _fields_ = [('numPackets', c_uint32), ('packet', Packet)]

    packets = PacketList()
    packets.numPackets = 1
    packets.packet.timeStamp = 0
    packets.packet.length = 3
    packets.packet.data[0] = 0xB0 | ((max(1, min(16, channel)) - 1) & 0x0F)
    packets.packet.data[1] = cc & 0x7F
    packets.packet.data[2] = value & 0x7F
    return cm.MIDISend(_MIDI['port'], target, byref(packets)) == 0


class LiveWorkbench:
    """Started before HX Edit's script is made: frida_options() goes into the script, receive() gets its messages."""

    def __init__(self, resources: Path, log=print, port: int = 8766, captures=None, converter=None, workspace=None):
        catalog, folders = workbench_demo.make_catalog(Path(resources))
        add_stereo_folders(catalog, resources)
        add_ampcab_category(catalog, resources)
        self.options = focus_view.frida_options(catalog['models'])
        self.session = LiveSession(catalog)
        self.set_captures(captures or {})
        try:
            import workbench_nam_macos
            self.session.nam = workbench_nam_macos.MacNam(self.session, converter, workspace, log=log)
        except Exception as error:                 # (the Workbench without its library: said once in the log)
            log(f'NAM library not opened: {error}')
        # (every interface: an iPad on the same Wi-Fi may open it with the key; LiveHandler._allowed)
        try:
            self.server = LiveServer(('0.0.0.0', port), self.session, folders)
        except OSError:
            self.server = LiveServer(('127.0.0.1', port), self.session, folders)
        self.url = f'http://127.0.0.1:{self.server.server_address[1]}/'
        self.log = log
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def receive(self, payload: dict) -> bool:
        kind = payload.get('type')
        if kind == 'focusState':
            self.session.live(payload.get('state'))
            return True
        if kind == 'workbenchNotice':
            self.session.notice_from_editor(payload.get('text'))
            self.log('notice: ' + str(payload.get('text')))
            return True
        if kind == 'workbenchNamLoaded':
            self.log('nam loaded: ' + json.dumps(payload, ensure_ascii=False))
            self.session.nam_loaded(payload)
            return True
        if kind == 'workbenchPreviewEnded':
            self.log('preview ended: ' + json.dumps(payload, ensure_ascii=False))
            self.session.preview_ended(payload)
            return True
        if kind == 'workbenchScanned':
            self.session.scanned(payload)
            return True
        if kind == 'workbenchIrCleared':
            self.log('ir cleared: ' + json.dumps(payload, ensure_ascii=False))
            self.session.ir_cleared(payload)
            return True
        if kind == 'workbenchIrRenamed':
            self.log('ir renamed: ' + json.dumps(payload, ensure_ascii=False))
            self.session.ir_renamed(payload)
            return True
        if kind == 'workbenchNamLoading':
            return True
        if kind == 'workbenchTrace':
            self.log('workbench: ' + json.dumps(payload, ensure_ascii=False))
            return True
        return False

    def set_captures(self, profiles):
        """The NAM captures on the Floor ({slot: name}, nam_inventory_macos.scan_profiles), each with the picture the
        library picks from its name (capture_icons.pick), as the Captures drawer and the chain show them."""
        import capture_icons
        found = []
        for slot, name in sorted((profiles or {}).items()):
            try:
                icon = capture_icons.pick(str(name))
            except Exception:
                icon = ''
            found.append({'slot': int(slot), 'name': str(name), 'icon': icon})
        self.session.captures = found

    def attach(self, script):
        """Commands for HX Edit go to its script (workbench_macos.js recv 'workbenchCommand')."""
        def post(command):
            try:
                script.post({'type': 'workbenchCommand', 'payload': command})
            except Exception as error:              # HX Edit closing
                self.log(f'command not sent: {error}')
        self.session.send_command = post

    def close(self):
        if self.session.nam:
            self.session.nam.close()
        self.server.shutdown()
