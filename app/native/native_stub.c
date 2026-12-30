/* `gtx.app.native` on Linux and Windows: nothing happens, and nothing is found. */
#include "native_abi.h"

int32_t blood_gtx_native_prepare(void) { return 0; }

int32_t blood_gtx_native_attach(void) { return 0; }

uint32_t blood_gtx_native_next(double *out, uint64_t n) {
    (void)out;
    (void)n;
    return GTX_NATIVE_NONE;
}

uint64_t blood_gtx_native_path_len(void) { return 0; }

uint64_t blood_gtx_native_take_path(uint8_t *out, uint64_t n) {
    (void)out;
    (void)n;
    return 0;
}

int32_t blood_gtx_native_set_menus(const uint8_t *wire, uint64_t n) {
    (void)wire;
    (void)n;
    return 0;
}

int32_t blood_gtx_native_popup(const uint8_t *wire, uint64_t n, double x, double y) {
    (void)wire;
    (void)n;
    (void)x;
    (void)y;
    return 0;
}

int32_t blood_gtx_native_note_recent(const uint8_t *path, uint64_t n) {
    (void)path;
    (void)n;
    return 0;
}

uint32_t blood_gtx_native_reduce_motion(void) { return 0; }

int32_t blood_gtx_native_set_tips(const double *rects, uint64_t n, const uint8_t *text, uint64_t m) {
    (void)rects;
    (void)n;
    (void)text;
    (void)m;
    return 0;
}
