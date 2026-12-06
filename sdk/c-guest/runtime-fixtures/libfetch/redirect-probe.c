/* SPDX-License-Identifier: Apache-2.0 */
#include <errno.h>
#include <fetch.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "probe.h"

static unsigned auth_calls;

static int application_auth(struct url *url) {
    (void)url;
    ++auth_calls;
    return -1;
}

static const char *application_credentials(struct url *url, const char *mode) {
    auth_t original = fetchAuthMethod;
    if (!strcmp(mode, "application-user")) strcpy(url->user, "example");
    else if (!strcmp(mode, "application-password")) strcpy(url->pwd, "sample");
    else if (!strcmp(mode, "application-netrc")) url->netrcfd = 0;
    else if (!strcmp(mode, "application-auth")) fetchAuthMethod = application_auth;
    else return "unknown-mode";
    FILE *stream = fetchGet(url, "");
    int status = fetchLastErrCode, error = errno;
    fetchAuthMethod = original;
    if (stream) { fclose(stream); return "unexpected-application-credential-request"; }
    return status == FETCH_PROTO && error == ENOTSUP && auth_calls == 0
        ? "unsupported-application-credentials" : "unexpected-credential-result";
}

static const char *request(struct url *url, const char *mode, bool *ok) {
    if (!strncmp(mode, "application-", sizeof("application-") - 1))
        return application_credentials(url, mode);
    const char *flags = !strcmp(mode, "get-A") ? "A" : "";
    struct url_stat stat;
    if (!strcmp(mode, "head")) {
        if (fetchStat(url, &stat, flags) == 0) {
            *ok = stat.size == 2;
            return *ok ? "head:2" : "incorrect-final-metadata";
        }
    } else {
        FILE *file;
        if (!strcmp(mode, "post")) file = fetchReqHTTP(url, "POST", flags, NULL, NULL);
        else if (!strcmp(mode, "post-framed"))
            file = fetchReqHTTP(url, "POST", flags, "application/octet-stream", "sdk-body");
        else if (!strcmp(mode, "get") || !strcmp(mode, "get-A")) file = fetchGet(url, flags);
        else return "unknown-mode";
        if (file) {
            char bytes[3];
            size_t count = fread(bytes, 1, sizeof(bytes), file);
            bool complete = count == 2 && !memcmp(bytes, "ok", 2) && feof(file) && !ferror(file);
            int closed = fclose(file);
            *ok = complete && closed == 0;
            return *ok ? "body:ok" : "incorrect-final-body";
        }
    }
    if (fetchLastErrCode == FETCH_MOVED && errno == ENOTSUP) return "redirect-refused";
    if (fetchLastErrCode == FETCH_AUTH && errno == EACCES) return "permission-denied";
    if (fetchLastErrCode == FETCH_PROTO && errno == EINVAL) return "invalid-location";
    if (fetchLastErrCode == FETCH_FULL && errno == EFBIG) return "transfer-limit";
    if (fetchLastErrCode == FETCH_MEMORY && errno == ENOMEM) return "budget-exhausted";
    return fetchLastErrString;
}

bool exports_examples_libfetch_api_run(probe_string_t *input, probe_string_t *result,
                                      probe_string_t *error) {
    if (!input->len || input->len >= 1024 || memchr(input->ptr, 0, input->len)) {
        probe_string_free(input); probe_string_dup(error, "invalid-input"); return false;
    }
    char text[1024];
    memcpy(text, input->ptr, input->len);
    text[input->len] = 0;
    probe_string_free(input);
    char *endpoint = strchr(text, '\n');
    if (!endpoint) { probe_string_dup(error, "invalid-input"); return false; }
    *endpoint++ = 0;
    struct url *url = fetchParseURL(endpoint);
    if (!url) { probe_string_dup(error, "invalid-url"); return false; }
    char *original = strdup(url->doc);
    if (!original) { fetchFreeURL(url); probe_string_dup(error, "input-memory"); return false; }
    bool ok = false;
    const char *message = request(url, text, &ok);
    if (strcmp(original, url->doc)) { ok = false; message = "original-url-changed"; }
    probe_string_dup(ok ? result : error, message);
    free(original);
    fetchFreeURL(url);
    return ok;
}
