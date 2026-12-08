/* Compare the maintained POSIX port and the public canonical stream import. */
#include "probe.h"
#include <errno.h>
#include <netinet/in.h>
#include <stdio.h>
#include <netdb.h>
#include <string.h>
#include <sys/socket.h>
#include <unistd.h>

static bool standard_connect(const char *node, const char *service, int flags, bool expect_denial) {
    struct addrinfo hints = {.ai_family = AF_INET, .ai_socktype = SOCK_STREAM, .ai_flags = flags};
    struct addrinfo *address = NULL;
    if (getaddrinfo(node, service, &hints, &address) != 0 || !address)
        return 0;
    int fd = socket(AF_INET, SOCK_STREAM, 0);
    if (fd < 0) {
        freeaddrinfo(address);
        return 0;
    }
    int connected = connect(fd, address->ai_addr, address->ai_addrlen);
    int connect_error = errno;
    freeaddrinfo(address);
    bool ok;
    if (expect_denial) {
        struct sockaddr_storage peer;
        socklen_t length = sizeof(peer);
        ok = connected == -1 && connect_error == EACCES
            && getpeername(fd, (struct sockaddr *)&peer, &length) == -1 && errno == ENOTCONN;
    } else {
        ok = connected == 0 && send(fd, "xyz", 3, 0) == 3;
    }
    return close(fd) == 0 && ok;
}

static bool passive_address(const char *service) {
    struct addrinfo hints = {.ai_family = AF_INET, .ai_socktype = SOCK_STREAM,
                             .ai_flags = AI_PASSIVE | AI_NUMERICHOST | AI_NUMERICSERV | AI_CANONNAME};
    struct addrinfo *address = NULL;
    if (getaddrinfo(NULL, service, &hints, &address) || !address) return false;
    char host[16], port[6];
    bool ok = !address->ai_next && !address->ai_canonname
        && getnameinfo(address->ai_addr, address->ai_addrlen, host, sizeof(host), port, sizeof(port),
                       NI_NUMERICHOST | NI_NUMERICSERV) == 0
        && strcmp(host, "0.0.0.0") == 0 && strcmp(port, service) == 0;
    int fd = socket(AF_INET, SOCK_STREAM, 0);
    if (fd >= 0) {
        ok = ok && bind(fd, address->ai_addr, address->ai_addrlen) == -1 && errno == ENOTSUP;
        ok = close(fd) == 0 && ok;
    } else {
        ok = false;
    }
    freeaddrinfo(address);
    return ok;
}

#if defined(LSF_C_STREAM_NONBLOCKING) && LSF_C_STREAM_NONBLOCKING
#include <wasi/api.h>

static ssize_t libc_vector_read(int fd, char *bytes, size_t capacity) {
    __wasi_iovec_t vector = {.buf = (uint8_t *)bytes, .buf_len = capacity};
    __wasi_size_t received = 0;
    return __wasi_fd_read((__wasi_fd_t)fd, &vector, 1, &received) ? -1 : (ssize_t)received;
}

static bool nonblocking_exchange(uint16_t port, bool denied, bool libc_read, char *diagnostic, size_t capacity) {
    struct sockaddr_in address = {.sin_family = AF_INET, .sin_port = htons(port),
                                 .sin_addr.s_addr = htonl(0x7f000001u)};
    int fd = socket(AF_INET, SOCK_STREAM | SOCK_CLOEXEC | SOCK_NONBLOCK, 0);
    if (fd < 0) return false;
    bool ok = false;
    int alias = -1;
    const char *stage = "descriptor-flags";
    int observed = 0;
    short first = 0, second = 0;
    if (fcntl(fd, F_GETFL) != (O_RDWR | O_NONBLOCK) || fcntl(fd, F_GETFD) != FD_CLOEXEC)
        goto done;
    stage = "connect";
    int connected = connect(fd, (const struct sockaddr *)&address, sizeof(address));
    if (denied) {
        ok = connected == -1 && errno == EACCES;
        goto done;
    }
    if (connected < 0 && errno != EINPROGRESS) goto done;
    stage = "duplicate-connecting-socket";
    alias = dup(fd);
    if (alias < 0 || fcntl(alias, F_GETFD) != 0 || fcntl(alias, F_GETFL) != (O_RDWR | O_NONBLOCK))
        goto done;
    struct pollfd completion[2] = {{.fd = fd, .events = POLLOUT}, {.fd = alias, .events = POLLIN}};
    stage = "completion-poll";
    observed = poll(completion, 2, 2000);
    first = completion[0].revents;
    second = completion[1].revents;
    if (observed != 1 || first != POLLOUT || second)
        goto done;
    stage = "socket-error";
    int error = -1;
    socklen_t size = sizeof(error);
    if (getsockopt(fd, SOL_SOCKET, SO_ERROR, &error, &size) || error || size != sizeof(error))
        goto done;
    stage = "empty-poll";
    struct pollfd idle = {.fd = fd, .events = POLLIN | POLLPRI};
    if (poll(&idle, 1, 0) != 0 || idle.revents) goto done;
    stage = "normal-and-band-write-poll";
    struct pollfd bands[3] = {{.fd = fd, .events = POLLWRNORM},
                              {.fd = fd, .events = POLLOUT | POLLWRNORM | POLLWRBAND},
                              {.fd = fd, .events = POLLRDBAND | POLLWRBAND}};
    if (poll(bands, 3, 0) != 2 || bands[0].revents != POLLWRNORM ||
        bands[1].revents != (POLLOUT | POLLWRNORM) || bands[2].revents) goto done;
    stage = "would-block";
    char data[4];
    if (recv(fd, data, sizeof(data), 0) != -1 || errno != EAGAIN) goto done;
    stage = "per-call-would-block";
    if (fcntl(alias, F_SETFL, 0) || fcntl(fd, F_GETFL) != O_RDWR ||
        recv(fd, data, sizeof(data), MSG_DONTWAIT) != -1 || errno != EAGAIN ||
        fcntl(fd, F_SETFL, O_NONBLOCK)) goto done;
    stage = "send";
    if (send(fd, "PING", 4, MSG_NOSIGNAL) != 4) goto done;
    stage = "duplicate-read-poll";
    struct pollfd watches[3] = {{.fd = fd, .events = POLLIN}, {.fd = -1, .events = POLLOUT},
                                {.fd = alias, .events = POLLRDNORM | POLLRDBAND | POLLPRI}};
    if (poll(watches, 3, 2000) != 2 || !(watches[0].revents & POLLIN) || watches[1].revents ||
        !(watches[2].revents & POLLRDNORM) || (watches[2].revents & (POLLPRI | POLLRDBAND)) ||
        (POLLIN != POLLRDNORM && (watches[2].revents & POLLIN))) goto done;
    stage = "retire-original-descriptor";
    if (close(fd) || fcntl(fd, F_GETFD) != -1 || errno != EBADF) goto done;
    fd = alias;
    alias = -1;
    idle.fd = fd;
    stage = "read";
    size_t used = 0;
    while (used < sizeof(data)) {
        ssize_t n = libc_read ? libc_vector_read(fd, data + used, sizeof(data) - used)
                              : recv(fd, data + used, sizeof(data) - used, 0);
        if (n <= 0) goto done;
        used += (size_t)n;
    }
    stage = "peer-bytes";
    if (memcmp(data, "PONG", 4)) goto done;
    stage = "eof";
    idle.events = POLLIN;
    if (poll(&idle, 1, 2000) != 1 || !(idle.revents & (POLLIN | POLLHUP)) ||
        recv(fd, data, sizeof(data), 0) != 0) goto done;
    stage = "invalid-poll";
    struct pollfd invalid[2] = {{.fd = 100, .events = 0}, {.fd = -1, .events = POLLIN}};
    ok = poll(invalid, 2, 0) == 1 && invalid[0].revents == POLLNVAL && !invalid[1].revents;
done:
    if (!ok) {
        int failure = errno;
        struct lsf_stream_error original;
        int code = lsf_stream_last_error(fd, &original) == 0 ? (int)original.code : -1;
        snprintf(diagnostic, capacity, "%s errno=%d stream=%d poll=%d/%d/%d",
                 stage, failure, code, observed, (int)first, (int)second);
    }
    if (alias >= 0 && close(alias)) ok = false;
    return close(fd) == 0 && ok;
}
#endif

static bool canonical_denied(uint16_t port) {
    static uint8_t host[] = "127.0.0.1";
    latent_network_streams_connect_request_t request = {
        .host = {.ptr = host, .len = sizeof(host) - 1},
        .port = port, .transport = LATENT_NETWORK_STREAMS_TRANSPORT_TCP,
        .timeout_millis = {.is_some = false},
    };
    latent_network_streams_own_connection_t connection;
    latent_network_streams_stream_error_t error;
    if (latent_network_streams_connect(&request, &connection, &error)) {
        latent_network_streams_observation_t observation;
        (void)latent_network_streams_close(connection, &observation, &error);
        return false;
    }
    return error.code == LATENT_NETWORK_STREAMS_ERROR_CODE_DENIED
        && error.accepted_prefix_bytes == 0 && !error.may_have_applied;
}

bool exports_examples_greeting_api_greet(probe_string_t *input, probe_string_t *value,
                                        probe_string_t *error) {
    /* The first byte selects the public call; the remainder is a numeric service. */
    const char *result = NULL;
    char diagnostic[96] = "unexpected-stream-outcome";
    if (input->len >= 2 && input->len <= 6) {
        char service[6] = {0};
        unsigned port = 0;
        for (size_t i = 1; i < input->len; ++i) {
            uint8_t digit = input->ptr[i];
            if (digit < '0' || digit > '9') { port = 0; break; }
            service[i-1] = (char)digit;
            port = 10 * port + (unsigned)(digit - '0');
        }
        if (port > 0 && port <= UINT16_MAX) {
            switch (input->ptr[0]) {
            case 'a':
                if (standard_connect("127.0.0.1", service, 0, false)) result = "wrote-three";
                break;
            case 'd':
                if (standard_connect("127.0.0.1", service, 0, true)) result = "standard-permission-denied";
                break;
            case 'l':
                if (standard_connect(NULL, service, AI_NUMERICHOST | AI_NUMERICSERV, false)) result = "wrote-three";
                break;
            case 'h':
                if (standard_connect(NULL, service, 0, true)) result = "standard-permission-denied";
                break;
            case 'p':
                if (standard_connect("127.0.0.1", service, AI_PASSIVE, false)) result = "wrote-three";
                break;
            case 'r':
                if (passive_address(service)) result = "wildcard-bind-unsupported";
                break;
            case 'z':
                if (standard_connect(NULL, service, AI_PASSIVE, true)) result = "standard-permission-denied";
                break;
#if defined(LSF_C_STREAM_NONBLOCKING) && LSF_C_STREAM_NONBLOCKING
            case 'i': {
                unsigned char byte = 0xa5;
                errno = 0;
                if (fread(&byte, 1, 1, stdin) == 0 && ferror(stdin) && errno == EBADF && byte == 0xa5)
                    result = "closed-standard-input";
                clearerr(stdin);
                break;
            }
            case 'v':
            case 'n':
                if (nonblocking_exchange((uint16_t)port, false, input->ptr[0] == 'v', diagnostic, sizeof(diagnostic))) result = "nonblocking-pong-and-eof";
                break;
            case 'e':
                if (nonblocking_exchange((uint16_t)port, true, false, diagnostic, sizeof(diagnostic))) result = "nonblocking-denied";
                break;
#endif
            case 'w':
                if (canonical_denied((uint16_t)port)) result = "canonical-denied-zero-prefix";
                break;
            }
        }
    }
    probe_string_free(input);
    if (!result) {
        probe_string_dup(error, diagnostic);
        return false;
    }
    probe_string_dup(value, result);
    return true;
}
