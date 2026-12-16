/* SPDX-License-Identifier: Elastic-2.0 */
#ifndef LSF_LIBCURL_THREADED_HTTP_H
#define LSF_LIBCURL_THREADED_HTTP_H

#include <curl/curl.h>
#include <errno.h>
#include <pthread.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

struct root_handoff {
    pthread_mutex_t mutex;
    pthread_cond_t changed;
    bool worker_reported;
    bool root_observed;
    bool received_prefix;
};

/* The root may close only after this worker observes response bytes, or reports
 * an earlier transfer failure. Both parties stop accessing the handshake before
 * the worker destroys it. No elapsed time establishes either transition. */
static void report_root_transfer(struct root_handoff *gate, bool received_prefix) {
    if (pthread_mutex_lock(&gate->mutex) != 0) abort();
    if (!gate->worker_reported) {
        gate->received_prefix = received_prefix;
        gate->worker_reported = true;
        if (pthread_cond_signal(&gate->changed) != 0) abort();
        while (!gate->root_observed)
            if (pthread_cond_wait(&gate->changed, &gate->mutex) != 0) abort();
    }
    if (pthread_mutex_unlock(&gate->mutex) != 0) abort();
}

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
    struct root_handoff *root_handoff;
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
    if (response->root_handoff && length && response->received == length)
        report_root_transfer(response->root_handoff, response->body[0] == 'd');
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

#define ROOT_RESULT_TEMPLATE "curl-000/http-000/bytes-00/body-0/owner-0/prefix-0/spawn-?/child-0"

struct root_request {
    struct thread_response transfer;
    unsigned char *result;
    struct root_handoff gate;
};

static void *late_child(void *argument) {
    return argument;
}

static void *finish_root_request(void *argument) {
    struct root_request *pending = argument;
    struct thread_response *transfer = &pending->transfer;
    easy_worker(transfer);
    // Wake the root even when setup or delivery failed before the first byte.
    report_root_transfer(&pending->gate, false);
    bool body_matches = transfer->received == 4 && memcmp(transfer->body, "done", 4) == 0;
    pthread_t child;
    int admission = pthread_create(&child, NULL, late_child, pending);
    void *returned = NULL;
    if (admission == 0 && pthread_join(child, &returned) != 0) abort();
    curl_global_cleanup();
    char summary[sizeof(ROOT_RESULT_TEMPLATE)];
    int length = snprintf(summary, sizeof(summary),
        "curl-%03d/http-%03ld/bytes-%02zu/body-%d/owner-%d/prefix-%d/spawn-%c/child-%d",
        (int)transfer->outcome, transfer->status, transfer->received, (int)body_matches,
        (int)transfer->identity_ok, (int)pending->gate.received_prefix, admission == 0 ? 'A' : admission == EAGAIN ? 'R' : '?',
        (int)(admission == 0 && returned == pending));
    if (length != (int)sizeof(summary) - 1) abort();
    memcpy(pending->result, summary, sizeof(summary) - 1);
    if (pthread_cond_destroy(&pending->gate.changed) != 0 ||
            pthread_mutex_destroy(&pending->gate.mutex) != 0) abort();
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
    pending->transfer.root_handoff = &pending->gate;
    if (pthread_mutex_init(&pending->gate.mutex, NULL) != 0) {
        curl_global_cleanup();
        free(pending);
        return false;
    }
    if (pthread_cond_init(&pending->gate.changed, NULL) != 0) {
        pthread_mutex_destroy(&pending->gate.mutex);
        curl_global_cleanup();
        free(pending);
        return false;
    }
    pthread_t worker;
    if (pthread_create(&worker, NULL, finish_root_request, pending) != 0) {
        pthread_cond_destroy(&pending->gate.changed);
        pthread_mutex_destroy(&pending->gate.mutex);
        curl_global_cleanup();
        free(pending);
        return false;
    }
    if (pthread_mutex_lock(&pending->gate.mutex) != 0) abort();
    while (!pending->gate.worker_reported)
        if (pthread_cond_wait(&pending->gate.changed, &pending->gate.mutex) != 0) abort();
    pending->gate.root_observed = true;
    if (pthread_cond_signal(&pending->gate.changed) != 0 ||
            pthread_mutex_unlock(&pending->gate.mutex) != 0) abort();
    // The accepted worker owns all remaining storage after the root acknowledges it.
    if (join && pthread_join(worker, NULL) != 0) abort();
    return true;
}

#endif
