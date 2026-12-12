
## Batch 4 mapping (2026-12-09)
| Feature | Mac function | Offset |
|---|---|---|
| Loaded preset (setlist, number) | HelixEditorLibrarian::getDevicePresetIndex(int&, int&) | 0x246754 |
| Load a preset (as HX Edit's preset list) | L6HelixLibrarianWorker::loadEditBufferFromDevice(uint, uint) | 0x673c0c |
| Save (as HX Edit's Save dialog) | setEditBufferMetaTag("name") slot 37 0x22fcb8, then L6HelixLibrarianWorker::saveEditBufferToDevice | 0x672c24 |
| Worker instance | hook L6HelixLibrarianWorker ctor (0x64ba3c is a 4-byte branch to it: never hook it) | 0x64b8a4 |
| Presets list | HXLibrarianViewController ctor view arg -> FindChild 'plst' (HXLibrarianListBox vtable 0xa98b78) | 0x6a0fa4 |
| Copy / paste / canPaste | slots 47 / 50 / 51 | 0x233f58 / 0x234188 / 0x234834 |
| One undo step | begin/endCompoundOperation slots 54 / 55 | 0x234e30 / 0x234f54 |
