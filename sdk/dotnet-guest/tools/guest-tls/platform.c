/* SPDX-License-Identifier: Apache-2.0 */
#include "client.h"
#include "ca.h"
#include <mbedtls/entropy.h>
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
