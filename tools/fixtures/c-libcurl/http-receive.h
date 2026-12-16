/* SPDX-License-Identifier: Elastic-2.0 */
#ifndef LSF_LIBCURL_HTTP_RECEIVE_FIXTURE_H
#define LSF_LIBCURL_HTTP_RECEIVE_FIXTURE_H
#include <curl/curl.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdio.h>
#include <string.h>

static const unsigned char download_payload[] = {0, 0xff, 'A', 0x80, 'Z'};

struct download_state {
    CURL *easy;
    unsigned char paused_bytes[sizeof(download_payload)];
    size_t paused_size;
    size_t accepted;
    bool resuming;
    bool unpaused;
    bool reentered;
    bool redelivered;
    bool reject;
    CURLcode resume_code;
};

static size_t receive_download(char *bytes, size_t size, size_t count, void *userdata) {
    struct download_state *state = userdata;
    if (size != 1 || count > sizeof(download_payload) - state->accepted) return CURL_WRITEFUNC_ERROR;
    if (!count) return 0;
    if (!state->paused_size) {
        memcpy(state->paused_bytes, bytes, count);
        state->paused_size = count;
        return CURL_WRITEFUNC_PAUSE;
    }
    if (!state->redelivered) {
        if (!state->unpaused || count < state->paused_size ||
            memcmp(bytes, state->paused_bytes, state->paused_size)) return CURL_WRITEFUNC_ERROR;
        state->redelivered = true;
        state->reentered = state->resuming;
        if (state->reject) return CURL_WRITEFUNC_ERROR;
    }
    if (memcmp(bytes, download_payload + state->accepted, count)) return CURL_WRITEFUNC_ERROR;
    state->accepted += count;
    return count;
}

static int resume_download(void *userdata, curl_off_t dltotal, curl_off_t dlnow,
                           curl_off_t ultotal, curl_off_t ulnow) {
    struct download_state *state = userdata;
    (void)dltotal;
    (void)dlnow;
    (void)ultotal;
    (void)ulnow;
    if (state->paused_size && !state->unpaused) {
        state->unpaused = true;
        state->resuming = true;
        state->resume_code = curl_easy_pause(state->easy, CURLPAUSE_CONT);
        state->resuming = false;
    }
    return state->resume_code != CURLE_OK;
}

static CURLcode http_receive(const char *url, bool reject, char *out, size_t capacity) {
    struct download_state state = {.reject = reject};
    long status = 0;
    CURLcode code = curl_global_init(CURL_GLOBAL_DEFAULT);
    if (code == CURLE_OK) {
        state.easy = curl_easy_init();
        if (!state.easy) code = CURLE_FAILED_INIT;
        if (!code) code = curl_easy_setopt(state.easy, CURLOPT_URL, url);
        if (!code) code = curl_easy_setopt(state.easy, CURLOPT_NOSIGNAL, 1L);
        if (!code) code = curl_easy_setopt(state.easy, CURLOPT_TIMEOUT_MS, 3500L);
        if (!code) code = curl_easy_setopt(state.easy, CURLOPT_WRITEFUNCTION, receive_download);
        if (!code) code = curl_easy_setopt(state.easy, CURLOPT_WRITEDATA, &state);
        if (!code) code = curl_easy_setopt(state.easy, CURLOPT_XFERINFOFUNCTION, resume_download);
        if (!code) code = curl_easy_setopt(state.easy, CURLOPT_XFERINFODATA, &state);
        if (!code) code = curl_easy_setopt(state.easy, CURLOPT_NOPROGRESS, 0L);
        if (!code) code = curl_easy_perform(state.easy);
        if (state.easy) {
            CURLcode info = curl_easy_getinfo(state.easy, CURLINFO_RESPONSE_CODE, &status);
            if (!code) code = info;
            curl_easy_cleanup(state.easy);
        }
        curl_global_cleanup();
    }
    snprintf(out, capacity, "curl-%d/http-%ld/resume-%d/redelivered-%d/reentered-%d/accepted-%zu",
             (int)code, status, (int)state.resume_code, state.redelivered, state.reentered, state.accepted);
    return code;
}
#endif
