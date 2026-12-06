/* ACXi VFPv2 semantics, 2026-10-27. SPDX-License-Identifier: MPL-2.0
 * Arithmetic is implemented by Berkeley SoftFloat's ARM-VFPv2 specialization.
 * Its original BSD license and source notices must accompany this dependency.
 */
#include "platform.h"
#include "softfloat.h"
#include "acxi_softfloat.h"
#include <stdbool.h>

static bool nan32(uint32_t x) { return (x & 0x7fffffffu) > 0x7f800000u; }
static bool nan64(uint64_t x) { return (x & UINT64_C(0x7fffffffffffffff)) > UINT64_C(0x7ff0000000000000); }
static bool snan32(uint32_t x) { return nan32(x) && !(x & 0x00400000u); }
static bool snan64(uint64_t x) { return nan64(x) && !(x & UINT64_C(0x0008000000000000)); }
static unsigned mode(uint32_t fpscr) {
    static const unsigned modes[4] = {softfloat_round_near_even, softfloat_round_max, softfloat_round_min, softfloat_round_minMag};
    return modes[(fpscr >> 22) & 3];
}
static void begin(uint32_t fpscr) {
    softfloat_roundingMode = mode(fpscr);
    softfloat_detectTininess = softfloat_tininess_beforeRounding;
    softfloat_exceptionFlags = 0;
}
static void finish(uint32_t *fpscr) {
    unsigned f = softfloat_exceptionFlags;
    /* VFP flush-to-zero reports UFC without newly raising IXC for a tiny
     * result. Existing cumulative IXC remains set in the caller's FPSCR. */
    if ((*fpscr & (1u << 24)) && (f & softfloat_flag_underflow))
        f &= ~softfloat_flag_inexact;
    *fpscr |= ((f & softfloat_flag_invalid) ? 1u : 0u)
            | ((f & softfloat_flag_infinite) ? 2u : 0u)
            | ((f & softfloat_flag_overflow) ? 4u : 0u)
            | ((f & softfloat_flag_underflow) ? 8u : 0u)
            | ((f & softfloat_flag_inexact) ? 16u : 0u);
}
static uint32_t input32(uint32_t *fpscr, uint32_t x) {
    if ((*fpscr & (1u << 24)) && (x & 0x7fffffffu) && !(x & 0x7f800000u)) {
        *fpscr |= 0x80u;
        return x & 0x80000000u;
    }
    return x;
}
static uint64_t input64(uint32_t *fpscr, uint64_t x) {
    if ((*fpscr & (1u << 24)) && (x & UINT64_C(0x7fffffffffffffff)) && !(x & UINT64_C(0x7ff0000000000000))) {
        *fpscr |= 0x80u;
        return x & UINT64_C(0x8000000000000000);
    }
    return x;
}
static uint32_t output32(uint32_t *fpscr, uint32_t x) {
    if ((*fpscr & (1u << 25)) && nan32(x)) return 0x7fc00000u;
    if ((*fpscr & (1u << 24)) && (x & 0x7fffffffu) && !(x & 0x7f800000u)) {
        *fpscr |= 8u;
        return x & 0x80000000u;
    }
    return x;
}
static uint64_t output64(uint32_t *fpscr, uint64_t x) {
    if ((*fpscr & (1u << 25)) && nan64(x)) return UINT64_C(0x7ff8000000000000);
    if ((*fpscr & (1u << 24)) && (x & UINT64_C(0x7fffffffffffffff)) && !(x & UINT64_C(0x7ff0000000000000))) {
        *fpscr |= 8u;
        return x & UINT64_C(0x8000000000000000);
    }
    return x;
}
/* Host fast path. It returns true only when the host result and the flags it
 * adds are bit-identical to the SoftFloat path above; every other case falls
 * through to SoftFloat. Conditions it relies on:
 *  - Inputs are normal or zero, so FZ (input flush, IDC) and DN never apply.
 *  - Results with magnitude above the smallest normal and below infinity are
 *    neither tiny (VFP detects tininess before rounding) nor overflowed, so
 *    IXC is the only flag that can be raised. Exact zeros raise nothing.
 *  - f32 values are always normal doubles, so host FTZ/DAZ cannot change any
 *    intermediate. RN(double) then RN(float) equals one RN(float) rounding for
 *    + - * / sqrt because 53 >= 2*24+2 (Figueroa).
 *  - The host's MXCSR rounds to nearest (the x86-64 default; nothing in the
 *    runtime changes it), and -ffp-contract=off keeps each operation separate.
 * Define ACXI_VFP_NO_FAST to build the pure SoftFloat reference. */
#if !defined(ACXI_VFP_NO_FAST) && (defined(__x86_64__) || defined(_M_X64))
#define ACXI_VFP_FAST 1
#include <emmintrin.h>
#include <string.h>
#define RMODE_MASK 0x00c00000u
static double d32(uint32_t x) { float f; memcpy(&f, &x, 4); return (double)f; }
static double d64(uint64_t x) { double d; memcpy(&d, &x, 8); return d; }
static uint32_t b32(float f) { uint32_t x; memcpy(&x, &f, 4); return x; }
static uint64_t b64(double d) { uint64_t x; memcpy(&x, &d, 8); return x; }
/* Normal or zero (either sign). */
static bool plain32(uint32_t x) { return ((x >> 23) & 0xffu) - 1u < 254u || !(x & 0x7fffffffu); }
static bool plain64(uint64_t x) { return ((unsigned)(x >> 52) & 0x7ffu) - 1u < 2046u || !(x & UINT64_C(0x7fffffffffffffff)); }
/* Round d to f32. True with *out set when the result is a normal above the
 * smallest normal, or an exact zero; inexact is reported through *ixc. */
static bool narrow32(double d, uint32_t *out, bool *ixc) {
    float r = (float)d;
    uint32_t bits = b32(r), mag = bits & 0x7fffffffu;
    if (mag > 0x00800000u && mag < 0x7f800000u) { *out = bits; *ixc = (double)r != d; return true; }
    if (d == 0.0) { *out = bits; *ixc = false; return true; }
    return false;
}
static bool fast32(uint32_t fpscr, int op, uint32_t x, uint32_t y, uint32_t *out, uint32_t *flags) {
    if ((fpscr & RMODE_MASK) || !plain32(x) || (op != 4 && !plain32(y))) return false;
    double a = d32(x), b = d32(y), d;
    bool ixc, extra = false;
    switch (op) {
    case 0: case 1: {
        if (op == 1) b = -b;
        d = a + b;                                   /* TwoSum: d + err == a + b exactly */
        double bb = d - a, err = (a - (d - bb)) + (b - bb);
        extra = err != 0.0;
        break;
    }
    case 2: d = a * b; break;                        /* 24x24-bit product: exact in double */
    case 3:
        if (b == 0.0) return false;
        d = a / b;
        break;
    default:
        if (x & 0x80000000u && x != 0x80000000u) return false;
        d = _mm_cvtsd_f64(_mm_sqrt_sd(_mm_setzero_pd(), _mm_set_sd(a)));
        break;
    }
    if (!narrow32(d, out, &ixc)) return false;
    if (op == 3 && d != 0.0) ixc = d32(*out) * b != a;          /* exact products */
    else if (op == 4 && d != 0.0) ixc = d32(*out) * d32(*out) != a;
    else ixc = ixc || extra;
    *flags = ixc ? 16u : 0u;
    return true;
}
#endif

uint32_t acxi_vfp32(uint32_t *fpscr, int op, uint32_t x, uint32_t y) {
#ifdef ACXI_VFP_FAST
    uint32_t fast, fast_flags;
    if (fast32(*fpscr, op, x, y, &fast, &fast_flags)) { *fpscr |= fast_flags; return fast; }
#endif
    float32_t a = {input32(fpscr, x)}, b = {input32(fpscr, y)}, r;
    begin(*fpscr);
    switch (op) {
    case 0: r = f32_add(a, b); break;
    case 1: r = f32_sub(a, b); break;
    case 2: r = f32_mul(a, b); break;
    case 3: r = f32_div(a, b); break;
    default: r = f32_sqrt(a); break;
    }
    finish(fpscr);
    return output32(fpscr, r.v);
}
uint64_t acxi_vfp64(uint32_t *fpscr, int op, uint64_t x, uint64_t y) {
    float64_t a = {input64(fpscr, x)}, b = {input64(fpscr, y)}, r;
    begin(*fpscr);
    switch (op) {
    case 0: r = f64_add(a, b); break;
    case 1: r = f64_sub(a, b); break;
    case 2: r = f64_mul(a, b); break;
    case 3: r = f64_div(a, b); break;
    default: r = f64_sqrt(a); break;
    }
    finish(fpscr);
    return output64(fpscr, r.v);
}
void acxi_vfp_compare(uint32_t *fpscr, uint64_t x, uint64_t y, int is64, int signal_nan) {
#ifdef ACXI_VFP_FAST
    /* Ordered, non-denormal operands raise no flag in any mode. */
    if (is64 ? plain64(x) && plain64(y) : plain32((uint32_t)x) && plain32((uint32_t)y)) {
        double a = is64 ? d64(x) : d32((uint32_t)x), b = is64 ? d64(y) : d32((uint32_t)y);
        *fpscr = (*fpscr & 0x0fffffffu) | (a == b ? 0x60000000u : a < b ? 0x80000000u : 0x20000000u);
        return;
    }
#endif
    uint32_t flags;
    begin(*fpscr);
    if (is64) {
        x = input64(fpscr, x); y = input64(fpscr, y);
        if (nan64(x) || nan64(y)) {
            if (signal_nan || snan64(x) || snan64(y)) softfloat_exceptionFlags |= softfloat_flag_invalid;
            flags = 0x30000000u;
        } else {
            float64_t a = {x}, b = {y};
            flags = f64_eq(a,b) ? 0x60000000u : f64_lt(a,b) ? 0x80000000u : 0x20000000u;
        }
    } else {
        uint32_t a_bits = input32(fpscr, (uint32_t)x), b_bits = input32(fpscr, (uint32_t)y);
        if (nan32(a_bits) || nan32(b_bits)) {
            if (signal_nan || snan32(a_bits) || snan32(b_bits)) softfloat_exceptionFlags |= softfloat_flag_invalid;
            flags = 0x30000000u;
        } else {
            float32_t a = {a_bits}, b = {b_bits};
            flags = f32_eq(a,b) ? 0x60000000u : f32_lt(a,b) ? 0x80000000u : 0x20000000u;
        }
    }
    *fpscr = (*fpscr & 0x0fffffffu) | flags;
    finish(fpscr);
}
uint32_t acxi_vfp_to_int(uint32_t *fpscr, uint64_t x, int is64, int uns, int truncate) {
#ifdef ACXI_VFP_FAST
    /* Truncation ignores RMode; vcvtr needs round-to-nearest. Results strictly
     * inside the destination range cannot raise IOC. */
    if ((truncate || !(*fpscr & RMODE_MASK)) && (is64 ? plain64(x) : plain32((uint32_t)x))) {
        double v = is64 ? d64(x) : d32((uint32_t)x);
        if (uns ? v >= 0.0 && v < 4294967295.0 : v > -2147483647.0 && v < 2147483647.0) {
            int64_t i = truncate ? _mm_cvttsd_si64(_mm_set_sd(v)) : _mm_cvtsd_si64(_mm_set_sd(v));
            if ((double)i != v) *fpscr |= 16u;
            return (uint32_t)i;
        }
    }
#endif
    begin(*fpscr);
    unsigned rounding = truncate ? softfloat_round_minMag : mode(*fpscr);
    uint32_t r;
    if (is64) {
        float64_t a = {input64(fpscr, x)};
        r = uns ? (uint32_t)f64_to_ui32(a,rounding,true) : (uint32_t)f64_to_i32(a,rounding,true);
    } else {
        float32_t a = {input32(fpscr, (uint32_t)x)};
        r = uns ? (uint32_t)f32_to_ui32(a,rounding,true) : (uint32_t)f32_to_i32(a,rounding,true);
    }
    finish(fpscr);
    return r;
}
uint64_t acxi_int_to_vfp(uint32_t *fpscr, uint32_t x, int uns, int is64) {
#ifdef ACXI_VFP_FAST
    /* Every 32-bit integer is exact in f64; f32 needs round-to-nearest. */
    if (is64 || !(*fpscr & RMODE_MASK)) {
        double v = uns ? (double)x : (double)(int32_t)x;
        if (is64) return b64(v);
        float r = (float)v;
        if ((double)r != v) *fpscr |= 16u;
        return b32(r);
    }
#endif
    begin(*fpscr);
    uint64_t r;
    if (is64) { float64_t a = uns ? ui32_to_f64(x) : i32_to_f64((int32_t)x); r = a.v; }
    else { float32_t a = uns ? ui32_to_f32(x) : i32_to_f32((int32_t)x); r = a.v; }
    finish(fpscr);
    return r;
}
uint64_t acxi_vfp_convert(uint32_t *fpscr, uint64_t x, int source64) {
#ifdef ACXI_VFP_FAST
    if (!source64 && plain32((uint32_t)x)) return b64(d32((uint32_t)x));   /* widening is exact */
    if (source64 && !(*fpscr & RMODE_MASK) && plain64(x)) {
        uint32_t r; bool ixc;
        if (narrow32(d64(x), &r, &ixc)) { if (ixc) *fpscr |= 16u; return r; }
    }
#endif
    begin(*fpscr);
    uint64_t r;
    if (source64) { float64_t a = {input64(fpscr,x)}; r = f64_to_f32(a).v; }
    else { float32_t a = {input32(fpscr,(uint32_t)x)}; r = f32_to_f64(a).v; }
    finish(fpscr);
    return source64 ? output32(fpscr,(uint32_t)r) : output64(fpscr,r);
}
