/* SPDX-License-Identifier: Elastic-2.0 */
#ifndef LSF_LIBCURL_TLS_PEER_H
#define LSF_LIBCURL_TLS_PEER_H
#include <curl/curl.h>

struct tls_peer {
    int tls13;
    const char *pin;
    const void *trust;
    size_t trust_size;
    struct curl_slist *resolve;
};

static CURLcode verify_tls_peer(CURL *easy, const struct tls_peer *peer) {
    struct curl_blob ca = {(void *)peer->trust, peer->trust_size, CURL_BLOB_COPY};
    long version = peer->tls13 ? (long)(CURL_SSLVERSION_TLSv1_3 | CURL_SSLVERSION_MAX_TLSv1_3)
                               : (long)(CURL_SSLVERSION_TLSv1_2 | CURL_SSLVERSION_MAX_TLSv1_2);
    CURLcode code = curl_easy_setopt(easy, CURLOPT_SSL_VERIFYPEER, 1L);
    if (!code) code = curl_easy_setopt(easy, CURLOPT_SSL_VERIFYHOST, 2L);
    if (!code) code = curl_easy_setopt(easy, CURLOPT_SSLVERSION, version);
    if (!code) code = curl_easy_setopt(easy, CURLOPT_CAINFO_BLOB, &ca);
    if (!code) code = curl_easy_setopt(easy, CURLOPT_PINNEDPUBLICKEY, peer->pin);
    /* Bound the entire verified transfer, including the SMTP upgrade and final reply. */
    if (!code) code = curl_easy_setopt(easy, CURLOPT_TIMEOUT_MS, 10000L);
    if (!code && peer->resolve) code = curl_easy_setopt(easy, CURLOPT_RESOLVE, peer->resolve);
    return code;
}
#endif
