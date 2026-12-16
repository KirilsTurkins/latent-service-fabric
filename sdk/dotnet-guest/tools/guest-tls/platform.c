/* SPDX-License-Identifier: Elastic-2.0 */
#include "client.h"
#include "ca.h"
#include <mbedtls/entropy.h>
#include <mbedtls/x509_crt.h>
#include <psa/crypto.h>
#include <mbedtls/platform_time.h>
#include <stdint.h>
#include <time.h>

/* Both runtime profiles link the reviewed System.Native entropy wrapper.
 * The application world must declare RANDOM and the two clocks. */
extern int32_t __wrap_SystemNative_GetCryptographicallySecureRandomBytes(uint8_t *, int32_t);
__attribute__((import_module("latent:clock/wall@0.1.0"), import_name("now-unix-millis")))
extern uint64_t lsf_dotnet_tls_wall(void);
__attribute__((import_module("latent:clock/monotonic@0.1.0"), import_name("now-nanos")))
extern uint64_t lsf_dotnet_tls_monotonic(void);

int mbedtls_hardware_poll(void *context, unsigned char *output, size_t length, size_t *written) {
    (void)context;
    *written = 0;
    int32_t count = length < 256 ? (int32_t)length : 256;
    if (count && __wrap_SystemNative_GetCryptographicallySecureRandomBytes(output, count) != 0)
        return MBEDTLS_ERR_ENTROPY_SOURCE_FAILED;
    *written = (size_t)count;
    return 0;
}

mbedtls_ms_time_t mbedtls_ms_time(void) {
    return (mbedtls_ms_time_t)(lsf_dotnet_tls_monotonic() / 1000000);
}

time_t lsf_guest_tls_wall_time(time_t *target) {
    time_t now = (time_t)(lsf_dotnet_tls_wall() / 1000);
    if (target) *target = now;
    return now;
}

lsf_tls_client *lsf_dotnet_tls_open(const unsigned char *name, size_t length, unsigned versions) {
    static const int32_t suites[] = {0x1301, 0x1302, 0xc02b, 0xc02c, 0xc02f, 0xc030};
    lsf_tls_client *client = lsf_tls_new(name, length, ca_der, sizeof(ca_der));
    if (client && !lsf_tls_configure(client, versions, suites, sizeof(suites) / sizeof(suites[0]))) {
        lsf_tls_free(client);
        return NULL;
    }
    return client;
}

struct lsf_certificate_info {
    int32_t version, serial_offset, serial_size;
    int32_t not_before[6], not_after[6];
};

static void calendar(int32_t values[6], const mbedtls_x509_time *source) {
    values[0] = source->year;
    values[1] = source->mon;
    values[2] = source->day;
    values[3] = source->hour;
    values[4] = source->min;
    values[5] = source->sec;
}

/* Return offsets into the caller's validated DER. The parser borrows the
 * input for this call and releases all of its native storage before return. */
int lsf_dotnet_x509_parse(const unsigned char *der, size_t length, struct lsf_certificate_info *info) {
    if (!der || !info || !length || length > 65536) return 0;
    mbedtls_x509_crt cert;
    mbedtls_x509_crt_init(&cert);
    int ok = mbedtls_x509_crt_parse_der_nocopy(&cert, der, length) == 0 &&
             cert.raw.p == der && cert.raw.len == length && cert.serial.len > 0;
    if (ok) {
        size_t offset = (size_t)(cert.serial.p - der);
        ok = offset <= length && cert.serial.len <= length - offset;
        if (ok) {
            info->version = cert.version;
            info->serial_offset = (int32_t)offset;
            info->serial_size = (int32_t)cert.serial.len;
            calendar(info->not_before, &cert.valid_from);
            calendar(info->not_after, &cert.valid_to);
        }
    }
    mbedtls_x509_crt_free(&cert);
    return ok;
}

int lsf_dotnet_x509_fingerprint(const unsigned char *der, size_t length, unsigned bits,
                                unsigned char *result, size_t capacity) {
    if (!der || !length || length > 65536 || !result) return 0;
    psa_algorithm_t algorithm;
    switch (bits) {
    case 256: algorithm = PSA_ALG_SHA_256; break;
    case 384: algorithm = PSA_ALG_SHA_384; break;
    default: return 0;
    }
    size_t written = 0;
    return capacity == bits / 8 && psa_crypto_init() == PSA_SUCCESS &&
           psa_hash_compute(algorithm, der, length, result, capacity, &written) == PSA_SUCCESS &&
           written == capacity;
}
