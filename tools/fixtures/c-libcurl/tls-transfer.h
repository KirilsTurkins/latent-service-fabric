/* SPDX-License-Identifier: Elastic-2.0 */
#ifndef LSF_LIBCURL_TLS_TRANSFER_H
#define LSF_LIBCURL_TLS_TRANSFER_H
#include "tls-peer.h"
#include <stdio.h>
#include <string.h>

struct tls_response {
    CURLcode code;
    long status;
    size_t body_size;
    char body[16];
};

static size_t tls_body(char *data, size_t size, size_t count, void *owner) {
    struct tls_response *response = owner;
    if (size && count > (sizeof(response->body) - response->body_size) / size)
        return CURL_WRITEFUNC_ERROR;
    size_t bytes = size * count;
    memcpy(response->body + response->body_size, data, bytes);
    response->body_size += bytes;
    return bytes;
}

static struct tls_response tls_fetch(unsigned port, const struct tls_peer *peer, int follow) {
    struct tls_response response = {0};
    char url[96];
    snprintf(url, sizeof(url), "https://second.test:%u/tls", port);
    response.code = curl_global_init(CURL_GLOBAL_DEFAULT);
    if (response.code != CURLE_OK) return response;
    struct curl_slist *headers = NULL;
    CURL *easy = curl_easy_init();
    if (!easy) {
        response.code = CURLE_OUT_OF_MEMORY;
        curl_global_cleanup();
        return response;
    }
#define LSF_TLS_OPTION(name, value) do { \
    response.code = curl_easy_setopt(easy, name, value); \
    if (response.code != CURLE_OK) goto finish; \
} while (0)
    LSF_TLS_OPTION(CURLOPT_URL, url);
    response.code = verify_tls_peer(easy, peer);
    if (response.code != CURLE_OK) goto finish;
    LSF_TLS_OPTION(CURLOPT_NOSIGNAL, 1L);
    LSF_TLS_OPTION(CURLOPT_WRITEFUNCTION, tls_body);
    LSF_TLS_OPTION(CURLOPT_WRITEDATA, &response);
    if (follow) {
        headers = curl_slist_append(NULL, "Authorization: SDK-redirect-control");
        if (!headers) {
            response.code = CURLE_OUT_OF_MEMORY;
            goto finish;
        }
        LSF_TLS_OPTION(CURLOPT_HTTPHEADER, headers);
        LSF_TLS_OPTION(CURLOPT_FOLLOWLOCATION, 1L);
        LSF_TLS_OPTION(CURLOPT_MAXREDIRS, 2L);
        LSF_TLS_OPTION(CURLOPT_REDIR_PROTOCOLS_STR, "https");
    }
    response.code = curl_easy_perform(easy);
    curl_easy_getinfo(easy, CURLINFO_RESPONSE_CODE, &response.status);
finish:
#undef LSF_TLS_OPTION
    curl_easy_cleanup(easy);
    curl_slist_free_all(headers);
    curl_global_cleanup();
    return response;
}

#endif
