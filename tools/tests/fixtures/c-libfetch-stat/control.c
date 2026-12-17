/* Execute the real libfetch frontend/backend with explicit fake HTTP ports. */
#include <assert.h>
#include <errno.h>
#include <stdio.h>
#include <string.h>
#include <fetch.h>
#include "lsf/streaming.h"

static int opens, finishes, aborts, expected_method, status = 200;
static bool deny, abort_failure;
static const char *length, *expected_media, *expected_body;
static size_t written;
static const char *modified, *second_modified;
static const char *expected_condition;
static const char *expected_url = "https://example.test/item";
static bool validate_url;
static char last_url[8193];

bool latent_http_streaming_open(const latent_http_streaming_request_t *request, int *out, http_error *error) {
    opens++;
    unsigned conditions = 0;
    for (size_t i = 0; i < request->headers.len; ++i) {
        const latent_http_streaming_header_t *header = request->headers.ptr + i;
        if (header->name.len != 17 || memcmp(header->name.ptr, "if-modified-since", 17)) continue;
        ++conditions;
        assert(expected_condition && header->value.len == strlen(expected_condition));
        assert(!memcmp(header->value.ptr, expected_condition, header->value.len));
    }
    assert(conditions == (expected_condition != NULL));
    assert(request->method == expected_method && request->body_length.is_some);
    assert(request->body_length.val == (expected_body ? strlen(expected_body) : 0));
    assert(request->body_media_type.is_some == (expected_media != NULL));
    if (expected_media) {
        assert(request->body_media_type.val.len == strlen(expected_media));
        assert(!memcmp(request->body_media_type.val.ptr, expected_media, strlen(expected_media)));
    }
    assert(request->url.len < sizeof(last_url));
    memcpy(last_url, request->url.ptr, request->url.len);
    last_url[request->url.len] = 0;
    if (validate_url) {
        const char *authority = strstr(last_url, "://");
        assert(authority);
        const char *path = strchr(authority + 3, '/');
        const char *query = path ? strchr(path, '?') : NULL;
        const char *percent = path ? strchr(path, '%') : NULL;
        /* Model only the real provider's literal-fragment and encoded-path
         * rejection; percent escapes in a query remain unchanged. */
        if (strchr(last_url, '#') || (percent && (!query || percent < query))) {
            error->tag = LATENT_HTTP_STREAMING_HTTP_ERROR_INVALID_URL;
            return false;
        }
    }
    assert(!strcmp(last_url, expected_url));
    if (deny) { error->tag = LATENT_HTTP_STREAMING_HTTP_ERROR_PERMISSION_DENIED; return false; }
    *out = 17; return true;
}
bool latent_http_streaming_write(int upload, const probe_list_u8_t *bytes, http_error *error) {
    (void)error; assert(upload == 17 && expected_body);
    const size_t expected = strlen(expected_body);
    assert(written <= expected && bytes->len <= expected - written);
    assert(!memcmp(bytes->ptr, expected_body + written, bytes->len));
    written += bytes->len;
    return true;
}
bool latent_http_streaming_finish(int upload, response *out, http_error *error) {
    (void)error; assert(upload == 17); finishes++;
    assert(written == (expected_body ? strlen(expected_body) : 0));
    out->status = status; out->body = 23;
    const char *names[] = {"Content-Length", "lAsT-mOdIfIeD", "Last-Modified"};
    const char *values[] = {length, modified, second_modified};
    out->headers.ptr = calloc(3, sizeof(*out->headers.ptr));
    assert(out->headers.ptr);
    for (size_t i = 0; i < 3; ++i) {
        if (!values[i]) continue;
        latent_http_streaming_header_t *field = &out->headers.ptr[out->headers.len++];
        field->name = (probe_string_t){(uint8_t *)strdup(names[i]), strlen(names[i])};
        field->value = (probe_string_t){(uint8_t *)strdup(values[i]), strlen(values[i])};
        assert(field->name.ptr && field->value.ptr);
    }
    return true;
}
bool latent_http_streaming_read(int body, uint32_t max, optional_chunk *out, http_error *error) {
    (void)body; (void)max; (void)error; out->is_some = false; return true;
}
bool latent_http_streaming_chunk_bytes(int chunk, probe_list_u8_t *out, http_error *error) {
    (void)chunk; (void)out; (void)error; assert(!"unexpected chunk"); return false;
}
bool latent_http_streaming_abort_body(int body, http_error *error) {
    assert(body == 23); aborts++;
    if (abort_failure) { error->tag = LATENT_HTTP_STREAMING_HTTP_ERROR_UNCERTAIN; return false; }
    return true;
}

static void reset(void) {
    opens = finishes = aborts = 0; expected_method = LATENT_HTTP_STREAMING_METHOD_HEAD;
    status = 200; deny = abort_failure = validate_url = false; length = NULL; errno = 0;
    expected_media = expected_body = modified = second_modified = NULL; written = 0;
    expected_url = "https://example.test/item"; last_url[0] = 0;
}

static void request_with_media(const char *type, const char *body, const char *media) {
    reset(); expected_method = LATENT_HTTP_STREAMING_METHOD_GET;
    expected_media = media; expected_body = body;
    struct url *url = fetchParseURL("https://example.test/item");
    assert(url);
    FILE *file = fetchReqHTTP(url, "GET", "A", type, body);
    assert(file && fclose(file) == 0 && opens == 1 && finishes == 1 && aborts == 1);
    fetchFreeURL(url);
}

static void constructed_url(const char *document, int port, const char *target, bool rejected) {
    reset(); expected_method = LATENT_HTTP_STREAMING_METHOD_GET;
    validate_url = true; expected_url = target;
    struct url *url = fetchMakeURL("https", "example.test", port, document, "", "");
    assert(url && !strcmp(url->doc, document));
    FILE *file = fetchXGet(url, NULL, "A");
    assert(!strcmp(last_url, target) && !strcmp(url->doc, document));
    if (rejected) {
        assert(!file && errno == EINVAL && fetchLastErrCode == FETCH_URL);
        assert(opens == 1 && finishes == 0 && aborts == 0);
    } else {
        assert(file && fclose(file) == 0);
        assert(opens == 1 && finishes == 1 && aborts == 1);
    }
    fetchFreeURL(url);
}

static void malformed_constructed_host(const char *host, const char *old_target) {
    reset(); expected_method = LATENT_HTTP_STREAMING_METHOD_GET;
    expected_url = old_target;
    struct url *url = fetchMakeURL("https", host, 0, "/item?document=1", "", "");
    assert(url && !strcmp(url->host, host) && !strcmp(url->doc, "/item?document=1"));
    FILE *file = fetchXGet(url, NULL, "A");
    assert(!file && errno == EINVAL && fetchLastErrCode == FETCH_URL);
    assert(opens == 0 && finishes == 0 && aborts == 0);
    assert(!strcmp(url->host, host) && !strcmp(url->doc, "/item?document=1"));
    fetchFreeURL(url);
}

static void valid_constructed_host(const char *host, int port, const char *target) {
    reset(); expected_method = LATENT_HTTP_STREAMING_METHOD_GET;
    expected_url = target;
    struct url *url = fetchMakeURL("https", host, port, "/item?document=1", "", "");
    assert(url && !strcmp(url->host, host));
    FILE *file = fetchXGet(url, NULL, "A");
    assert(file && fclose(file) == 0);
    assert(opens == 1 && finishes == 1 && aborts == 1);
    assert(!strcmp(last_url, target) && !strcmp(url->host, host) &&
           !strcmp(url->doc, "/item?document=1"));
    fetchFreeURL(url);
}

int main(void) {
    const char *url = "https://example.test/item";
    struct url_stat stat;
    reset(); length = "12345";
    assert(fetchStatURL(url, &stat, "A") == 0);
    assert(stat.size == 12345 && stat.atime == 0 && stat.mtime == 0);
    assert(opens == 1 && finishes == 1 && aborts == 1);

    reset(); modified = "Sun, 06 Nov 1994 08:49:37 GMT";
    assert(fetchStatURL(url, &stat, "A") == 0 && stat.atime == INT64_C(784111777) && stat.mtime == stat.atime);
    reset(); modified = "Tue, 29 Feb 2000 00:00:00 UTC";
    expected_method = LATENT_HTTP_STREAMING_METHOD_GET;
    FILE *dated = fetchXGetURL(url, &stat, "A");
    assert(dated && stat.atime == INT64_C(951782400) && stat.mtime == stat.atime && fclose(dated) == 0);
    reset(); modified = "Fri, 01 Jan 2100 00:00:00 GMT";
    assert(fetchStatURL(url, &stat, "A") == 0 && stat.mtime == INT64_C(4102444800));
    second_modified = modified;
    assert(fetchStatURL(url, &stat, "A") == 0 && stat.mtime == 0 && stat.atime == 0);
    const char *invalid_dates[] = {"Mon, 29 Feb 1900 00:00:00 GMT", "Sun, 06 Nov 1994 24:00:01 GMT",
        "Sun, 06 Nuv 1994 08:49:37 GMT", "Sun, 06 Nov 1994 08:49:37 PST", "Sun, 06 Nov 1994 08:49:37 GMT.",
        "Sun, 06 Nov 1994 08:49:3x GMT", "Sux, 06 Nov 1994 08:49:37 GMT", ""};
    for (size_t i = 0; i < sizeof(invalid_dates) / sizeof(invalid_dates[0]); ++i) {
        reset(); modified = invalid_dates[i]; length = "19";
        assert(fetchStatURL(url, &stat, "A") == 0 && stat.size == 19 && stat.mtime == 0 && stat.atime == 0);
    }

    /* HEAD metadata is 64-bit even when wasm32 URL.length is not. */
    reset(); length = "5000000000";
    struct url *wide = fetchParseURL(url);
    assert(wide && fetchStat(wide, &stat, "A") == 0 && stat.size == INT64_C(5000000000));
    assert(wide->length == (SIZE_MAX < UINT64_C(5000000000) ? SIZE_MAX : (size_t)UINT64_C(5000000000)));
    assert(opens == 1 && finishes == 1 && aborts == 1);
    fetchFreeURL(wide);
    reset(); length = "9223372036854775807";
    assert(fetchStatURL(url, &stat, "A") == 0 && stat.size == INT64_MAX);
    reset(); length = "9223372036854775808";
    assert(fetchStatURL(url, &stat, "A") == -1 && stat.size == -1);
    assert(errno == EOVERFLOW && fetchLastErrCode == FETCH_PROTO);
    assert(opens == 1 && finishes == 1 && aborts == 1);
    length = "19";
    assert(fetchStatURL(url, &stat, "A") == 0 && stat.size == 19);
    assert(opens == 2 && finishes == 2 && aborts == 2);

    /* Upstream ignores content_type when the body pointer is NULL. */
    request_with_media("application/json", NULL, NULL);
    request_with_media("", NULL, NULL);
    request_with_media(NULL, NULL, NULL);
    request_with_media("application/json", "", "application/json");
    request_with_media("application/json", "abc", "application/json");
    char overlong_media[258];
    memset(overlong_media, 'x', sizeof(overlong_media) - 1);
    overlong_media[sizeof(overlong_media) - 1] = 0;
    request_with_media(overlong_media, NULL, NULL);
    reset(); expected_method = LATENT_HTTP_STREAMING_METHOD_GET;
    struct url *overlong_url = fetchParseURL(url);
    assert(overlong_url && !fetchReqHTTP(overlong_url, "GET", "A", overlong_media, ""));
    assert(errno == EFBIG && fetchLastErrCode == FETCH_FULL && opens == 0);
    fetchFreeURL(overlong_url);

    reset(); assert(fetchStatURL(url, &stat, "A") == 0);
    assert(stat.size == -1 && stat.atime == 0 && stat.mtime == 0 && aborts == 1);
    reset(); assert(fetchStatURL(url, NULL, "A") == 0 && aborts == 1);

    /* The actual status is never retried or turned into a transport timeout.
     * Preserve the profile's existing errno while matching libfetch categories. */
    const struct { int status, category, error; } errors[] = {
        {400, FETCH_PROTO, EIO}, {401, FETCH_AUTH, EACCES},
        {402, FETCH_AUTH, EIO}, {403, FETCH_AUTH, EACCES},
        {404, FETCH_UNAVAIL, ENOENT}, {405, FETCH_PROTO, EIO},
        {406, FETCH_PROTO, EIO}, {407, FETCH_AUTH, EIO},
        {408, FETCH_TIMEOUT, EIO}, {409, FETCH_EXISTS, EIO},
        {410, FETCH_UNAVAIL, ENOENT}, {411, FETCH_PROTO, EIO},
        {412, FETCH_SERVER, EIO}, {413, FETCH_PROTO, EIO},
        {414, FETCH_PROTO, EIO}, {415, FETCH_PROTO, EIO},
        {416, FETCH_UNAVAIL, EIO}, {417, FETCH_SERVER, EIO},
        {418, FETCH_SERVER, EIO}, {500, FETCH_SERVER, EIO},
        {501, FETCH_PROTO, EIO}, {502, FETCH_SERVER, EIO},
        {503, FETCH_TEMP, EIO}, {504, FETCH_TIMEOUT, EIO},
        {505, FETCH_PROTO, EIO}, {599, FETCH_SERVER, EIO},
    };
    for (size_t index = 0; index < sizeof(errors) / sizeof(errors[0]); ++index) {
        reset();
        status = errors[index].status;
        if (status == 404) length = "9223372036854775808";
        /* An abort failure cannot replace the first actual HTTP outcome. */
        abort_failure = status == 503;
        assert(fetchStatURL(url, &stat, "A") == -1);
        assert(fetchLastErrCode == errors[index].category);
        assert(errno == errors[index].error);
        char expected_status[32];
        snprintf(expected_status, sizeof(expected_status), "HTTP status %d", status);
        assert(strstr(fetchLastErrString, expected_status));
        assert(opens == 1 && finishes == 1 && aborts == 1);

        /* Same frontend/port, fresh explicit request; no automatic replay. */
        status = 200; abort_failure = false; length = NULL;
        assert(fetchStatURL(url, &stat, "A") == 0);
        assert(opens == 2 && finishes == 2 && aborts == 2);
    }
    reset(); expected_method = LATENT_HTTP_STREAMING_METHOD_GET;
    status = 503; abort_failure = true; length = "9223372036854775808";
    assert(!fetchXGetURL(url, &stat, "A"));
    assert(fetchLastErrCode == FETCH_TEMP && errno == EIO);
    assert(opens == 1 && finishes == 1 && aborts == 1);
    status = 200; abort_failure = false; length = NULL;
    FILE *after_error = fetchXGetURL(url, &stat, "A");
    assert(after_error && fclose(after_error) == 0);
    assert(opens == 2 && finishes == 2 && aborts == 2);

    malformed_constructed_host("example.test?changed=1",
                               "https://example.test?changed=1/item?document=1");
    malformed_constructed_host("example.test/other",
                               "https://example.test/other/item?document=1");
    malformed_constructed_host("example.test#local",
                               "https://example.test#local/item?document=1");
    malformed_constructed_host("a@example.test",
                               "https://a@example.test/item?document=1");
    malformed_constructed_host("example.test\\other",
                               "https://example.test\\other/item?document=1");
    valid_constructed_host("example.test", 8443,
                           "https://example.test:8443/item?document=1");
    valid_constructed_host("example.test:8443", 0,
                           "https://example.test:8443/item?document=1");
    valid_constructed_host("[::1]", 8443,
                           "https://[::1]:8443/item?document=1");
    valid_constructed_host("[::1]:8443", 0,
                           "https://[::1]:8443/item?document=1");
    valid_constructed_host("[2001:db8::1]", 0,
                           "https://[2001:db8::1]/item?document=1");

    reset(); status = 404;
    assert(fetchStatURL(url, &stat, "A") == -1 && errno == ENOENT && fetchLastErrCode == FETCH_UNAVAIL);
    assert(opens == 1 && finishes == 1 && aborts == 1);
    reset(); length = "12x";
    assert(fetchStatURL(url, &stat, "A") == -1 && errno == EOVERFLOW && fetchLastErrCode == FETCH_PROTO);
    assert(opens == 1 && finishes == 1 && aborts == 1);
    reset(); deny = true;
    assert(fetchStatURL(url, &stat, "A") == -1 && errno == EACCES && fetchLastErrCode == FETCH_AUTH);
    assert(opens == 1 && finishes == 0 && aborts == 0);
    reset(); abort_failure = true; length = "9";
    assert(fetchStatURL(url, &stat, "A") == -1 && errno == EIO && fetchLastErrCode == FETCH_UNKNOWN);
    assert(stat.size == -1 && aborts == 1);
    reset(); assert(fetchStatURL(url, &stat, "unsupported") == -1 && errno == ENOTSUP && opens == 0);

    reset(); expected_method = LATENT_HTTP_STREAMING_METHOD_GET; length = "12";
    FILE *file = fetchXGetURL(url, &stat, "A");
    assert(file && stat.size == 12 && fclose(file) == 0 && aborts == 1);
    constructed_url("/item?query=%23value#local", 0, "https://example.test/item?query=%23value", false);
    constructed_url("/item#", 0, "https://example.test/item", false);
    constructed_url("/item#local?ignored=1", 0, "https://example.test/item", false);
    constructed_url("/item?query=%23value", 0, "https://example.test/item?query=%23value", false);
    constructed_url("/item?query=%23value#local", 8443, "https://example.test:8443/item?query=%23value", false);
    constructed_url("/item%23encoded?query=%23value#local", 0,
                    "https://example.test/item%23encoded?query=%23value", true);

    /* The same existing provider denial remains authoritative after stripping. */
    reset(); expected_method = LATENT_HTTP_STREAMING_METHOD_GET;
    validate_url = true; deny = true;
    struct url *denied = fetchMakeURL("https", "example.test", 0, "/item#local", "", "");
    assert(denied && !fetchXGet(denied, NULL, "A") && errno == EACCES && fetchLastErrCode == FETCH_AUTH);
    assert(opens == 1 && !strcmp(last_url, "https://example.test/item") && !strcmp(denied->doc, "/item#local"));
    fetchFreeURL(denied);
    constructed_url("/item#fresh", 0, "https://example.test/item", false);

    /* Both original full-document bounds still apply before fragment removal. */
    char long_document[8194];
    for (size_t i = 0; i < 2; ++i) {
        const size_t size = i ? 8193 : 8180;
        memset(long_document, 'a', size);
        long_document[0] = '/'; long_document[1] = '#'; long_document[size] = 0;
        reset(); expected_method = LATENT_HTTP_STREAMING_METHOD_GET;
        struct url *long_url = fetchMakeURL("https", "example.test", 0, long_document, "", "");
        assert(long_url && !strcmp(long_url->doc, long_document));
        assert(!fetchXGet(long_url, NULL, "A") && errno == ENAMETOOLONG && fetchLastErrCode == FETCH_URL);
        assert(opens == 0 && !strcmp(long_url->doc, long_document));
        fetchFreeURL(long_url);
    }
    reset();
    struct url *conditional_url = fetchParseURL(url);
    assert(conditional_url);
    conditional_url->ims_time = 4102444800LL;
    expected_method = LATENT_HTTP_STREAMING_METHOD_HEAD;
    expected_condition = "Fri, 01 Jan 2100 00:00:00 GMT";
    status = 304;
    assert(fetchStat(conditional_url, &stat, "Ai") == -1);
    assert(fetchLastErrCode == FETCH_OK && !strcmp(fetchLastErrString, "Not Modified"));
    assert(opens == 1 && finishes == 1 && aborts == 1);
    expected_condition = NULL;
    status = 200;
    assert(fetchStat(conditional_url, &stat, "A") == 0);
    conditional_url->ims_time = 0;
    assert(fetchStat(conditional_url, &stat, "i") == 0);
    conditional_url->ims_time = INT64_MAX;
    assert(fetchStat(conditional_url, &stat, "i") == -1 && errno == EOVERFLOW && opens == 3);
    assert(!fetchReqHTTP(conditional_url, "POST", "i", NULL, NULL) && errno == ENOTSUP && opens == 3);
    fetchFreeURL(conditional_url);
    puts("libfetch HEAD metadata, fragment and failure controls passed (fake HTTP port)");
}
