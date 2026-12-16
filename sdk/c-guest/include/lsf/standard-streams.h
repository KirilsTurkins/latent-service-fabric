/* SPDX-License-Identifier: Elastic-2.0
 * Compiler-selected invocation-local IPv4 stream subset. No DNS or ambient
 * descriptor capability is created by these declarations.
 */
#ifndef LSF_C_STANDARD_STREAMS_H
#define LSF_C_STANDARD_STREAMS_H
#if defined(LSF_C_NAMED_IPV4) && LSF_C_NAMED_IPV4
#include <lsf/named-ipv4.h>
#endif
#include <stdbool.h>
#include <stdint.h>
#include <sys/socket.h>
#include <netinet/tcp.h>
#include <sys/types.h>
#if defined(readv) || defined(writev) || defined(__lsf_c_net_readv) || defined(__lsf_c_net_writev)
#error vector I/O names are owned by the selected C stream profile
#endif
#include <sys/uio.h>
#include <unistd.h>
#include <poll.h>
#include <fcntl.h>

/* Preserve stream error facts that POSIX errno and a partial count cannot carry.
 * `code` is the exact latent:network/streams@0.1.0 error-code discriminant.
 */
struct lsf_stream_error {
    uint32_t code;
    uint32_t accepted_prefix_bytes;
    bool may_have_applied;
};
int lsf_stream_last_error(int, struct lsf_stream_error *);

/* Socket functions are not declared by the pinned WASI preview1 headers. */
int __lsf_c_net_socket(int, int, int);
int __lsf_c_net_connect(int, const struct sockaddr *, socklen_t);
int __lsf_c_net_bind(int, const struct sockaddr *, socklen_t);
int __lsf_c_net_getpeername(int, struct sockaddr *, socklen_t *);
ssize_t __lsf_c_net_send(int, const void *, size_t, int);
ssize_t __lsf_c_net_recv(int, void *, size_t, int);
ssize_t __lsf_c_net_read(int, void *, size_t);
ssize_t __lsf_c_net_write(int, const void *, size_t);
ssize_t __lsf_c_net_readv(int, const struct iovec *, int);
ssize_t __lsf_c_net_writev(int, const struct iovec *, int);
int __lsf_c_net_shutdown(int, int);
int __lsf_c_net_close(int);
int __lsf_c_net_dup(int);
int __lsf_c_net_dup2(int, int);
/* WASI preview1 omits descriptor duplication. Use the musl fcntl command. */
#ifndef F_DUPFD
#define F_DUPFD 0
#elif F_DUPFD != 0
#error incompatible F_DUPFD value for the C stream profile
#endif
#ifndef F_DUPFD_CLOEXEC
#define F_DUPFD_CLOEXEC 1030
#elif F_DUPFD_CLOEXEC != 1030
#error incompatible F_DUPFD_CLOEXEC value for the C stream profile
#endif
int __lsf_c_net_poll(struct pollfd *, nfds_t, int);
int __lsf_c_net_fcntl(int, int, ...);
int __lsf_c_net_getsockopt(int, int, int, void *, socklen_t *);
int __lsf_c_net_setsockopt(int, int, int, const void *, socklen_t);

/* WASI preview1 omits MSG_NOSIGNAL; this profile uses the same value as the
 * pinned libc's WASI preview2 header. The stream adapter never raises SIGPIPE. */
#ifndef MSG_NOSIGNAL
#define MSG_NOSIGNAL 0x4000
#elif MSG_NOSIGNAL != 0x4000
#error incompatible MSG_NOSIGNAL value for the C stream profile
#endif

#if defined(LSF_C_STREAM_NONBLOCKING) && LSF_C_STREAM_NONBLOCKING
/* WASI has no local sockets. Let sources with an unused AF_UNIX branch
 * name sun_path in the existing padding without changing the target ABI. */
#if defined(__wasm32__) && defined(__wasi__)
#include <sys/un.h>
#include <stddef.h>
struct __lsf_unix_address {
    __attribute__((aligned(__alignof__(struct sockaddr_un)))) sa_family_t sun_family;
    char sun_path[sizeof(struct sockaddr_un) - sizeof(sa_family_t)];
};
_Static_assert(sizeof(struct __lsf_unix_address) == sizeof(struct sockaddr_un), "local address size");
_Static_assert(__alignof__(struct __lsf_unix_address) == __alignof__(struct sockaddr_un), "local address alignment");
_Static_assert(offsetof(struct __lsf_unix_address, sun_family) == offsetof(struct sockaddr_un, sun_family),
               "local address family offset");
#define sockaddr_un __lsf_unix_address
#endif

/* WASI preview1 omits these names; values match the pinned musl socket ABI. */
#ifndef SO_REUSEADDR
#define SO_REUSEADDR 2
#elif defined(__wasm__) && SO_REUSEADDR != 2
#error incompatible SO_REUSEADDR value for the nonblocking C stream profile
#endif
#ifndef SO_SNDTIMEO
#define SO_SNDTIMEO 67
#elif defined(__wasm__) && SO_SNDTIMEO != 67
#error incompatible SO_SNDTIMEO value for the nonblocking C stream profile
#endif
#ifndef SO_ERROR
#define SO_ERROR 4
#elif SO_ERROR != 4
#error incompatible SO_ERROR value for the nonblocking C stream profile
#endif
#ifndef MSG_DONTWAIT
#define MSG_DONTWAIT 0x0040
#elif MSG_DONTWAIT != 0x0040
#error incompatible MSG_DONTWAIT value for the nonblocking C stream profile
#endif
#endif

/* These absent WASI declarations can be named but are never silently served. */
#ifndef POLLPRI
#define POLLPRI 0x0004
#endif
#ifndef POLLRDBAND
#define POLLRDBAND 0x0008
#endif
#ifndef POLLWRBAND
#define POLLWRBAND 0x0010
#endif
#ifndef SO_KEEPALIVE
#define SO_KEEPALIVE 9
#endif
/* The pinned 32-bit WASI libc's upstream socket constants use 66. Naming
 * this option does not enable socket timeouts: setsockopt returns ENOTSUP. */
#ifndef SO_RCVTIMEO
#define SO_RCVTIMEO 66
#elif defined(__wasm__) && SO_RCVTIMEO != 66
#error incompatible SO_RCVTIMEO value for the C stream profile
#endif
#ifndef SOL_IP
#define SOL_IP 0
#endif

#if defined(LSF_C_NAMED_IPV4) && LSF_C_NAMED_IPV4
/* Path operations on this filesystem-free profile report an unsupported operation. */
int __lsf_c_closed_rename(const char *, const char *);
int __lsf_c_closed_unlink(const char *);
#define rename __lsf_c_closed_rename
#define unlink __lsf_c_closed_unlink
#endif

#define socket __lsf_c_net_socket
#define connect __lsf_c_net_connect
#define bind __lsf_c_net_bind
#define getpeername __lsf_c_net_getpeername
#define send __lsf_c_net_send
#define recv __lsf_c_net_recv
#define read __lsf_c_net_read
#define write __lsf_c_net_write
#define readv __lsf_c_net_readv
#define writev __lsf_c_net_writev
#define shutdown __lsf_c_net_shutdown
#define close __lsf_c_net_close
#define dup __lsf_c_net_dup
#define dup2 __lsf_c_net_dup2
#define poll __lsf_c_net_poll
#define fcntl __lsf_c_net_fcntl
#define getsockopt __lsf_c_net_getsockopt
#define setsockopt __lsf_c_net_setsockopt
#endif
