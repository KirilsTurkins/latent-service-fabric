/* SPDX-License-Identifier: Apache-2.0 */
#include "probe.h"
#define CURL_STATICLIB 1
#include <curl/curl.h>
#include <stdbool.h>
#include <stdio.h>
#include <string.h>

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

bool exports_examples_greeting_api_greet(probe_string_t *input, probe_string_t *value,
                                        probe_string_t *error) {
    unsigned port = 0;
    char mode = input->len ? (char)input->ptr[0] : 0;
    if (input->len >= 2 && input->len <= 6) {
        for (size_t i = 1; i < input->len; ++i) {
            unsigned char digit = input->ptr[i];
            if (digit < '0' || digit > '9') { port = 0; break; }
            port = 10u * port + (unsigned)(digit - '0');
        }
    }
    probe_string_free(input);
    if ((!mode || !strchr("emhfpatdr", mode)) || !port || port > 65535) {
        probe_string_dup(error, "invalid-request");
        return false;
    }
    char url[64];
    snprintf(url, sizeof(url), "http://127.0.0.1:%u/status", port);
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
        if (result == CURLE_OK) result = curl_easy_setopt(easy, CURLOPT_TIMEOUT_MS, mode == 't' ? 350L : 2500L);
        if (result == CURLE_OK && (mode == 'd' || mode == 'r')) {
            headers = curl_slist_append(NULL, "Authorization: SDK-Fixture");
            result = headers ? curl_easy_setopt(easy, CURLOPT_HTTPHEADER, headers) : CURLE_OUT_OF_MEMORY;
        }
        if (result == CURLE_OK && mode == 'r') result = curl_easy_setopt(easy, CURLOPT_FOLLOWLOCATION, 1L);
        if (result == CURLE_OK && mode == 'r') result = curl_easy_setopt(easy, CURLOPT_MAXREDIRS, 1L);
        if (result == CURLE_OK && mode == 'f') result = curl_easy_setopt(easy, CURLOPT_FAILONERROR, 1L);
        if (result == CURLE_OK) result = curl_easy_setopt(easy, CURLOPT_WRITEFUNCTION, receive_body);
        if (result == CURLE_OK) result = curl_easy_setopt(easy, CURLOPT_WRITEDATA, &body);
        if (result == CURLE_OK)
            result = mode == 'm' || mode == 'p' ? multi_transfer(easy) : curl_easy_perform(easy);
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
