/* SPDX-License-Identifier: Elastic-2.0 */
#ifndef LSF_LIBCURL_MULTI_HTTP_H
#define LSF_LIBCURL_MULTI_HTTP_H
#include <curl/curl.h>
#include <stdbool.h>
#include <stdio.h>
#include <string.h>

struct multi_response {
    CURL *easy;
    char data[8];
    size_t used;
    long status;
    CURLcode code;
    bool added, completed, removed, reject, late;
};

static size_t multi_receive(char *bytes, size_t size, size_t count, void *owner) {
    struct multi_response *response = owner;
    if (response->completed || response->removed) {
        response->late = true;
        return CURL_WRITEFUNC_ERROR;
    }
    if (size && count > (sizeof(response->data) - 1 - response->used) / size)
        return CURL_WRITEFUNC_ERROR;
    size_t length = size * count;
    memcpy(response->data + response->used, bytes, length);
    response->used += length;
    return response->reject && response->used >= 4 ? CURL_WRITEFUNC_ERROR : length;
}

static bool multi_attach(CURLM *multi, struct multi_response *response, const char *url) {
    CURL *easy = response->easy = curl_easy_init();
    if (!easy || curl_easy_setopt(easy, CURLOPT_URL, url) != CURLE_OK ||
        curl_easy_setopt(easy, CURLOPT_HTTP_VERSION, (long)CURL_HTTP_VERSION_1_1) != CURLE_OK ||
        curl_easy_setopt(easy, CURLOPT_NOSIGNAL, 1L) != CURLE_OK ||
        curl_easy_setopt(easy, CURLOPT_TIMEOUT_MS, 3500L) != CURLE_OK ||
        curl_easy_setopt(easy, CURLOPT_WRITEFUNCTION, multi_receive) != CURLE_OK ||
        curl_easy_setopt(easy, CURLOPT_WRITEDATA, response) != CURLE_OK ||
        curl_easy_setopt(easy, CURLOPT_PRIVATE, response) != CURLE_OK ||
        curl_multi_add_handle(multi, easy) != CURLM_OK) return false;
    response->added = true;
    return true;
}

static bool multi_detach(CURLM *multi, struct multi_response *response) {
    if (curl_multi_remove_handle(multi, response->easy) != CURLM_OK) return false;
    response->added = false;
    response->removed = true;
    return true;
}

static bool simultaneous_http(const char *origin, char mode, char *summary, size_t capacity) {
    struct multi_response held = {0}, fast = {0};
    fast.reject = mode == 'J';
    bool ok = false;
    char held_url[96], fast_url[96];
    if (snprintf(held_url, sizeof(held_url), "%sheld", origin) >= (int)sizeof(held_url) ||
        snprintf(fast_url, sizeof(fast_url), "%sfast", origin) >= (int)sizeof(fast_url)) return false;
    if (curl_global_init(CURL_GLOBAL_DEFAULT) != CURLE_OK) return false;
    CURLM *multi = curl_multi_init();
    if (!multi || !multi_attach(multi, &held, held_url) || !multi_attach(multi, &fast, fast_url)) goto finish;
    for (unsigned turn = 0; turn < 96; ++turn) {
        int running, pending;
        if (curl_multi_perform(multi, &running) != CURLM_OK) goto finish;
        CURLMsg *message;
        while ((message = curl_multi_info_read(multi, &pending)) != NULL) {
            char *private_data = NULL;
            CURL *easy = message->easy_handle;
            struct multi_response *response = easy == fast.easy ? &fast : &held;
            if (message->msg != CURLMSG_DONE || response->easy != easy || response->completed || response->removed ||
                curl_easy_getinfo(easy, CURLINFO_PRIVATE, &private_data) != CURLE_OK ||
                (void *)private_data != (void *)response ||
                curl_easy_getinfo(easy, CURLINFO_RESPONSE_CODE, &response->status) != CURLE_OK) goto finish;
            response->code = message->data.result;
            response->completed = true;
            if (response == &held && !fast.completed) goto finish;
            if (response == &fast && mode == 'K' && !multi_detach(multi, &held)) goto finish;
        }
        if (fast.completed && (held.completed || held.removed)) break;
        if (!running || curl_multi_poll(multi, NULL, 0, 100, NULL) != CURLM_OK) goto finish;
    }
    if (!fast.completed || (!held.completed && !held.removed)) goto finish;
    if (held.removed)
        snprintf(summary, capacity, "fast-%d-%ld-%s/held-removed-%zu", (int)fast.code, fast.status, fast.data, held.used);
    else
        snprintf(summary, capacity, "fast-%d-%ld-%s/held-%d-%ld-%s", (int)fast.code, fast.status, fast.data,
                 (int)held.code, held.status, held.data);
    ok = true;
finish:
    if (held.added && !multi_detach(multi, &held)) ok = false;
    if (fast.added && !multi_detach(multi, &fast)) ok = false;
    if (held.easy) curl_easy_cleanup(held.easy);
    if (fast.easy) curl_easy_cleanup(fast.easy);
    if (multi && curl_multi_cleanup(multi) != CURLM_OK) ok = false;
    curl_global_cleanup();
    return ok && !held.late && !fast.late;
}
#endif
