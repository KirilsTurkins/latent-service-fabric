/* SPDX-License-Identifier: Elastic-2.0 */
/* Ordinary libfetch API only; the HTTP transport remains the SDK backend. */
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <fetch.h>
#include "probe.h"

static bool range_request(const char *mode, const char *text, probe_string_t *result,
                          probe_string_t *error) {
    struct url *url = fetchParseURL(text);
    if (!url) { probe_string_dup(error, "range-url"); return false; }
    bool chunked = !strcmp(mode, "range-chunked");
    bool early = !strcmp(mode, "range-short-body");
    bool excess = !strcmp(mode, "range-long-body");
    url->offset = !strcmp(mode, "range-unsolicited") ? 0 : 5;
    if (chunked) url->offset = 6;
    if (early) url->offset = 7;
    if (excess) url->offset = 8;
    struct url_stat stat;
    FILE *file = fetchXGet(url, &stat, "A");
    int saved = errno, code = fetchLastErrCode;
    if (!file) {
        fetchFreeURL(url);
        probe_string_dup(error, !strcmp(mode, "range-denied") && code == FETCH_AUTH && saved == EACCES
                                ? "permission-denied" :
            (!strcmp(mode, "range-unsolicited") || !strcmp(mode, "range-before")) && code == FETCH_PROTO &&
                !strcmp(fetchLastErrString, "Invalid or inconsistent HTTP content range")
                                ? "invalid-content-range" : "unexpected-range-error");
        return false;
    }
    if (strcmp(mode, "range") && strcmp(mode, "range-ignored") && !chunked && !early && !excess) {
        fclose(file); fetchFreeURL(url); probe_string_dup(error, "unexpected-range-success"); return false;
    }
    uint32_t checksum = 0;
    size_t count = 0;
    unsigned char bytes[256];
    for (;;) {
        size_t n = fread(bytes, 1, sizeof(bytes), file);
        if (count > 32768 - n) {
            fclose(file); fetchFreeURL(url); probe_string_dup(error, "range-body-limit"); return false;
        }
        count += n;
        for (size_t i = 0; i < n; ++i) checksum = checksum * 33u + bytes[i];
        if (n < sizeof(bytes)) break;
    }
    int failed = ferror(file);
    if (early || excess) {
        const char *expected = early ? "HTTP body ended before its content range" : "HTTP body exceeded its content range";
        bool length_error = failed && !feof(file) && errno == EIO && fetchLastErrCode == FETCH_PROTO
            && !strcmp(fetchLastErrString, expected);
        int closed = fclose(file);
        fetchFreeURL(url);
        char detail[64];
        snprintf(detail, sizeof(detail), "range-body-length:%zu:%u", count, (unsigned)checksum);
        probe_string_dup(error, length_error && !closed ? detail : "unexpected-range-body-result");
        return false;
    }
    if (fclose(file) != 0) failed = 1;
    if (failed) {
        fetchFreeURL(url); probe_string_dup(error, "range-body-error"); return false;
    }
    char output[128];
    int written = snprintf(output, sizeof(output), "%lld:%zu:%lld:%zu:%u",
                           (long long)url->offset, url->length, (long long)stat.size,
                           count, (unsigned)checksum);
    fetchFreeURL(url);
    if (written < 0 || (size_t)written >= sizeof(output)) {
        probe_string_dup(error, "range-format"); return false;
    }
    probe_string_dup(result, output); return true;
}

static bool conditional_request(const char *mode, const char *endpoint,
                                probe_string_t *result, probe_string_t *error) {
    struct url *url = fetchParseURL(endpoint);
    if (!url) { probe_string_dup(error, "conditional-url"); return false; }
    bool changed = !strcmp(mode, "conditional-changed");
    bool head = !strcmp(mode, "conditional-head");
    bool denied = !strcmp(mode, "conditional-denied");
    url->ims_time = changed ? 784111777 : INT64_C(4102444800);
    struct url_stat stat = {.size = -7};
    FILE *file = NULL;
    int status;
    if (head) status = fetchStat(url, &stat, "Ai");
    else {
        file = fetchXGet(url, &stat, "Ai");
        status = file ? 0 : -1;
    }
    int category = fetchLastErrCode;
    int saved = errno;
    bool unchanged = status == -1 && category == FETCH_OK && !strcmp(fetchLastErrString, "Not Modified");
    bool confirmed = false;
    if (file) {
        char bytes[3];
        size_t count = fread(bytes, 1, sizeof(bytes), file);
        confirmed = changed && count == 2 && !memcmp(bytes, "ok", 2) && feof(file) && !ferror(file);
        if (fclose(file) != 0) confirmed = false;
    }
    fetchFreeURL(url);
    if (denied && status == -1 && category == FETCH_AUTH && saved == EACCES) {
        probe_string_dup(error, "permission-denied"); return false;
    }
    if (confirmed && stat.size == 2) { probe_string_dup(result, "changed:ok"); return true; }
    if (!changed && !denied && unchanged && stat.size == -1 && stat.atime == 0 && stat.mtime == 0) {
        probe_string_dup(result, "not modified"); return true;
    }
    probe_string_dup(error, "unexpected-conditional-result"); return false;
}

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
    if (!strcmp(copy, "request-timeout") || !strcmp(copy, "body-timeout") || !strcmp(copy, "root-timeout")) {
        const int original_timeout = fetchTimeout;
        const bool reading_body = !strcmp(copy, "body-timeout");
        fetchTimeout = !strcmp(copy, "root-timeout") ? 4 : 1;
        FILE *file = fetchGetURL(url, "A");
        const char *outcome = "unexpected-libfetch-timeout-result";
        if (!file) {
            if (fetchLastErrCode == FETCH_UNKNOWN && errno == EIO &&
                    !strcmp(fetchLastErrString, "HTTP completion uncertain; no retry"))
                outcome = "libfetch-response-uncertain";
        } else {
            if (reading_body) {
                unsigned char prefix[16];
                size_t count = fread(prefix, 1, sizeof(prefix), file);
                if (count == 5 && !memcmp(prefix, "first", 5) && ferror(file) && !feof(file)
                        && errno == ETIMEDOUT && fetchLastErrCode == FETCH_TIMEOUT)
                    outcome = "libfetch-body-timeout:first";
            }
            fclose(file);
        }
        fetchTimeout = original_timeout;
        free(copy);
        probe_string_dup(error, outcome);
        return false;
    }
    if (!strncmp(copy, "conditional-", 12)) {
        bool ok = conditional_request(copy, url, result, error);
        free(copy); return ok;
    }
    if (!strncmp(copy, "range", 5)) {
        bool ok = range_request(copy, url, result, error);
        free(copy); return ok;
    }
    if (!strcmp(copy, "oversized")) {
        FILE *file = fetchGetURL(url, "A");
        int saved = errno, code = fetchLastErrCode;
        if (file) {
            fclose(file); free(copy); probe_string_dup(error, "unexpected-oversized-success"); return false;
        }
        free(copy);
        probe_string_dup(error, code == FETCH_FULL && saved == EFBIG
                                ? "response-too-large" : "unexpected-oversized-error");
        return false;
    }
    struct url_stat stat;
    int rc = fetchStatURL(url, &stat, "A");
    int saved = errno, code = fetchLastErrCode;
    if (rc != 0) {
        const char *message = !strcmp(copy, "denied") && code == FETCH_AUTH && saved == EACCES
            ? "permission-denied" : !strcmp(copy, "not-found") && code == FETCH_UNAVAIL && saved == ENOENT
            ? "unavailable" : !strcmp(copy, "redirect") && code == FETCH_MOVED && saved == ENOTSUP
            ? "redirect-unsupported" : "unexpected-stat-error";
        free(copy); probe_string_dup(error, message); return false;
    }
    if (strcmp(copy, "normal") && strcmp(copy, "fresh") && strcmp(copy, "modified")) {
        free(copy); probe_string_dup(error, "unexpected-stat-success"); return false;
    }
    free(copy);
    char text[96];
    int written = snprintf(text, sizeof(text), "%lld:%lld:%lld", (long long)stat.size,
                           (long long)stat.atime, (long long)stat.mtime);
    if (written < 0 || (size_t)written >= sizeof(text)) {
        probe_string_dup(error, "stat-format"); return false;
    }
    probe_string_dup(result, text); return true;
}
