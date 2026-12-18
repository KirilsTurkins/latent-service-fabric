#include "request.h"
#include "message.h"

#include <ne_request.h>
#include <ne_session.h>
#include <stdio.h>
#include <string.h>

struct body {
    unsigned char data[16];
    size_t length;
};

static int receive_body(void *context, const char *data, size_t size) {
    struct body *body = context;
    if (size > sizeof(body->data) - body->length) return NE_ERROR;
    if (size) memcpy(body->data + body->length, data, size);
    body->length += size;
    return NE_OK;
}

static bool read_blocks(ne_session *session, const char *path, bool abandon, char *summary, size_t capacity) {
    static const char digits[] = "0123456789abcdef";
    ne_request *request = ne_request_create(session, "GET", path);
    int begin = ne_begin_request(request);
    int status = ne_get_status(request)->code;
    int terminal = -1, end = -1;
    char hex[33] = {0};
    size_t used = 0;
    if (begin == NE_OK) {
        char block[2];
        for (;;) {
            size_t width = abandon ? sizeof(block) - used : sizeof(block);
            ssize_t count = ne_read_response_block(request, block, width);
            if (count <= 0) {
                terminal = (int)count;
                if (count == 0) end = ne_end_request(request);
                break;
            }
            if ((size_t)count > width || used + (size_t)count > (sizeof(hex) - 1) / 2) {
                ne_close_connection(session);
                ne_request_destroy(request);
                return false;
            }
            for (ssize_t i = 0; i < count; ++i) {
                unsigned char byte = (unsigned char)block[i];
                hex[2 * used] = digits[byte >> 4];
                hex[2 * used + 1] = digits[byte & 15];
                ++used;
            }
            if (abandon && used == sizeof(block)) {
                ne_close_connection(session);
                terminal = 1;
                break;
            }
        }
    }
    snprintf(summary, capacity, "%d/%d/%d/%d/%s", begin, status, terminal, end, hex);
    ne_request_destroy(request);
    return begin == NE_OK && ((terminal == 0 && end == NE_OK) || (abandon && terminal == 1));
}

static bool streamed(char mode, ne_session *session, const char *path, char *summary, size_t capacity) {
    char first[48] = {0};
    bool ok = read_blocks(session, path, mode == 'a', first, sizeof(first));
    if (ok && mode == 'k') {
        char second[48] = {0};
        ok = read_blocks(session, "/again", false, second, sizeof(second));
        snprintf(summary, capacity, "%s+%s", first, second);
    } else {
        snprintf(summary, capacity, "%s", first);
    }
    return ok;
}

bool outside_request(char mode, unsigned port, char *summary, size_t capacity) {
    static const char digits[] = "0123456789abcdef";
    const char payload[] = {0, MESSAGE_TAG, (char)0xff, '\r'};
    const bool post = mode == 'p' || mode == 'l';
    const char path[] = {'/', mode, 0};
    struct body body = {0};
    ne_session *session = ne_session_create("http", "127.0.0.1", port);
    if (strchr("btak", mode)) {
        bool ok = streamed(mode, session, path, summary, capacity);
        ne_session_destroy(session);
        return ok;
    }
    ne_request *request = ne_request_create(session, post ? "POST" : "GET", path);
    if (post) {
        ne_set_request_flag(request, NE_REQFLAG_IDEMPOTENT, 0);
        ne_set_request_body_buffer(request, payload, sizeof(payload));
    }
    ne_add_response_body_reader(request, ne_accept_always, receive_body, &body);
    int result = ne_request_dispatch(request);
    const char *header = ne_get_response_header(request, "X-Neon-Response");
    int status = ne_get_status(request)->code;
    char hex[2 * sizeof(body.data) + 1];
    for (size_t i = 0; i < body.length; ++i) {
        hex[2 * i] = digits[body.data[i] >> 4];
        hex[2 * i + 1] = digits[body.data[i] & 15];
    }
    hex[2 * body.length] = 0;
    snprintf(summary, capacity, "%d/%d/%d/%s", result, status, header && !strcmp(header, "observed"), hex);
    ne_request_destroy(request);
    ne_session_destroy(session);
    return result == NE_OK;
}
