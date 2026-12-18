/* SPDX-License-Identifier: Elastic-2.0
 * A bounded, invocation-local POSIX subset over the existing stream provider.
 * The selected profile implements numeric IPv4 sockets. Nonblocking calls
 * require the optional companion on the same scoped stream provider.
 */
#include "probe.h"
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <netinet/in.h>
#include <stdarg.h>
#include <stdbool.h>
#include <stdint.h>
#include <string.h>
#include <poll.h>
#include <sys/select.h>
#include <sys/socket.h>
#include <sys/types.h>
#include <time.h>

#include <lsf/standard-streams.h>

enum { FIRST_FD = 3, SLOT_COUNT = 8, MAX_TRANSFER = 16384, MAX_INACTIVE_POLL_FDS = 64,
       MAX_VECTOR_IOVECS = 16, MAX_VECTOR_TRANSFER = 4096 };

/* Static storage belongs to this component instance's charged linear memory.
 * Descriptor aliases share one open socket, including its in-flight call.
 * The final reference holds its socket slot until the provider returns.
 */
struct stream_socket {
    unsigned references;
    bool busy;
    bool has_connection;
#if defined(LSF_C_STREAM_NONBLOCKING) && LSF_C_STREAM_NONBLOCKING
    bool nonblocking;
    bool connecting;
    int socket_error;
    latent_network_nonblocking_streams_own_connect_attempt_t attempt;
#endif
    bool write_shut;
    bool failed;
    bool has_error;
    struct in_addr peer_address;
    in_port_t peer_port;
    latent_network_streams_own_connection_t connection;
    latent_network_streams_stream_error_t last_error;
};
static struct stream_socket sockets[SLOT_COUNT];
struct fd_entry {
    struct stream_socket *socket;
    bool close_on_exec;
};
static struct fd_entry descriptors[SLOT_COUNT];

static int fail(int code) { errno = code; return -1; }

#if defined(LSF_C_NAMED_IPV4) && LSF_C_NAMED_IPV4
int __lsf_c_closed_rename(const char *old_path, const char *new_path) {
    (void)old_path;
    (void)new_path;
    return fail(ENOTSUP);
}

int __lsf_c_closed_unlink(const char *path) {
    (void)path;
    return fail(ENOTSUP);
}
#endif

static struct stream_socket *find_descriptor(int fd) {
    if (fd < FIRST_FD || fd >= FIRST_FD + SLOT_COUNT) return NULL;
    return descriptors[fd - FIRST_FD].socket;
}

static int error_number(latent_network_streams_error_code_t code) {
    switch (code) {
    case LATENT_NETWORK_STREAMS_ERROR_CODE_INVALID_INPUT: return EINVAL;
    case LATENT_NETWORK_STREAMS_ERROR_CODE_INVALID_STATE: return EIO;
    case LATENT_NETWORK_STREAMS_ERROR_CODE_UNSUPPORTED: return ENOTSUP;
    case LATENT_NETWORK_STREAMS_ERROR_CODE_DENIED: return EACCES;
    case LATENT_NETWORK_STREAMS_ERROR_CODE_REVOKED: return ESTALE;
    case LATENT_NETWORK_STREAMS_ERROR_CODE_EXHAUSTED: return ENOBUFS;
    case LATENT_NETWORK_STREAMS_ERROR_CODE_TIMEOUT: return ETIMEDOUT;
    case LATENT_NETWORK_STREAMS_ERROR_CODE_CANCELLED: return ECANCELED;
    default: return EIO;
    }
}

static void record_failure(struct stream_socket *slot, latent_network_streams_stream_error_t error) {
    slot->last_error = error;
    slot->has_error = true;
    slot->failed = true;
}

static int failed_call(struct stream_socket *slot, latent_network_streams_stream_error_t error) {
    record_failure(slot, error);
    slot->busy = false;
    return fail(error_number(error.code));
}

int lsf_stream_last_error(int fd, struct lsf_stream_error *out) {
    struct stream_socket *slot = find_descriptor(fd);
    if (!slot) return fail(EBADF);
    if (!out) return fail(EINVAL);
    if (!slot->has_error) return fail(ENOENT);
    *out = (struct lsf_stream_error) {
        .code = slot->last_error.code,
        .accepted_prefix_bytes = slot->last_error.accepted_prefix_bytes,
        .may_have_applied = slot->last_error.may_have_applied,
    };
    return 0;
}

static latent_network_streams_borrow_connection_t borrow(struct stream_socket *slot) {
    return latent_network_streams_borrow_connection(slot->connection);
}

static struct stream_socket *ready_descriptor(int fd) {
    struct stream_socket *slot = find_descriptor(fd);
    if (!slot) { errno = EBADF; return NULL; }
    if (slot->busy) { errno = EBUSY; return NULL; }
    if (!slot->has_connection) { errno = ENOTCONN; return NULL; }
    if (slot->failed) { errno = EIO; return NULL; }
    return slot;
}

#if defined(LSF_C_STREAM_NONBLOCKING) && LSF_C_STREAM_NONBLOCKING
enum attempt_state { ATTEMPT_ERROR = -1, ATTEMPT_PENDING, ATTEMPT_READY, ATTEMPT_FAILED };

/* The caller owns the slot across both guarded imports. Finishing consumes
 * the original connect attempt on either outcome and never opens a socket. */
static enum attempt_state refresh_attempt(struct stream_socket *slot) {
    latent_network_nonblocking_streams_connect_status_t status;
    latent_network_streams_stream_error_t error;
    if (!latent_network_nonblocking_streams_get_connect_status(
            latent_network_nonblocking_streams_borrow_connect_attempt(slot->attempt), &status, &error)) {
        latent_network_nonblocking_streams_connect_attempt_drop_own(slot->attempt);
        slot->connecting = false;
        record_failure(slot, error);
        return (enum attempt_state)fail(error_number(error.code));
    }
    if (status.tag == LATENT_NETWORK_NONBLOCKING_STREAMS_CONNECT_STATUS_PENDING)
        return ATTEMPT_PENDING;
    slot->connecting = false;
    if (!latent_network_nonblocking_streams_finish_connect(slot->attempt, &slot->connection, &error)) {
        record_failure(slot, error);
        if (status.tag == LATENT_NETWORK_NONBLOCKING_STREAMS_CONNECT_STATUS_FAILED &&
            status.val.failed.code == error.code) {
            slot->socket_error = error_number(error.code);
            return ATTEMPT_FAILED;
        }
        return (enum attempt_state)fail(error_number(error.code));
    }
    slot->has_connection = true;
    return ATTEMPT_READY;
}
#endif

static int free_fd(int minimum) {
    for (int fd = minimum < FIRST_FD ? FIRST_FD : minimum; fd < FIRST_FD + SLOT_COUNT; ++fd)
        if (!descriptors[fd - FIRST_FD].socket) return fd;
    return fail(EMFILE);
}

int __lsf_c_net_socket(int domain, int type, int protocol) {
    if (domain != AF_INET) return fail(EAFNOSUPPORT);
#if defined(LSF_C_STREAM_NONBLOCKING) && LSF_C_STREAM_NONBLOCKING
    bool nonblocking = (type & SOCK_NONBLOCK) != 0;
    type &= ~SOCK_NONBLOCK;
#endif
    bool close_on_exec = type == (SOCK_STREAM | SOCK_CLOEXEC);
    if ((type != SOCK_STREAM && !close_on_exec) || (protocol != 0 && protocol != IPPROTO_TCP))
        return fail(ENOTSUP);
    int fd = free_fd(FIRST_FD);
    if (fd < 0) return -1;
    for (int index = 0; index < SLOT_COUNT; ++index) {
        struct stream_socket *slot = &sockets[index];
        if (!slot->references) {
            *slot = (struct stream_socket){ .references = 1 };
            descriptors[fd - FIRST_FD] = (struct fd_entry){slot, close_on_exec};
#if defined(LSF_C_STREAM_NONBLOCKING) && LSF_C_STREAM_NONBLOCKING
            slot->nonblocking = nonblocking;
#endif
            return fd;
        }
    }
    return fail(EMFILE);
}

static int duplicate_at_least(struct stream_socket *socket, int minimum, bool close_on_exec) {
    if (minimum < 0 || minimum >= FIRST_FD + SLOT_COUNT) return fail(EINVAL);
    if (socket->busy) return fail(EBUSY);
    int target = free_fd(minimum);
    if (target < 0) return -1;
    ++socket->references;
    descriptors[target - FIRST_FD] = (struct fd_entry){socket, close_on_exec};
    return target;
}

int __lsf_c_net_dup(int fd) {
    struct stream_socket *socket = find_descriptor(fd);
    return socket ? duplicate_at_least(socket, FIRST_FD, false) : fail(EBADF);
}

int __lsf_c_net_fcntl(int fd, int command, ...) {
    struct stream_socket *slot = find_descriptor(fd);
    if (!slot) return fail(EBADF);
    if (command == F_GETFL) {
#if defined(LSF_C_STREAM_NONBLOCKING) && LSF_C_STREAM_NONBLOCKING
        if (slot->nonblocking) return O_RDWR | O_NONBLOCK;
#endif
        return O_RDWR;
    }
    if (command == F_DUPFD || command == F_DUPFD_CLOEXEC) {
        va_list arguments;
        va_start(arguments, command);
        int minimum = va_arg(arguments, int);
        va_end(arguments);
        return duplicate_at_least(slot, minimum, command == F_DUPFD_CLOEXEC);
    }
    if (command == F_GETFD) return descriptors[fd - FIRST_FD].close_on_exec ? FD_CLOEXEC : 0;
    if (command == F_SETFL) {
        va_list arguments;
        va_start(arguments, command);
        int flags = va_arg(arguments, int);
        va_end(arguments);
#if defined(LSF_C_STREAM_NONBLOCKING) && LSF_C_STREAM_NONBLOCKING
        if (slot->busy) return fail(EBUSY);
        if ((flags & ~O_NONBLOCK) != 0 && (flags & ~O_NONBLOCK) != O_RDWR) return fail(ENOTSUP);
        slot->nonblocking = (flags & O_NONBLOCK) != 0;
#else
        if (flags != 0 && flags != O_RDWR) return fail(ENOTSUP);
#endif
        return 0;
    }
    if (command == F_SETFD) {
        va_list arguments;
        va_start(arguments, command);
        int flags = va_arg(arguments, int);
        va_end(arguments);
        if (flags & ~FD_CLOEXEC) return fail(ENOTSUP);
        descriptors[fd - FIRST_FD].close_on_exec = (flags & FD_CLOEXEC) != 0;
        return 0;
    }
    return fail(ENOTSUP);
}

int __lsf_c_net_getsockopt(int fd, int level, int option, void *value, socklen_t *length) {
    struct stream_socket *slot = find_descriptor(fd);
    if (!slot) return fail(EBADF);
    bool fixed_nodelay = level == IPPROTO_TCP && option == TCP_NODELAY;
    bool supported = fixed_nodelay || (level == SOL_SOCKET && option == SO_TYPE);
#if defined(LSF_C_STREAM_NONBLOCKING) && LSF_C_STREAM_NONBLOCKING
    supported = supported || (level == SOL_SOCKET && option == SO_ERROR);
#endif
    if (!supported) return fail(ENOTSUP);
    if (!length) return fail(EINVAL);
    socklen_t copied = *length < sizeof(int) ? *length : sizeof(int);
    if (copied && !value) return fail(EINVAL);
    int result = fixed_nodelay ? 1 : SOCK_STREAM;
#if defined(LSF_C_STREAM_NONBLOCKING) && LSF_C_STREAM_NONBLOCKING
    if (level == SOL_SOCKET && option == SO_ERROR) {
        if (slot->busy) return fail(EBUSY);
        if (slot->connecting) {
            slot->busy = true;
            enum attempt_state state = refresh_attempt(slot);
            slot->busy = false;
            if (state == ATTEMPT_ERROR) return -1;
        }
        result = slot->socket_error;
        slot->socket_error = 0;
    }
#endif
    if (copied) memcpy(value, &result, copied);
    *length = copied;
    return 0;
}

int __lsf_c_net_setsockopt(int fd, int level, int option, const void *value, socklen_t length) {
    if (!find_descriptor(fd)) return fail(EBADF);
    if (level != IPPROTO_TCP || option != TCP_NODELAY) return fail(ENOTSUP);
    if (!value || length < sizeof(int)) return fail(EINVAL);
    int enabled;
    memcpy(&enabled, value, sizeof(enabled));
    /* The installed TCP provider sets this before exposing every connection. */
    return enabled ? 0 : fail(ENOTSUP);
}

#if defined(LSF_C_NAMED_IPV4) && LSF_C_NAMED_IPV4
#include <netdb.h>

int __lsf_c_resolve_named_ipv4(const char *host, size_t length, uint16_t port, uint8_t bytes[4],
                              struct __lsf_ipv4_reference *reference) {
    probe_string_t name = { .ptr = (uint8_t *)host, .len = length };
    latent_network_named_ipv4_addresses_resolved_ipv4_t resolved;
    latent_network_streams_stream_error_t fault;
    if (!latent_network_named_ipv4_addresses_resolve(&name, port, &resolved, &fault)) {
        if (fault.code == LATENT_NETWORK_STREAMS_ERROR_CODE_TIMEOUT ||
            fault.code == LATENT_NETWORK_STREAMS_ERROR_CODE_EXHAUSTED) return EAI_AGAIN;
        if (fault.code == LATENT_NETWORK_STREAMS_ERROR_CODE_INVALID_INPUT ||
            fault.code == LATENT_NETWORK_STREAMS_ERROR_CODE_DENIED ||
            fault.code == LATENT_NETWORK_STREAMS_ERROR_CODE_DNS_FAILED) return EAI_NONAME;
        errno = error_number(fault.code);
        return EAI_SYSTEM;
    }
    if (!resolved.reference.high || !resolved.reference.low) return EAI_FAIL;
    for (unsigned index = 0; index < 4; ++index)
        bytes[index] = (uint8_t)(resolved.address >> (24u - 8u * index));
    reference->high = resolved.reference.high;
    reference->low = resolved.reference.low;
    return 0;
}
#endif

/* Format the actual address for independently authorized numeric connections. */
static size_t decimal_octet(char *out, uint8_t value) {
    size_t length = 0;
    if (value >= 100) out[length++] = (char)('0' + value / 100);
    if (value >= 10) out[length++] = (char)('0' + (value / 10) % 10);
    out[length++] = (char)('0' + value % 10);
    return length;
}

int __lsf_c_net_connect(int fd, const struct sockaddr *address, socklen_t length) {
    struct stream_socket *slot = find_descriptor(fd);
    if (!slot) return fail(EBADF);
    if (slot->busy) return fail(EBUSY);
#if defined(LSF_C_STREAM_NONBLOCKING) && LSF_C_STREAM_NONBLOCKING
    if (slot->connecting) {
        slot->busy = true;
        enum attempt_state state = refresh_attempt(slot);
        slot->busy = false;
        if (state == ATTEMPT_ERROR) return -1;
        if (state == ATTEMPT_PENDING) return fail(EALREADY);
        if (state == ATTEMPT_FAILED) return fail(slot->socket_error);
    }
#endif
    if (slot->has_connection) return fail(EISCONN);
    if (slot->failed) return fail(EIO);
    if (!address || length < sizeof(struct sockaddr_in)) return fail(EINVAL);
    struct sockaddr_in input;
    memcpy(&input, address, sizeof(input));
    if (input.sin_family != AF_INET) return fail(EAFNOSUPPORT);
    uint8_t octets[4], port_bytes[2];
    memcpy(octets, &input.sin_addr, sizeof(octets));
    memcpy(port_bytes, &input.sin_port, sizeof(port_bytes));
    uint16_t port = (uint16_t)((uint16_t)port_bytes[0] * 256u + port_bytes[1]);
    if (!port) return fail(EINVAL);
#if defined(LSF_C_NAMED_IPV4) && LSF_C_NAMED_IPV4
    bool named = input.__lsf_reference.high || input.__lsf_reference.low;
    if (named && (!input.__lsf_reference.high || !input.__lsf_reference.low)) return fail(EINVAL);
    latent_network_named_ipv4_addresses_resolved_ipv4_t resolved = {
        .address = ((uint32_t)octets[0] << 24) | ((uint32_t)octets[1] << 16) |
                   ((uint32_t)octets[2] << 8) | octets[3],
        .reference = { .high = input.__lsf_reference.high, .low = input.__lsf_reference.low },
    };
#endif
    char host[15]; size_t used = 0;
    for (unsigned index = 0; index < 4; ++index) {
        if (index) host[used++] = '.';
        used += decimal_octet(host + used, octets[index]);
    }
    latent_network_streams_connect_request_t request = {
        .host = { .ptr = (uint8_t *)host, .len = used },
        .port = port, .transport = LATENT_NETWORK_STREAMS_TRANSPORT_TCP,
        .timeout_millis = { .is_some = false },
    };
    latent_network_streams_own_connection_t connection;
    latent_network_streams_stream_error_t error;
    slot->busy = true;
#if defined(LSF_C_STREAM_NONBLOCKING) && LSF_C_STREAM_NONBLOCKING
    if (slot->nonblocking) {
        bool started =
#if defined(LSF_C_NAMED_IPV4) && LSF_C_NAMED_IPV4
            named ? latent_network_named_ipv4_addresses_begin_connect(&resolved, port, &slot->attempt, &error) :
#endif
            latent_network_nonblocking_streams_begin_connect(&request, &slot->attempt, &error);
        if (!started) return failed_call(slot, error);
        slot->connecting = true;
        slot->peer_address = input.sin_addr;
        slot->peer_port = input.sin_port;
        enum attempt_state state = refresh_attempt(slot);
        slot->busy = false;
        if (state == ATTEMPT_PENDING) return fail(EINPROGRESS);
        if (state == ATTEMPT_FAILED) return fail(slot->socket_error);
        return state == ATTEMPT_READY ? 0 : -1;
    }
#endif
    bool connected =
#if defined(LSF_C_NAMED_IPV4) && LSF_C_NAMED_IPV4
        named ? latent_network_named_ipv4_addresses_connect(&resolved, port, &connection, &error) :
#endif
        latent_network_streams_connect(&request, &connection, &error);
    if (!connected) return failed_call(slot, error);
    slot->connection = connection;
    slot->peer_address = input.sin_addr;
    slot->peer_port = input.sin_port;
    slot->has_connection = true;
    slot->busy = false;
    return 0;
}

int __lsf_c_net_getpeername(int fd, struct sockaddr *address, socklen_t *length) {
    struct stream_socket *slot = find_descriptor(fd);
    if (!slot) return fail(EBADF);
    if (!slot->has_connection) return fail(ENOTCONN);
    if (slot->failed) return fail(EIO);
    if (!length) return fail(EFAULT);
    if (*length > INT_MAX) return fail(EINVAL);

    /* A confirmed numeric connection owns these fields for the descriptor's
     * lifetime. Caller-supplied sockaddr padding is never retained. */
    struct sockaddr_in peer;
    memset(&peer, 0, sizeof(peer));
    peer.sin_family = AF_INET;
    peer.sin_addr = slot->peer_address;
    peer.sin_port = slot->peer_port;
    socklen_t copied = *length < sizeof(peer) ? *length : sizeof(peer);
    *length = sizeof(peer);
    if (copied && !address) return fail(EFAULT);
    if (copied) memcpy(address, &peer, copied);
    return 0;
}

int __lsf_c_net_bind(int fd, const struct sockaddr *address, socklen_t length) {
    (void)address; (void)length;
    if (!find_descriptor(fd)) return fail(EBADF);
    return fail(ENOTSUP);
}

ssize_t __lsf_c_net_send(int fd, const void *buffer, size_t length, int flags) {
    struct stream_socket *slot = ready_descriptor(fd);
    if (!slot) return -1;
    /* This adapter never raises SIGPIPE; NOSIGNAL needs no new action. */
#if defined(LSF_C_STREAM_NONBLOCKING) && LSF_C_STREAM_NONBLOCKING
    if (flags & ~(MSG_NOSIGNAL | MSG_DONTWAIT)) return fail(ENOTSUP);
#else
    if (flags & ~MSG_NOSIGNAL) return fail(ENOTSUP);
#endif
    if (slot->write_shut) return fail(EPIPE);
    if (!length) return 0;
    if (!buffer) return fail(EINVAL);
    if (length > MAX_TRANSFER) length = MAX_TRANSFER;
    probe_list_u8_t input = { .ptr = (uint8_t *)buffer, .len = length };
    latent_network_streams_stream_error_t error;
    uint32_t written = 0;
    slot->busy = true;
    bool ok;
#if defined(LSF_C_STREAM_NONBLOCKING) && LSF_C_STREAM_NONBLOCKING
    if (slot->nonblocking || (flags & MSG_DONTWAIT)) {
        latent_network_nonblocking_streams_write_result_t result;
        ok = latent_network_nonblocking_streams_try_write(borrow(slot), &input, &result, &error);
        if (ok && result.tag == LATENT_NETWORK_NONBLOCKING_STREAMS_WRITE_RESULT_WOULD_BLOCK) {
            slot->busy = false;
            return fail(EAGAIN);
        }
        if (ok) written = result.val.written;
    } else
#endif
    {
        ok = latent_network_streams_write(borrow(slot), &input, NULL, &written, &error);
    }
    if (!ok) {
        int failure = failed_call(slot, error);
        if (error.accepted_prefix_bytes > 0 && error.accepted_prefix_bytes <= length)
            return (ssize_t)error.accepted_prefix_bytes;
        return failure;
    }
    slot->busy = false;
    if (written == 0 || written > length) { slot->failed = true; return fail(EIO); }
    return (ssize_t)written;
}

ssize_t __lsf_c_net_recv(int fd, void *buffer, size_t length, int flags) {
    struct stream_socket *slot = ready_descriptor(fd);
    if (!slot) return -1;
#if defined(LSF_C_STREAM_NONBLOCKING) && LSF_C_STREAM_NONBLOCKING
    if (flags & ~MSG_DONTWAIT) return fail(ENOTSUP);
#else
    if (flags != 0) return fail(ENOTSUP);
#endif
    if (!length) return 0;
    if (!buffer) return fail(EINVAL);
    if (length > MAX_TRANSFER) length = MAX_TRANSFER;
    latent_network_streams_stream_error_t error;
    latent_network_streams_option_own_chunk_t chunk;
    slot->busy = true;
#if defined(LSF_C_STREAM_NONBLOCKING) && LSF_C_STREAM_NONBLOCKING
    if (slot->nonblocking || (flags & MSG_DONTWAIT)) {
        latent_network_nonblocking_streams_read_result_t result;
        if (!latent_network_nonblocking_streams_try_read(borrow(slot), (uint32_t)length, &result, &error))
            return failed_call(slot, error);
        if (result.tag == LATENT_NETWORK_NONBLOCKING_STREAMS_READ_RESULT_WOULD_BLOCK) {
            slot->busy = false;
            return fail(EAGAIN);
        }
        chunk.is_some = result.tag == LATENT_NETWORK_NONBLOCKING_STREAMS_READ_RESULT_BYTES;
        if (chunk.is_some) chunk.val = result.val.bytes;
    } else
#endif
    if (!latent_network_streams_read(borrow(slot), (uint32_t)length, NULL, &chunk, &error))
        return failed_call(slot, error);
    if (!chunk.is_some) { slot->busy = false; return 0; }
    probe_list_u8_t bytes = {0};
    bool copied = latent_network_streams_chunk_bytes(latent_network_streams_borrow_chunk(chunk.val), &bytes, &error);
    if (!copied) {
        latent_network_streams_chunk_drop_own(chunk.val);
        return failed_call(slot, error);
    }
    if (!bytes.ptr || bytes.len == 0 || bytes.len > length) {
        probe_list_u8_free(&bytes);
        latent_network_streams_chunk_drop_own(chunk.val);
        slot->failed = true; slot->busy = false;
        return fail(EIO);
    }
    size_t count = bytes.len;
    memcpy(buffer, bytes.ptr, count);
    probe_list_u8_free(&bytes);
    latent_network_streams_chunk_drop_own(chunk.val);
    slot->busy = false;
    return (ssize_t)count;
}

ssize_t __lsf_c_net_read(int fd, void *buffer, size_t length) {
    return __lsf_c_net_recv(fd, buffer, length, 0);
}

#if defined(LSF_C_STREAM_STDIO) && LSF_C_STREAM_STDIO
/* Only the combined profile links the existing bounded log-backed stdio. */
extern ssize_t net_stdio_write(int, const void *, size_t) __asm__("write");
#endif
ssize_t __lsf_c_net_write(int fd, const void *buffer, size_t length) {
#if defined(LSF_C_STREAM_STDIO) && LSF_C_STREAM_STDIO
    if (fd == 1 || fd == 2) return net_stdio_write(fd, buffer, length);
#endif
    return __lsf_c_net_send(fd, buffer, length, 0);
}

/* Validate and snapshot all vectors before any provider operation. The
 * temporary bytes and descriptors stay on the original charged C stack. */
static int vector_range(const void *pointer,size_t length) {
    if (!length) return 1;
    uint64_t memory=(uint64_t)__builtin_wasm_memory_size(0)*65536u;
    uint64_t address=(uintptr_t)pointer;
    return address!=0 && address<=memory && length<=memory-address;
}
static int vector_descriptor(int fd,int writing) {
#if defined(LSF_C_STREAM_STDIO) && LSF_C_STREAM_STDIO
    if (writing && (fd==1 || fd==2)) return 0;
#else
    (void)writing;
#endif
    struct stream_socket *slot=find_descriptor(fd);
    if (!slot) return fail(EBADF);
    if (slot->busy) return fail(EBUSY);
    if (slot->failed) return fail(EIO);
    return 0;
}
struct vector_state {
    struct iovec snapshot[MAX_VECTOR_IOVECS];
    uint8_t bytes[MAX_VECTOR_TRANSFER];
};
static int vector_overlaps_state(const void *pointer,size_t length,const struct vector_state *state) {
    if (!length) return 0;
    uint64_t start=(uintptr_t)pointer,end=start+length;
    uint64_t state_start=(uintptr_t)state,state_end=state_start+sizeof(*state);
    return start<state_end && state_start<end;
}
static int vector_snapshot(const struct iovec *vectors,int count,struct vector_state *state,size_t *total) {
    if (count<0 || count>MAX_VECTOR_IOVECS) return fail(EINVAL);
    size_t vector_bytes=(size_t)count*sizeof(*vectors);
    if (!vector_range(vectors,vector_bytes) || vector_overlaps_state(vectors,vector_bytes,state))
        return fail(EFAULT);
    size_t used=0;
    for (int index=0;index<count;++index) {
        struct iovec *entry=&state->snapshot[index];
        memcpy(entry,(const uint8_t *)vectors+(size_t)index*sizeof(*vectors),sizeof(*vectors));
        if (entry->iov_len>(size_t)SSIZE_MAX-used) return fail(EINVAL);
        if (!vector_range(entry->iov_base,entry->iov_len) ||
            vector_overlaps_state(entry->iov_base,entry->iov_len,state)) return fail(EFAULT);
        used+=entry->iov_len;
    }
    *total=used;return 0;
}
ssize_t __lsf_c_net_writev(int fd,const struct iovec *vectors,int count) {
    if (vector_descriptor(fd,1)) return -1;
    struct vector_state state;size_t total;
    if (vector_snapshot(vectors,count,&state,&total)) return -1;
    if (!total) return 0;
    size_t used=0;
    for (int index=0;index<count && used<sizeof(state.bytes);++index) {
        size_t available=sizeof(state.bytes)-used;
        size_t copied=state.snapshot[index].iov_len<available?state.snapshot[index].iov_len:available;
        if (copied) memcpy(state.bytes+used,state.snapshot[index].iov_base,copied);
        used+=copied;
    }
    return __lsf_c_net_write(fd,state.bytes,used);
}
ssize_t __lsf_c_net_readv(int fd,const struct iovec *vectors,int count) {
    if (vector_descriptor(fd,0)) return -1;
    struct vector_state state;size_t total;
    if (vector_snapshot(vectors,count,&state,&total)) return -1;
    if (!total) return 0;
    size_t limit=total<sizeof(state.bytes)?total:sizeof(state.bytes);
    ssize_t received=__lsf_c_net_read(fd,state.bytes,limit);
    if (received<=0) return received;
    size_t used=0;
    for (int index=0;index<count && used<(size_t)received;++index) {
        size_t available=(size_t)received-used;
        size_t copied=state.snapshot[index].iov_len<available?state.snapshot[index].iov_len:available;
        if (copied) memcpy(state.snapshot[index].iov_base,state.bytes+used,copied);
        used+=copied;
    }
    return received;
}

int __lsf_c_net_shutdown(int fd, int how) {
    struct stream_socket *slot = ready_descriptor(fd);
    if (!slot) return -1;
    /* The v1 provider's BOTH stops the transport; it does not implement a
     * POSIX receive shutdown or preserve buffered input for later reads. */
    if (how != SHUT_WR) return fail(ENOTSUP);
    if (slot->write_shut) return 0;
    latent_network_streams_observation_t observation;
    latent_network_streams_stream_error_t error;
    slot->busy = true;
    if (!latent_network_streams_shutdown(borrow(slot), LATENT_NETWORK_STREAMS_SHUTDOWN_MODE_SEND,
            &observation, &error)) return failed_call(slot, error);
    slot->write_shut = true;
    slot->busy = false;
    return 0;
}

/* Only the last reference calls the provider. Keep references nonzero across
 * that call so a concurrent socket() cannot reuse its storage. */
static int release_socket(struct stream_socket *slot) {
    if (slot->references > 1) {
        --slot->references;
        return 0;
    }
#if defined(LSF_C_STREAM_NONBLOCKING) && LSF_C_STREAM_NONBLOCKING
    if (slot->connecting) {
        latent_network_streams_stream_error_t error;
        slot->busy = true;
        bool cancelled = latent_network_nonblocking_streams_cancel_connect(slot->attempt, &error);
        *slot = (struct stream_socket){0};
        return cancelled ? 0 : fail(error_number(error.code));
    }
#endif
    if (!slot->has_connection) { *slot = (struct stream_socket){0}; return 0; }
    latent_network_streams_observation_t observation;
    latent_network_streams_stream_error_t error;
    slot->busy = true;
    bool closed = latent_network_streams_close(slot->connection, &observation, &error);
    *slot = (struct stream_socket){0};
    return closed ? 0 : fail(error_number(error.code));
}

int __lsf_c_net_close(int fd) {
#if defined(LSF_C_STREAM_STDIO) && LSF_C_STREAM_STDIO
    if (fd == 1 || fd == 2) return fail(ENOTSUP);
#endif
    struct stream_socket *slot = find_descriptor(fd);
    if (!slot) return fail(EBADF);
    if (slot->busy) return fail(EBUSY);
    int result = release_socket(slot);
    descriptors[fd - FIRST_FD] = (struct fd_entry){0};
    return result;
}

int __lsf_c_net_dup2(int fd, int target) {
    struct stream_socket *source = find_descriptor(fd);
    if (!source || target < 0 || target >= FIRST_FD + SLOT_COUNT) return fail(EBADF);
    if (target < FIRST_FD) return fail(ENOTSUP);
    if (fd == target) return target;
    struct fd_entry *entry = &descriptors[target - FIRST_FD];
    struct stream_socket *previous = entry->socket;
    if (source->busy || (previous && previous->busy)) return fail(EBUSY);

    /* Publish the replacement before a final close can suspend. Any later
     * user of target sees the new socket, and no intervening open can take it. */
    if (source != previous) {
        ++source->references;
        *entry = (struct fd_entry){source, false};
        if (previous) {
            int saved_errno = errno;
            (void)release_socket(previous);
            errno = saved_errno;
        }
    } else {
        entry->close_on_exec = false;
    }
    return target;
}

extern int net_original_poll(struct pollfd *, nfds_t, int) __asm__("poll");
#if defined(LSF_C_STREAM_NONBLOCKING) && LSF_C_STREAM_NONBLOCKING
#include "standard-stream-poll.h"
#else
/* The authenticated WASI fd_set is a bounded list, not a native bitmap.
 * Exceptional descriptors and more than one distinct descriptor are refused
 * before entering the provider. Entries at or above nfds are ignored.
 */
static int select_collect(const fd_set *set, int nfds, int *selected, bool exceptional) {
    if (!set) return 0;
    if (set->__nfds > FD_SETSIZE) return fail(EINVAL);
    for (size_t index = 0; index < set->__nfds; ++index) {
        int fd = set->__fds[index];
        if (fd < 0) return fail(EINVAL);
        if (fd >= nfds) continue;
        if (exceptional) return fail(ENOTSUP);
        if (*selected != -1 && *selected != fd) return fail(ENOTSUP);
        *selected = fd;
    }
    return 0;
}

int __lsf_c_net_select(int nfds, fd_set *readfds, fd_set *writefds,
                       fd_set *errorfds, const struct timeval *timeout) {
    if (nfds < 0) return fail(EINVAL);
    int selected = -1;
    if (select_collect(readfds, nfds, &selected, false) ||
        select_collect(writefds, nfds, &selected, false) ||
        select_collect(errorfds, nfds, &selected, true)) return -1;
    if (selected < 0) return fail(ENOTSUP);
    struct stream_socket *slot = ready_descriptor(selected);
    if (!slot) return -1;
    bool want_read = readfds && FD_ISSET(selected, readfds);
    bool want_write = writefds && FD_ISSET(selected, writefds);
    if (timeout) {
        struct timeval value = *timeout;
        if (value.tv_sec < 0 || value.tv_usec < 0 || value.tv_usec >= 1000000)
            return fail(EINVAL);
        /* WIT Timeout does not distinguish an observation deadline from
         * expiration of the original connection or activation. Never turn
         * an ambiguous failure into a successful empty POSIX observation. */
        return fail(ENOTSUP);
    }
    latent_network_streams_interest_t interest = want_read && want_write ?
        LATENT_NETWORK_STREAMS_INTEREST_EITHER : want_read ?
        LATENT_NETWORK_STREAMS_INTEREST_READABLE : LATENT_NETWORK_STREAMS_INTEREST_WRITABLE;
    latent_network_streams_stream_error_t error;
    latent_network_streams_readiness_t ready = {0};
    slot->busy = true;
    if (!latent_network_streams_ready(borrow(slot), interest, NULL, &ready, &error))
        return failed_call(slot, error);
    int count = (want_read && ready.readable) + (want_write && ready.writable);
    if (!count) { slot->failed = true; slot->busy = false; return fail(EIO); }
    slot->busy = false;
    if (readfds) { FD_ZERO(readfds); if (want_read && ready.readable) FD_SET(selected, readfds); }
    if (writefds) { FD_ZERO(writefds); if (want_write && ready.writable) FD_SET(selected, writefds); }
    if (errorfds) FD_ZERO(errorfds);
    return count;
}

int __lsf_c_net_pselect(int nfds, fd_set *readfds, fd_set *writefds,
                        fd_set *errorfds, const struct timespec *timeout) {
    if (nfds < 0) return fail(EINVAL);
    if (!timeout) return __lsf_c_net_select(nfds, readfds, writefds, errorfds, NULL);
    struct timespec value = *timeout;
    if (value.tv_sec < 0 || value.tv_nsec < 0 || value.tv_nsec >= 1000000000)
        return fail(EINVAL);
    return fail(ENOTSUP);
}
#endif

int __lsf_c_net_poll(struct pollfd *fds, nfds_t count, int timeout) {
    if (count > MAX_INACTIVE_POLL_FDS) return fail(ENOTSUP);
    if (count && !fds) return fail(EINVAL);
    for (nfds_t index = 0; index < count; ++index)
        if (fds[index].fd >= 0) {
#if defined(LSF_C_STREAM_NONBLOCKING) && LSF_C_STREAM_NONBLOCKING
            return poll_streams(fds, count, timeout);
#else
            return fail(ENOTSUP);
#endif
        }
    if (count <= SLOT_COUNT) return net_original_poll(fds, count, timeout);
    /* All entries are ignored descriptors. Reuse one original timer wait
     * without growing libc's per-entry subscription array; publish cleared
     * revents only after the wait succeeds. */
    int result = net_original_poll(NULL, 0, timeout);
    if (result != 0) return result;
    for (nfds_t index = 0; index < count; ++index) fds[index].revents = 0;
    return 0;
}
