/* SPDX-License-Identifier: Elastic-2.0 */
#ifndef LSF_LIBCURL_HTTP_UPLOAD_FIXTURE_H
#define LSF_LIBCURL_HTTP_UPLOAD_FIXTURE_H
#include <curl/curl.h>
#include <stdbool.h>
#include <stddef.h>
#include <string.h>

static const unsigned char upload_body[] = {'A', 0, 'B', 0xff, 'C', 'D', 'E'};

struct upload_state {
    CURL *easy;
    size_t supplied;
    bool paused;
    bool resumed;
    bool abort_after_prefix;
};

struct upload_result {
    CURLcode code;
    long status;
    size_t supplied;
    bool resumed;
};

static size_t read_upload(char *out, size_t size, size_t count, void *userdata) {
    struct upload_state *state = userdata;
    if (size != 1 || !count) return CURL_READFUNC_ABORT;
    if (state->supplied == 3 && !state->resumed) {
        state->paused = true;
        return CURL_READFUNC_PAUSE;
    }
    if (state->abort_after_prefix && state->resumed) return CURL_READFUNC_ABORT;
    size_t left = sizeof(upload_body) - state->supplied;
    size_t take = left < count ? left : count;
    if (take > 3) take = 3;
    memcpy(out, upload_body + state->supplied, take);
    state->supplied += take;
    return take;
}

static int resume_upload(void *userdata, curl_off_t dltotal, curl_off_t dlnow,
                         curl_off_t ultotal, curl_off_t ulnow) {
    struct upload_state *state = userdata;
    (void)dltotal;
    (void)dlnow;
    (void)ultotal;
    (void)ulnow;
    if (!state->paused) return 0;
    state->paused = false;
    state->resumed = true;
    return curl_easy_pause(state->easy, CURLPAUSE_CONT) != CURLE_OK;
}

static struct upload_result http_upload(const char *url, bool fixed_length, bool abort_after_prefix) {
    struct upload_result result = {.code = curl_global_init(CURL_GLOBAL_DEFAULT)};
    if (result.code != CURLE_OK) return result;
    CURL *easy = curl_easy_init();
    struct curl_slist *headers = curl_slist_append(NULL, "Expect:");
    struct upload_state state = {.easy = easy, .abort_after_prefix = abort_after_prefix};
    result.code = !easy ? CURLE_FAILED_INIT : !headers ? CURLE_OUT_OF_MEMORY : CURLE_OK;
    if (!result.code) result.code = curl_easy_setopt(easy, CURLOPT_URL, url);
    if (!result.code) result.code = curl_easy_setopt(easy, CURLOPT_NOSIGNAL, 1L);
    if (!result.code) result.code = curl_easy_setopt(easy, CURLOPT_TIMEOUT_MS, 3500L);
    if (!result.code) result.code = curl_easy_setopt(easy, CURLOPT_UPLOAD, 1L);
    if (!result.code) result.code = curl_easy_setopt(easy, CURLOPT_HTTPHEADER, headers);
    if (!result.code && fixed_length)
        result.code = curl_easy_setopt(easy, CURLOPT_INFILESIZE_LARGE, (curl_off_t)sizeof(upload_body));
    if (!result.code) result.code = curl_easy_setopt(easy, CURLOPT_READFUNCTION, read_upload);
    if (!result.code) result.code = curl_easy_setopt(easy, CURLOPT_READDATA, &state);
    if (!result.code) result.code = curl_easy_setopt(easy, CURLOPT_XFERINFOFUNCTION, resume_upload);
    if (!result.code) result.code = curl_easy_setopt(easy, CURLOPT_XFERINFODATA, &state);
    if (!result.code) result.code = curl_easy_setopt(easy, CURLOPT_NOPROGRESS, 0L);
    if (!result.code) result.code = curl_easy_perform(easy);
    if (easy) {
        CURLcode info = curl_easy_getinfo(easy, CURLINFO_RESPONSE_CODE, &result.status);
        if (!result.code) result.code = info;
        curl_easy_cleanup(easy);
    }
    curl_slist_free_all(headers);
    curl_global_cleanup();
    result.supplied = state.supplied;
    result.resumed = state.resumed;
    return result;
}
#endif
