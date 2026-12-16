/* SPDX-License-Identifier: Elastic-2.0 */
#ifndef LSF_LIBCURL_SMTP_FIXTURE_H
#define LSF_LIBCURL_SMTP_FIXTURE_H
#include <curl/curl.h>
#include <string.h>

static const char message[] = "Subject: standard socket\r\n\r\n.first\r\nlast\r\n";

struct smtp_result {
    CURLcode code;
    long status;
    size_t bytes;
};

static size_t read_message(char *out, size_t size, size_t count, void *userdata) {
    size_t *sent = userdata;
    size_t available = sizeof(message) - 1 - *sent;
    /* libcurl specifies size == 1 here. Short application reads are supported. */
    if (size != 1) return CURL_READFUNC_ABORT;
    size_t take = available < count ? available : count;
    if (take > 7) take = 7;
    memcpy(out, message + *sent, take);
    *sent += take;
    return take;
}

struct tls_peer;
#ifdef LSF_C_GUEST_TLS
#include <stdio.h>
#include "tls-peer.h"
#endif

static struct smtp_result smtp_upload(const char *url, const struct tls_peer *peer) {
#ifndef LSF_C_GUEST_TLS
    if (peer != NULL) return (struct smtp_result){CURLE_NOT_BUILT_IN, 0, 0};
#endif
    struct smtp_result result = {curl_global_init(CURL_GLOBAL_DEFAULT), 0, 0};
    if (result.code != CURLE_OK) return result;
    CURL *easy = curl_easy_init();
    struct curl_slist *recipients = curl_slist_append(NULL, "<recipient@example.test>");
    if (!easy || !recipients) {
        result.code = CURLE_OUT_OF_MEMORY;
    } else {
        result.code = curl_easy_setopt(easy, CURLOPT_URL, url);
        if (!result.code) result.code = curl_easy_setopt(easy, CURLOPT_NOSIGNAL, 1L);
        if (!result.code) result.code = curl_easy_setopt(easy, CURLOPT_TIMEOUT_MS, 2500L);
#ifdef LSF_C_GUEST_TLS
        if (!result.code && peer) result.code = curl_easy_setopt(easy, CURLOPT_USE_SSL, (long)CURLUSESSL_ALL);
        if (!result.code && peer) result.code = verify_tls_peer(easy, peer);
#endif
        if (!result.code) result.code = curl_easy_setopt(easy, CURLOPT_MAIL_FROM, "<sender@example.test>");
        if (!result.code) result.code = curl_easy_setopt(easy, CURLOPT_MAIL_RCPT, recipients);
        if (!result.code) result.code = curl_easy_setopt(easy, CURLOPT_READFUNCTION, read_message);
        if (!result.code) result.code = curl_easy_setopt(easy, CURLOPT_READDATA, &result.bytes);
        if (!result.code) result.code = curl_easy_setopt(easy, CURLOPT_UPLOAD, 1L);
        if (!result.code) result.code = curl_easy_perform(easy);
        if (curl_easy_getinfo(easy, CURLINFO_RESPONSE_CODE, &result.status) != CURLE_OK && !result.code)
            result.code = CURLE_BAD_FUNCTION_ARGUMENT;
    }
    if (easy) curl_easy_cleanup(easy);
    curl_slist_free_all(recipients);
    curl_global_cleanup();
    return result;
}

static struct smtp_result smtp_transfer(const char *url) {
    return smtp_upload(url, NULL);
}

#ifdef LSF_C_GUEST_TLS
static struct smtp_result smtp_starttls(unsigned port, const struct tls_peer *peer) {
    char url[96];
    snprintf(url, sizeof(url), "smtp://second.test:%u/client.example.test", port);
    return smtp_upload(url, peer);
}
#endif
#endif
