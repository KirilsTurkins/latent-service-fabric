/* SPDX-License-Identifier: Apache-2.0 */
#ifndef LSF_LIBCURL_TLS_TRANSFER_H
#define LSF_LIBCURL_TLS_TRANSFER_H
#include <curl/curl.h>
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

static struct tls_response tls_fetch(unsigned port, int tls13, const char *pin,
                                     const void *trust, size_t trust_size,
                                     struct curl_slist *resolve) {
    struct tls_response response = {0};
    char url[96];
    snprintf(url, sizeof(url), "https://second.test:%u/tls", port);
    struct curl_blob ca = {(void *)trust, trust_size, CURL_BLOB_COPY};
    response.code = curl_global_init(CURL_GLOBAL_DEFAULT);
    if (response.code != CURLE_OK) return response;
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
    LSF_TLS_OPTION(CURLOPT_SSL_VERIFYPEER, 1L);
    LSF_TLS_OPTION(CURLOPT_SSL_VERIFYHOST, 2L);
    LSF_TLS_OPTION(CURLOPT_SSLVERSION, tls13 ?
        (long)(CURL_SSLVERSION_TLSv1_3 | CURL_SSLVERSION_MAX_TLSv1_3) :
        (long)(CURL_SSLVERSION_TLSv1_2 | CURL_SSLVERSION_MAX_TLSv1_2));
    LSF_TLS_OPTION(CURLOPT_CAINFO_BLOB, &ca);
    LSF_TLS_OPTION(CURLOPT_PINNEDPUBLICKEY, pin);
    LSF_TLS_OPTION(CURLOPT_TIMEOUT_MS, 4000L);
    LSF_TLS_OPTION(CURLOPT_NOSIGNAL, 1L);
    LSF_TLS_OPTION(CURLOPT_WRITEFUNCTION, tls_body);
    LSF_TLS_OPTION(CURLOPT_WRITEDATA, &response);
    if (resolve) LSF_TLS_OPTION(CURLOPT_RESOLVE, resolve);
    response.code = curl_easy_perform(easy);
    curl_easy_getinfo(easy, CURLINFO_RESPONSE_CODE, &response.status);
finish:
#undef LSF_TLS_OPTION
    curl_easy_cleanup(easy);
    curl_global_cleanup();
    return response;
}

#endif
