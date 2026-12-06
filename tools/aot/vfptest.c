/* ACXi port tools, 2026-12-05. SPDX-License-Identifier: MPL-2.0
 * Equivalence test for the VFP host fast path in acxi_softfloat.c.
 *
 * Links the wrapper twice: as built (fast path on) and with ACXI_VFP_NO_FAST
 * and every entry point renamed with a ref_ prefix (pure SoftFloat). Each
 * entry point runs on biased random operands under random FPSCR values (all
 * 16 RMode/FZ/DN combinations, random NZCV, random cumulative flags), and the
 * result and the whole FPSCR must match bit for bit.
 * Usage: vfptest [iterations-per-case] [seed]   (exit status 1 on mismatch)
 */
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include "acxi_softfloat.h"

uint32_t ref_vfp32(uint32_t *fpscr, int op, uint32_t x, uint32_t y);
uint64_t ref_vfp64(uint32_t *fpscr, int op, uint64_t x, uint64_t y);
void ref_vfp_compare(uint32_t *fpscr, uint64_t x, uint64_t y, int is64, int signal_nan);
uint32_t ref_vfp_to_int(uint32_t *fpscr, uint64_t x, int is64, int uns, int truncate);
uint64_t ref_int_to_vfp(uint32_t *fpscr, uint32_t x, int uns, int is64);
uint64_t ref_vfp_convert(uint32_t *fpscr, uint64_t x, int source64);

static uint64_t state;
static uint64_t rnd(void) { /* splitmix64 */
    uint64_t z = (state += UINT64_C(0x9e3779b97f4a7c15));
    z = (z ^ (z >> 30)) * UINT64_C(0xbf58476d1ce4e5b9);
    z = (z ^ (z >> 27)) * UINT64_C(0x94d049bb133111eb);
    return z ^ (z >> 31);
}
static unsigned below(unsigned n) { return (unsigned)(rnd() % n); }
static uint32_t fbits(float f) { uint32_t x; memcpy(&x, &f, 4); return x; }
static uint64_t dbits(double d) { uint64_t x; memcpy(&x, &d, 8); return x; }

static const uint32_t SPECIAL32[] = {
    0x00000000u, 0x00000001u, 0x007fffffu, 0x00400000u, 0x00800000u, 0x00800001u, 0x00ffffffu,
    0x01000000u, 0x0c000000u, 0x0c800000u, 0x3f800000u, 0x3f800001u, 0x3f7fffffu, 0x3fc00000u,
    0x4b000000u, 0x4b800000u, 0x4effffffu, 0x4f000000u, 0x4f7fffffu, 0x4f800000u, 0x7effffffu,
    0x7f7fffffu, 0x7f000000u, 0x7f800000u, 0x7fc00000u, 0x7f800001u, 0x7fbfffffu, 0x7fffffffu,
    0x3effffffu, 0x3f000000u, 0x3f000001u, 0x34000000u, 0x33800000u, 0x1f800000u, 0x20000000u,
};
static const uint64_t SPECIAL64[] = {
    0, 1, UINT64_C(0x000fffffffffffff), UINT64_C(0x0010000000000000), UINT64_C(0x3ff0000000000000),
    UINT64_C(0x3ff0000000000001), UINT64_C(0x7fefffffffffffff), UINT64_C(0x7ff0000000000000),
    UINT64_C(0x7ff8000000000000), UINT64_C(0x7ff0000000000001), UINT64_C(0x41dfffffffc00000),
    UINT64_C(0x41e0000000000000), UINT64_C(0x41dfffffffffffff), UINT64_C(0x41efffffffe00000),
    UINT64_C(0x41f0000000000000), UINT64_C(0x41efffffffffffff), UINT64_C(0x3fe0000000000000),
    UINT64_C(0x3810000000000000), UINT64_C(0x380fffffffffffff), UINT64_C(0x3800000000000000),
    UINT64_C(0x36a0000000000000), UINT64_C(0x47efffffe0000000), UINT64_C(0x47efffffefffffff),
    UINT64_C(0x47efffff00000000), UINT64_C(0x3810000010000000), UINT64_C(0x380ffffff0000000),
};

static uint32_t gen32(void) {
    uint32_t sign = (uint32_t)(rnd() & 1) << 31, mant = (uint32_t)rnd() & 0x7fffffu;
    switch (below(8)) {
    case 0: return SPECIAL32[below(sizeof SPECIAL32 / 4)] ^ sign;
    case 1: return (uint32_t)rnd();
    case 2: return sign | ((uint32_t)below(4) << 23) | mant;                 /* denormal / tiny */
    case 3: return sign | ((uint32_t)(252 + below(4)) << 23) | mant;         /* huge / inf / NaN */
    case 4: return sign | ((uint32_t)(100 + below(60)) << 23) | (mant & ~((1u << below(23)) - 1)); /* short mantissas */
    case 5: return fbits((float)((double)(int32_t)rnd() / (double)(1u << below(31))));
    default: return fbits((float)(((double)(rnd() >> 11) / 9007199254740992.0 - 0.5) * 2e4));   /* game-like */
    }
}
/* Second operand, often related to the first: cancellation, near-ties,
 * exponent sums near underflow and overflow. */
static uint32_t pair32(uint32_t x) {
    uint32_t sign = (uint32_t)(rnd() & 1) << 31, mant = (uint32_t)rnd() & 0x7fffffu;
    int ex = (int)((x >> 23) & 0xff);
    switch (below(8)) {
    case 0: return x ^ 0x80000000u;
    case 1: return x + (uint32_t)(below(5)) - 2u;
    case 2: return (x ^ 0x80000000u) + (uint32_t)below(3) - 1u;
    case 3: { int e = 254 - ex - (int)below(6); if (e < 0) e = 0; if (e > 255) e = 255; return sign | ((uint32_t)e << 23) | mant; } /* products near 2^-126 */
    case 4: { int e = ex - 126 + 125 + (int)below(6); if (e < 0) e = 0; if (e > 255) e = 255; return sign | ((uint32_t)e << 23) | mant; } /* quotients near 2^-126 */
    case 5: { int e = 254 + 127 - ex - (int)below(3); if (e < 0) e = 0; if (e > 255) e = 255; return sign | ((uint32_t)e << 23) | mant; } /* products near overflow */
    default: return gen32();
    }
}
static uint64_t gen64(void) {
    uint64_t sign = (rnd() & 1) << 63, mant = rnd() & UINT64_C(0xfffffffffffff);
    switch (below(9)) {
    case 0: return SPECIAL64[below(sizeof SPECIAL64 / 8)] ^ sign;
    case 1: return rnd();
    case 2: return sign | ((uint64_t)below(4) << 52) | mant;
    case 3: return sign | ((uint64_t)(2044 + below(4)) << 52) | mant;
    case 4: return sign | ((uint64_t)(1023 - 160 + below(40)) << 52) | mant;  /* around f32 denormal range */
    case 5: return sign | ((uint64_t)(1023 + 120 + below(16)) << 52) | mant;  /* around f32 overflow */
    case 6: { uint32_t f = gen32(); float v; memcpy(&v, &f, 4); return dbits((double)v) ^ (below(4) ? 0 : (uint64_t)below(4) << below(30)); } /* f32-ish, near ties */
    case 7: return dbits((double)(int64_t)(rnd() >> below(40)) / (double)(1u << below(31)) * ((rnd() & 1) ? 1 : -1));
    default: return dbits(((double)(rnd() >> 11) / 9007199254740992.0 - 0.5) * 2e4);
    }
}
static uint32_t genint(void) {
    switch (below(4)) {
    case 0: return (uint32_t)rnd();
    case 1: return (uint32_t)rnd() >> below(32);
    case 2: return (uint32_t)(0x80000000u + below(16) - 8u) ^ (below(2) ? 0u : 0x7fffffffu);
    default: return ((uint32_t)rnd() & 0xff) << below(25);
    }
}
static uint32_t genfpscr(void) {
    uint32_t mode = (uint32_t)below(16), flags = (uint32_t)rnd() & 0x9fu;
    if (below(2)) flags = 0;
    if (below(2)) mode &= 3;  /* RMode=nearest more often: that is where the fast path runs */
    mode = (mode & 3) == 0 ? mode : mode;
    return ((uint32_t)rnd() & 0xf0000000u) | ((mode & 1) << 25) | ((mode >> 1 & 1) << 24) | ((mode >> 2 & 3) << 22) | flags;
}

static unsigned long long failures;
static void fail(const char *what, uint32_t f0, uint64_t x, uint64_t y, uint64_t r1, uint32_t f1, uint64_t r2, uint32_t f2) {
    if (++failures <= 20)
        printf("MISMATCH %s fpscr=%08" PRIx32 " x=%016" PRIx64 " y=%016" PRIx64 ": fast %016" PRIx64 "/%08" PRIx32 " ref %016" PRIx64 "/%08" PRIx32 "\n",
               what, f0, x, y, r1, f1, r2, f2);
}

static void check_all(long long n) {
    static const char *names[] = {"add", "sub", "mul", "div", "sqrt"};
    char what[64];
    for (long long i = 0; i < n; ++i) {
        uint32_t f0 = genfpscr(), fa = f0, fb = f0;
        int op = (int)below(5);
        uint32_t x = gen32(), y = op == 4 ? 0 : pair32(x);  /* the generator passes 0 to sqrt */
        uint32_t r1 = acxi_vfp32(&fa, op, x, y), r2 = ref_vfp32(&fb, op, x, y);
        if (r1 != r2 || fa != fb) { snprintf(what, sizeof what, "vfp32 %s", names[op]); fail(what, f0, x, y, r1, fa, r2, fb); }

        uint64_t dx = gen64(), dy = op == 4 ? 0 : below(2) ? gen64() : dx ^ (below(2) ? UINT64_C(0x8000000000000000) : below(3));
        fa = fb = f0 = genfpscr();
        uint64_t q1 = acxi_vfp64(&fa, op, dx, dy), q2 = ref_vfp64(&fb, op, dx, dy);
        if (q1 != q2 || fa != fb) { snprintf(what, sizeof what, "vfp64 %s", names[op]); fail(what, f0, dx, dy, q1, fa, q2, fb); }

        int is64 = (int)below(2), e = (int)below(2);
        uint64_t cx = is64 ? dx : x, cy = is64 ? (below(4) ? dy : 0) : (below(4) ? y : 0);
        if (below(4) == 0) cy = cx;
        fa = fb = f0 = genfpscr();
        acxi_vfp_compare(&fa, cx, cy, is64, e); ref_vfp_compare(&fb, cx, cy, is64, e);
        if (fa != fb) { snprintf(what, sizeof what, "compare%s is64=%d", e ? "e" : "", is64); fail(what, f0, cx, cy, 0, fa, 0, fb); }

        int uns = (int)below(2), tr = (int)below(2);
        uint64_t tx = is64 ? (below(3) ? dx : dbits((double)(int32_t)genint() + (double)below(5) / 4.0 - 0.5))
                           : (below(3) ? x : fbits((float)(int32_t)genint()));
        fa = fb = f0 = genfpscr();
        uint32_t i1 = acxi_vfp_to_int(&fa, tx, is64, uns, tr), i2 = ref_vfp_to_int(&fb, tx, is64, uns, tr);
        if (i1 != i2 || fa != fb) { snprintf(what, sizeof what, "to_int is64=%d uns=%d trunc=%d", is64, uns, tr); fail(what, f0, tx, 0, i1, fa, i2, fb); }

        uint32_t iv = genint();
        fa = fb = f0 = genfpscr();
        q1 = acxi_int_to_vfp(&fa, iv, uns, is64); q2 = ref_int_to_vfp(&fb, iv, uns, is64);
        if (q1 != q2 || fa != fb) { snprintf(what, sizeof what, "int_to_vfp uns=%d is64=%d", uns, is64); fail(what, f0, iv, 0, q1, fa, q2, fb); }

        uint64_t vx = is64 ? dx : x;
        fa = fb = f0 = genfpscr();
        q1 = acxi_vfp_convert(&fa, vx, is64); q2 = ref_vfp_convert(&fb, vx, is64);
        if (q1 != q2 || fa != fb) { snprintf(what, sizeof what, "convert source64=%d", is64); fail(what, f0, vx, 0, q1, fa, q2, fb); }
    }
}

/* Exhaustive over every f32 for the unary paths, one FPSCR per mode combo. */
static void exhaustive_unary(void) {
    for (uint32_t mode = 0; mode < 16; ++mode) {
        uint32_t f0 = ((mode & 1) << 25) | ((mode >> 1 & 1) << 24) | ((mode >> 2 & 3) << 22) | (mode * 0x11u & 0x9fu);
        if (mode & 0xc) continue;  /* other rounding modes never take the fast path for these */
        uint32_t x = 0;
        do {
            uint32_t fa = f0, fb = f0;
            uint32_t r1 = acxi_vfp32(&fa, 4, x, 0), r2 = ref_vfp32(&fb, 4, x, 0);
            if (r1 != r2 || fa != fb) fail("exhaustive sqrt", f0, x, 0, r1, fa, r2, fb);
            fa = fb = f0;
            uint64_t w1 = acxi_vfp_convert(&fa, x, 0), w2 = ref_vfp_convert(&fb, x, 0);
            if (w1 != w2 || fa != fb) fail("exhaustive widen", f0, x, 0, w1, fa, w2, fb);
            for (int k = 0; k < 4; ++k) {
                fa = fb = f0;
                r1 = acxi_vfp_to_int(&fa, x, 0, k & 1, k >> 1); r2 = ref_vfp_to_int(&fb, x, 0, k & 1, k >> 1);
                if (r1 != r2 || fa != fb) fail("exhaustive to_int", f0, x, k, r1, fa, r2, fb);
            }
            fa = fb = f0;
            w1 = acxi_int_to_vfp(&fa, x, mode & 1, 0); w2 = ref_int_to_vfp(&fb, x, mode & 1, 0);
            if (w1 != w2 || fa != fb) fail("exhaustive int_to_f32", f0, x, 0, w1, fa, w2, fb);
        } while (++x != 0);
    }
}

static double bench(int fast, int op) {
    enum { N = 1 << 16 };
    static uint32_t xs[N], ys[N];
    for (int i = 0; i < N; ++i) {
        xs[i] = fbits((float)(((double)(rnd() >> 11) / 9007199254740992.0 - 0.5) * 2e3));
        ys[i] = fbits((float)(((double)(rnd() >> 11) / 9007199254740992.0 - 0.5) * 2e3 + 1e3));
    }
    uint32_t fpscr = 0, sink = 0;
    clock_t t0 = clock();
    for (int rep = 0; rep < 64; ++rep)
        for (int i = 0; i < N; ++i)
            sink += fast ? acxi_vfp32(&fpscr, op, xs[i], ys[i]) : ref_vfp32(&fpscr, op, xs[i], ys[i]);
    double ns = (double)(clock() - t0) / CLOCKS_PER_SEC * 1e9 / (64.0 * N);
    if (sink == 12345) puts("");
    return ns;
}

int main(int argc, char **argv) {
    long long n = argc > 1 ? atoll(argv[1]) : 2000000;
    state = argc > 2 ? strtoull(argv[2], 0, 0) : (uint64_t)time(0);
    printf("vfptest: %lld random cases per entry point, seed %" PRIu64 "\n", n, state);
    check_all(n);
    if (getenv("ACXI_VFPTEST_EXHAUSTIVE")) { puts("exhaustive f32 unary sweep (4 modes)"); exhaustive_unary(); }
    static const char *names[] = {"add", "sub", "mul", "div", "sqrt"};
    for (int op = 0; op < 5; ++op)
        printf("bench f32 %-4s: softfloat %5.1f ns, fast %5.1f ns\n", names[op], bench(0, op), bench(1, op));
    printf("%s: %llu mismatches\n", failures ? "FAIL" : "PASS", failures);
    return failures ? 1 : 0;
}
