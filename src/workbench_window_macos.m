// HX Edit Unbound for Mac: the Workbench in its own window, inside the running HX Edit copy.
// Loaded with DYLD_INSERT_LIBRARIES next to Frida Gadget; workbench_macos.js calls hx_workbench_open on the main thread.
// HX Edit's own window stays hidden behind it (it is what talks to the Floor); Unbound > Switch to Classic HX Edit shows
// it on its own, with a button back.
#import <Cocoa/Cocoa.h>
#import <WebKit/WebKit.h>

static NSWindow *gWindow;
static WKWebView *gWeb;
// HX Edit's own window (it is what talks to the Floor): kept hidden while HX Edit Unbound is shown, and shown on its
// own in Classic (the Unbound menu, or Classic in the Workbench's layouts), with a button back to HX Edit Unbound.
static NSWindow *gHXMain;
static BOOL gClassic;
static NSTimer *gKeeper;
static NSMutableArray<NSWindow *> *gPopups;   // (TONE3000's sign-in windows)
static void HXToneHide(void);
static NSWindow *HXFindMain(void);
static void HXAddBackButton(NSWindow *main);
static void HXKeepHidden(void);
static void HXAlertAnswer(long alertId, long index);

// HX Edit's questions and notices (an alert on its hidden window: "Failed to get preset names", "Save changes?") are
// asked in HX Edit Unbound's own page instead (window.hxNativeAlert); the answer comes back here and clicks that
// button of HX Edit's alert. HX Edit's window is never brought up for them.
@interface HXAlertTarget : NSObject <WKScriptMessageHandler>
@end
@implementation HXAlertTarget
- (void)userContentController:(WKUserContentController *)controller didReceiveScriptMessage:(WKScriptMessage *)message {
    if (![message.body isKindOfClass:[NSDictionary class]]) return;
    NSNumber *alertId = message.body[@"id"], *index = message.body[@"button"];
    if (![alertId isKindOfClass:[NSNumber class]] || ![index isKindOfClass:[NSNumber class]]) return;
    HXAlertAnswer(alertId.longValue, index.longValue);
}
@end
static HXAlertTarget *gAlertTarget;

@interface HXWorkbenchTarget : NSObject <WKNavigationDelegate, WKUIDelegate, NSWindowDelegate>
@end

@implementation HXWorkbenchTarget
- (void)showHXEdit:(id)sender {
    // Classic: HX Edit exactly as Line 6 made it, on its own; HX Edit Unbound waits behind (Unbound menu, or the
    // button in HX Edit's title bar, brings it back)
    NSWindow *main = HXFindMain();
    if (!main) return;
    gClassic = YES;
    HXAddBackButton(main);
    [main makeKeyAndOrderFront:nil];
    [gWindow orderOut:nil];
}
- (void)showWorkbench:(id)sender {
    gClassic = NO;
    [gWindow makeKeyAndOrderFront:nil];
    HXKeepHidden();
}
- (void)webView:(WKWebView *)webView didStartProvisionalNavigation:(WKNavigation *)navigation {
    if (webView == gWeb) HXToneHide();
}
- (void)reload:(id)sender { [gWeb reload]; }
- (void)appActive:(NSNotification *)note {
    // (the Dock icon or Cmd-Tab: the layout in use comes forward, never HX Edit's window by surprise)
    if (gClassic) return;
    if (!gWindow.isVisible && !gWindow.isMiniaturized) [gWindow makeKeyAndOrderFront:nil];
    HXKeepHidden();
}
// Only the local Workbench page loads in this window; anything else opens in the browser.
- (void)webView:(WKWebView *)webView decidePolicyForNavigationAction:(WKNavigationAction *)action
    decisionHandler:(void (^)(WKNavigationActionPolicy))decide {
    NSURL *url = action.request.URL;
    BOOL local = [url.host isEqual:@"127.0.0.1"] || [url.host isEqual:@"localhost"] || [url.scheme isEqual:@"about"] ||
                 [url.scheme isEqual:@"blob"] || [url.scheme isEqual:@"data"];
    // (a file link of the page, /api/..., would replace the Workbench in this window: never followed here)
    if (local && action.targetFrame.isMainFrame && [url.path hasPrefix:@"/api/"]) { decide(WKNavigationActionPolicyCancel); return; }
    if (local) { decide(WKNavigationActionPolicyAllow); return; }
    [[NSWorkspace sharedWorkspace] openURL:url];
    decide(WKNavigationActionPolicyCancel);
}
- (WKWebView *)webView:(WKWebView *)webView createWebViewWithConfiguration:(WKWebViewConfiguration *)configuration
   forNavigationAction:(WKNavigationAction *)action windowFeatures:(WKWindowFeatures *)features {
    if (action.request.URL) [[NSWorkspace sharedWorkspace] openURL:action.request.URL];
    return nil;
}
- (void)webView:(WKWebView *)webView runOpenPanelWithParameters:(WKOpenPanelParameters *)parameters
    initiatedByFrame:(WKFrameInfo *)frame completionHandler:(void (^)(NSArray<NSURL *> *))done {
    NSOpenPanel *panel = [NSOpenPanel openPanel];
    panel.allowsMultipleSelection = parameters.allowsMultipleSelection;
    panel.canChooseDirectories = parameters.allowsDirectories;
    [panel beginSheetModalForWindow:gWindow completionHandler:^(NSModalResponse result) {
        done(result == NSModalResponseOK ? panel.URLs : nil);
    }];
}
// The tuner (getUserMedia on the local page): allowed for the Workbench's own page only.
- (void)webView:(WKWebView *)webView requestMediaCapturePermissionForOrigin:(WKSecurityOrigin *)origin
    initiatedByFrame:(WKFrameInfo *)frame type:(WKMediaCaptureType)type decisionHandler:(void (^)(WKPermissionDecision))decide
    API_AVAILABLE(macos(12.0)) {
    BOOL local = [origin.host isEqualToString:@"127.0.0.1"] || [origin.host isEqualToString:@"localhost"];
    decide(local && type == WKMediaCaptureTypeMicrophone ? WKPermissionDecisionGrant : WKPermissionDecisionPrompt);
}
- (void)webView:(WKWebView *)webView runJavaScriptAlertPanelWithMessage:(NSString *)message
    initiatedByFrame:(WKFrameInfo *)frame completionHandler:(void (^)(void))done {
    NSAlert *alert = [NSAlert new];
    alert.messageText = message;
    [alert beginSheetModalForWindow:gWindow completionHandler:^(NSModalResponse r) { done(); }];
}
- (void)webView:(WKWebView *)webView runJavaScriptConfirmPanelWithMessage:(NSString *)message
    initiatedByFrame:(WKFrameInfo *)frame completionHandler:(void (^)(BOOL))done {
    NSAlert *alert = [NSAlert new];
    alert.messageText = message;
    [alert addButtonWithTitle:@"OK"];
    [alert addButtonWithTitle:@"Cancel"];
    [alert beginSheetModalForWindow:gWindow completionHandler:^(NSModalResponse r) { done(r == NSAlertFirstButtonReturn); }];
}
// Closing the Workbench window quits the whole app (HX Edit included), as closing the app's window would.
- (void)windowWillClose:(NSNotification *)notification { [NSApp terminate:nil]; }
@end

static HXWorkbenchTarget *gTarget;

static void AddMenu(void) {
    NSMenu *bar = NSApp.mainMenu;
    if (!bar || [bar itemWithTitle:@"Unbound"]) return;
    NSMenuItem *top = [[NSMenuItem alloc] initWithTitle:@"Unbound" action:nil keyEquivalent:@""];
    NSMenu *menu = [[NSMenu alloc] initWithTitle:@"Unbound"];
    NSMenuItem *workbench = [menu addItemWithTitle:@"Switch to HX Edit Unbound" action:@selector(showWorkbench:) keyEquivalent:@"1"];
    NSMenuItem *classic = [menu addItemWithTitle:@"Switch to Classic HX Edit" action:@selector(showHXEdit:) keyEquivalent:@"2"];
    [menu addItem:[NSMenuItem separatorItem]];
    NSMenuItem *reload = [menu addItemWithTitle:@"Reload Workbench" action:@selector(reload:) keyEquivalent:@"r"];
    for (NSMenuItem *item in @[workbench, classic, reload]) {
        item.target = gTarget;
        item.keyEquivalentModifierMask = NSEventModifierFlagCommand | NSEventModifierFlagOption;
    }
    top.submenu = menu;
    [bar insertItem:top atIndex:MIN((NSInteger)bar.numberOfItems, 2)];
}

__attribute__((visibility("default")))
// The private copy now lives inside the launcher's own bundle (one Dock icon), whose Info.plist is an agent's (so its
// launch script shows no icon of its own): HX Edit Unbound makes itself a regular app again, with its icon and menus.
static void HXBeRegular(void) {
    if (NSApp && NSApp.activationPolicy != NSApplicationActivationPolicyRegular) {
        [NSApp setActivationPolicy:NSApplicationActivationPolicyRegular];
        [NSApp activateIgnoringOtherApps:YES];
    }
}
__attribute__((constructor)) static void HXRegularAtLaunch(void) {
    [[NSNotificationCenter defaultCenter] addObserverForName:NSApplicationWillFinishLaunchingNotification object:nil
                                                       queue:nil usingBlock:^(NSNotification *note) { HXBeRegular(); }];
    [[NSNotificationCenter defaultCenter] addObserverForName:NSApplicationDidFinishLaunchingNotification object:nil
                                                       queue:nil usingBlock:^(NSNotification *note) { HXBeRegular(); }];
}

void hx_workbench_open(const char *url) {
    HXBeRegular();
    NSString *address = url ? [NSString stringWithUTF8String:url] : nil;
    if (!address) return;
    if (gWindow) {
        [gWeb loadRequest:[NSURLRequest requestWithURL:[NSURL URLWithString:address]]];
        [gWindow makeKeyAndOrderFront:nil];
        return;
    }
    gTarget = [HXWorkbenchTarget new];
    NSRect screen = NSScreen.mainScreen.visibleFrame;
    NSRect frame = NSMakeRect(0, 0, MIN(1440, screen.size.width * .92), MIN(900, screen.size.height * .92));
    gWindow = [[NSWindow alloc] initWithContentRect:frame
                                          styleMask:NSWindowStyleMaskTitled | NSWindowStyleMaskClosable |
                                                    NSWindowStyleMaskMiniaturizable | NSWindowStyleMaskResizable
                                            backing:NSBackingStoreBuffered defer:NO];
    gWindow.title = @"HX Edit Unbound";
    gWindow.appearance = [NSAppearance appearanceNamed:NSAppearanceNameDarkAqua];
    gWindow.backgroundColor = [NSColor colorWithSRGBRed:.07 green:.075 blue:.09 alpha:1];
    gWindow.minSize = NSMakeSize(960, 600);
    gWindow.releasedWhenClosed = NO;
    gWindow.delegate = gTarget;
    gWindow.tabbingMode = NSWindowTabbingModeDisallowed;
    [gWindow setFrameAutosaveName:@"HXEditUnboundWorkbench"];
    if (![gWindow setFrameUsingName:@"HXEditUnboundWorkbench"]) [gWindow center];

    WKWebViewConfiguration *config = [WKWebViewConfiguration new];
    config.websiteDataStore = [WKWebsiteDataStore defaultDataStore];
    gAlertTarget = [HXAlertTarget new];
    [config.userContentController addScriptMessageHandler:gAlertTarget name:@"hxAlert"];
    gWeb = [[WKWebView alloc] initWithFrame:gWindow.contentView.bounds configuration:config];
    gWeb.autoresizingMask = NSViewWidthSizable | NSViewHeightSizable;
    gWeb.navigationDelegate = gTarget;
    gWeb.UIDelegate = gTarget;
    [gWeb setValue:@NO forKey:@"drawsBackground"];
    [gWindow.contentView addSubview:gWeb];
    [gWeb loadRequest:[NSURLRequest requestWithURL:[NSURL URLWithString:address]]];
    AddMenu();
    [NSApp activateIgnoringOtherApps:YES];
    [gWindow makeKeyAndOrderFront:nil];
    HXFindMain();
    HXKeepHidden();
    // in the common modes, so it also runs while HX Edit shows a modal alert
    gKeeper = [NSTimer timerWithTimeInterval:0.4 repeats:YES block:^(NSTimer *timer) { HXKeepHidden(); }];
    [[NSRunLoop mainRunLoop] addTimer:gKeeper forMode:NSRunLoopCommonModes];
    [[NSNotificationCenter defaultCenter] addObserverForName:NSWindowDidBecomeKeyNotification object:nil queue:nil
                                                  usingBlock:^(NSNotification *note) {
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 50 * NSEC_PER_MSEC), dispatch_get_main_queue(), ^{ HXKeepHidden(); });
    }];
    [[NSNotificationCenter defaultCenter] addObserver:gTarget selector:@selector(appActive:)
                                                 name:NSApplicationDidBecomeActiveNotification object:nil];
}

// HX Edit's main window: the first ordinary window that is not ours (not a panel, a sheet or a TONE3000 sign-in window)
static NSWindow *HXFindMain(void) {
    if (gHXMain) return gHXMain;
    for (NSWindow *window in NSApp.windows) {
        if (window == gWindow || window.isSheet || [window isKindOfClass:[NSPanel class]] || !window.canBecomeMainWindow) continue;
        if (gPopups && [gPopups containsObject:window]) continue;
        gHXMain = window;
        return window;
    }
    return nil;
}

// While HX Edit Unbound is shown, HX Edit's window stays hidden, also when HX Edit brings it forward by itself (the
// Dock icon, switching apps). A question HX Edit asks on its window (a sheet: a save, a timeout) shows it at once, so
// it is never left waiting unseen.
// HX Edit's "IR(s) ... could not be found in the Impulse Library" notice. The Workbench marks those blocks with its
// own No IR badge, so while HX Edit Unbound is shown this one notice is answered with OK at once. Every other
// question HX Edit asks is still shown.
static BOOL HXHasText(NSView *view, NSString *needle) {
    if ([view isKindOfClass:[NSTextField class]] && [((NSTextField *)view).stringValue rangeOfString:needle options:NSCaseInsensitiveSearch].location != NSNotFound) return YES;
    if ([view isKindOfClass:[NSTextView class]] && [((NSTextView *)view).string rangeOfString:needle options:NSCaseInsensitiveSearch].location != NSNotFound) return YES;
    for (NSView *sub in view.subviews) if (HXHasText(sub, needle)) return YES;
    return NO;
}
static NSButton *HXFindButton(NSView *view, NSString *title) {
    if ([view isKindOfClass:[NSButton class]] && [((NSButton *)view).title isEqualToString:title]) return (NSButton *)view;
    for (NSView *sub in view.subviews) { NSButton *b = HXFindButton(sub, title); if (b) return b; }
    return nil;
}
static BOOL HXDismissNoIR(void) {
    BOOL done = NO;
    for (NSWindow *window in [NSApp.windows copy]) {
        if (window == gWindow || !window.isVisible || !window.contentView) continue;
        if (gPopups && [gPopups containsObject:window]) continue;
        if (!HXHasText(window.contentView, @"could not be found in the Impulse Library")) continue;
        NSButton *ok = HXFindButton(window.contentView, @"OK");
        if (!ok) continue;
        [ok performClick:nil];
        done = YES;
    }
    return done;
}

// ---- HX Edit's alerts, asked in HX Edit Unbound ----------------------------------------------------------------------
static NSWindow *gAlertWindow;          // (the alert being asked in the page, and its buttons in order)
static NSArray<NSButton *> *gAlertButtons;
static long gAlertId;
static BOOL gAlertComplex;              // (one the page cannot ask: HX Edit's window is shown for it, as before)
static BOOL gAlertNotice;               // (a notice answered at once: the page keeps showing it until its OK)

static void HXCollect(NSView *view, NSMutableArray<NSString *> *texts, NSMutableArray<NSButton *> *buttons, BOOL *complex) {
    if (view.isHidden) return;
    if ([view isKindOfClass:[NSTableView class]] || [view isKindOfClass:[NSOutlineView class]] || [view isKindOfClass:[NSPopUpButton class]] ||
        [view isKindOfClass:[NSSlider class]] || [view isKindOfClass:[NSProgressIndicator class]]) { *complex = YES; return; }
    if ([view isKindOfClass:[NSTextField class]]) {
        NSTextField *field = (NSTextField *)view;
        if (field.isEditable) { *complex = YES; return; }
        NSString *text = [field.stringValue stringByTrimmingCharactersInSet:NSCharacterSet.whitespaceAndNewlineCharacterSet];
        if (text.length) [texts addObject:text];
        return;
    }
    if ([view isKindOfClass:[NSTextView class]]) {
        NSTextView *tv = (NSTextView *)view;
        if (tv.isEditable) { *complex = YES; return; }
        NSString *text = [tv.string stringByTrimmingCharactersInSet:NSCharacterSet.whitespaceAndNewlineCharacterSet];
        if (text.length) [texts addObject:text];
        return;
    }
    if ([view isKindOfClass:[NSButton class]]) {
        NSButton *button = (NSButton *)view;
        NSString *title = [button.title stringByTrimmingCharactersInSet:NSCharacterSet.whitespaceAndNewlineCharacterSet];
        if (!title.length) return;                                       // (an icon, the help button)
        NSButtonCell *cell = [button.cell isKindOfClass:[NSButtonCell class]] ? (NSButtonCell *)button.cell : nil;
        // (a checkbox or a radio button shows its state: a choice the page does not ask)
        if (button.allowsMixedState || (cell && cell.showsStateBy != 0)) { *complex = YES; return; }
        [buttons addObject:button];
        return;
    }
    for (NSView *sub in view.subviews) HXCollect(sub, texts, buttons, complex);
}

static NSString *HXJSON(id object) {
    NSData *data = [NSJSONSerialization dataWithJSONObject:object options:0 error:nil];
    return data ? [[NSString alloc] initWithData:data encoding:NSUTF8StringEncoding] : @"null";
}

// The alert HX Edit is asking now, if any: a sheet on its window, or a window of its own over it.
static NSWindow *HXPendingAlert(NSWindow *main) {
    if (main.attachedSheet) return main.attachedSheet;
    NSWindow *modal = NSApp.modalWindow;
    if (modal && modal != gWindow && modal.sheetParent != gWindow && !(gPopups && [gPopups containsObject:modal])) return modal;
    for (NSWindow *window in NSApp.windows) {
        if (window == gWindow || window == main || !window.isVisible || !window.contentView) continue;
        if (window.sheetParent == gWindow || window.parentWindow == gWindow) continue;      // (our own: the page's confirm)
        if ([NSStringFromClass(window.class) containsString:@"ToolTip"]) continue;          // (a tooltip, not a question)
        if (gPopups && [gPopups containsObject:window]) continue;
        if ((window.parentWindow == main || window.sheetParent == main || [window isKindOfClass:[NSPanel class]]) &&
            window.level >= NSModalPanelWindowLevel) return window;
    }
    return nil;
}

static void HXAlertGone(void) {
    if (!gAlertWindow) return;
    if (!gAlertNotice) [gWeb evaluateJavaScript:[NSString stringWithFormat:@"window.hxNativeAlertGone && hxNativeAlertGone(%ld)", gAlertId] completionHandler:nil];
    gAlertWindow = nil; gAlertButtons = nil; gAlertComplex = NO; gAlertNotice = NO;
}

// Ask it in the page; NO when it cannot be asked there (HX Edit's window is shown for it instead).
static BOOL HXMirrorAlert(NSWindow *alert) {
    if (alert == gAlertWindow) return !gAlertComplex;
    HXAlertGone();
    gAlertWindow = alert;
    NSMutableArray<NSString *> *texts = [NSMutableArray array];
    NSMutableArray<NSButton *> *buttons = [NSMutableArray array];
    BOOL complex = NO;
    if (alert.contentView) HXCollect(alert.contentView, texts, buttons, &complex);
    // (the window a modal session runs for takes every click, so the page could not be answered: a notice with one
    // button (OK) is answered at once and shown in the page; a real question stays HX Edit's own alert)
    BOOL notice = NSApp.modalWindow == alert && !alert.isSheet;
    if (notice && buttons.count != 1) complex = YES;
    NSLog(@"[unbound] HX Edit alert: %@ sheet=%d modal=%d buttons=%lu texts=%@ complex=%d", NSStringFromClass(alert.class), alert.isSheet,
          NSApp.modalWindow == alert, (unsigned long)buttons.count, [texts componentsJoinedByString:@" | "], complex);
    // (a window with nothing to answer that HX Edit is not waiting on: no alert at all, left alone)
    if (!buttons.count && !complex && !alert.isSheet && NSApp.modalWindow != alert) { gAlertComplex = NO; gAlertNotice = YES; return YES; }
    if (!buttons.count || buttons.count > 4 || complex || !gWeb) { gAlertComplex = YES; return NO; }
    gAlertButtons = [buttons copy];
    gAlertId += 1;
    NSMutableArray *labels = [NSMutableArray array];
    long preferred = 0;
    for (NSUInteger i = 0; i < buttons.count; i++) {
        [labels addObject:buttons[i].title];
        if ([buttons[i].keyEquivalent isEqualToString:@"\r"]) preferred = (long)i;
    }
    NSString *title = alert.title.length ? alert.title : @"HX Edit";
    NSDictionary *payload = @{@"id": @(gAlertId), @"title": title, @"texts": texts, @"buttons": labels, @"preferred": @(preferred),
                              @"notice": @(notice)};
    long mine = gAlertId;
    if (notice) {
        [gWeb evaluateJavaScript:[NSString stringWithFormat:@"window.hxNativeAlert && hxNativeAlert(%@)", HXJSON(payload)] completionHandler:nil];
        NSButton *only = buttons[0];
        gAlertButtons = nil; gAlertNotice = YES;      // (gAlertWindow stays: it is not asked twice while it closes)
        if (only.action) [NSApp sendAction:only.action to:only.target from:only];
        else [only performClick:nil];
        return YES;
    }
    [gWeb evaluateJavaScript:[NSString stringWithFormat:@"window.hxNativeAlert ? hxNativeAlert(%@) : false", HXJSON(payload)]
           completionHandler:^(id result, NSError *error) {
        // (a page without it, still loading or the Focus view before it has it: HX Edit's window shows the alert)
        if (mine == gAlertId && gAlertWindow && (error || ![result isKindOfClass:[NSNumber class]] || ![result boolValue])) {
            gAlertComplex = YES;
            HXKeepHidden();
        }
    }];
    return YES;
}

static void HXAlertAnswer(long alertId, long index) {
    if (alertId != gAlertId || !gAlertWindow || index < 0 || index >= (long)gAlertButtons.count) return;
    NSButton *button = gAlertButtons[(NSUInteger)index];
    gAlertWindow = nil; gAlertButtons = nil;
    if (button.action) [NSApp sendAction:button.action to:button.target from:button];   // (its window may be hidden)
    else [button performClick:nil];
    dispatch_async(dispatch_get_main_queue(), ^{ HXKeepHidden(); });
}

static void HXKeepHidden(void) {
    NSWindow *main = HXFindMain();
    if (!main || gClassic || !gWindow || NSApp.isHidden) return;
    HXDismissNoIR();
    NSWindow *alert = HXPendingAlert(main);
    if (!alert) HXAlertGone();
    else if (!HXMirrorAlert(alert)) {
        // (one the page cannot ask: a choice of files, a list, a field to type in: HX Edit's window, as before)
        if (alert.isSheet || alert.sheetParent == main || alert.parentWindow == main) { if (!main.isVisible) [main orderFront:nil]; }
        else [alert orderFrontRegardless];
        return;
    }
    if (main.isVisible && !main.isMiniaturized) [main orderOut:nil];
    if (alert && !gAlertNotice && !alert.isSheet && alert.isVisible) [alert orderOut:nil];     // (asked in the page instead)
}

@interface HXBackTarget : NSObject
@end
@implementation HXBackTarget
- (void)back:(id)sender { if (gTarget) [gTarget showWorkbench:nil]; }
@end
static HXBackTarget *gBackTarget;

// "Back to HX Edit Unbound" in HX Edit's own title bar (once)
static void HXAddBackButton(NSWindow *main) {
    static BOOL added;
    if (added || !main) return;
    if (!(main.styleMask & NSWindowStyleMaskTitled)) return;
    added = YES;
    gBackTarget = [HXBackTarget new];
    NSButton *button = [NSButton buttonWithTitle:@"Back to HX Edit Unbound" target:gBackTarget action:@selector(back:)];
    button.bezelStyle = NSBezelStyleRounded;
    button.controlSize = NSControlSizeSmall;
    button.font = [NSFont systemFontOfSize:NSFont.smallSystemFontSize weight:NSFontWeightSemibold];
    [button sizeToFit];
    NSView *holder = [[NSView alloc] initWithFrame:NSMakeRect(0, 0, button.frame.size.width + 16, 28)];
    button.frame = NSMakeRect(4, (28 - button.frame.size.height) / 2, button.frame.size.width, button.frame.size.height);
    [holder addSubview:button];
    NSTitlebarAccessoryViewController *accessory = [NSTitlebarAccessoryViewController new];
    accessory.view = holder;
    accessory.layoutAttribute = NSLayoutAttributeRight;
    [main addTitlebarAccessoryViewController:accessory];
}

__attribute__((visibility("default")))
void hx_workbench_show_hxedit(void) {
    if (gTarget) [gTarget showHXEdit:nil];
}


// ---- TONE3000 in the Workbench (its TONE3000 view): the site in a pane over the view's left part ----------------------
// The page says where (in its own pixels, devicePixelRatio included); the pane is a WKWebView of its own with the same
// website data (signed in once, it stays signed in). A capture downloaded there (.nam, or a .zip of them) is saved in
// ~/Library/Application Support/HX Edit Unbound/TONE3000 Downloads with "<file>.source" holding the tone page it came
// from; the launcher adds each to the NAM library. Nothing here touches the Floor.
static WKWebView *gTone;

static NSString *HXToneFolder(void) {
    NSString *base = [NSHomeDirectory() stringByAppendingPathComponent:@"Library/Application Support/HX Edit Unbound/TONE3000 Downloads"];
    [[NSFileManager defaultManager] createDirectoryAtPath:[base stringByAppendingPathComponent:@".incoming"]
                              withIntermediateDirectories:YES attributes:nil error:nil];
    return base;
}

static BOOL HXWebURL(NSURL *url) {
    NSString *scheme = url.scheme.lowercaseString;
    return [scheme isEqual:@"https"] || [scheme isEqual:@"http"] || [scheme isEqual:@"about"] ||
           [scheme isEqual:@"blob"] || [scheme isEqual:@"data"];
}

API_AVAILABLE(macos(11.3))
@interface HXToneTarget : NSObject <WKNavigationDelegate, WKUIDelegate, WKDownloadDelegate>
@property NSMapTable<WKDownload *, NSString *> *pages;
@property NSMapTable<WKDownload *, NSString *> *paths;
@end

@implementation HXToneTarget
- (instancetype)init {
    if ((self = [super init])) {
        _pages = [NSMapTable strongToStrongObjectsMapTable];
        _paths = [NSMapTable strongToStrongObjectsMapTable];
    }
    return self;
}
- (void)webView:(WKWebView *)webView decidePolicyForNavigationAction:(WKNavigationAction *)action
    decisionHandler:(void (^)(WKNavigationActionPolicy))decide {
    if (action.shouldPerformDownload) { decide(WKNavigationActionPolicyDownload); return; }
    if (HXWebURL(action.request.URL)) { decide(WKNavigationActionPolicyAllow); return; }
    if (action.request.URL) [[NSWorkspace sharedWorkspace] openURL:action.request.URL];
    decide(WKNavigationActionPolicyCancel);
}
- (void)webView:(WKWebView *)webView decidePolicyForNavigationResponse:(WKNavigationResponse *)response
    decisionHandler:(void (^)(WKNavigationResponsePolicy))decide {
    NSString *disposition = nil;
    if ([response.response isKindOfClass:[NSHTTPURLResponse class]]) {
        disposition = [(NSHTTPURLResponse *)response.response valueForHTTPHeaderField:@"Content-Disposition"];
    }
    NSString *name = response.response.suggestedFilename.lowercaseString ?: @"";
    BOOL capture = [name hasSuffix:@".nam"] || [name hasSuffix:@".zip"];
    if (!response.canShowMIMEType || [disposition.lowercaseString containsString:@"attachment"] || (capture && !response.isForMainFrame)) {
        decide(WKNavigationResponsePolicyDownload);
        return;
    }
    decide(WKNavigationResponsePolicyAllow);
}
- (void)webView:(WKWebView *)webView navigationAction:(WKNavigationAction *)action didBecomeDownload:(WKDownload *)download {
    download.delegate = self;
    [self.pages setObject:(webView.URL.absoluteString ?: @"") forKey:download];
}
- (void)webView:(WKWebView *)webView navigationResponse:(WKNavigationResponse *)response didBecomeDownload:(WKDownload *)download {
    download.delegate = self;
    [self.pages setObject:(webView.URL.absoluteString ?: @"") forKey:download];
}
- (void)download:(WKDownload *)download decideDestinationUsingResponse:(NSURLResponse *)response
    suggestedFilename:(NSString *)suggested completionHandler:(void (^)(NSURL *))done {
    NSString *name = [suggested.lastPathComponent stringByReplacingOccurrencesOfString:@":" withString:@"-"];
    if (!name.length || [name hasPrefix:@"."]) name = @"capture.nam";
    NSString *folder = [HXToneFolder() stringByAppendingPathComponent:@".incoming"];
    NSString *path = [folder stringByAppendingPathComponent:[NSString stringWithFormat:@"%@-%@", NSUUID.UUID.UUIDString, name]];
    [self.paths setObject:path forKey:download];
    done([NSURL fileURLWithPath:path]);
}
- (void)downloadDidFinish:(WKDownload *)download {
    NSString *path = [self.paths objectForKey:download], *page = [self.pages objectForKey:download] ?: @"";
    if (!path) return;
    NSString *name = [path.lastPathComponent substringFromIndex:MIN((NSUInteger)37, path.lastPathComponent.length)];
    NSString *folder = HXToneFolder(), *target = [folder stringByAppendingPathComponent:name];
    for (int n = 2; [[NSFileManager defaultManager] fileExistsAtPath:target]; n++) {
        target = [folder stringByAppendingPathComponent:[NSString stringWithFormat:@"%@ %d.%@",
                  name.stringByDeletingPathExtension, n, name.pathExtension]];
    }
    // (the page first: the launcher takes a file only once its .source is there)
    [[NSFileManager defaultManager] moveItemAtPath:path toPath:target error:nil];
    [page writeToFile:[target stringByAppendingString:@".source"] atomically:YES encoding:NSUTF8StringEncoding error:nil];
    [self.paths removeObjectForKey:download];
    [self.pages removeObjectForKey:download];
}
- (void)download:(WKDownload *)download didFailWithError:(NSError *)error resumeData:(NSData *)data {
    NSString *path = [self.paths objectForKey:download];
    if (path) [[NSFileManager defaultManager] removeItemAtPath:path error:nil];
    [self.paths removeObjectForKey:download];
    [self.pages removeObjectForKey:download];
}
// A sign-in window the site opens (Google, Apple): a small window of its own, so the site's opener still works.
- (WKWebView *)webView:(WKWebView *)webView createWebViewWithConfiguration:(WKWebViewConfiguration *)configuration
   forNavigationAction:(WKNavigationAction *)action windowFeatures:(WKWindowFeatures *)features {
    NSWindow *popup = [[NSWindow alloc] initWithContentRect:NSMakeRect(0, 0, 520, 680)
                                                  styleMask:NSWindowStyleMaskTitled | NSWindowStyleMaskClosable | NSWindowStyleMaskResizable
                                                    backing:NSBackingStoreBuffered defer:NO];
    popup.releasedWhenClosed = NO;
    popup.title = @"TONE3000";
    WKWebView *view = [[WKWebView alloc] initWithFrame:popup.contentView.bounds configuration:configuration];
    view.autoresizingMask = NSViewWidthSizable | NSViewHeightSizable;
    view.navigationDelegate = self;
    view.UIDelegate = self;
    view.customUserAgent = webView.customUserAgent;
    [popup.contentView addSubview:view];
    [popup center];
    [popup makeKeyAndOrderFront:nil];
    if (!gPopups) gPopups = [NSMutableArray array];
    [gPopups addObject:popup];
    return view;
}
- (void)webViewDidClose:(WKWebView *)webView {
    NSWindow *popup = webView.window;
    if (popup && popup != gWindow) { [popup orderOut:nil]; [gPopups removeObject:popup]; }
}
@end

static id gToneTarget;

static void HXToneHide(void) { if (gTone) gTone.hidden = YES; }

static void HXTonePlace(double x, double y, double w, double h) {
    if (!gWindow || w < 40 || h < 40) return;
    if (@available(macOS 11.3, *)) {
        if (!gTone) {
            gToneTarget = [HXToneTarget new];
            WKWebViewConfiguration *config = [WKWebViewConfiguration new];
            config.websiteDataStore = [WKWebsiteDataStore defaultDataStore];
            gTone = [[WKWebView alloc] initWithFrame:NSZeroRect configuration:config];
            gTone.navigationDelegate = gToneTarget;
            gTone.UIDelegate = gToneTarget;
            // (Safari's own words: some sign-in pages refuse an app's web view)
            gTone.customUserAgent = @"Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.5 Safari/605.1.15";
            [gWindow.contentView addSubview:gTone positioned:NSWindowAbove relativeTo:gWeb];
            [gTone loadRequest:[NSURLRequest requestWithURL:[NSURL URLWithString:@"https://www.tone3000.com/"]]];
        }
        CGFloat k = gWindow.backingScaleFactor ?: 1, height = gWindow.contentView.bounds.size.height;
        gTone.frame = NSMakeRect(x / k, height - (y + h) / k, w / k, h / k);
        gTone.hidden = NO;
    }
}

// mode 0: show the pane at the page's rectangle; 1: hide it for now (a menu open over it); 2: closed (kept for its
// sign-in and page; shown again where it was left); 3: go back to TONE3000's home page.
__attribute__((visibility("default")))
void hx_workbench_tool(int mode, double x, double y, double w, double h) {
    void (^work)(void) = ^{
        if (mode == 0) HXTonePlace(x, y, w, h);
        else if (mode == 3 && gTone) [gTone loadRequest:[NSURLRequest requestWithURL:[NSURL URLWithString:@"https://www.tone3000.com/"]]];
        else HXToneHide();
    };
    if (NSThread.isMainThread) work(); else dispatch_async(dispatch_get_main_queue(), work);
}
