/* SPDX-License-Identifier: Elastic-2.0 */
#ifndef LSF_GUEST_TLS_CLIENT_H
#define LSF_GUEST_TLS_CLIENT_H
#include <stddef.h>
#include <stdint.h>

typedef struct lsf_tls_client lsf_tls_client;

enum lsf_tls_operation {
    LSF_TLS_HANDSHAKE, LSF_TLS_READ, LSF_TLS_WRITE, LSF_TLS_CLOSE
};

enum lsf_tls_status {
    LSF_TLS_DONE, LSF_TLS_NEED_INPUT, LSF_TLS_NEED_OUTPUT, LSF_TLS_PEER_CLOSED,
    LSF_TLS_UNEXPECTED_EOF, LSF_TLS_ERROR, LSF_TLS_INVALID
};

#define LSF_TLS_WINDOW 16384u
typedef struct {
    uint32_t consumed;
    uint32_t produced;
    uint32_t plaintext;
    int32_t tls_error;
} lsf_tls_progress;

/* The caller supplies its CA certificate in DER and the expected peer name.
 * Entropy and wall time come from the selected guest's platform bindings. */
lsf_tls_client *lsf_tls_new(const unsigned char *name, size_t name_len,
                            const unsigned char *ca_der, size_t ca_len);
void lsf_tls_free(lsf_tls_client *client);
/* Apply protocol and IANA suite choices before the first handshake step. */
int lsf_tls_configure(lsf_tls_client *client, unsigned versions, const int32_t *suites, size_t count);
int lsf_tls_version(const lsf_tls_client *client);
int lsf_tls_cipher(const lsf_tls_client *client);
int lsf_tls_peer_der(const lsf_tls_client *client, unsigned index, unsigned char *output, size_t capacity);

/* Keep the original write bytes stable across Mbed TLS WANT_READ/WANT_WRITE. */
int lsf_tls_queue_write(lsf_tls_client *client, const unsigned char *data, size_t len);

/* Each span is borrowed only during this call. Transport ownership and pending
 * input/output stay with the guest runtime. It must send produced bytes before
 * resuming and pass any unconsumed input on the next step. */
enum lsf_tls_status lsf_tls_step(lsf_tls_client *client, enum lsf_tls_operation op,
                                 const unsigned char *input, size_t in_len, int eof,
                                 unsigned char *output, size_t out_len,
                                 unsigned char *plaintext, size_t plain_len,
                                 lsf_tls_progress *progress);
#endif
