/* SPDX-License-Identifier: GPL-2.0-only WITH Linux-syscall-note */
#ifndef LSF_KUNIT_USERSPACE_OBSERVATION_H
#define LSF_KUNIT_USERSPACE_OBSERVATION_H
#include <linux/ioctl.h>
#include <linux/types.h>

/* The boot fixture delegates a read-only descriptor for a single owner.
 * The record has the same layout on 32- and 64-bit callers. */
struct lsf_socket_observation {
    __u64 owner_generation;
    __u64 socket_generation;
    __u64 charged_bytes;
    __u32 live_allocations;
    __u32 final_frees;
    __u32 drained;
    __u32 reserved;
};

#define LSF_SOCKET_OBSERVE _IOR('L', 1, struct lsf_socket_observation)

/* Test-only output. No address, allocator handle or authority crosses here. */
#define LSF_KUNIT_STACK_BYTES (2U * 1024 * 1024)
struct lsf_provider_memory {
    __u64 stack_resident;
    __u64 roots_peak;
    __u64 tls_peak;
    __u64 dns_peak;
};
#endif
