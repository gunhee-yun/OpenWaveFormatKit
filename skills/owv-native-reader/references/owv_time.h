/* SPDX-License-Identifier: Apache-2.0
 * Copyright 2026 Gun Hee Yun (see NOTICE)
 *
 * OWV exact time conversion for plugin authors (reader-spec.md 2.6). Header only, portable C99, no compiler
 * extensions (no __int128, no long double). It is a helper, not part of the ABI: a plugin may use it, copy it or
 * write its own, as long as the results are bit-identical to the 2.6 conversion (native/golden/ticks.json).
 *
 *   double owv_tick_to_double(int64_t tick, uint32_t ts_num, uint32_t ts_den, int32_t ts_exp);
 *
 * returns tick * ts_num / ts_den * 10^ts_exp, the exact rational rounded once to the nearest binary64 (ties to
 * even); tick 0 gives +0.0. Valid for ts_num, ts_den in 1..2^32-1 and ts_exp in -30..30 (the 2.6 ranges). Use it
 * for tick_seconds, for owv_read x of an integer-time signal and for x_min / x_max of a SPAN. Do not use
 * (double)tick * tick_seconds or (double)tick / 1e15: they round twice and are not conforming.
 * Cost: about 12 ns when the exact fast path applies (|tick * ts_num| < 2^53 and the divisor < 2^53), about 600 ns
 * otherwise; keep the converted x of a signal whose ticks are large instead of converting every call.
 */
#ifndef OWV_TIME_H
#define OWV_TIME_H

#include <stdint.h>
#include <string.h>

#define OWV_TIME_INLINE static inline /* C99 and C++ */

typedef struct owv_big { uint32_t w[8]; } owv_big; /* 256 bits, little endian limbs; P needs 195 bits, Q 132 */

OWV_TIME_INLINE void owv_big_set(owv_big *a, uint64_t v) {
    memset(a, 0, sizeof(*a));
    a->w[0] = (uint32_t)v;
    a->w[1] = (uint32_t)(v >> 32);
}
OWV_TIME_INLINE void owv_big_mul(owv_big *a, uint32_t m) {
    uint64_t carry = 0;
    for (int i = 0; i < 8; i++) {
        uint64_t p = (uint64_t)a->w[i] * m + carry;
        a->w[i] = (uint32_t)p;
        carry = p >> 32;
    }
}
OWV_TIME_INLINE int owv_big_bits(const owv_big *a) {
    for (int i = 7; i >= 0; i--)
        if (a->w[i]) {
            int b = 32;
            for (uint32_t v = a->w[i]; !(v & 0x80000000u); v <<= 1) b--;
            return i * 32 + b;
        }
    return 0;
}
OWV_TIME_INLINE void owv_big_shl(owv_big *a, int n) {
    int limbs = n / 32, bits = n % 32;
    for (int i = 7; i >= 0; i--) {
        uint32_t hi = i - limbs >= 0 ? a->w[i - limbs] : 0, lo = i - limbs - 1 >= 0 ? a->w[i - limbs - 1] : 0;
        a->w[i] = bits ? (hi << bits) | (lo >> (32 - bits)) : hi;
    }
}
OWV_TIME_INLINE void owv_big_shr1(owv_big *a) {
    for (int i = 0; i < 8; i++) a->w[i] = (a->w[i] >> 1) | (i < 7 ? a->w[i + 1] << 31 : 0);
}
OWV_TIME_INLINE int owv_big_cmp(const owv_big *a, const owv_big *b) {
    for (int i = 7; i >= 0; i--)
        if (a->w[i] != b->w[i]) return a->w[i] > b->w[i] ? 1 : -1;
    return 0;
}
OWV_TIME_INLINE void owv_big_sub(owv_big *a, const owv_big *b) {
    int64_t borrow = 0;
    for (int i = 0; i < 8; i++) {
        int64_t d = (int64_t)a->w[i] - (int64_t)b->w[i] - borrow;
        borrow = d < 0;
        a->w[i] = (uint32_t)(d + (borrow ? 4294967296LL : 0));
    }
}

OWV_TIME_INLINE double owv_tick_to_double(int64_t tick, uint32_t ts_num, uint32_t ts_den, int32_t ts_exp) {
    if (tick == 0) return 0.0; /* +0.0, never -0.0 */
    int negative = tick < 0;
    uint64_t mag = negative ? (uint64_t)0 - (uint64_t)tick : (uint64_t)tick;
    const uint64_t two53 = (uint64_t)1 << 53;
    double sign = negative ? -1.0 : 1.0;
    if (ts_exp <= 0) { /* fast path, exact: one IEEE division of two exactly representable integers */
        uint64_t q = ts_den;
        for (int32_t e = 0; e < -ts_exp && q < two53; e++) q *= 10;
        if (q < two53 && mag <= (two53 - 1) / ts_num) return sign * ((double)(mag * ts_num) / (double)q);
    }
    owv_big p, q;
    owv_big_set(&p, mag);
    owv_big_mul(&p, ts_num);
    for (int32_t e = 0; e < ts_exp; e++) owv_big_mul(&p, 10);
    owv_big_set(&q, ts_den);
    for (int32_t e = 0; e < -ts_exp; e++) owv_big_mul(&q, 10);
    int s = 63 - (owv_big_bits(&p) - owv_big_bits(&q)); /* floor(P * 2^s / Q) has 63 or 64 bits */
    if (s > 0) owv_big_shl(&p, s);
    else if (s < 0) owv_big_shl(&q, -s);
    uint64_t quotient = 0;
    owv_big shifted = q; /* Q * 2^i, i from 63 down: shifted right by one each step */
    owv_big_shl(&shifted, 63);
    for (int i = 63; i >= 0; i--) {
        if (owv_big_cmp(&p, &shifted) >= 0) {
            owv_big_sub(&p, &shifted);
            quotient |= (uint64_t)1 << i;
        }
        owv_big_shr1(&shifted);
    }
    int sticky = owv_big_bits(&p) != 0;
    int shift = (quotient >> 63 ? 64 : 63) - 53;
    uint64_t mantissa = quotient >> shift, rest = quotient & (((uint64_t)1 << shift) - 1), half = (uint64_t)1 << (shift - 1);
    if (rest > half || (rest == half && (sticky || (mantissa & 1)))) mantissa++;
    uint64_t bits = (uint64_t)(1023 + shift - s) << 52; /* 2^(shift-s) as a normal double (never subnormal or overflowing here, spec 2.6) */
    double scale;
    memcpy(&scale, &bits, 8);
    return sign * ((double)mantissa * scale);
}

#endif /* OWV_TIME_H */
