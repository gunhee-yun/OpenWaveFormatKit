/* SPDX-License-Identifier: Apache-2.0
 *
 * Minimal OWV native reader, one file, no dependencies. ABI 1.0 plus full names from ABI 1.1, analog signals, double time.
 *
 * This file is a WORKING reader for the toy format OWSY (its layout is in the comment below). It is
 * the template: to support another format, replace only the parts marked [FORMAT]:
 *   1. the layout comment and constants below
 *   2. parse_file()  - validate the file and fill file_t (signal names, units, counts, data offsets)
 *   3. decode_range() - turn the stored bytes of one signal range into x[] and y[]
 *   4. sniff_score()  - cheap magic check
 *   5. the display name in owv_get_info(), the axis name and unit in owv_axis_info(), and the block-gathering
 *      loop in owv_read() (it follows the layout formula above)
 * The template computes x as t0 + i * dt and reads each signal as one contiguous block. If your format stores its own x
 * values, or interleaves the signals, replace decode_range() and the block loop in owv_read(), and refuse (CORRUPT) any x
 * that is not finite or that decreases.
 * Stored time steps (most circuit simulators): open reads only what says where the times are (counts, block offsets and sizes, a block's first
 * time if a table holds it). owv_read() checks every time it decodes: finite, and not below the one before it, also the last one before the range
 * and across blocks. A bad one is CORRUPT with x[] and y[] untouched, so decode into a buffer of your own and copy at the end.
 * The plugin id and file extension are NOT edited here: build.py passes them as -DFORMAT_ID and -DFORMAT_EXT, so
 * owv_get_info() always agrees with the manifest. Everything else (handles, error codes, UTF-8 paths,
 * struct_size checks, copy-out reads) is the contract of reader-spec.md and should stay as it is.
 *
 * [FORMAT] OWSY layout, all little-endian:
 *   header 32 bytes: "OWSY", u16 version (1), u16 flags, u32 n_signals, u32 n_samples, f64 t0, f64 dt
 *   flags bit 0 set: a u32 chunk_len K >= 1 follows the header (data is stored in blocks, see below)
 *   table, per signal: u16 name_len, name bytes ("/" separates hierarchy), u8 unit_len, unit bytes,
 *                      u8 dtype (0 = f64, 1 = f32)
 *   data, flags bit 0 clear: per signal in table order, all n_samples values of its dtype.
 *         flags bit 0 set:   block-major: for each block of K samples (the last one may be shorter),
 *                            for each signal in table order, that block's values of the signal.
 *   x[i] = t0 + i * dt for all signals. The file size must equal header + table + data exactly.
 *   Both data layouts are one formula: block b holds cnt = min(K, n - b*K) samples, and signal s starts at
 *   data_start + b*K*rowbytes + cnt*prefix[s]. Unchunked is the same with K = n (one block).
 *
 * Known limits (shortcut: fine for a first reader; lift when a real file needs it):
 *   - owv_signal_info has room for 127 bytes, so it gives a longer name, or one ending in "~digits", as P~index
 *     (short_name()). The full name comes from owv_signal_name (spec 10.2): keep it, with OWV_CAP_LONGNAME.
 *   - at most 64 files open at once, paths up to 4095 UTF-16 units on Windows
 */
#define _POSIX_C_SOURCE 200809L
#define _FILE_OFFSET_BITS 64
#include "owv_plugin.h"

/* build.py passes the real values (-DFORMAT_ID="myfmt" -DFORMAT_EXT=".myf" -DFORMAT_VERSION="0.1.1"); these defaults serve a plain compile. */
#ifndef FORMAT_ID
#define FORMAT_ID "owsy"
#endif
#ifndef FORMAT_EXT
#define FORMAT_EXT ".owsy"
#endif
#ifndef FORMAT_VERSION
#define FORMAT_VERSION "0.1.0" /* build.py --version: raise it with every fix */
#endif

#include <math.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#ifdef _WIN32
#include <windows.h>
#endif

#define MAX_FILES 64
#define HEADER_BYTES 32u

typedef struct {
    char name[128];   /* short name (spec 2.4) */
    char *full;       /* full escaped name, any length */
    char unit[16];
    uint8_t dtype;    /* [FORMAT] 0 = f64, 1 = f32 */
    uint64_t prefix;  /* bytes per sample row stored before this signal (sum of the earlier signals' sizes) */
} sig_t;

typedef struct {
    FILE *f;
    uint64_t size, n_samples, chunk, data_start, rowbytes;
    uint32_t n_signals;
    double t0, dt;
    sig_t *sig;
} file_t;

static file_t *g_files[MAX_FILES];
static char g_err[256];

static int fail(int code, const char *fmt, ...) {
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(g_err, sizeof g_err, fmt, ap);
    va_end(ap);
    return code;
}

/* ---- little-endian decoding, independent of the host byte order ---- */
#if defined(__GNUC__)
#define MAY_BE_UNUSED __attribute__((unused)) /* a format need not use every one */
#else
#define MAY_BE_UNUSED
#endif
MAY_BE_UNUSED static uint16_t le16(const uint8_t *p) { return (uint16_t)(p[0] | p[1] << 8); }
MAY_BE_UNUSED static uint32_t le32(const uint8_t *p) { return (uint32_t)p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24; }
MAY_BE_UNUSED static uint64_t le64(const uint8_t *p) { return (uint64_t)le32(p) | (uint64_t)le32(p + 4) << 32; }
MAY_BE_UNUSED static double lef64(const uint8_t *p) { uint64_t u = le64(p); double d; memcpy(&d, &u, 8); return d; }
MAY_BE_UNUSED static float lef32(const uint8_t *p) { uint32_t u = le32(p); float d; memcpy(&d, &u, 4); return d; }

static FILE *open_utf8(const char *path) {
#ifdef _WIN32
    wchar_t w[4096]; /* spec 4.3: fopen with a UTF-8 path fails on non-ASCII names */
    if (!MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, path, -1, w, 4096)) return NULL;
    return _wfopen(w, L"rb");
#else
    return fopen(path, "rb");
#endif
}

static int seek64(FILE *f, uint64_t off) {
#ifdef _WIN32
    return _fseeki64(f, (__int64)off, SEEK_SET);
#else
    return fseeko(f, (off_t)off, SEEK_SET);
#endif
}

static int file_size(FILE *f, uint64_t *size) {
#ifdef _WIN32
    if (_fseeki64(f, 0, SEEK_END)) return -1;
    __int64 n = _ftelli64(f);
#else
    if (fseeko(f, 0, SEEK_END)) return -1;
    off_t n = ftello(f);
#endif
    if (n < 0) return -1;
    *size = (uint64_t)n;
    return 0;
}

/* Read exactly n bytes at off. A short read means the file is shorter than its own header says. */
static int read_at(file_t *ft, uint64_t off, void *buf, size_t n) {
    if (off + n > ft->size) return fail(OWV_E_CORRUPT, "file ends early (need %llu bytes at offset %llu, size %llu)",
                                        (unsigned long long)n, (unsigned long long)off, (unsigned long long)ft->size);
    if (seek64(ft->f, off) || fread(buf, 1, n, ft->f) != n) return fail(OWV_E_IO, "read failed");
    return OWV_OK;
}

/* Copy UTF-8 into a fixed field, cut on a code point boundary (spec 4.3). */
static void copy_utf8(char *dst, size_t cap, const char *src, size_t len) {
    if (len > cap - 1) {
        len = cap - 1;
        while (len > 0 && ((unsigned char)src[len] & 0xC0) == 0x80) len--;
    }
    memcpy(dst, src, len);
    dst[len] = 0;
}

/* Strict UTF-8 check (no overlongs, surrogates or values above U+10FFFF): spec 4.3 says all strings are UTF-8.
 * A NUL byte is refused too: names and units are C strings from here on, so it would silently cut them short. */
static int valid_utf8(const unsigned char *p, size_t n) {
    for (size_t i = 0; i < n;) {
        unsigned c = p[i];
        if (c == 0) return 0;
        size_t k = c < 0x80 ? 0 : (c >= 0xC2 && c <= 0xDF) ? 1 : (c >= 0xE0 && c <= 0xEF) ? 2 : (c >= 0xF0 && c <= 0xF4) ? 3 : 99;
        if (k == 99 || i + k >= n) return 0;
        for (size_t j = 1; j <= k; j++) if ((p[i + j] & 0xC0) != 0x80) return 0;
        if ((c == 0xE0 && p[i + 1] < 0xA0) || (c == 0xED && p[i + 1] > 0x9F) || (c == 0xF0 && p[i + 1] < 0x90) || (c == 0xF4 && p[i + 1] > 0x8F)) return 0;
        i += k + 1;
    }
    return 1;
}

static int ends_in_tilde_digits(const char *s) {
    size_t n = strlen(s), i = n;
    while (i > 0 && s[i - 1] >= '0' && s[i - 1] <= '9') i--;
    return i < n && i > 0 && s[i - 1] == '~';
}

/* Spec 2.4: the short name is the full escaped name when that fits 127 bytes and does not end in "~digits", else P~index,
 * P the longest prefix that fits, cut on a code point boundary and never inside an escape. */
static void short_name(const char *full, uint32_t index, char out[128]) {
    size_t n = strlen(full);
    if (n <= 127 && !ends_in_tilde_digits(full)) { memcpy(out, full, n + 1); return; }
    char tail[16];
    size_t t = (size_t)snprintf(tail, sizeof tail, "~%u", (unsigned)index), cut = n < 127 - t ? n : 127 - t, slashes = 0;
    while (cut > 0 && ((unsigned char)full[cut] & 0xC0) == 0x80) cut--;
    while (slashes < cut && full[cut - 1 - slashes] == '\\') slashes++;
    if (slashes & 1) cut--;
    memcpy(out, full, cut);
    memcpy(out + cut, tail, t + 1);
}

static void free_file(file_t *ft) {
    if (!ft) return;
    if (ft->f) fclose(ft->f);
    for (uint32_t i = 0; ft->sig && i < ft->n_signals; i++) free(ft->sig[i].full);
    free(ft->sig);
    free(ft);
}

static file_t *lookup(uint64_t h) {
    return (h >= 1 && h <= MAX_FILES) ? g_files[h - 1] : NULL;
}

/* [FORMAT] Validate everything that can be validated from the header and table; fill ft. */
static int parse_file(file_t *ft) {
    uint8_t hdr[HEADER_BYTES];
    if (ft->size < 4) return fail(OWV_E_NOT_OURS, "file is too short to be this format");
    if (seek64(ft->f, 0) || fread(hdr, 1, 4, ft->f) != 4) return fail(OWV_E_IO, "read failed");
    if (memcmp(hdr, "OWSY", 4) != 0) return fail(OWV_E_NOT_OURS, "missing OWSY signature");
    int rc = read_at(ft, 0, hdr, HEADER_BYTES);
    if (rc) return rc;
    if (le16(hdr + 4) != 1) return fail(OWV_E_UNSUPPORTED, "format version %u is not supported", le16(hdr + 4));
    ft->n_signals = le32(hdr + 8);
    ft->n_samples = le32(hdr + 12);
    uint32_t flags = le16(hdr + 6);
    if (flags & ~1u) return fail(OWV_E_UNSUPPORTED, "unknown flags 0x%x", flags);
    ft->t0 = lef64(hdr + 16);
    ft->dt = lef64(hdr + 24);
    if (!isfinite(ft->t0) || !isfinite(ft->dt) || ft->dt < 0) return fail(OWV_E_CORRUPT, "bad time axis");
    if (ft->n_samples && !isfinite(ft->t0 + (double)(ft->n_samples - 1) * ft->dt)) return fail(OWV_E_CORRUPT, "time axis overflows (last x is not finite)");
    /* every table entry is at least 5 bytes: reject absurd counts before allocating */
    if ((uint64_t)ft->n_signals > (ft->size - HEADER_BYTES) / 5) return fail(OWV_E_CORRUPT, "signal count %u does not fit the file", ft->n_signals);
    ft->sig = (sig_t *)calloc(ft->n_signals ? ft->n_signals : 1, sizeof(sig_t));
    if (!ft->sig) return fail(OWV_E_LIMIT, "out of memory");

    uint64_t pos = HEADER_BYTES;
    ft->chunk = ft->n_samples; /* unchunked = one block */
    if (flags & 1) {
        uint8_t kb[4];
        if ((rc = read_at(ft, pos, kb, 4))) return rc;
        pos += 4;
        ft->chunk = le32(kb);
        if (ft->chunk == 0) return fail(OWV_E_CORRUPT, "chunk length is 0");
    }
    for (uint32_t i = 0; i < ft->n_signals; i++) {
        uint8_t b[2];
        if ((rc = read_at(ft, pos, b, 2))) return rc;
        uint32_t nlen = le16(b);
        if (nlen == 0) return fail(OWV_E_CORRUPT, "signal %u has an empty name", i);
        char *raw = (char *)malloc(nlen), *esc = (char *)malloc(2u * nlen + 1);
        ft->sig[i].full = esc; /* freed with the file, also on a refusal */
        if (!raw || !esc) { free(raw); return fail(OWV_E_LIMIT, "out of memory"); }
        esc[0] = 0;
        if ((rc = read_at(ft, pos + 2, raw, nlen))) { free(raw); return rc; }
        pos += 2 + nlen;
        uint8_t ulen = 0, dtype = 0;
        char unit[256];
        if (!(rc = read_at(ft, pos, &ulen, 1)) && !(rc = read_at(ft, pos + 1, unit, ulen))) rc = read_at(ft, pos + 1 + ulen, &dtype, 1);
        if (rc) { free(raw); return rc; }
        pos += 2u + ulen;
        ft->sig[i].dtype = dtype;
        if (dtype > 1) { free(raw); return fail(OWV_E_UNSUPPORTED, "signal %u has unknown data type %u", i, dtype); }
        if (!valid_utf8((const unsigned char *)raw, nlen) || !valid_utf8((const unsigned char *)unit, ulen)) {
            free(raw);
            return fail(OWV_E_CORRUPT, "signal %u: name or unit is not valid UTF-8 text (or holds a NUL byte)", i);
        }
        /* hierarchy: stored "/" -> ".", and inside a component "\" -> "\\" and "." -> "\." (spec 2.4) */
        size_t o = 0;
        for (uint32_t k = 0; k < nlen; k++) {
            if (raw[k] == '/') esc[o++] = '.';
            else {
                if (raw[k] == '.' || raw[k] == '\\') esc[o++] = '\\';
                esc[o++] = raw[k];
            }
        }
        esc[o] = 0;
        free(raw);
        short_name(esc, i, ft->sig[i].name);
        copy_utf8(ft->sig[i].unit, sizeof ft->sig[i].unit, unit, ulen);
        for (uint32_t j = 0; j < i; j++) /* shortcut: O(n^2), fine below ~10^4 signals; use a sorted index above that */
            if (strcmp(ft->sig[j].full, esc) == 0) return fail(OWV_E_CORRUPT, "duplicate signal name '%.120s'", esc);
    }

    ft->data_start = pos;
    for (uint32_t i = 0; i < ft->n_signals; i++) {
        ft->sig[i].prefix = ft->rowbytes;
        ft->rowbytes += ft->sig[i].dtype == 0 ? 8u : 4u; /* <= 8 * n_signals, cannot overflow */
    }
    if (ft->n_samples && ft->rowbytes > (ft->size - pos) / ft->n_samples) return fail(OWV_E_CORRUPT, "sample data is cut off (file is truncated)");
    pos += ft->n_samples * ft->rowbytes;
    if (pos != ft->size) return fail(OWV_E_CORRUPT, "%llu unexpected bytes after the last signal", (unsigned long long)(ft->size - pos));
    return OWV_OK;
}

/* [FORMAT] Decode m samples of one signal, starting at sample `start`, from the raw bytes `raw`. */
static void decode_range(const file_t *ft, const sig_t *s, uint64_t start, uint64_t m, const uint8_t *raw, double *x, double *y) {
    for (uint64_t i = 0; i < m; i++) {
        x[i] = ft->t0 + (double)(start + i) * ft->dt;
        y[i] = s->dtype == 0 ? lef64(raw + 8 * i) : (double)lef32(raw + 4 * i);
    }
}

/* [FORMAT] 0 = not ours, 100 = sure. Read at most 64 KiB, never fail (spec 6). */
static int sniff_score(FILE *f) {
    uint8_t h[6];
    if (fread(h, 1, 6, f) != 6 || memcmp(h, "OWSY", 4) != 0) return 0;
    return le16(h + 4) == 1 ? 100 : 40;
}

/* ================= ABI ================= */

OWV_API int owv_get_info(owv_info *out) {
    if (!out || out->struct_size < sizeof(owv_info)) return fail(OWV_E_ARG, "bad owv_info argument");
    out->abi_version = OWV_ABI_VERSION;
    out->capabilities = OWV_CAP_READER | OWV_CAP_LONGNAME;
    snprintf(out->id, sizeof out->id, "%s", FORMAT_ID);
    snprintf(out->name, sizeof out->name, "OWSY example reader"); /* [FORMAT] display name */
    snprintf(out->version, sizeof out->version, "%s", FORMAT_VERSION);
    snprintf(out->license, sizeof out->license, "not stated"); /* [FORMAT] the license of YOUR reader */
    snprintf(out->extensions, sizeof out->extensions, "%s", FORMAT_EXT);
    return OWV_OK;
}

OWV_API int owv_last_error(char *buf, uint32_t capacity) {
    if (!buf || capacity == 0) return OWV_E_ARG;
    copy_utf8(buf, capacity, g_err, strlen(g_err));
    return OWV_OK;
}

OWV_API int owv_sniff(const char *path) {
    if (!path) return 0;
    FILE *f = open_utf8(path);
    if (!f) return 0;
    int s = sniff_score(f);
    fclose(f);
    return s;
}

OWV_API int owv_open(const char *path, uint64_t *handle) {
    if (!path || !handle) return fail(OWV_E_ARG, "NULL argument");
    int slot = 0;
    while (slot < MAX_FILES && g_files[slot]) slot++;
    if (slot == MAX_FILES) return fail(OWV_E_LIMIT, "too many open files");
    file_t *ft = (file_t *)calloc(1, sizeof *ft);
    if (!ft) return fail(OWV_E_LIMIT, "out of memory");
    ft->f = open_utf8(path);
    if (!ft->f) { free_file(ft); return fail(OWV_E_IO, "cannot open the file"); }
    int rc = file_size(ft->f, &ft->size);
    if (rc) { free_file(ft); return fail(OWV_E_IO, "cannot get the file size"); }
    rc = parse_file(ft);
    if (rc) { free_file(ft); return rc; }
    g_files[slot] = ft;
    *handle = (uint64_t)slot + 1; /* 0 is never a valid handle */
    return OWV_OK;
}

OWV_API int owv_axis_info(uint64_t handle, owv_axis *out) {
    if (!lookup(handle) || !out || out->struct_size < sizeof(owv_axis)) return fail(OWV_E_ARG, "bad handle or argument");
    snprintf(out->name, sizeof out->name, "time"); /* [FORMAT] axis name and unit */
    snprintf(out->unit, sizeof out->unit, "s");
    return OWV_OK;
}

OWV_API int owv_signal_count(uint64_t handle, uint32_t *count) {
    file_t *ft = lookup(handle);
    if (!ft || !count) return fail(OWV_E_ARG, "bad handle or argument");
    *count = ft->n_signals;
    return OWV_OK;
}

OWV_API int owv_signal_info(uint64_t handle, uint32_t index, owv_signal *out) {
    file_t *ft = lookup(handle);
    if (!ft || !out || out->struct_size < sizeof(owv_signal) || index >= ft->n_signals) return fail(OWV_E_ARG, "bad handle, index or argument");
    memcpy(out->name, ft->sig[index].name, sizeof out->name);
    memcpy(out->unit, ft->sig[index].unit, sizeof out->unit);
    out->samples = ft->n_samples;
    /* [FORMAT] A count the header does not store: count here on first use, by walking the data, and keep it. During
     * that walk note checkpoints (sample index -> file offset, e.g. one per block) so owv_read() does not walk from
     * the start again. A host asks every signal when it lists them: if one walk can count all signals, do one walk. */
    return OWV_OK;
}

/* The full name, any length (spec 10.2, the string pattern of 4.3): *needed is its byte length plus 1; a buffer smaller
 * than that (a size query passes NULL, 0) is E_BUFFER and stays unchanged. */
OWV_API int owv_signal_name(uint64_t handle, uint32_t index, char *buf, uint32_t capacity, uint32_t *needed) {
    file_t *ft = lookup(handle);
    if (!ft || !needed || index >= ft->n_signals) return fail(OWV_E_ARG, "bad handle, index or argument");
    size_t n = strlen(ft->sig[index].full) + 1; /* a stored name is at most 65535 bytes, twice that escaped */
    *needed = (uint32_t)n;
    if (capacity < n) return fail(OWV_E_BUFFER, "the name needs %u bytes", (unsigned)n);
    if (!buf) return fail(OWV_E_ARG, "NULL buffer");
    memcpy(buf, ft->sig[index].full, n);
    return OWV_OK;
}

OWV_API int owv_read(uint64_t handle, uint32_t index, uint64_t start, uint64_t count, double *x, double *y, uint64_t *returned) {
    file_t *ft = lookup(handle);
    if (!ft || !x || !y || !returned || index >= ft->n_signals) return fail(OWV_E_ARG, "bad handle, index or argument");
    const sig_t *s = &ft->sig[index];
    uint64_t m = start >= ft->n_samples ? 0 : (count < ft->n_samples - start ? count : ft->n_samples - start);
    if (m) {
        size_t el = s->dtype == 0 ? 8 : 4;
        uint8_t *raw = (uint8_t *)malloc((size_t)m * el); /* bounded by the caller's count; outputs stay untouched on error */
        if (!raw) return fail(OWV_E_LIMIT, "out of memory");
        /* [FORMAT] gather the range block by block: a range may cross block boundaries */
        for (uint64_t done = 0; done < m;) {
            uint64_t at = start + done, b = at / ft->chunk, j = at % ft->chunk;
            uint64_t cnt = ft->n_samples - b * ft->chunk < ft->chunk ? ft->n_samples - b * ft->chunk : ft->chunk;
            uint64_t take = cnt - j < m - done ? cnt - j : m - done;
            int rc = read_at(ft, ft->data_start + b * ft->chunk * ft->rowbytes + cnt * s->prefix + j * el, raw + done * el, (size_t)(take * el));
            if (rc) { free(raw); return rc; }
            done += take;
        }
        decode_range(ft, s, start, m, raw, x, y);
        free(raw);
    }
    *returned = m;
    return OWV_OK;
}

OWV_API int owv_close(uint64_t handle) {
    file_t *ft = lookup(handle);
    if (!ft) return fail(OWV_E_ARG, "unknown or already closed handle");
    g_files[handle - 1] = NULL;
    free_file(ft);
    return OWV_OK;
}
