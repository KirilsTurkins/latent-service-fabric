/* Execute the selected libfetch frontend and backend with observable HTTP ports. */
#include <assert.h>
#include <errno.h>
#include <fetch.h>
#include <stdio.h>
#include <string.h>
#include "lsf/streaming.h"

static const char first[] = "https://example.test:843/first";
static const char second[] = "https://example.test:843/second?q=%23";
static const char *location;
static unsigned opened, closed;
static int first_status, final_status;
static bool duplicate, fail_close;

bool latent_http_streaming_open(const latent_http_streaming_request_t *r, int *out, http_error *error) {
    (void)error;
    assert(opened < 2 && opened == closed);
    const char *expected = opened ? second : first;
    assert(r->method == LATENT_HTTP_STREAMING_METHOD_GET);
    assert(r->url.len == strlen(expected) && !memcmp(r->url.ptr, expected, r->url.len));
    *out = ++opened;
    return true;
}
bool latent_http_streaming_write(int upload, const probe_list_u8_t *bytes, http_error *error) {
    (void)upload; (void)bytes; (void)error;
    assert(!"empty requests do not write an upload");
    return false;
}
bool latent_http_streaming_finish(int upload, response *out, http_error *error) {
    (void)error;
    out->body = upload;
    out->status = upload == 1 ? first_status : final_status;
    if (out->status == 200 || !location) return true;
    const size_t count = duplicate ? 2 : 1;
    out->headers.ptr = calloc(count, sizeof(*out->headers.ptr));
    assert(out->headers.ptr);
    out->headers.len = count;
    for (size_t i = 0; i < count; ++i) {
        latent_http_streaming_header_t *h = &out->headers.ptr[i];
        h->name = (probe_string_t){(uint8_t *)strdup("lOCaTIOn"), 8};
        h->value = (probe_string_t){(uint8_t *)strdup(location), strlen(location)};
        assert(h->name.ptr && h->value.ptr);
    }
    return true;
}
bool latent_http_streaming_read(int body, uint32_t max, optional_chunk *out, http_error *error) {
    (void)body; (void)max; (void)error;
    out->is_some = false;
    return true;
}
bool latent_http_streaming_chunk_bytes(int owner, probe_list_u8_t *out, http_error *error) {
    (void)owner; (void)out; (void)error;
    assert(!"the redirect body must be dropped, never read");
    return false;
}
bool latent_http_streaming_abort_body(int body, http_error *error) {
    ++closed;
    assert(body == (int)closed);
    if (body == 1 && fail_close) {
        error->tag = LATENT_HTTP_STREAMING_HTTP_ERROR_UNCERTAIN;
        return false;
    }
    return true;
}

static void exercise(int status, const char *flags, const char *doc, int terminal,
                     unsigned requests, int fetch_code, int err) {
    opened = closed = 0;
    first_status = status;
    final_status = terminal;
    location = doc;
    struct url *url = fetchParseURL(first);
    assert(url);
    FILE *f = fetchGet(url, flags);
    assert(!strcmp(url->doc, "/first") && !strcmp(url->host, "example.test") && url->port == 843);
    if (fetch_code) {
        assert(!f && fetchLastErrCode == fetch_code && errno == err);
    } else {
        assert(f && fclose(f) == 0);
    }
    assert(opened == requests && closed == opened);
    fetchFreeURL(url);
}

int main(void) {
    const char *doc = "/second?q=%23#fragment";
    exercise(302, "", doc, 200, 2, 0, 0);
    exercise(301, "A", doc, 200, 2, 0, 0);
    exercise(308, "A", doc, 200, 2, 0, 0);
    exercise(307, "A", doc, 200, 1, FETCH_MOVED, ENOTSUP);
    exercise(307, "", doc, 301, 2, FETCH_MOVED, ENOTSUP);
    exercise(302, "", NULL, 200, 1, FETCH_MOVED, ENOTSUP);
    exercise(302, "", "next", 200, 1, FETCH_MOVED, ENOTSUP);
    exercise(302, "", "//example.test/second", 200, 1, FETCH_MOVED, ENOTSUP);
    exercise(302, "", "https://example.test:843/second", 200, 1, FETCH_MOVED, ENOTSUP);
    exercise(302, "", "/second\\invalid", 200, 1, FETCH_PROTO, EINVAL);
    exercise(302, "", "/second\rthird", 200, 1, FETCH_PROTO, EINVAL);
    duplicate = true;
    exercise(307, "", doc, 200, 1, FETCH_PROTO, EINVAL);
    duplicate = false;
    fail_close = true;
    exercise(302, "", doc, 200, 1, FETCH_UNKNOWN, EIO);
    fail_close = false;
    exercise(307, "", doc, 200, 2, 0, 0);
    return 0;
}
