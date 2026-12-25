/* SPDX-License-Identifier: Apache-2.0
 * Copyright 2026 Gun Hee Yun (see NOTICE)
 *
 * OpenWaveViewer native plugin ABI, version 1 (document revision 1.1, frozen: reader-spec.md revision 4).
 * The normative contract is docs/reader-spec.md; this header and that file must agree.
 *
 * A plugin is one shared library (.dll on Windows, .so on Linux) plus a manifest next to it
 * (<name>.owvplugin.json, see docs/native-plugin-abi.md). The viewer never loads the library into its own
 * process: a helper process loads it and talks to the viewer over a pipe, so a crash, a hang or a memory
 * fault in a plugin cannot take the viewer down.
 *
 * Rules that make the ABI small and stable:
 *   - Plain C, no C++ types across the boundary, no callbacks, no global state visible to the host.
 *   - Strings are UTF-8, NUL terminated.
 *   - Copy-out only: the host allocates every buffer and passes its capacity; the plugin writes into it and
 *     never keeps a pointer it was given after the call returns. The plugin never returns a pointer to its
 *     own memory and never expects the host to free anything.
 *   - Handles are opaque 64 bit integers (0 is never a valid handle).
 *   - Every struct starts with `struct_size` (set by the caller); a plugin writes only the fields that fit in
 *     it. The four 1.0 structs are frozen; new data comes in new structs through new functions.
 *   - All functions return an OWV_* code; on failure owv_last_error() gives a short message.
 *   - Calls never overlap (the helper process is single threaded) and keep no hidden cursor between calls.
 *   - The prefixes owv_ and OWV_ are reserved for this ABI. Export no other owv_* symbol, and declared ones
 *     only with these signatures: a later host looks optional functions up by name.
 */
#ifndef OWV_PLUGIN_H
#define OWV_PLUGIN_H

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#if defined(_WIN32)
#define OWV_API __declspec(dllexport)
#else
#define OWV_API __attribute__((visibility("default")))
#endif

#define OWV_ABI_VERSION 1

/* result codes */
#define OWV_OK 0
#define OWV_E_NOT_OURS 1    /* the file is not in this plugin's format */
#define OWV_E_CORRUPT 2     /* the file is damaged */
#define OWV_E_IO 3          /* read or write failed */
#define OWV_E_UNSUPPORTED 4 /* valid, but uses something this plugin does not do */
#define OWV_E_LIMIT 5       /* too large for this plugin */
#define OWV_E_BUFFER 6      /* a buffer was too small; the needed size is in *needed if the call has one */
#define OWV_E_ARG 7         /* bad argument (index out of range, bad handle) */
#define OWV_E_INTERNAL 8

/* capabilities */
#define OWV_CAP_READER 1u
#define OWV_CAP_WRITER 2u
#define OWV_CAP_DIGITAL 4u /* the plugin also provides digital signals (the *_ex / *_events / *_digital functions) */
/* ABI 1.1 (reader-spec.md section 10): a feature is present only when its bit is set AND its functions
 * are exported. Never listed in the manifest. Plugin and host-caps bits share these values.
 * 0x8000 .. 0x40000000 are unassigned and must not be set. */
#define OWV_CAP_HOSTCAPS 0x8u        /* owv_set_host_caps */
#define OWV_CAP_LONGNAME 0x10u       /* owv_signal_name */
#define OWV_CAP_ENVELOPE 0x20u       /* owv_read_envelope */
#define OWV_CAP_SCOPE 0x40u          /* owv_scope_info/_name/_children/_signals, owv_signal_scope */
#define OWV_CAP_COMPLEX 0x80u        /* reserved: owv_read_complex; gated by host caps */
#define OWV_CAP_DATASETS 0x100u      /* reserved: owv_dataset_count/_info/_param, owv_open_dataset */
#define OWV_CAP_META 0x200u          /* owv_signal_info_meta */
#define OWV_CAP_TICKS 0x400u         /* owv_read_ticks; requires OWV_CAP_META */
#define OWV_CAP_FIND 0x800u          /* owv_find_index_x, owv_find_index_tick */
#define OWV_CAP_LIST 0x1000u         /* owv_signal_list, owv_signal_names */
#define OWV_CAP_SEARCH 0x2000u       /* owv_find_signals */
#define OWV_CAP_DIAG 0x4000u         /* owv_diag_count, owv_diag_info, owv_diag_text */
#define OWV_CAP_MORE 0x80000000u     /* reserved: a second capability word, when these run out */

/* signal kinds */
#define OWV_KIND_ANALOG 0 /* x, y doubles */
#define OWV_KIND_LOGIC 1  /* one bit: 0 1 x z */
#define OWV_KIND_BUS 2    /* width > 1 bits, most significant first */
/* OWV_KIND_COMPLEX 3 is reserved (OWV_CAP_COMPLEX); not defined until its contract is. */

/* ABI 1.1 values */
#define OWV_INTERP_LINEAR 0u  /* owv_signal_meta.interp */
#define OWV_INTERP_STEP 1u    /* holds y[i] until x[i+1] */
#define OWV_TIME_DOUBLE 0u    /* owv_signal_meta.time_kind: x is binary64 (analog only) */
#define OWV_TIME_TICKS 1u     /* int64 ticks times ts_num / ts_den * 10^ts_exp (all digital signals) */
#define OWV_META_SPAN 1u      /* owv_signal_meta.flags: tick_min/tick_max/x_min/x_max are valid */
#define OWV_SIDE_LEFT 0u      /* find: first index with time >= key */
#define OWV_SIDE_RIGHT 1u     /* find: first index with time > key */
#define OWV_MATCH_GLOB 0u     /* find_signals mode (low byte): * ? and \c */
#define OWV_MATCH_SUBSTRING 1u
#define OWV_MATCH_ICASE 0x100u /* ASCII letters only */
#define OWV_MATCH_DIRECT 0x200u /* only signals directly in the scope (needs OWV_CAP_SCOPE) */
#define OWV_SCOPE_ROOT 0u     /* scope id of the root; other ids are opaque and non-zero */
#define OWV_DIAG_OMITTED 1u   /* owv_diag.effect */
#define OWV_DIAG_LOSSY 2u
#define OWV_DIAG_NOTE 3u
#define OWV_DIAG_SUBJECT 0u   /* owv_diag_text field: full name of the object, "" for an aggregate */
#define OWV_DIAG_MESSAGE 1u

typedef struct owv_info {
    uint32_t struct_size;   /* set by the host to sizeof(owv_info) */
    uint32_t abi_version;   /* set by the plugin: OWV_ABI_VERSION it was built against */
    uint32_t capabilities;  /* OWV_CAP_* bits */
    uint32_t reserved;
    char id[64];            /* short lower-case id, same as the manifest "id" */
    char name[64];
    char version[32];
    char license[64];
    char extensions[128];   /* ";"-separated, lower case, with dot: ".owvtest;.owvt" */
} owv_info;

typedef struct owv_signal {
    uint32_t struct_size;
    uint32_t reserved;
    char name[128];         /* full signal name, "." separates hierarchy */
    char unit[16];          /* "V", "A", ... or "" */
    uint64_t samples;       /* number of samples */
} owv_signal;

/* Kind and width of a signal (OWV_CAP_DIGITAL). A plugin without it has analog signals only. */
typedef struct owv_signal_ex {
    uint32_t struct_size;
    uint32_t kind;          /* OWV_KIND_* */
    uint32_t width;         /* bits; 1 for analog and OWV_KIND_LOGIC */
    uint32_t reserved;
    double tick_seconds;    /* digital: seconds per tick of the times returned by owv_read_events; 0 for analog */
} owv_signal_ex;

typedef struct owv_axis {
    uint32_t struct_size;
    uint32_t reserved;
    char name[32];          /* "time", "frequency", ... */
    char unit[16];          /* "s", "Hz", ... */
} owv_axis;

/* ABI 1.1 (OWV_CAP_META): per-signal data the frozen 1.0 structs cannot carry. */
typedef struct owv_signal_meta {
    uint32_t struct_size;
    uint32_t interp;        /* OWV_INTERP_*; 0 for digital */
    uint32_t time_kind;     /* OWV_TIME_* */
    /* timescale per tick = ts_num / ts_den * 10^ts_exp axis units (seconds for digital), exact (spec 2.6):
     * ts_exp -30..30, ts_num and ts_den 1..2^32-1 with gcd 1; all three 0 for OWV_TIME_DOUBLE */
    int32_t ts_exp;
    uint32_t ts_num;
    uint32_t ts_den;
    uint32_t flags;         /* OWV_META_SPAN */
    uint32_t reserved;
    int64_t tick_min;       /* first and last tick (OWV_TIME_TICKS and OWV_META_SPAN) */
    int64_t tick_max;
    double x_min;           /* first and last x as binary64 (OWV_META_SPAN) */
    double x_max;
} owv_signal_meta;

/* ABI 1.1 (OWV_CAP_DIAG): one entry of what the plugin left out or changed at open. */
typedef struct owv_diag {
    uint32_t struct_size;
    uint32_t effect;        /* OWV_DIAG_OMITTED / _LOSSY / _NOTE */
    uint32_t code;          /* the OWV_E_* code that describes it */
    uint32_t reserved;
    uint64_t count;         /* objects this entry covers, >= 1 */
} owv_diag;

/* ABI 1.1 (OWV_CAP_SCOPE): one node of the scope tree. */
typedef struct owv_scope {
    uint32_t struct_size;
    uint32_t reserved;
    uint64_t parent;        /* OWV_SCOPE_ROOT for children of the root and for the root itself */
    uint32_t child_count;   /* direct child scopes */
    uint32_t signal_count;  /* signals directly in this scope */
} owv_scope;

/* The layout is part of the ABI. A compiler that disagrees fails the build here instead of corrupting memory
 * later (checked against the ctypes view in openwaveviewer/native/abi.py by tests/test_native_abi_stability.py). */
#if defined(__cplusplus) && __cplusplus >= 201103L
#define OWV_STATIC_ASSERT(cond, msg) static_assert(cond, msg)
#elif !defined(__cplusplus) && defined(__STDC_VERSION__) && __STDC_VERSION__ >= 201112L
#define OWV_STATIC_ASSERT(cond, msg) _Static_assert(cond, msg)
#else
#define OWV_CAT2(a, b) a##b
#define OWV_CAT(a, b) OWV_CAT2(a, b)
#define OWV_STATIC_ASSERT(cond, msg) typedef char OWV_CAT(owv_assert_, __LINE__)[(cond) ? 1 : -1]
#endif
OWV_STATIC_ASSERT(sizeof(owv_info) == 368, "owv_info size");
OWV_STATIC_ASSERT(sizeof(owv_signal) == 160, "owv_signal size");
OWV_STATIC_ASSERT(sizeof(owv_axis) == 56, "owv_axis size");
OWV_STATIC_ASSERT(sizeof(owv_signal_ex) == 24, "owv_signal_ex size");
OWV_STATIC_ASSERT(sizeof(owv_signal_meta) == 64, "owv_signal_meta size");
OWV_STATIC_ASSERT(sizeof(owv_diag) == 24, "owv_diag size");
OWV_STATIC_ASSERT(sizeof(owv_scope) == 24, "owv_scope size");

/* ---- always ---- */
OWV_API int owv_get_info(owv_info *out);
OWV_API int owv_last_error(char *buf, uint32_t capacity);  /* message of the last failure; always NUL terminated */

/* ---- reader (OWV_CAP_READER) ---- */
/* 0 = not ours; larger wins among plugins. Optional: a plugin without it is chosen by extension. Read at
 * most the first 64 KiB, keep no handle. */
OWV_API int owv_sniff(const char *path_utf8);
OWV_API int owv_open(const char *path_utf8, uint64_t *handle);
OWV_API int owv_axis_info(uint64_t handle, owv_axis *out);
OWV_API int owv_signal_count(uint64_t handle, uint32_t *count);
OWV_API int owv_signal_info(uint64_t handle, uint32_t index, owv_signal *out);
/* Original samples [start, start+count) of one signal into x[] and y[] (capacity `count` each); *returned is
 * the number written (less than count at the end of the signal). No interpolation. */
OWV_API int owv_read(uint64_t handle, uint32_t index, uint64_t start, uint64_t count,
                     double *x, double *y, uint64_t *returned);
OWV_API int owv_close(uint64_t handle);

/* ---- digital reader (OWV_CAP_DIGITAL; optional) ---- */
OWV_API int owv_signal_info_ex(uint64_t handle, uint32_t index, owv_signal_ex *out);
/* Value changes [start, start+count) of a digital signal (owv_signal.samples counts them): the integer time of
 * each change in ticks (non-decreasing) and the new value as `width` characters per change, most significant
 * bit first, each one of '0' '1' 'x' 'z' (states[] has capacity count*width). */
OWV_API int owv_read_events(uint64_t handle, uint32_t index, uint64_t start, uint64_t count,
                            int64_t *ticks, char *states, uint64_t *returned);

/* ---- writer (OWV_CAP_WRITER) ---- */
/* The host passes a temporary path; it moves the file to its final name only after owv_writer_close(commit=1)
 * succeeded. options_json is a UTF-8 JSON object (possibly "{}"). */
OWV_API int owv_writer_open(const char *path_utf8, const char *options_json, uint64_t *handle);
OWV_API int owv_writer_add_signal(uint64_t handle, const char *name, const char *unit, const char *x_unit,
                                  uint32_t *index);
OWV_API int owv_writer_append(uint64_t handle, uint32_t index, const double *x, const double *y, uint64_t count);
OWV_API int owv_writer_close(uint64_t handle, int commit);  /* commit 0 = abandon the file */
/* digital writer (OWV_CAP_DIGITAL; optional): same rules as owv_read_events */
OWV_API int owv_writer_add_digital(uint64_t handle, const char *name, uint32_t width, double tick_seconds,
                                   uint32_t *index);
OWV_API int owv_writer_append_events(uint64_t handle, uint32_t index, const int64_t *ticks, const char *states,
                                     uint64_t count);

/* ---- ABI 1.1 (optional; an ABI 1.0 host never calls these) ---- */
/* Host features, same bit values as OWV_CAP_*. Called at most once, after owv_get_info, before anything else.
 * Never called = 0 = an ABI 1.0 host: then behave exactly as ABI 1.0. */
OWV_API int owv_set_host_caps(uint32_t host_caps);
/* Full UTF-8 name of any length. *needed = bytes + 1 on OWV_OK and OWV_E_BUFFER; buf untouched on OWV_E_BUFFER
 * (buf NULL with capacity 0 is a size query). Hierarchy components joined by '.', with '\' -> "\\" and '.' -> "\."
 * inside a component. owv_signal.name is the short name of spec 2.4: this name, or a cut prefix + "~<index>"
 * when it is longer than 127 bytes or itself ends in "~<digits>" (collision free by construction). */
OWV_API int owv_signal_name(uint64_t handle, uint32_t index, char *buf, uint32_t capacity, uint32_t *needed);
/* Min/max of an analog signal over `buckets` (1..16384) equal x slices of [x_min, x_max], for drawing only:
 * 4 doubles x_at_min, y_min, x_at_max, y_max per non-empty slice in x order (out capacity 4*buckets);
 * *returned = slices written. Exact rules: reader-spec.md 10.3. */
OWV_API int owv_read_envelope(uint64_t handle, uint32_t index, double x_min, double x_max, uint32_t buckets,
                              double *out, uint32_t *returned);
/* OWV_CAP_META: interpolation, exact timescale and span of any signal, without reading samples (10.4). */
OWV_API int owv_signal_info_meta(uint64_t handle, uint32_t index, owv_signal_meta *out);
/* OWV_CAP_TICKS: owv_read with exact int64 time, for analog signals with OWV_TIME_TICKS (10.5). */
OWV_API int owv_read_ticks(uint64_t handle, uint32_t index, uint64_t start, uint64_t count,
                           int64_t *ticks, double *y, uint64_t *returned);
/* OWV_CAP_FIND (10.6): first index with time >= key (OWV_SIDE_LEFT) or > key (OWV_SIDE_RIGHT); `samples` if
 * none. _tick compares int64 ticks exactly in the signal's own timescale; _x compares owv_read's binary64 x. */
OWV_API int owv_find_index_x(uint64_t handle, uint32_t index, double x, uint32_t side, uint64_t *found);
OWV_API int owv_find_index_tick(uint64_t handle, uint32_t index, int64_t tick, uint32_t side, uint64_t *found);
/* OWV_CAP_LIST (10.7), stateless pages from `first`; *returned >= 1 while first < signal count. */
OWV_API int owv_signal_list(uint64_t handle, uint32_t first, uint32_t count, owv_signal *out, uint32_t *returned);
OWV_API int owv_signal_names(uint64_t handle, uint32_t first, uint32_t count, char *buf, uint64_t capacity,
                             uint32_t *returned, uint64_t *needed);
/* OWV_CAP_SEARCH (10.8): matching indices from `start`, ascending; continue at *next (signal count = done).
 * scope: OWV_SCOPE_ROOT = all signals; another id (OWV_CAP_SCOPE) = its subtree, or with OWV_MATCH_DIRECT only
 * the signals directly in it. The pattern matches the escaped full name. */
OWV_API int owv_find_signals(uint64_t handle, uint64_t scope, const char *pattern, uint32_t flags, uint32_t start,
                             uint32_t *indices, uint32_t capacity, uint32_t *returned, uint32_t *next);
/* OWV_CAP_DIAG (10.9): what was left out or changed at open; fixed per handle. */
OWV_API int owv_diag_count(uint64_t handle, uint32_t *count);
OWV_API int owv_diag_info(uint64_t handle, uint32_t index, owv_diag *out);
OWV_API int owv_diag_text(uint64_t handle, uint32_t index, uint32_t field, char *buf, uint32_t capacity,
                          uint32_t *needed);
/* OWV_CAP_SCOPE (10.10): scope tree; children and signals page as 10.7; names are unescaped components. */
OWV_API int owv_scope_info(uint64_t handle, uint64_t scope, owv_scope *out);
OWV_API int owv_scope_name(uint64_t handle, uint64_t scope, char *buf, uint32_t capacity, uint32_t *needed);
OWV_API int owv_scope_children(uint64_t handle, uint64_t scope, uint32_t first, uint32_t count, uint64_t *scopes,
                               uint32_t *returned);
OWV_API int owv_scope_signals(uint64_t handle, uint64_t scope, uint32_t first, uint32_t count, uint32_t *indices,
                              uint32_t *returned);
OWV_API int owv_signal_scope(uint64_t handle, uint32_t index, uint64_t *scope);
/* Reserved names (10.11), not declared until their contracts exist: owv_read_complex,
 * owv_dataset_count, owv_dataset_info, owv_dataset_param, owv_open_dataset, type owv_dataset. */

#ifdef __cplusplus
}
#endif
#endif /* OWV_PLUGIN_H */
