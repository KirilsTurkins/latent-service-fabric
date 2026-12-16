/* SPDX-License-Identifier: Elastic-2.0 */
#include "client.h"
#include "client-bridge.h"
#include "ca.h"

void *lsf_java_tls_new(void *name, int32_t length, int32_t versions, void *suites, int32_t count) {
    lsf_tls_client *client = lsf_tls_new(name, (size_t)length, ca_der, sizeof(ca_der));
    if (!lsf_tls_configure(client, (unsigned)versions, suites, (size_t)count)) {
        lsf_tls_free(client);
        return NULL;
    }
    return client;
}

void lsf_java_tls_free(void *client) { lsf_tls_free(client); }
int32_t lsf_java_tls_cipher(void *client) { return lsf_tls_cipher(client); }
int32_t lsf_java_tls_version(void *client) { return lsf_tls_version(client); }

int32_t lsf_java_tls_peer_der(void *client, int32_t index, void *target, int32_t size) {
    return lsf_tls_peer_der(client, (unsigned)index, target, (size_t)size);
}

int32_t lsf_java_tls_queue(void *client, void *data, int32_t length) {
    return lsf_tls_queue_write(client, data, (size_t)length);
}

int32_t lsf_java_tls_step(void *client, int32_t op, void *input, int32_t size, int32_t eof,
                          void *output, int32_t capacity, void *plain, int32_t limit, void *progress) {
    return lsf_tls_step(client, op, input, (size_t)size, eof, output, (size_t)capacity,
                        plain, (size_t)limit, progress);
}
