/* SPDX-License-Identifier: Elastic-2.0 */
#ifndef LSF_LIBCURL_TLS_PAIR_H
#define LSF_LIBCURL_TLS_PAIR_H
#include "tls-transfer.h"

struct tls_pair {
    struct tls_response responses[2];
    long new_connections[2];
    CURLcode outcome;
};

#define LSF_TLS_PAIR_MODES "rcfadmphnzso"
#define LSF_COOKIE_MODES "mphnzso"

static CURLcode configure_pair(CURL *easy, const struct tls_peer *peer, int enable_cookies) {
    CURLcode code = verify_tls_peer(easy, peer);
    if (!code) code = curl_easy_setopt(easy, CURLOPT_HTTP_VERSION, CURL_HTTP_VERSION_1_1);
    if (!code) code = curl_easy_setopt(easy, CURLOPT_NOSIGNAL, 1L);
    if (!code) code = curl_easy_setopt(easy, CURLOPT_WRITEFUNCTION, tls_body);
    /* An empty string starts libcurl's in-memory engine without a cookie file. */
    if (!code && enable_cookies) code = curl_easy_setopt(easy, CURLOPT_COOKIEFILE, "");
    return code;
}

/* Libcurl owns both the socket pool and the cookie store on each easy handle. */
static struct tls_pair tls_pair_fetch(unsigned port, const struct tls_peer *peer, char mode) {
    struct tls_pair result = {0};
    result.outcome = curl_global_init(CURL_GLOBAL_DEFAULT);
    if (result.outcome != CURLE_OK) return result;
    CURL *easy = curl_easy_init();
    if (!easy) {
        result.outcome = CURLE_OUT_OF_MEMORY;
        curl_global_cleanup();
        return result;
    }
#define LSF_PAIR_SET(option, value) do { \
    result.outcome = curl_easy_setopt(easy, option, value); \
    if (result.outcome != CURLE_OK) goto finish; \
} while (0)
    int enable_cookies = mode != 'o' && strchr(LSF_COOKIE_MODES, mode) != NULL;
    result.outcome = configure_pair(easy, peer, enable_cookies);
    if (result.outcome != CURLE_OK) goto finish;
    for (unsigned i = 0; i < 2; ++i) {
        const char *host = "second.test";
        if (i && (mode == 'a' || mode == 'h')) host = "redirect.test";
        if (i && mode == 'd') host = "denied.test";
        if (i && mode == 'n') {
            curl_easy_cleanup(easy);
            easy = curl_easy_init();
            if (!easy) {
                result.outcome = CURLE_OUT_OF_MEMORY;
                goto finish;
            }
            result.outcome = configure_pair(easy, peer, enable_cookies);
            if (result.outcome != CURLE_OK) goto finish;
        }
        if (i && mode == 'z') LSF_PAIR_SET(CURLOPT_COOKIELIST, "ALL");
        const char *scheme = i && mode == 's' ? "http" : "https";
        const char *path = i && mode == 'p' ? "outside" : "pool";
        char url[96];
        snprintf(url, sizeof(url), "%s://%s:%u/%s/%u", scheme, host, port, path, i + 1);
        LSF_PAIR_SET(CURLOPT_URL, url);
        LSF_PAIR_SET(CURLOPT_WRITEDATA, &result.responses[i]);
        if (i && mode == 'f') LSF_PAIR_SET(CURLOPT_FRESH_CONNECT, 1L);
        result.outcome = result.responses[i].code = curl_easy_perform(easy);
        CURLcode status = curl_easy_getinfo(easy, CURLINFO_RESPONSE_CODE, &result.responses[i].status);
        CURLcode count = curl_easy_getinfo(easy, CURLINFO_NUM_CONNECTS, &result.new_connections[i]);
        if (status != CURLE_OK || count != CURLE_OK) {
            result.outcome = status != CURLE_OK ? status : count;
            break;
        }
        if (result.outcome != CURLE_OK) break;
    }
finish:
#undef LSF_PAIR_SET
    curl_easy_cleanup(easy);
    curl_global_cleanup();
    return result;
}

static void tls_pair_summary(char *output, size_t length, const struct tls_pair *pair) {
    const struct tls_response *a = &pair->responses[0], *b = &pair->responses[1];
    snprintf(output, length, "curl-%d/%ld-%.*s-%ld/%ld-%.*s-%ld", (int)pair->outcome,
             a->status, (int)a->body_size, a->body, pair->new_connections[0],
             b->status, (int)b->body_size, b->body, pair->new_connections[1]);
}
#endif
