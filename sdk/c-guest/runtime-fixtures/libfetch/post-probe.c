/* SPDX-License-Identifier: Elastic-2.0 */
/* Ordinary public libfetch/stdio only; no transport callback or SDK HTTP call. */
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <fetch.h>
#include "probe.h"

static const char body[] = "ordinary-post:value=42";
static const char media[] = "text/plain; charset=utf-8";

bool exports_examples_libfetch_api_run(probe_string_t *input, probe_string_t *result,
                                     probe_string_t *error) {
    if (!input->len || input->len > 8192 || memchr(input->ptr, 0, input->len)) {
        probe_string_free(input); probe_string_dup(error, "invalid-input"); return false;
    }
    char *copy = malloc(input->len + 1);
    if (!copy) { probe_string_free(input); probe_string_dup(error, "input-memory"); return false; }
    memcpy(copy, input->ptr, input->len); copy[input->len] = 0; probe_string_free(input);
    char *url = strchr(copy, '\n');
    if (!url) { free(copy); probe_string_dup(error, "invalid-input"); return false; }
    *url++ = 0;
    const int normal = !strcmp(copy, "fresh-get");
    const int partial = !strcmp(copy, "truncated-get");
    const int echo = !strcmp(copy, "post-echo");
    const int uncertain = !strcmp(copy, "post-uncertain");
    const int cancelled = !strcmp(copy, "post-cancel");
    if (!normal && !partial && !echo && !uncertain && !cancelled) {
        free(copy); probe_string_dup(error, "invalid-input"); return false;
    }
    struct url *parsed = fetchParseURL(url);
    FILE *file = parsed ? ((normal || partial) ? fetchGetHTTP(parsed, "A") :
        fetchReqHTTP(parsed, "POST", "A", media, body)) : NULL;
    const int saved_errno = errno, saved_code = fetchLastErrCode;
    if (parsed) fetchFreeURL(parsed);
    free(copy);
    if (!file) {
        probe_string_dup(error, uncertain && saved_errno == EIO && saved_code == FETCH_UNKNOWN
            ? "uncertain" : "unexpected-open-error");
        return false;
    }
    if (uncertain || cancelled) {
        fclose(file); probe_string_dup(error, "unexpected-success"); return false;
    }
    unsigned char bytes[7];
    char domain[256];
    uint32_t count = 0, checksum = 0;
    size_t size;
    while ((size = fread(bytes, 1, sizeof(bytes), file)) != 0) {
        if (size > 65536u - count) {
            fclose(file); probe_string_dup(error, "response-bound"); return false;
        }
        if (normal || partial) {
            if (size >= sizeof(domain) - count) {
                fclose(file); probe_string_dup(error, "domain-bound"); return false;
            }
            memcpy(domain + count, bytes, size);
        }
        count += (uint32_t)size;
        for (size_t i = 0; i < size; ++i) checksum = checksum * 33u + bytes[i];
    }
    const int failed = ferror(file) != 0;
    const int read_errno = errno, read_code = fetchLastErrCode;
    const int closed = fclose(file);
    if (partial) {
        if (!failed || closed || count != 5 || memcmp(domain, "short", 5) != 0 ||
            read_errno != EIO || read_code != FETCH_PROTO) {
            probe_string_dup(error, "unexpected-partial-read"); return false;
        }
        probe_string_dup(error, "truncated:short"); return false;
    }
    if (failed || closed) { probe_string_dup(error, "read-or-close-error"); return false; }
    char text[64];
    if (normal) {
        domain[count] = 0;
        const char *field = strstr(domain, "\"id\":");
        if (!field) { probe_string_dup(error, "domain-id-missing"); return false; }
        const char *digits = field + sizeof("\"id\":") - 1;
        char *end;
        errno = 0;
        const long id = strtol(digits, &end, 10);
        if (end == digits || (*end != ',' && *end != '}') || errno || id < 0) {
            probe_string_dup(error, "domain-id-invalid"); return false;
        }
        snprintf(text, sizeof(text), "%u:%u:id=%ld", count, checksum, id);
    } else snprintf(text, sizeof(text), "%u:%u", count, checksum);
    probe_string_dup(result, text); return true;
}
