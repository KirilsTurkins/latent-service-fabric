/* SPDX-License-Identifier: Elastic-2.0 */
#ifndef LSF_LIBCURL_HTTP_ALLOCATION_H
#define LSF_LIBCURL_HTTP_ALLOCATION_H
#include <curl/curl.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

struct allocation_reply {
    char body[5];
    size_t received;
};

static size_t allocation_body(char *data, size_t size, size_t count, void *owner) {
    struct allocation_reply *reply = owner;
    if (size && count > (sizeof(reply->body) - reply->received) / size)
        return CURL_WRITEFUNC_ERROR;
    size_t length = size * count;
    memcpy(reply->body + reply->received, data, length);
    reply->received += length;
    return length;
}

/* The caller's live source and libcurl's private copy share the same activation memory. */
static bool http_copy_under_limit(const char *url, char mode, char *out, size_t capacity) {
    const unsigned mib = mode == 'R' ? 18u : mode == 'Y' ? 4u : 8u;
    const size_t length = (size_t)mib * 1024u * 1024u;
    if (curl_global_init(CURL_GLOBAL_DEFAULT) != CURLE_OK) return false;
    CURL *easy = curl_easy_init();
    unsigned char *source = NULL;
    struct curl_slist *headers = NULL;
    struct allocation_reply reply = {0};
    bool ok = false;
    if (!easy) goto finish;
    headers = curl_slist_append(NULL, "Content-Type: application/octet-stream");
    if (!headers) goto finish;
    if (curl_easy_setopt(easy, CURLOPT_NOSIGNAL, 1L) ||
        curl_easy_setopt(easy, CURLOPT_TIMEOUT_MS, 3500L) ||
        curl_easy_setopt(easy, CURLOPT_URL, url) ||
        curl_easy_setopt(easy, CURLOPT_HTTPHEADER, headers) ||
        curl_easy_setopt(easy, CURLOPT_WRITEFUNCTION, allocation_body) ||
        curl_easy_setopt(easy, CURLOPT_WRITEDATA, &reply) ||
        curl_easy_setopt(easy, CURLOPT_POSTFIELDSIZE_LARGE, (curl_off_t)length))
        goto finish;
    source = malloc(length);
    if (!source) goto finish;
    memset(source, 0x5a, length);
    CURLcode copied = CURLE_OK;
    if (mode == 'H')
        copied = curl_easy_setopt(easy, CURLOPT_POSTFIELDS, (char *)source);
    else
        copied = curl_easy_setopt(easy, CURLOPT_COPYPOSTFIELDS, (char *)source);
    if (copied != CURLE_OK && copied != CURLE_OUT_OF_MEMORY) goto finish;

    /* Replace the pending body on this same handle before dispatching its only request. */
    char marker[4] = {'C', 0, (char)0xff, mode};
    if (curl_easy_setopt(easy, CURLOPT_POSTFIELDSIZE_LARGE, (curl_off_t)sizeof(marker)) ||
        curl_easy_setopt(easy, CURLOPT_COPYPOSTFIELDS, marker))
        goto finish;
    /* Replacing the last borrowed value ends the caller's lifetime obligation. */
    free(source);
    source = NULL;
    marker[0] = 'Z';
    CURLcode sent = curl_easy_perform(easy);
    long status = 0;
    if (curl_easy_getinfo(easy, CURLINFO_RESPONSE_CODE, &status) != CURLE_OK) goto finish;
    ok = sent == CURLE_OK && status == 201 && reply.received == sizeof(reply.body) &&
         !memcmp(reply.body, "saved", sizeof(reply.body));
    if (mode == 'H')
        snprintf(out, capacity, "held/source-%zu/send-%d/http-%ld", length, (int)sent, status);
    else
        snprintf(out, capacity, "copy-%d/source-%zu/send-%d/http-%ld", (int)copied, length, (int)sent, status);
finish:
    curl_easy_cleanup(easy);
    free(source);
    curl_slist_free_all(headers);
    curl_global_cleanup();
    return ok;
}
#endif
