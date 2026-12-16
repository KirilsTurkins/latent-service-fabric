/* SPDX-License-Identifier: Elastic-2.0 */
#include <stddef.h>
#include <stdint.h>
#include <stdlib.h>
#include <time.h>
#include <unistd.h>
#include <mbedtls/entropy.h>
#include <mbedtls/platform_time.h>

/* getentropy is limited to 256 bytes on both the reference libc and the
 * standard guest profile. Mbed TLS accepts a partial sample per poll. */
int mbedtls_hardware_poll(void *context, unsigned char *output,
                          size_t length, size_t *written) {
    (void)context;
    *written = 0;
    size_t count = length < 256 ? length : 256;
    if (count && getentropy(output, count) != 0)
        return MBEDTLS_ERR_ENTROPY_SOURCE_FAILED;
    *written = count;
    return 0;
}

mbedtls_ms_time_t mbedtls_ms_time(void) {
    struct timespec now;
    if (clock_gettime(CLOCK_MONOTONIC, &now) != 0 || now.tv_sec < 0 ||
        now.tv_nsec < 0 || now.tv_nsec >= 1000000000L ||
        (uint64_t)now.tv_sec > (INT64_MAX - now.tv_nsec / 1000000) / 1000)
        abort();
    return (mbedtls_ms_time_t)now.tv_sec * 1000 + now.tv_nsec / 1000000;
}
