/* SPDX-License-Identifier: Elastic-2.0 */
#ifndef LSF_JAVA_TLS_BRIDGE_H
#define LSF_JAVA_TLS_BRIDGE_H
#include <stdint.h>
void *lsf_java_tls_new(void *name, int32_t length, int32_t versions, void *suites, int32_t count);
void lsf_java_tls_free(void *client);
int32_t lsf_java_tls_queue(void *client, void *data, int32_t length);
int32_t lsf_java_tls_step(void *client, int32_t op, void *input, int32_t size, int32_t eof,
                          void *output, int32_t capacity, void *plain, int32_t limit, void *progress);
int32_t lsf_java_tls_version(void *client);
int32_t lsf_java_tls_peer_der(void *client, int32_t index, void *target, int32_t size);
int32_t lsf_java_tls_cipher(void *client);
#endif
