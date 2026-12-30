/* The C ABI of `gtx.app.native`: what GroundTruth's window takes from AppKit beyond what `ui`
 * and `ui.desktop` give it.
 *
 * Implemented on macOS in `native_mac.m`, and on Linux and Windows by `native_stub.c`, where
 * every call does nothing. Every call is made on the main thread, between the event pump's
 * waits, so the queues below need no lock.
 */
#ifndef BLOOD_GTX_NATIVE_ABI_H
#define BLOOD_GTX_NATIVE_ABI_H

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/* What `blood_gtx_native_next` found, and what it wrote to `out`. */
#define GTX_NATIVE_NONE        0u /* nothing waits */
#define GTX_NATIVE_MAGNIFY     1u /* a pinch: magnification, x, y, phase (1 begins, 8 ends) */
#define GTX_NATIVE_SMART       2u /* a double tap with two fingers: x, y */
#define GTX_NATIVE_MENU        3u /* a menu item picked: its id */
#define GTX_NATIVE_DRAG_OVER   4u /* files dragged over the window: x, y */
#define GTX_NATIVE_DRAG_EXIT   5u /* the drag left, or dropped */
#define GTX_NATIVE_PATHS       6u /* files dropped or opened from the Finder wait in the queue */

/* The most bytes a path, or a menu's wire, may take. */
#define GTX_NATIVE_MAX_PATH  ((uint64_t)65536u)
#define GTX_NATIVE_MAX_WIRE  ((uint64_t)1048576u)

/* Lets the app's delegate take files the Finder opens with the app. Call before the window
 * opens, since AppKit hands over those it was launched with as it finishes launching. */
int32_t blood_gtx_native_prepare(void);

/* Finds the window `ui` opened and listens to it: its pinches, and files dragged onto it.
 * Returns 1 if it found the window. */
int32_t blood_gtx_native_attach(void);

/* Takes the next thing that happened, writing up to `n` numbers about it to `out`, and returns
 * its kind, or `GTX_NATIVE_NONE`. Points are the window's, from its top left corner. */
uint32_t blood_gtx_native_next(double *out, uint64_t n);

/* The length in bytes of the next path waiting, or 0 when none does; and that path, copied into
 * `out` and taken from the queue. Returns the bytes copied: 0 if `n` is short. */
uint64_t blood_gtx_native_path_len(void);
uint64_t blood_gtx_native_take_path(uint8_t *out, uint64_t n);

/* Puts the menus of `ui.Menu`'s wire (`Menu.encode`) in the menu bar, in place of those it put
 * there before: File after the app's menu, Help last, the rest before Window. Their keys are
 * shown but left to the app, which reads them itself. Returns 1 if the wire was read. */
int32_t blood_gtx_native_set_menus(const uint8_t *wire, uint64_t n);

/* Shows the menu of the wire at (`x`, `y`) in the window, and returns once it closes; the item
 * picked, if any, comes as a `GTX_NATIVE_MENU`. Returns 1 if it was shown. */
int32_t blood_gtx_native_popup(const uint8_t *wire, uint64_t n, double x, double y);

/* Adds the file at `path` to the app's Recent Items. */
int32_t blood_gtx_native_note_recent(const uint8_t *path, uint64_t n);

/* 1 when the system asks for less motion. */
uint32_t blood_gtx_native_reduce_motion(void);

/* Puts the system's tooltips over parts of the window, in place of those it put there before:
 * `rects` holds `n` numbers, four for each part (x, y, width and height, in the window's points
 * from its top left corner), and `text` the `m` bytes of their tooltips, a line each, in UTF-8.
 * A part whose line is empty has none. Returns 1 if they were put there. */
int32_t blood_gtx_native_set_tips(const double *rects, uint64_t n, const uint8_t *text, uint64_t m);

#ifdef __cplusplus
}
#endif

#endif
