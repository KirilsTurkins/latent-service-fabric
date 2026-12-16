/* SPDX-License-Identifier: Elastic-2.0 */
#include "probe.h"
#define CURL_STATICLIB 1
#include <curl/curl.h>
#include <stdbool.h>
#include <stdio.h>
#include <string.h>

#ifdef LSF_C_NAMED_IPV4
#include "named-ipv4-cases.h"
#include "smtp-transfer.h"
#else
#include "http-upload.h"
#include "http-receive.h"
#include "http-allocation.h"
#include "socket-select.h"
#include "multi-http.h"
#include "threaded-http.h"
#endif

#ifdef LSF_C_GUEST_TLS
#include "tls-pair.h"

static bool tls_case(probe_string_t *input, probe_string_t *value, probe_string_t *error) {
    const unsigned char *data = input->ptr;
    size_t length = input->len;
    char pair = 0;
    if (length && data[0] == '^') {
        if (length < 4 || data[1] == 0 || !strchr(LSF_TLS_PAIR_MODES, data[1])) goto invalid;
        pair = data[1];
        ++data;
        --length;
    }
    unsigned port = 0;
    size_t i = 2;
    if (length < 3 || length > 4096 || (data[1] != '2' && data[1] != '3'))
        goto invalid;
    while (i < length && i < 7 && data[i] >= '0' && data[i] <= '9')
        port = port * 10 + data[i++] - '0';
    if (!port || port > 65535 || i == length || data[i++] != '\n') goto invalid;
    size_t start = i;
    while (i < length && data[i] != '\n') ++i;
    char pin[64];
    if (i - start != 52 || i == length || memcmp(data + start, "sha256//", 8))
        goto invalid;
    memcpy(pin, data + start, i - start);
    pin[i - start] = '\0';
    if (++i == length) goto invalid;
    struct tls_peer peer = {data[1] == '3', pin, data + i, length - i, NULL};
    char summary[64];
    CURLcode code;
    if (pair) {
        struct tls_pair result = tls_pair_fetch(port, &peer, pair);
        code = result.outcome;
        tls_pair_summary(summary, sizeof(summary), &result);
    } else if (data[0] == '~') {
        struct smtp_result result = smtp_starttls(port, &peer);
        code = result.code;
        snprintf(summary, sizeof(summary), "curl-%d/smtp-%ld/upload-%zu",
                 (int)code, result.status, result.bytes);
    } else {
        struct tls_response result = tls_fetch(port, &peer, data[0] == '>');
        code = result.code;
        snprintf(summary, sizeof(summary), "curl-%d/http-%ld/%.*s", (int)code,
                 result.status, (int)result.body_size, result.body);
    }
    probe_string_dup(code == CURLE_OK ? value : error, summary);
    return code == CURLE_OK;
invalid:
    probe_string_dup(error, "invalid-tls-input");
    return false;
}
#endif

struct body {
    char bytes[32];
    size_t length;
    bool reject_body;
};

static size_t receive_body(char *data, size_t size, size_t count, void *owner) {
    struct body *body = owner;
    if (size && count > (sizeof(body->bytes) - body->length) / size)
        return 0;
    size_t length = size * count;
    memcpy(body->bytes + body->length, data, length);
    body->length += length;
    if (body->reject_body && body->length >= 4) return CURL_WRITEFUNC_ERROR;
    return length;
}

static CURLcode multi_transfer(CURL *easy) {
    CURLM *multi = curl_multi_init();
    if (!multi) return CURLE_OUT_OF_MEMORY;
    CURLMcode state = curl_multi_add_handle(multi, easy);
    int running = 0;
    CURLcode outcome = CURLE_FAILED_INIT;
    if (state == CURLM_OK) {
        for (unsigned waits = 0; waits < 64; ++waits) {
            state = curl_multi_perform(multi, &running);
            if (state != CURLM_OK || !running) break;
            int ready = 0;
            state = curl_multi_poll(multi, NULL, 0, 100, &ready);
            if (state != CURLM_OK) break;
        }
        if (state == CURLM_OK && !running) {
            int remaining;
            CURLMsg *message = curl_multi_info_read(multi, &remaining);
            if (message && message->msg == CURLMSG_DONE && message->easy_handle == easy)
                outcome = message->data.result;
        }
        curl_multi_remove_handle(multi, easy);
    }
    curl_multi_cleanup(multi);
    return outcome;
}

static unsigned parse_port(const unsigned char *digits, size_t length) {
    if (!length || length > 5) return 0;
    unsigned port = 0;
    for (size_t i = 0; i < length; ++i) {
        if (digits[i] < '0' || digits[i] > '9') return 0;
        port = 10u * port + (unsigned)(digits[i] - '0');
    }
    return port <= 65535 ? port : 0;
}

bool exports_examples_greeting_api_greet(probe_string_t *input, probe_string_t *value,
                                        probe_string_t *error) {
#ifdef LSF_C_GUEST_TLS
    if (input->len && (input->ptr[0] == '!' || input->ptr[0] == '~' || input->ptr[0] == '>' || input->ptr[0] == '^')) {
        bool ok = tls_case(input, value, error);
        probe_string_free(input);
        return ok;
    }
#endif
    unsigned port = 0;
    char mode = input->len ? (char)input->ptr[0] : 0;
    size_t start = 1;
#ifdef LSF_C_NAMED_IPV4
    struct __lsf_ipv4_reference previous = {0};
    if (mode == 'F') {
        start = 33;
        if (input->len <= start || !decode_reference_word(input->ptr + 1, &previous.high) ||
            !decode_reference_word(input->ptr + 17, &previous.low) || !previous.high || !previous.low)
            mode = 0;
    }
#endif
    size_t end = input->len;
#ifndef LSF_C_NAMED_IPV4
    unsigned fast_port = 0;
    if (mode && strchr("PEB", mode) && end > start) {
        const unsigned char *separator = memchr(input->ptr + start, ',', end - start);
        if (separator) {
            size_t index = (size_t)(separator - input->ptr);
            fast_port = parse_port(separator + 1, end - index - 1);
            end = index;
        }
    }
#endif
    if (end > start) port = parse_port(input->ptr + start, end - start);
    probe_string_free(input);
#ifdef LSF_C_NAMED_IPV4
    if (port && mode == 'U') {
        int renamed = rename("session-a", "session-b");
        int rename_error = errno;
        errno = 0;
        int removed = unlink("session-a");
        bool closed = renamed == -1 && rename_error == ENOTSUP && removed == -1 && errno == ENOTSUP;
        probe_string_dup(closed ? value : error, closed ? "closed-file-operations" : "unexpected-file-result");
        return closed;
    }
    if (port && port <= 65535 && mode && strchr("STXA", mode)) {
        const char *host = mode == 'X' ? "denied.test" : mode == 'T' ? "second.test" : "mail.test";
        char url[96];
        snprintf(url, sizeof(url), "%s://%s:%u/client.example.test",
                 mode == 'A' ? "smtps" : "smtp", host, port);
        struct smtp_result observed = smtp_transfer(url);
        char result[96];
        snprintf(result, sizeof(result), "curl-%d/smtp-%ld/upload-%zu",
                 (int)observed.code, observed.status, observed.bytes);
        probe_string_dup(observed.code == CURLE_OK ? value : error, result);
        return observed.code == CURLE_OK;
    }
    if (port && port <= 65535 && (mode == 'R' || mode == 'F'))
        return stored_reference_case(mode, port, previous, value, error);
    if (port && port <= 65535 && mode && strchr("ICL", mode)) {
        const char *reason = named_copy_case(mode, port);
        probe_string_dup(reason ? error : value, reason ? reason : "named-copy-checked");
        return reason == NULL;
    }
    const char *modes = "emhfpatdrnqx";
#else
    if (port && mode && strchr("ONG", mode)) {
        char url[64];
        snprintf(url, sizeof(url), "http://127.0.0.1:%u/drain", port);
        probe_string_t *result = mode == 'G' ? error : value;
        probe_string_dup(result, ROOT_RESULT_TEMPLATE);
        if (!start_root_request(url, mode == 'O', result->ptr)) {
            probe_string_free(result);
            probe_string_dup(error, "root-worker-refused");
            return false;
        }
        return mode != 'G';
    }
    if (port && fast_port && mode && strchr("PEB", mode)) {
        char held_origin[64], fast_origin[64], result[96];
        snprintf(held_origin, sizeof(held_origin), "http://127.0.0.1:%u/threads/", port);
        snprintf(fast_origin, sizeof(fast_origin), "http://127.0.0.1:%u/threads/", fast_port);
        bool ok = threaded_http(held_origin, fast_origin, mode, result, sizeof(result));
        probe_string_dup(ok ? value : error, ok ? result : "threaded-http-call-failed");
        return ok;
    }
    if (port && port <= 65535 && mode && strchr("MJK", mode)) {
        char origin[64], result[96];
        snprintf(origin, sizeof(origin), "http://127.0.0.1:%u/multi/", port);
        bool ok = simultaneous_http(origin, mode, result, sizeof(result));
        probe_string_dup(ok ? value : error, ok ? result : "multi-http-call-failed");
        return ok;
    }
    if (port && port <= 65535 && mode == 'S') {
        char url[64];
        snprintf(url, sizeof(url), "http://127.0.0.1:%u/", port);
        const char *reason = socket_selection(url);
        probe_string_dup(reason ? error : value, reason ? reason : "fast-then-held-and-eof");
        return reason == NULL;
    }
    if (port && port <= 65535 && mode && strchr("YHQR", mode)) {
        char url[64], result[96];
        snprintf(url, sizeof(url), "http://127.0.0.1:%u/submit", port);
        bool ok = http_copy_under_limit(url, mode, result, sizeof(result));
        probe_string_dup(ok ? value : error, ok ? result : "copy-under-limit-failed");
        return ok;
    }
    if (port && port <= 65535 && (mode == 'D' || mode == 'F')) {
        char url[64], result[96];
        snprintf(url, sizeof(url), "http://127.0.0.1:%u/receive", port);
        CURLcode code = http_receive(url, mode == 'F', result, sizeof(result));
        probe_string_dup(code == CURLE_OK ? value : error, result);
        return code == CURLE_OK;
    }
    if (port && port <= 65535 && mode && strchr("VWZ", mode)) {
        char url[64], result[96];
        snprintf(url, sizeof(url), "http://127.0.0.1:%u/upload", port);
        struct upload_result transfer = http_upload(url, mode != 'W', mode == 'Z');
        snprintf(result, sizeof(result), "curl-%d/http-%ld/supplied-%zu/resumed-%d",
                 (int)transfer.code, transfer.status, transfer.supplied, transfer.resumed);
        probe_string_dup(transfer.code == CURLE_OK ? value : error, result);
        return transfer.code == CURLE_OK;
    }
    const char *modes = "emhfpatdruk";
#endif
    if ((!mode || !strchr(modes, mode)) || !port || port > 65535) {
        probe_string_dup(error, "invalid-request");
        return false;
    }
    char url[64];
#ifdef LSF_C_NAMED_IPV4
    const char *hostname = mode == 'n' ? "harbor.test" : mode == 'q' ? "second.test" :
                           mode == 'x' ? "denied.test" : "127.0.0.1";
    snprintf(url, sizeof(url), "http://%s:%u/status", hostname, port);
#else
    bool posting = mode == 'u' || mode == 'k';
    char post[] = {'A', '\0', 'B', (char)0xff};
    snprintf(url, sizeof(url), "http://127.0.0.1:%u/%s", port, posting ? "submit" : "status");
#endif
    struct body body = {.reject_body = mode == 'a'};
    CURLcode result = curl_global_init(CURL_GLOBAL_DEFAULT);
    if (result != CURLE_OK) {
        probe_string_dup(error, curl_easy_strerror(result));
        return false;
    }
    CURL *easy = curl_easy_init();
    struct curl_slist *headers = NULL;
    long status = 0;
    result = CURLE_FAILED_INIT;
    if (easy) {
        result = curl_easy_setopt(easy, CURLOPT_URL, url);
        if (result == CURLE_OK) result = curl_easy_setopt(easy, CURLOPT_NOSIGNAL, 1L);
        if (result == CURLE_OK) result = curl_easy_setopt(easy, CURLOPT_TIMEOUT_MS, mode == 't' ? 1200L : 2500L);
        if (result == CURLE_OK && (mode == 'd' || mode == 'r')) {
            headers = curl_slist_append(NULL, "Authorization: SDK-Fixture");
            result = headers ? curl_easy_setopt(easy, CURLOPT_HTTPHEADER, headers) : CURLE_OUT_OF_MEMORY;
        }
#ifndef LSF_C_NAMED_IPV4
        if (result == CURLE_OK && posting) {
            headers = curl_slist_append(NULL, "Content-Type: application/octet-stream");
            result = headers ? curl_easy_setopt(easy, CURLOPT_HTTPHEADER, headers) : CURLE_OUT_OF_MEMORY;
            if (result == CURLE_OK)
                result = curl_easy_setopt(easy, CURLOPT_POSTFIELDSIZE_LARGE, (curl_off_t)sizeof(post));
            if (result == CURLE_OK)
                result = mode == 'u' ? curl_easy_setopt(easy, CURLOPT_POSTFIELDS, post)
                                     : curl_easy_setopt(easy, CURLOPT_COPYPOSTFIELDS, post);
            post[0] = 'Z';
        }
#endif
        if (result == CURLE_OK && mode == 'r') result = curl_easy_setopt(easy, CURLOPT_FOLLOWLOCATION, 1L);
        if (result == CURLE_OK && mode == 'r') result = curl_easy_setopt(easy, CURLOPT_MAXREDIRS, 1L);
        if (result == CURLE_OK && mode == 'f') result = curl_easy_setopt(easy, CURLOPT_FAILONERROR, 1L);
        if (result == CURLE_OK) result = curl_easy_setopt(easy, CURLOPT_WRITEFUNCTION, receive_body);
        if (result == CURLE_OK) result = curl_easy_setopt(easy, CURLOPT_WRITEDATA, &body);
        if (result == CURLE_OK)
            result = (mode == 'm' || mode == 'p'
#ifdef LSF_C_NAMED_IPV4
                      || mode == 'q'
#endif
                     ) ? multi_transfer(easy) : curl_easy_perform(easy);
        CURLcode info = curl_easy_getinfo(easy, CURLINFO_RESPONSE_CODE, &status);
        if (result == CURLE_OK) result = info;
        curl_easy_cleanup(easy);
    }
    curl_slist_free_all(headers);
    curl_global_cleanup();
    if (mode != 'e' && mode != 'm') {
        char observation[96];
        if (result == CURLE_OK) {
            snprintf(observation, sizeof(observation), "http-%ld/%.*s", status, (int)body.length, body.bytes);
            probe_string_dup(value, observation);
            return true;
        }
        snprintf(observation, sizeof(observation), "curl-error-%d/http-%ld/%.*s",
                 (int)result, status, (int)body.length, body.bytes);
        probe_string_dup(error, observation);
        return false;
    }
    if (result != CURLE_OK) {
        char diagnostic[32];
        snprintf(diagnostic, sizeof(diagnostic), "curl-error-%d", (int)result);
        probe_string_dup(error, diagnostic);
        return false;
    }
    const char expected[] = "qualified-body";
    if (status != 200 || body.length != sizeof(expected) - 1 ||
        memcmp(body.bytes, expected, sizeof(expected) - 1)) {
        probe_string_dup(error, "unexpected-http-response");
        return false;
    }
    probe_string_dup(value, mode == 'e' ? "easy-qualified-body" : "multi-qualified-body");
    return true;
}
