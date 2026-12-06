/* SPDX-License-Identifier: Apache-2.0 */
#ifndef LSF_LIBCURL_THREADED_HTTP_H
#define LSF_LIBCURL_THREADED_HTTP_H

#include <curl/curl.h>
#include <errno.h>
#include <pthread.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

struct thread_response {
    char url[96];
    char body[8];
    size_t received;
    long status;
    CURLcode outcome;
    pthread_t caller;
    pthread_t self;
    bool reject;
    bool identity_ok;
};

/* A callback sees its own worker, its original user pointer, and the same TLS
 * value after a real socket wait. The root does not set this pointer. */
static _Thread_local struct thread_response *active_transfer;

static size_t threaded_receive(char *bytes, size_t size, size_t count, void *owner) {
    struct thread_response *response = owner;
    if (active_transfer != response || !pthread_equal(pthread_self(), response->self)) {
        response->identity_ok = false;
        return CURL_WRITEFUNC_ERROR;
    }
    if (size && count > (sizeof(response->body) - 1 - response->received) / size)
        return CURL_WRITEFUNC_ERROR;
    size_t length = size * count;
    memcpy(response->body + response->received, bytes, length);
    response->received += length;
    return response->reject && response->received >= 4 ? CURL_WRITEFUNC_ERROR : length;
}

static void *easy_worker(void *argument) {
    struct thread_response *response = argument;
    response->self = pthread_self();
    response->identity_ok = !pthread_equal(response->self, response->caller) && active_transfer == NULL;
    active_transfer = response;
    CURL *easy = curl_easy_init();
    response->outcome = CURLE_FAILED_INIT;
    if (easy) {
        if (curl_easy_setopt(easy, CURLOPT_URL, response->url) == CURLE_OK &&
            curl_easy_setopt(easy, CURLOPT_HTTP_VERSION, (long)CURL_HTTP_VERSION_1_1) == CURLE_OK &&
            curl_easy_setopt(easy, CURLOPT_NOSIGNAL, 1L) == CURLE_OK &&
            curl_easy_setopt(easy, CURLOPT_TIMEOUT_MS, 3500L) == CURLE_OK &&
            curl_easy_setopt(easy, CURLOPT_WRITEFUNCTION, threaded_receive) == CURLE_OK &&
            curl_easy_setopt(easy, CURLOPT_WRITEDATA, response) == CURLE_OK &&
            curl_easy_setopt(easy, CURLOPT_PRIVATE, response) == CURLE_OK) {
            char *original = NULL;
            response->outcome = curl_easy_perform(easy);
            if (curl_easy_getinfo(easy, CURLINFO_RESPONSE_CODE, &response->status) != CURLE_OK ||
                curl_easy_getinfo(easy, CURLINFO_PRIVATE, &original) != CURLE_OK || (void *)original != response)
                response->identity_ok = false;
        }
        curl_easy_cleanup(easy);
    }
    if (active_transfer != response || !pthread_equal(response->self, pthread_self()))
        response->identity_ok = false;
    active_transfer = NULL;
    return response;
}

static bool threaded_http(const char *held_origin, const char *fast_origin, char mode,
                          char *summary, size_t capacity) {
    struct thread_response held = {.caller = pthread_self()}, fast = {.caller = pthread_self(), .reject = mode == 'E'};
    int held_bytes = snprintf(held.url, sizeof(held.url), "%sheld", held_origin);
    int fast_bytes = snprintf(fast.url, sizeof(fast.url), "%sfast", fast_origin);
    if (held_bytes < 0 || (size_t)held_bytes >= sizeof(held.url) ||
        fast_bytes < 0 || (size_t)fast_bytes >= sizeof(fast.url) || active_transfer != NULL)
        return false;
    if (curl_global_init(CURL_GLOBAL_DEFAULT) != CURLE_OK) return false;

    pthread_t held_thread, fast_thread;
    bool held_started = pthread_create(&held_thread, NULL, easy_worker, &held) == 0;
    bool fast_started = held_started && pthread_create(&fast_thread, NULL, easy_worker, &fast) == 0;
    void *held_result = NULL, *fast_result = NULL;
    /* Both stack records stay live through the last join, even if admission
     * refused the second worker. Returning with a live borrower is invalid. */
    if (held_started && pthread_join(held_thread, &held_result) != 0) abort();
    if (fast_started && pthread_join(fast_thread, &fast_result) != 0) abort();
    curl_global_cleanup();
    if (!fast_started || held_result != &held || fast_result != &fast ||
        !held.identity_ok || !fast.identity_ok || active_transfer != NULL)
        return false;
    int length = snprintf(summary, capacity, "fast-%d-%ld-%s/held-%d-%ld-%s",
                          (int)fast.outcome, fast.status, fast.body, (int)held.outcome, held.status, held.body);
    return length >= 0 && (size_t)length < capacity;
}

#define ROOT_RESULT_TEMPLATE "curl-000/http-000/bytes-00/body-0/owner-0/spawn-?/child-0"

struct root_request {
    struct thread_response transfer;
    unsigned char *result;
};

static void *late_child(void *argument) {
    return argument;
}

static void *finish_root_request(void *argument) {
    struct root_request *pending = argument;
    struct thread_response *transfer = &pending->transfer;
    easy_worker(transfer);
    bool body_matches = transfer->received == 4 && memcmp(transfer->body, "done", 4) == 0;
    pthread_t child;
    int admission = pthread_create(&child, NULL, late_child, pending);
    void *returned = NULL;
    if (admission == 0 && pthread_join(child, &returned) != 0) abort();
    curl_global_cleanup();
    char summary[sizeof(ROOT_RESULT_TEMPLATE)];
    int length = snprintf(summary, sizeof(summary),
        "curl-%03d/http-%03ld/bytes-%02zu/body-%d/owner-%d/spawn-%c/child-%d",
        (int)transfer->outcome, transfer->status, transfer->received, (int)body_matches,
        (int)transfer->identity_ok, admission == 0 ? 'A' : admission == EAGAIN ? 'R' : '?',
        (int)(admission == 0 && returned == pending));
    if (length != (int)sizeof(summary) - 1) abort();
    memcpy(pending->result, summary, sizeof(summary) - 1);
    free(pending);
    return NULL;
}

static bool start_root_request(const char *url, bool join, unsigned char *result) {
    struct root_request *pending = calloc(1, sizeof(*pending));
    if (!pending) return false;
    int length = snprintf(pending->transfer.url, sizeof(pending->transfer.url), "%s", url);
    if (length < 0 || (size_t)length >= sizeof(pending->transfer.url)
            || curl_global_init(CURL_GLOBAL_DEFAULT) != CURLE_OK) {
        free(pending);
        return false;
    }
    pending->transfer.caller = pthread_self();
    pending->result = result;
    pthread_t worker;
    if (pthread_create(&worker, NULL, finish_root_request, pending) != 0) {
        curl_global_cleanup();
        free(pending);
        return false;
    }
    // A returning root leaves only heap storage with the accepted worker.
    if (join && pthread_join(worker, NULL) != 0) abort();
    return true;
}

#endif
