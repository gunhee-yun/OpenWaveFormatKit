/* SPDX-License-Identifier: Apache-2.0
 *
 * Runs a reader over many files under AddressSanitizer (gcc on Linux). Build the reader source into it, then run:
 *
 *   gcc -g -O1 -fsanitize=address,undefined -fno-sanitize-recover=all -I<skill>/references \
 *       <skill>/assets/asan_harness.c <id>.c -lm -o harness
 *   ./harness good.file variants/...
 *
 * One line per file: the refusal code, or OK with a hash of every name, unit and sample. A memory error stops the run
 * with a report; the file named last on stderr caused it. A changed copy that is OK with another hash than the good
 * file is damage that went unnoticed. Analog signals only.
 *
 * gcc on Linux only. It does not build as it is with MSVC, which has no weak symbols (`#pragma weak`), and MSVC has no
 * UndefinedBehaviorSanitizer. With MSVC, dump each damaged copy and compare instead.
 */
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "owv_plugin.h"
#pragma weak owv_sniff /* optional (ABI 1): a reader may leave it out */

#define CHUNK 4096
#define MAX_POINTS 100000000ull /* per file: a damaged count that passes the reader must not loop for hours */

static uint64_t fnv(uint64_t h, const void *p, size_t n) {
    for (size_t i = 0; i < n; i++) h = (h ^ ((const unsigned char *)p)[i]) * 1099511628211ull;
    return h;
}

static void run(const char *path) {
    static double x[CHUNK], y[CHUNK];
    static const char *const codes[] = {"OK", "NOT_OURS", "CORRUPT", "IO", "UNSUPPORTED", "LIMIT", "BUFFER", "ARG", "INTERNAL"};
    uint64_t h = 0, got = 0, hash = 14695981039346656037ull, points = 0;
    uint32_t n = 0;
    owv_axis axis;
    if (owv_sniff) owv_sniff(path);
    int rc = owv_open(path, &h);
    if (rc) {
        printf("%s: %s\n", path, rc > 0 && rc <= 8 ? codes[rc] : "unknown code");
        return;
    }
    memset(&axis, 0, sizeof axis);
    axis.struct_size = sizeof axis;
    rc = owv_axis_info(h, &axis);
    if (!rc) rc = owv_signal_count(h, &n);
    hash = fnv(fnv(hash, axis.name, sizeof axis.name), axis.unit, sizeof axis.unit);
    for (uint32_t i = 0; !rc && i < n; i++) {
        owv_signal s;
        memset(&s, 0, sizeof s);
        s.struct_size = sizeof s;
        if ((rc = owv_signal_info(h, i, &s))) break;
        hash = fnv(fnv(fnv(hash, s.name, sizeof s.name), s.unit, sizeof s.unit), &s.samples, sizeof s.samples);
        if (s.samples > MAX_POINTS - points) { rc = OWV_E_LIMIT; break; }
        points += s.samples;
        for (uint64_t at = 0; at < s.samples; at += got) {
            uint64_t want = s.samples - at < CHUNK ? s.samples - at : CHUNK;
            if ((rc = owv_read(h, i, at, want, x, y, &got))) break;
            if (got != want) { rc = OWV_E_INTERNAL; break; }
            hash = fnv(fnv(hash, x, (size_t)got * sizeof *x), y, (size_t)got * sizeof *y);
        }
        /* ranges at and past the end, and one odd split */
        if (!rc && s.samples) owv_read(h, i, s.samples - 1, 10, x, y, &got);
        owv_read(h, i, s.samples, 1, x, y, &got);
        owv_read(h, i, UINT64_MAX, CHUNK, x, y, &got);
    }
    owv_read(h, n, 0, 1, x, y, &got);
    owv_close(h);
    if (rc) printf("%s: %s while reading\n", path, rc > 0 && rc <= 8 ? codes[rc] : "unknown code");
    else printf("%s: OK signals=%" PRIu32 " points=%" PRIu64 " hash=%016" PRIx64 "\n", path, n, points, hash);
}

int main(int argc, char **argv) {
    for (int i = 1; i < argc; i++) {
        fprintf(stderr, "file %s\n", argv[i]);
        run(argv[i]);
        fflush(stdout);
    }
    return 0;
}
