/* SPDX-License-Identifier: Elastic-2.0 */
#include "probe.h"
#include <mbedtls/entropy.h>
#include <mbedtls/platform_time.h>
#include <stdint.h>
#include <string.h>
#include <time.h>

int mbedtls_hardware_poll(void *context, unsigned char *output, size_t length, size_t *written) {
    (void)context;
    *written = 0;
    uint32_t count = length < 256 ? (uint32_t)length : 256;
    if (!count) return 0;
    latent_random_random_result_list_u8_random_error_t result;
    latent_random_random_bytes(count, &result);
    if (result.is_err) return MBEDTLS_ERR_ENTROPY_SOURCE_FAILED;
    if (result.val.ok.len == count && result.val.ok.ptr != NULL) {
        memcpy(output, result.val.ok.ptr, count);
        memset(result.val.ok.ptr, 0, count);
        *written = count;
    }
    probe_list_u8_free(&result.val.ok);
    return *written == count ? 0 : MBEDTLS_ERR_ENTROPY_SOURCE_FAILED;
}

mbedtls_ms_time_t mbedtls_ms_time(void) {
    return (mbedtls_ms_time_t)(latent_clock_monotonic_now_nanos() / 1000000);
}

time_t lsf_guest_tls_wall_time(time_t *target) {
    time_t now = (time_t)(latent_clock_wall_now_unix_millis() / 1000);
    if (target) *target = now;
    return now;
}
