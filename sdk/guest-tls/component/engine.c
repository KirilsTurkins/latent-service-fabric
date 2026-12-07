/* SPDX-License-Identifier: Apache-2.0 */
#include "probe.h"
#include "client.h"
#include "ca.h"
#include <stdlib.h>

/* Linear memory has an independent hard limit at link time. Kept sessions are
 * owned Component Model resources, each with a destructor in this instance. */
enum { MAX_SESSIONS = 8 };
static unsigned live_sessions;

struct exports_lsf_guest_tls_client_session_t {
    lsf_tls_client *client;
};

void exports_lsf_guest_tls_client_session_destructor(exports_lsf_guest_tls_client_session_t *session) {
    lsf_tls_free(session->client);
    free(session);
    --live_sessions;
}

void exports_lsf_guest_tls_client_open(probe_string_t *peer,
        exports_lsf_guest_tls_client_protocols_t versions,
        exports_lsf_guest_tls_client_result_own_session_failure_t *ret) {
    ret->is_err = true;
    ret->val.err = EXPORTS_LSF_GUEST_TLS_CLIENT_FAILURE_INVALID_INPUT;
    if (!peer->len || peer->len > 253 || versions > EXPORTS_LSF_GUEST_TLS_CLIENT_PROTOCOLS_TLS12_OR_TLS13)
        goto done;
    if (live_sessions >= MAX_SESSIONS) {
        ret->val.err = EXPORTS_LSF_GUEST_TLS_CLIENT_FAILURE_CAPACITY;
        goto done;
    }
    exports_lsf_guest_tls_client_session_t *session = malloc(sizeof(*session));
    if (!session) {
        ret->val.err = EXPORTS_LSF_GUEST_TLS_CLIENT_FAILURE_CAPACITY;
        goto done;
    }
    session->client = lsf_tls_new(peer->ptr, peer->len, ca_der, sizeof(ca_der));
    const int32_t suites[] = {0x1301, 0x1302, 0xc02b, 0xc02c, 0xc02f, 0xc030};
    if (!session->client || !lsf_tls_configure(session->client, versions + 1, suites,
                                               sizeof(suites) / sizeof(suites[0]))) {
        lsf_tls_free(session->client);
        free(session);
        ret->val.err = EXPORTS_LSF_GUEST_TLS_CLIENT_FAILURE_HANDSHAKE_FAILED;
        goto done;
    }
    ++live_sessions;
    ret->is_err = false;
    ret->val.ok = exports_lsf_guest_tls_client_session_new(session);
done:
    probe_string_free(peer);
}

void exports_lsf_guest_tls_client_method_session_queue_write(
        exports_lsf_guest_tls_client_borrow_session_t session, probe_list_u8_t *bytes,
        exports_lsf_guest_tls_client_result_void_failure_t *ret) {
    ret->is_err = !lsf_tls_queue_write(session->client, bytes->ptr, bytes->len);
    if (ret->is_err) ret->val.err = EXPORTS_LSF_GUEST_TLS_CLIENT_FAILURE_INVALID_INPUT;
    probe_list_u8_free(bytes);
}

/* Canonical post-return owns nonempty result lists. A zero-length list has
 * nothing for wit-bindgen to free, even when the BIO had a writable buffer. */
static probe_list_u8_t returned_bytes(unsigned char *buffer, size_t count) {
    if (!count) {
        free(buffer);
        buffer = NULL;
    }
    return (probe_list_u8_t){buffer, count};
}

void exports_lsf_guest_tls_client_method_session_advance(
        exports_lsf_guest_tls_client_borrow_session_t session,
        exports_lsf_guest_tls_client_operation_t action, probe_list_u8_t *encrypted,
        bool eof, uint32_t max_read, exports_lsf_guest_tls_client_result_progress_failure_t *ret) {
    unsigned char *cipher = NULL, *plain = NULL;
    ret->is_err = true;
    ret->val.err = EXPORTS_LSF_GUEST_TLS_CLIENT_FAILURE_INVALID_INPUT;
    if (encrypted->len > LSF_TLS_WINDOW || max_read > LSF_TLS_WINDOW ||
            action > EXPORTS_LSF_GUEST_TLS_CLIENT_OPERATION_CLOSE ||
            ((action == EXPORTS_LSF_GUEST_TLS_CLIENT_OPERATION_READ) != (max_read != 0)))
        goto done;

    /* Both possible results must fit before the irreversible protocol step. */
    cipher = malloc(LSF_TLS_WINDOW);
    plain = max_read ? malloc(max_read) : NULL;
    if (!cipher || (max_read && !plain)) {
        ret->val.err = EXPORTS_LSF_GUEST_TLS_CLIENT_FAILURE_CAPACITY;
        goto done;
    }
    lsf_tls_progress amount;
    enum lsf_tls_status state = lsf_tls_step(session->client, (enum lsf_tls_operation)action,
        encrypted->ptr, encrypted->len, eof, cipher, LSF_TLS_WINDOW, plain, max_read, &amount);
    if (state > LSF_TLS_PEER_CLOSED) {
        if (state == LSF_TLS_UNEXPECTED_EOF)
            ret->val.err = EXPORTS_LSF_GUEST_TLS_CLIENT_FAILURE_TRUNCATED;
        else if (state == LSF_TLS_ERROR)
            ret->val.err = action == LSF_TLS_HANDSHAKE ? EXPORTS_LSF_GUEST_TLS_CLIENT_FAILURE_HANDSHAKE_FAILED :
                                                        EXPORTS_LSF_GUEST_TLS_CLIENT_FAILURE_PROTOCOL_ERROR;
        goto done;
    }
    ret->is_err = false;
    ret->val.ok = (exports_lsf_guest_tls_client_progress_t){
        .consumed = amount.consumed, .encrypted = returned_bytes(cipher, amount.produced),
        .plaintext = returned_bytes(plain, action == LSF_TLS_READ ? amount.plaintext : 0),
        .transferred = amount.plaintext, .status = (exports_lsf_guest_tls_client_state_t)state
    };
    probe_list_u8_free(encrypted);
    return;
done:
    free(cipher);
    free(plain);
    probe_list_u8_free(encrypted);
}

void exports_lsf_guest_tls_client_method_session_protocol_version(
        exports_lsf_guest_tls_client_borrow_session_t session, probe_string_t *ret) {
    switch (lsf_tls_version(session->client)) {
    case 0x0304: probe_string_dup(ret, "TLSv1.3"); break;
    case 0x0303: probe_string_dup(ret, "TLSv1.2"); break;
    default: *ret = (probe_string_t){0}; break;
    }
}

uint32_t exports_lsf_guest_tls_client_method_session_cipher_suite(
        exports_lsf_guest_tls_client_borrow_session_t session) {
    return (uint32_t)lsf_tls_cipher(session->client);
}
