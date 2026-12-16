/* SPDX-License-Identifier: Elastic-2.0 */
#include "client.h"
#include <stdlib.h>
#include <string.h>
#include <mbedtls/ctr_drbg.h>
#include <mbedtls/entropy.h>
#include <mbedtls/platform_util.h>
#include <mbedtls/ssl.h>
#include <mbedtls/x509_crt.h>
#include <psa/crypto.h>

struct lsf_tls_client {
    mbedtls_ssl_context ssl;
    mbedtls_ssl_config config;
    mbedtls_x509_crt trust;
    mbedtls_ctr_drbg_context random;
    mbedtls_entropy_context entropy;
    unsigned char pending_write[LSF_TLS_WINDOW];
    size_t pending_len;
    char peer[254];
    int suites[7];
    int started, connected, sent_close, received_close, failed;
};

struct transport {
    const unsigned char *input;
    unsigned char *output;
    size_t in_len, out_len;
    int eof;
    lsf_tls_progress *progress;
};

static int receive(void *context, unsigned char *target, size_t requested) {
    struct transport *io = context;
    size_t available = io->in_len - io->progress->consumed;
    if (!available) return io->eof ? 0 : MBEDTLS_ERR_SSL_WANT_READ;
    size_t count = requested < available ? requested : available;
    memcpy(target, io->input + io->progress->consumed, count);
    io->progress->consumed += (uint32_t)count;
    return (int)count;
}

static int transmit(void *context, const unsigned char *source, size_t requested) {
    struct transport *io = context;
    size_t available = io->out_len - io->progress->produced;
    if (!available) return MBEDTLS_ERR_SSL_WANT_WRITE;
    size_t count = requested < available ? requested : available;
    memcpy(io->output + io->progress->produced, source, count);
    io->progress->produced += (uint32_t)count;
    return (int)count;
}

void lsf_tls_free(lsf_tls_client *c) {
    if (!c) return;
    mbedtls_ssl_free(&c->ssl);
    mbedtls_ssl_config_free(&c->config);
    mbedtls_x509_crt_free(&c->trust);
    mbedtls_ctr_drbg_free(&c->random);
    mbedtls_entropy_free(&c->entropy);
    mbedtls_platform_zeroize(c, sizeof(*c));
    free(c);
}

lsf_tls_client *lsf_tls_new(const unsigned char *name, size_t name_len,
                            const unsigned char *ca_der, size_t ca_len) {
    if (!name || !name_len || name_len > 253 || !ca_der || !ca_len || ca_len > 65536)
        return NULL;
    char peer[254];
    for (size_t i = 0; i < name_len; ++i) {
        if (name[i] < 33 || name[i] > 126) return NULL;
        peer[i] = (char)name[i];
    }
    peer[name_len] = 0;
    lsf_tls_client *c = calloc(1, sizeof(*c));
    if (!c) return NULL;
    mbedtls_ssl_init(&c->ssl);
    mbedtls_ssl_config_init(&c->config);
    mbedtls_x509_crt_init(&c->trust);
    mbedtls_ctr_drbg_init(&c->random);
    mbedtls_entropy_init(&c->entropy);
    if (mbedtls_x509_crt_parse_der(&c->trust, ca_der, ca_len) != 0
            || psa_crypto_init() != PSA_SUCCESS
            || mbedtls_ctr_drbg_seed(&c->random, mbedtls_entropy_func, &c->entropy, NULL, 0) != 0
            || mbedtls_ssl_config_defaults(&c->config, MBEDTLS_SSL_IS_CLIENT,
                    MBEDTLS_SSL_TRANSPORT_STREAM, MBEDTLS_SSL_PRESET_DEFAULT) != 0) {
        lsf_tls_free(c);
        return NULL;
    }
    mbedtls_ssl_conf_authmode(&c->config, MBEDTLS_SSL_VERIFY_REQUIRED);
    mbedtls_ssl_conf_min_tls_version(&c->config, MBEDTLS_SSL_VERSION_TLS1_2);
    mbedtls_ssl_conf_max_tls_version(&c->config, MBEDTLS_SSL_VERSION_TLS1_3);
    mbedtls_ssl_conf_ca_chain(&c->config, &c->trust, NULL);
    mbedtls_ssl_conf_rng(&c->config, mbedtls_ctr_drbg_random, &c->random);
    memcpy(c->peer, peer, name_len + 1);
    return c;
}

int lsf_tls_configure(lsf_tls_client *c, unsigned versions, const int32_t *suites, size_t count) {
    if (!c || c->started || !versions || versions > 3 || !suites || !count || count > 6)
        return 0;
    const int *available = mbedtls_ssl_list_ciphersuites();
    for (size_t i = 0; i < count; ++i) {
        const int *suite = available;
        while (*suite && *suite != suites[i]) ++suite;
        if (!*suite) return 0;
    }
    for (size_t i = 0; i < count; ++i) c->suites[i] = suites[i];
    c->suites[count] = 0;
    mbedtls_ssl_conf_ciphersuites(&c->config, c->suites);
    mbedtls_ssl_conf_min_tls_version(&c->config, versions & 1 ? MBEDTLS_SSL_VERSION_TLS1_2 : MBEDTLS_SSL_VERSION_TLS1_3);
    mbedtls_ssl_conf_max_tls_version(&c->config, versions & 2 ? MBEDTLS_SSL_VERSION_TLS1_3 : MBEDTLS_SSL_VERSION_TLS1_2);
    return 1;
}

int lsf_tls_version(const lsf_tls_client *c) {
    return c && c->connected ? (int)mbedtls_ssl_get_version_number(&c->ssl) : 0;
}

int lsf_tls_cipher(const lsf_tls_client *c) {
    return c && c->connected ? mbedtls_ssl_get_ciphersuite_id_from_ssl(&c->ssl) : 0;
}

int lsf_tls_peer_der(const lsf_tls_client *c, unsigned index, unsigned char *output, size_t capacity) {
    if (!c || !c->connected || index >= 16) return -1;
    const mbedtls_x509_crt *crt = mbedtls_ssl_get_peer_cert(&c->ssl);
    while (crt && index--) crt = crt->next;
    if (!crt) return 0;
    if (crt->raw.len > 65536 || !crt->raw.len) return -1;
    if (output) {
        if (capacity < crt->raw.len) return -1;
        memcpy(output, crt->raw.p, crt->raw.len);
    }
    return (int)crt->raw.len;
}

int lsf_tls_queue_write(lsf_tls_client *c, const unsigned char *data, size_t len) {
    if (!c || !c->connected || c->sent_close || c->failed || c->pending_len
            || !data || !len || len > sizeof(c->pending_write)) return 0;
    memcpy(c->pending_write, data, len);
    c->pending_len = len;
    return 1;
}

enum lsf_tls_status lsf_tls_step(lsf_tls_client *c, enum lsf_tls_operation op,
                                 const unsigned char *input, size_t in_len, int eof,
                                 unsigned char *output, size_t out_len,
                                 unsigned char *plaintext, size_t plain_len,
                                 lsf_tls_progress *progress) {
    if (!progress) return LSF_TLS_INVALID;
    memset(progress, 0, sizeof(*progress));
    if (!c || c->failed || in_len > LSF_TLS_WINDOW || out_len > LSF_TLS_WINDOW
            || plain_len > LSF_TLS_WINDOW || (in_len && !input) || (out_len && !output)
            || (op == LSF_TLS_READ && (!plaintext || !plain_len))
            || (op != LSF_TLS_HANDSHAKE && !c->connected)
            || (c->pending_len && op != LSF_TLS_WRITE)
            || (op == LSF_TLS_WRITE && (!c->pending_len || c->sent_close))
            || op < LSF_TLS_HANDSHAKE || op > LSF_TLS_CLOSE) return LSF_TLS_INVALID;
    if (op == LSF_TLS_HANDSHAKE && c->connected) return LSF_TLS_DONE;
    if (op == LSF_TLS_CLOSE && c->sent_close) return LSF_TLS_DONE;
    if (op == LSF_TLS_READ && c->received_close) return LSF_TLS_PEER_CLOSED;

    if (!c->started) {
        // Mbed TLS snapshots the negotiated-version bounds during setup.
        // Apply the application's suite/protocol selection before this point.
        int setup = mbedtls_ssl_setup(&c->ssl, &c->config);
        if (setup == 0) setup = mbedtls_ssl_set_hostname(&c->ssl, c->peer);
        if (setup != 0) {
            c->failed = 1;
            progress->tls_error = setup;
            return LSF_TLS_ERROR;
        }
        c->started = 1;
    }
    struct transport io = {input, output, in_len, out_len, eof, progress};
    mbedtls_ssl_set_bio(&c->ssl, &io, transmit, receive, NULL);
    int rc;
    switch (op) {
    case LSF_TLS_HANDSHAKE: rc = mbedtls_ssl_handshake(&c->ssl); break;
    case LSF_TLS_READ: rc = mbedtls_ssl_read(&c->ssl, plaintext, plain_len); break;
    case LSF_TLS_WRITE: rc = mbedtls_ssl_write(&c->ssl, c->pending_write, c->pending_len); break;
    default: rc = mbedtls_ssl_close_notify(&c->ssl); break;
    }
    mbedtls_ssl_set_bio(&c->ssl, NULL, NULL, NULL, NULL);
    if (rc == MBEDTLS_ERR_SSL_WANT_READ) return LSF_TLS_NEED_INPUT;
    if (rc == MBEDTLS_ERR_SSL_WANT_WRITE) return LSF_TLS_NEED_OUTPUT;
    if (rc == MBEDTLS_ERR_SSL_PEER_CLOSE_NOTIFY) {
        c->received_close = 1;
        return LSF_TLS_PEER_CLOSED;
    }
    if ((op == LSF_TLS_READ && rc == 0) || rc == MBEDTLS_ERR_SSL_CONN_EOF) {
        c->failed = 1;
        return LSF_TLS_UNEXPECTED_EOF;
    }
    if (rc < 0) {
        c->failed = 1;
        progress->tls_error = rc;
        return LSF_TLS_ERROR;
    }
    if (op == LSF_TLS_HANDSHAKE) c->connected = 1;
    if (op == LSF_TLS_CLOSE) c->sent_close = 1;
    if (op == LSF_TLS_READ || op == LSF_TLS_WRITE) progress->plaintext = (uint32_t)rc;
    if (op == LSF_TLS_WRITE) {
        mbedtls_platform_zeroize(c->pending_write, c->pending_len);
        c->pending_len = 0;
    }
    return LSF_TLS_DONE;
}
