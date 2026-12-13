/* Copy addresses exactly as a C dependency can, then release the resolver's list. */
#include <arpa/inet.h>
#include <errno.h>
#include <inttypes.h>
#include <netdb.h>
#include <netinet/in.h>
#include <sys/socket.h>
#include <unistd.h>

static int copied_address(const char *host, unsigned port, struct sockaddr_in *address) {
    char service[6];
    struct addrinfo hints = { .ai_family = AF_INET, .ai_socktype = SOCK_STREAM };
    struct addrinfo *result = NULL;
    snprintf(service, sizeof(service), "%u", port);
    int status = getaddrinfo(host, service, &hints, &result);
    if (status) return status;
    if (!result || result->ai_next || result->ai_addrlen != sizeof(*address)) {
        freeaddrinfo(result);
        return EAI_FAIL;
    }
    memcpy(address, result->ai_addr, sizeof(*address));
    freeaddrinfo(result);
    return 0;
}

static int copied_connect(const struct sockaddr_in *address, socklen_t length, int marker) {
    int fd = socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
    if (fd < 0) return -1;
    int status = connect(fd, (const struct sockaddr *)address, length);
    int failure = errno;
    if (status == 0 && marker) {
        char byte = (char)marker;
        if (send(fd, &byte, 1, 0) != 1) { status = -1; failure = errno; }
    }
    close(fd);
    return status == 0 ? 0 : failure;
}

static bool decode_reference_word(const uint8_t *text, uint64_t *word) {
    *word = 0;
    for (unsigned i = 0; i < 16; ++i) {
        uint8_t digit = text[i];
        if (digit >= '0' && digit <= '9') digit -= '0';
        else if (digit >= 'a' && digit <= 'f') digit = digit - 'a' + 10;
        else return false;
        *word = (*word << 4) | digit;
    }
    return true;
}

static bool stored_reference_case(char mode, unsigned port, struct __lsf_ipv4_reference previous,
                                  probe_string_t *value, probe_string_t *error) {
    struct sockaddr_in current;
    if (copied_address("second.test", port, &current)) {
        probe_string_dup(error, "stored-address-lookup-failed");
        return false;
    }
    if (mode == 'R') {
        char words[33];
        snprintf(words, sizeof(words), "%016" PRIx64 "%016" PRIx64,
                 current.__lsf_reference.high, current.__lsf_reference.low);
        probe_string_dup(value, words);
        return true;
    }
    current.__lsf_reference = previous;
    if (copied_connect(&current, sizeof(current), 0) != EACCES) {
        probe_string_dup(error, "previous-reference-denial-missing");
        return false;
    }
    probe_string_dup(value, "previous-reference-denied");
    return true;
}

static const char *named_copy_case(char mode, unsigned port) {
    struct sockaddr_in first, second;
    if (copied_address("harbor.test", port, &first)) return "first-lookup";
    if (mode == 'L') {
        for (unsigned index = 1; index < 4; ++index)
            if (copied_address("second.test", port, &second)) return "early-resolution-cap";
        if (copied_address("second.test", port, &second) != EAI_AGAIN) return "resolution-cap";
        return NULL;
    }
    if (mode == 'C') {
        struct sockaddr_in altered = first;
        altered.sin_port = htons(port == 65535 ? 1 : (uint16_t)(port + 1));
        if (copied_connect(&altered, sizeof(altered), 0) != EACCES) return "wrong-port";
        altered = first;
        altered.sin_addr.s_addr = htonl(0x7f000002);
        if (copied_connect(&altered, sizeof(altered), 0) != EACCES) return "wrong-ip";
        altered = first;
        altered.__lsf_reference.low = 0;
        if (copied_connect(&altered, sizeof(altered), 0) != EINVAL) return "incomplete-reference";
        if (copied_connect(&first, 16, 0) != EINVAL) return "truncated-address";
        altered = first;
        altered.__lsf_reference = (struct __lsf_ipv4_reference){0};
        if (copied_connect(&altered, sizeof(altered), 0) != EACCES) return "literal-grant";
        return NULL;
    }
    if (copied_address("second.test", port, &second)) return "second-lookup";
    if (first.sin_addr.s_addr != second.sin_addr.s_addr ||
        !memcmp(&first.__lsf_reference, &second.__lsf_reference, sizeof(first.__lsf_reference)))
        return "name-association";
    int status = copied_connect(&second, sizeof(second), 'B');
    if (status) return status == ETIMEDOUT ? "second-timeout" : "second-connect";
    status = copied_connect(&first, sizeof(first), 'A');
    if (status) return status == ETIMEDOUT ? "first-timeout" : "first-connect";
    return NULL;
}
