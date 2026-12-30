// `gtx.app.native` on macOS: pinches and smart zoom, files dropped on the window or opened from
// the Finder, the app's menus in the menu bar, a menu at the pointer, Recent Items, tooltips over
// the toolbar's tools, and whether the system asks for less motion.
//
// `ui` opens the window and pumps its events; this listens beside it. What happens is queued
// here, on the main thread, and the app takes it with `blood_gtx_native_next` between pumps.
#import <AppKit/AppKit.h>
#import <objc/runtime.h>

#include <math.h>
#include <string.h>

#include "native_abi.h"

// ---- the queue

typedef struct {
    uint32_t kind;
    double v[4];
} GtxEvent;

#define GTX_RING 256u

static GtxEvent g_ring[GTX_RING];
static uint32_t g_head = 0u;
static uint32_t g_count = 0u;

static NSMutableArray<NSString *> *g_paths = nil;

static NSMutableArray<NSString *> *paths(void) {
    if (!g_paths) g_paths = [NSMutableArray array];
    return g_paths;
}

static GtxEvent *tail(void) {
    if (g_count == 0u) return NULL;
    return &g_ring[(g_head + g_count - 1u) % GTX_RING];
}

static void push(uint32_t kind, double a, double b, double c, double d) {
    // When full, the oldest goes.
    if (g_count == GTX_RING) {
        g_head = (g_head + 1u) % GTX_RING;
        g_count--;
    }
    g_ring[(g_head + g_count) % GTX_RING] = (GtxEvent){ .kind = kind, .v = { a, b, c, d } };
    g_count++;
}

// Ends the pump's wait, so the app takes what was queued now rather than at its next event.
static void wake(void) {
    if (!NSApp) return;
    NSEvent *e = [NSEvent otherEventWithType:NSEventTypeApplicationDefined
                                    location:NSZeroPoint
                               modifierFlags:0
                                   timestamp:0
                                windowNumber:0
                                     context:nil
                                     subtype:0
                                       data1:0
                                       data2:0];
    if (e) [NSApp postEvent:e atStart:NO];
}

static void queue_path(NSURL *url) {
    if (!url.isFileURL) return;
    NSString *p = url.path;
    if (p.length == 0) return;
    if ([p lengthOfBytesUsingEncoding:NSUTF8StringEncoding] > GTX_NATIVE_MAX_PATH) return;
    [paths() addObject:p];
}

// ---- the window

static __weak NSWindow *g_window = nil;
static __weak NSView *g_view = nil;
static id g_monitor = nil;

static NSView *find_view(NSView *v, Class cls) {
    if (!v) return nil;
    if ([v isKindOfClass:cls]) return v;
    for (NSView *sub in v.subviews) {
        NSView *found = find_view(sub, cls);
        if (found) return found;
    }
    return nil;
}

// A point of the window, in the view's points from its top left corner.
static NSPoint in_view(NSPoint p) {
    NSView *view = g_view;
    if (!view) return p;
    NSPoint q = [view convertPoint:p fromView:nil];
    if (!view.isFlipped) q.y = view.bounds.size.height - q.y;
    return q;
}

// ---- files dropped

static BOOL has_files(id<NSDraggingInfo> info) {
    NSDictionary *only = @{ NSPasteboardURLReadingFileURLsOnlyKey: @YES };
    return [info.draggingPasteboard canReadObjectForClasses:@[ NSURL.class ] options:only];
}

static NSDragOperation drag_over(id self, SEL cmd, id<NSDraggingInfo> info) {
    (void)self;
    (void)cmd;
    if (!has_files(info)) return NSDragOperationNone;
    NSPoint p = in_view(info.draggingLocation);
    GtxEvent *t = tail();
    if (t && t->kind == GTX_NATIVE_DRAG_OVER) {
        t->v[0] = p.x;
        t->v[1] = p.y;
    } else {
        push(GTX_NATIVE_DRAG_OVER, p.x, p.y, 0.0, 0.0);
    }
    wake();
    return NSDragOperationCopy;
}

static void drag_exited(id self, SEL cmd, id<NSDraggingInfo> info) {
    (void)self;
    (void)cmd;
    (void)info;
    push(GTX_NATIVE_DRAG_EXIT, 0.0, 0.0, 0.0, 0.0);
    wake();
}

static BOOL drag_prepare(id self, SEL cmd, id<NSDraggingInfo> info) {
    (void)self;
    (void)cmd;
    return has_files(info);
}

static BOOL drag_perform(id self, SEL cmd, id<NSDraggingInfo> info) {
    (void)self;
    (void)cmd;
    NSDictionary *only = @{ NSPasteboardURLReadingFileURLsOnlyKey: @YES };
    NSArray *urls = [info.draggingPasteboard readObjectsForClasses:@[ NSURL.class ] options:only];
    NSUInteger before = paths().count;
    for (id u in urls) {
        if ([u isKindOfClass:NSURL.class]) queue_path((NSURL *)u);
    }
    BOOL any = paths().count > before;
    push(GTX_NATIVE_DRAG_EXIT, 0.0, 0.0, 0.0, 0.0);
    if (any) push(GTX_NATIVE_PATHS, 0.0, 0.0, 0.0, 0.0);
    wake();
    return any;
}

// Adds the dragging destination's methods to `cls`, where it has none of its own.
static void take_drops(Class cls) {
    if (!cls) return;
    char over[16];
    char yes[16];
    snprintf(over, sizeof over, "%s@:@", @encode(NSDragOperation));
    snprintf(yes, sizeof yes, "%s@:@", @encode(BOOL));
    class_addMethod(cls, @selector(draggingEntered:), (IMP)drag_over, over);
    class_addMethod(cls, @selector(draggingUpdated:), (IMP)drag_over, over);
    class_addMethod(cls, @selector(draggingExited:), (IMP)drag_exited, "v@:@");
    class_addMethod(cls, @selector(prepareForDragOperation:), (IMP)drag_prepare, yes);
    class_addMethod(cls, @selector(performDragOperation:), (IMP)drag_perform, yes);
}

// ---- files opened from the Finder

static void open_urls(id self, SEL cmd, NSApplication *app, NSArray<NSURL *> *urls) {
    (void)self;
    (void)cmd;
    (void)app;
    NSUInteger before = paths().count;
    for (NSURL *u in urls) queue_path(u);
    if (paths().count > before) {
        push(GTX_NATIVE_PATHS, 0.0, 0.0, 0.0, 0.0);
        wake();
    }
}

int32_t blood_gtx_native_prepare(void) {
    Class cls = objc_getClass("UiAppDelegate");
    if (!cls) return 0;
    if (class_getInstanceMethod(cls, @selector(application:openURLs:))) return 1;
    return class_addMethod(cls, @selector(application:openURLs:), (IMP)open_urls, "v@:@@") ? 1 : 0;
}

int32_t blood_gtx_native_attach(void) {
    if (!NSApp) return 0;
    Class metal = NSClassFromString(@"UiMetalView");
    if (!metal) return 0;
    NSWindow *found = nil;
    NSView *view = nil;
    for (NSWindow *w in NSApp.windows) {
        NSView *root = w.contentView.superview ?: w.contentView;
        view = find_view(root, metal);
        if (view) {
            found = w;
            break;
        }
    }
    if (!found) return 0;
    g_window = found;
    g_view = view;

    if (!g_monitor) {
        g_monitor = [NSEvent addLocalMonitorForEventsMatchingMask:(NSEventMaskMagnify | NSEventMaskSmartMagnify)
                                                          handler:^NSEvent *(NSEvent *e) {
            NSWindow *w = g_window;
            if (!w || e.window != w) return e;
            NSPoint p = in_view(e.locationInWindow);
            if (e.type == NSEventTypeMagnify) {
                double phase = (double)e.phase;
                GtxEvent *t = tail();
                // A pinch under way, not yet taken, grows by this step rather than queueing it.
                if (t && t->kind == GTX_NATIVE_MAGNIFY && e.phase == NSEventPhaseChanged && t->v[3] == phase) {
                    t->v[0] = (1.0 + t->v[0]) * (1.0 + e.magnification) - 1.0;
                    t->v[1] = p.x;
                    t->v[2] = p.y;
                } else {
                    push(GTX_NATIVE_MAGNIFY, e.magnification, p.x, p.y, phase);
                }
            } else {
                push(GTX_NATIVE_SMART, p.x, p.y, 0.0, 0.0);
            }
            return nil;
        }];
    }

    NSArray *types = @[ NSPasteboardTypeFileURL ];
    [view registerForDraggedTypes:types];
    [found registerForDraggedTypes:types];
    take_drops(metal);
    if (found.delegate) take_drops(object_getClass(found.delegate));
    return 1;
}

uint32_t blood_gtx_native_next(double *out, uint64_t n) {
    if (g_count == 0u) return GTX_NATIVE_NONE;
    GtxEvent e = g_ring[g_head];
    g_head = (g_head + 1u) % GTX_RING;
    g_count--;
    if (out) {
        for (uint64_t i = 0; i < n && i < 4u; i++) out[i] = e.v[i];
    }
    return e.kind;
}

uint64_t blood_gtx_native_path_len(void) {
    if (!g_paths || g_paths.count == 0) return 0;
    return (uint64_t)[g_paths[0] lengthOfBytesUsingEncoding:NSUTF8StringEncoding];
}

uint64_t blood_gtx_native_take_path(uint8_t *out, uint64_t n) {
    if (!g_paths || g_paths.count == 0 || !out) return 0;
    NSString *p = g_paths[0];
    const char *bytes = p.UTF8String;
    uint64_t len = bytes ? (uint64_t)strlen(bytes) : 0u;
    if (len == 0 || len > n) return 0;
    memcpy(out, bytes, (size_t)len);
    [g_paths removeObjectAtIndex:0];
    return len;
}

// ---- menus

// The app's menus in the menu bar show their keys but leave them to the app: `ui` asks each menu
// of the bar to perform a ⌘ key before giving it to the window, and these say no.
@interface GtxQuietMenu : NSMenu
@end

@implementation GtxQuietMenu
- (BOOL)performKeyEquivalent:(NSEvent *)event {
    (void)event;
    return NO;
}
@end

@interface GtxMenuTarget : NSObject
- (void)pick:(NSMenuItem *)sender;
@end

@implementation GtxMenuTarget
- (void)pick:(NSMenuItem *)sender {
    push(GTX_NATIVE_MENU, (double)sender.tag, 0.0, 0.0, 0.0);
    wake();
}
@end

static GtxMenuTarget *g_target = nil;
static NSMutableArray<NSMenuItem *> *g_bar_items = nil;

typedef struct {
    const uint8_t *p;
    uint64_t n;
    uint64_t at;
    bool bad;
} Reader;

static uint64_t take_le(Reader *r, uint64_t width) {
    if (r->bad || r->n - r->at < width) {
        r->bad = true;
        return 0;
    }
    uint64_t v = 0;
    for (uint64_t i = 0; i < width; i++) v |= (uint64_t)r->p[r->at + i] << (8u * i);
    r->at += width;
    return v;
}

static NSString *take_text(Reader *r) {
    uint64_t len = take_le(r, 2);
    if (r->bad || r->n - r->at < len) {
        r->bad = true;
        return @"";
    }
    NSString *s = [[NSString alloc] initWithBytes:r->p + r->at length:(NSUInteger)len encoding:NSUTF8StringEncoding];
    r->at += len;
    if (!s) r->bad = true;
    return s ?: @"";
}

// The key a menu item shows for `code`, as `ui.KeyChord` has it.
static NSString *key_text(uint32_t code) {
    if (code == 9u) return @"\t";
    if (code == 13u) return @"\r";
    if (code == 27u) return @"\x1b";
    if (code == 127u) return @"\x08";
    if (code == 0u || code > 0x10FFFFu) return @"";
    uint32_t c = code;
    NSString *s = [[NSString alloc] initWithBytes:&c length:4 encoding:NSUTF32LittleEndianStringEncoding];
    return s ?: @"";
}

static NSEventModifierFlags key_mods(uint64_t bits) {
    NSEventModifierFlags m = 0;
    if (bits & 1u) m |= NSEventModifierFlagShift;
    if (bits & 2u) m |= NSEventModifierFlagOption;
    if (bits & 4u) m |= NSEventModifierFlagControl;
    if (bits & 8u) m |= NSEventModifierFlagCommand;
    return m;
}

// Reads the nodes of the wire up to the end of the menu they are in, or of the wire, into `menu`;
// each submenu at the top, when `top` is given, goes there instead, as a menu of the bar.
static void read_into(Reader *r, NSMenu *menu, NSMutableArray<NSMenu *> *top, int depth) {
    while (!r->bad && r->at < r->n) {
        uint64_t tag = take_le(r, 1);
        if (tag == 1u) {
            uint64_t flags = take_le(r, 1);
            uint64_t id = take_le(r, 4);
            NSString *label = take_text(r);
            NSString *key = @"";
            uint64_t mods = 0;
            if (flags & 4u) {
                key = key_text((uint32_t)take_le(r, 4));
                mods = take_le(r, 2);
            }
            if (r->bad) return;
            if (!menu) continue;
            NSMenuItem *item = [[NSMenuItem alloc] initWithTitle:label action:@selector(pick:) keyEquivalent:key];
            item.target = g_target;
            item.tag = (NSInteger)id;
            item.enabled = (flags & 1u) != 0;
            item.state = (flags & 2u) ? NSControlStateValueOn : NSControlStateValueOff;
            if (key.length > 0) item.keyEquivalentModifierMask = key_mods(mods);
            [menu addItem:item];
        } else if (tag == 2u) {
            if (menu) [menu addItem:[NSMenuItem separatorItem]];
        } else if (tag == 3u) {
            NSString *label = take_text(r);
            if (r->bad || depth >= 8) {
                r->bad = true;
                return;
            }
            NSMenu *sub = top ? [[GtxQuietMenu alloc] initWithTitle:label] : [[NSMenu alloc] initWithTitle:label];
            sub.autoenablesItems = NO;
            read_into(r, sub, NULL, depth + 1);
            if (top) {
                [top addObject:sub];
            } else if (menu) {
                NSMenuItem *holder = [[NSMenuItem alloc] initWithTitle:label action:nil keyEquivalent:@""];
                holder.submenu = sub;
                [menu addItem:holder];
            }
        } else if (tag == 4u) {
            return;
        } else {
            r->bad = true;
        }
    }
}

static bool read_wire(const uint8_t *wire, uint64_t n, NSMenu *menu, NSMutableArray<NSMenu *> *top) {
    if (!wire || n == 0 || n > GTX_NATIVE_MAX_WIRE || wire[0] != 1u) return false;
    if (!g_target) g_target = [[GtxMenuTarget alloc] init];
    Reader r = { .p = wire, .n = n, .at = 1, .bad = false };
    read_into(&r, menu, top, 0);
    return !r.bad;
}

int32_t blood_gtx_native_set_menus(const uint8_t *wire, uint64_t n) {
    NSMenu *bar = NSApp.mainMenu;
    if (!bar) return 0;
    NSMutableArray<NSMenu *> *menus = [NSMutableArray array];
    if (!read_wire(wire, n, nil, menus)) return 0;
    if (!g_bar_items) g_bar_items = [NSMutableArray array];
    for (NSMenuItem *old in g_bar_items) {
        if ([bar indexOfItem:old] >= 0) [bar removeItem:old];
    }
    [g_bar_items removeAllObjects];
    for (NSMenu *m in menus) {
        NSMenuItem *holder = [[NSMenuItem alloc] initWithTitle:m.title action:nil keyEquivalent:@""];
        holder.submenu = m;
        NSInteger count = bar.numberOfItems;
        if ([m.title isEqualToString:@"File"]) {
            [bar insertItem:holder atIndex:(count > 0 ? 1 : 0)];
        } else if ([m.title isEqualToString:@"Help"]) {
            [bar addItem:holder];
            NSApp.helpMenu = m;
        } else {
            NSInteger at = NSApp.windowsMenu ? [bar indexOfItemWithSubmenu:NSApp.windowsMenu] : -1;
            if (at < 0) {
                [bar addItem:holder];
            } else {
                [bar insertItem:holder atIndex:at];
            }
        }
        [g_bar_items addObject:holder];
    }
    return 1;
}

int32_t blood_gtx_native_popup(const uint8_t *wire, uint64_t n, double x, double y) {
    NSView *view = g_view;
    if (!view) return 0;
    NSMenu *menu = [[NSMenu alloc] initWithTitle:@""];
    menu.autoenablesItems = NO;
    if (!read_wire(wire, n, menu, nil)) return 0;
    if (menu.numberOfItems == 0) return 0;
    NSPoint p = NSMakePoint(x, view.isFlipped ? y : view.bounds.size.height - y);
    [menu popUpMenuPositioningItem:nil atLocation:p inView:view];
    return 1;
}

// ---- the rest

int32_t blood_gtx_native_note_recent(const uint8_t *path, uint64_t n) {
    if (!path || n == 0 || n > GTX_NATIVE_MAX_PATH) return 0;
    NSString *p = [[NSString alloc] initWithBytes:path length:(NSUInteger)n encoding:NSUTF8StringEncoding];
    if (!p || ![p hasPrefix:@"/"]) return 0;
    [[NSDocumentController sharedDocumentController] noteNewRecentDocumentURL:[NSURL fileURLWithPath:p]];
    return 1;
}

uint32_t blood_gtx_native_reduce_motion(void) {
    return NSWorkspace.sharedWorkspace.accessibilityDisplayShouldReduceMotion ? 1u : 0u;
}

// ---- tooltips

// The view holds a tooltip's owner weakly, so the strings it shows are held here, with the tags
// that take them away again.
static NSMutableArray<NSString *> *g_tips = nil;
static NSMutableArray<NSNumber *> *g_tip_tags = nil;

int32_t blood_gtx_native_set_tips(const double *rects, uint64_t n, const uint8_t *text, uint64_t m) {
    NSView *view = g_view;
    if (!view) return 0;
    if ((n > 0 && !rects) || (m > 0 && !text) || m > GTX_NATIVE_MAX_WIRE || n % 4 != 0) return 0;
    NSString *all = m == 0 ? @"" : [[NSString alloc] initWithBytes:text length:(NSUInteger)m encoding:NSUTF8StringEncoding];
    if (!all) return 0;
    if (!g_tips) g_tips = [NSMutableArray array];
    if (!g_tip_tags) g_tip_tags = [NSMutableArray array];
    for (NSNumber *tag in g_tip_tags) [view removeToolTip:(NSToolTipTag)tag.integerValue];
    [g_tip_tags removeAllObjects];
    [g_tips removeAllObjects];
    NSArray<NSString *> *lines = [all componentsSeparatedByString:@"\n"];
    uint64_t count = n / 4;
    if ((uint64_t)lines.count < count) count = (uint64_t)lines.count;
    for (uint64_t i = 0; i < count; i++) {
        NSString *tip = lines[(NSUInteger)i];
        double x = rects[4 * i], y = rects[4 * i + 1], w = rects[4 * i + 2], h = rects[4 * i + 3];
        if (tip.length == 0 || !(w > 0.0 && h > 0.0) || !isfinite(x) || !isfinite(y)) continue;
        NSRect r = NSMakeRect(x, view.isFlipped ? y : view.bounds.size.height - y - h, w, h);
        NSToolTipTag tag = [view addToolTipRect:r owner:tip userData:NULL];
        [g_tips addObject:tip];
        [g_tip_tags addObject:@(tag)];
    }
    return 1;
}
