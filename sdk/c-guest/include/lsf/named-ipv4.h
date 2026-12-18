/* SPDX-License-Identifier: Elastic-2.0
 * Source ABI for the opt-in named IPv4 profile, on the pinned wasm32-wasi libc.
 * All source units see this definition before the libc socket declarations.
 */
#ifndef LSF_C_NAMED_IPV4_H
#define LSF_C_NAMED_IPV4_H
#if !defined(__wasm32__) || !defined(__wasi__)
#error the named IPv4 source ABI requires wasm32-wasi
#endif
#ifdef __wasilibc___struct_sockaddr_in_h
#error the named IPv4 ABI must be installed before the libc socket headers
#endif
#define __wasilibc___struct_sockaddr_in_h
#include <__typedef_sa_family_t.h>
#include <__typedef_in_port_t.h>
#include <__struct_in_addr.h>
#include <stddef.h>
#include <stdint.h>

struct __lsf_ipv4_reference {
    uint64_t high;
    uint64_t low;
};

struct sockaddr_in {
    __attribute__((aligned(__BIGGEST_ALIGNMENT__))) sa_family_t sin_family;
    in_port_t sin_port;
    struct in_addr sin_addr;
    __attribute__((aligned(16))) struct __lsf_ipv4_reference __lsf_reference;
};

#include <sys/socket.h>
_Static_assert(sizeof(struct sockaddr_in) == 32 && _Alignof(struct sockaddr_in) == 16,
               "named IPv4 address size and alignment");
_Static_assert(offsetof(struct sockaddr_in, sin_family) == 0 &&
               offsetof(struct sockaddr_in, sin_port) == 2 &&
               offsetof(struct sockaddr_in, sin_addr) == 4 &&
               offsetof(struct sockaddr_in, __lsf_reference) == 16,
               "named IPv4 address fields");
_Static_assert(sizeof(struct sockaddr_storage) >= sizeof(struct sockaddr_in) &&
               _Alignof(struct sockaddr_storage) >= _Alignof(struct sockaddr_in),
               "socket storage must hold a complete named IPv4 address");

/* Internal link between the captured resolver and the selected socket adapter. */
int __lsf_c_resolve_named_ipv4(const char *, size_t, uint16_t, uint8_t[4],
                              struct __lsf_ipv4_reference *);
#endif
