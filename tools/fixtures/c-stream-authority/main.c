/* Compare the maintained POSIX port and the public canonical stream import. */
#include "probe.h"
#include <errno.h>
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
            case 'w':
                if (canonical_denied((uint16_t)port)) result = "canonical-denied-zero-prefix";
                break;
            }
        }
    }
    probe_string_free(input);
    if (!result) {
        probe_string_dup(error, "unexpected-stream-outcome");
        return false;
    }
    probe_string_dup(value, result);
    return true;
}
