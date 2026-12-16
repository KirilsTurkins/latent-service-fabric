/* SPDX-License-Identifier: Elastic-2.0 */
#include <curl/curl.h>
#include <errno.h>
#include <stdbool.h>
#include <sys/select.h>
#include <sys/socket.h>
#include <unistd.h>

static bool select_open(CURL *easy, const char *url, curl_socket_t *socket_fd) {
    return easy && curl_easy_setopt(easy, CURLOPT_URL, url) == CURLE_OK &&
        curl_easy_setopt(easy, CURLOPT_NOSIGNAL, 1L) == CURLE_OK &&
        curl_easy_setopt(easy, CURLOPT_CONNECT_ONLY, 1L) == CURLE_OK &&
        curl_easy_setopt(easy, CURLOPT_TIMEOUT_MS, 4000L) == CURLE_OK &&
        curl_easy_perform(easy) == CURLE_OK &&
        curl_easy_getinfo(easy, CURLINFO_ACTIVESOCKET, socket_fd) == CURLE_OK &&
        *socket_fd >= 0 && *socket_fd < FD_SETSIZE;
}

static bool select_send(CURL *easy, char value) {
    size_t sent = 0;
    return curl_easy_send(easy, &value, 1, &sent) == CURLE_OK && sent == 1;
}

static bool select_receive(CURL *easy, char expected) {
    size_t received = 0;
    char value = 0;
    return curl_easy_recv(easy, &value, 1, &received) == CURLE_OK &&
        (expected ? received == 1 && value == expected : received == 0);
}

/* Both peers stay silent until the timed probes finish. The fast peer must
 * complete before the held peer can send, regardless of runner scheduling. */
static const char *socket_selection(const char *url) {
    if (curl_global_init(CURL_GLOBAL_DEFAULT) != CURLE_OK) return "global-init";
    CURL *held = curl_easy_init(), *fast = curl_easy_init();
    curl_socket_t first = CURL_SOCKET_BAD, second = CURL_SOCKET_BAD;
    const char *result = "connect";
    if (!select_open(held, url, &first) || !select_open(fast, url, &second) || first == second)
        goto done;
    int nfds = (first > second ? first : second) + 1;
    result = "identify-sockets";
    if (!select_send(held, 'H') || !select_send(fast, 'F')) goto done;
    fd_set reads, writes, exceptional;
    struct timespec short_wait = {.tv_nsec = 500000};
    FD_ZERO(&reads); FD_SET(first, &reads); FD_SET(second, &reads);
    result = "pselect-expiry";
    if (pselect(nfds, &reads, NULL, NULL, &short_wait, NULL) != 0 ||
        FD_ISSET(first, &reads) || FD_ISSET(second, &reads) || short_wait.tv_nsec != 500000)
        goto done;

    int unopened = socket(AF_INET, SOCK_STREAM, 0);
    result = "descriptor-validation";
    if (unopened < 0 || close(unopened) != 0 || unopened >= FD_SETSIZE) goto done;
    FD_ZERO(&reads); FD_SET(first, &reads); FD_SET(unopened, &reads);
    struct timeval zero = {0};
    int checked = nfds > unopened ? nfds : unopened + 1;
    if (select(checked, &reads, NULL, NULL, &zero) != -1 || errno != EBADF ||
        !FD_ISSET(first, &reads) || !FD_ISSET(unopened, &reads)) goto done;

    result = "release-fast";
    if (!select_send(held, 'G')) goto done;
    FD_ZERO(&reads); FD_SET(first, &reads); FD_SET(second, &reads);
    FD_ZERO(&exceptional); FD_SET(first, &exceptional); FD_SET(second, &exceptional);
    struct timeval wait = {.tv_sec = 2};
    result = "select-fast";
    if (select(nfds, &reads, NULL, &exceptional, &wait) != 1 || FD_ISSET(first, &reads) ||
        !FD_ISSET(second, &reads) || FD_ISSET(first, &exceptional) || FD_ISSET(second, &exceptional))
        goto done;
    result = "acknowledge-fast";
    if (!select_receive(fast, 'f') || !select_send(fast, 'D')) goto done;
    FD_ZERO(&reads); FD_SET(first, &reads); FD_SET(second, &reads);
    result = "pselect-held";
    struct timespec bounded = {.tv_sec = 2};
    if (pselect(nfds, &reads, NULL, NULL, &bounded, NULL) != 1 ||
        !FD_ISSET(first, &reads) || FD_ISSET(second, &reads)) goto done;
    FD_ZERO(&reads); FD_SET(first, &reads);
    FD_ZERO(&writes); FD_SET(first, &writes);
    zero = (struct timeval){0};
    result = "two-bits";
    if (select(nfds, &reads, &writes, NULL, &zero) != 2 || !FD_ISSET(first, &reads) ||
        !FD_ISSET(first, &writes) || !select_receive(held, 'h')) goto done;
    FD_ZERO(&reads); FD_SET(first, &reads);
    result = "readable-eof";
    if (pselect(nfds, &reads, NULL, NULL, &bounded, NULL) != 1 ||
        !FD_ISSET(first, &reads) || !select_receive(held, 0)) goto done;
    result = NULL;
done:
    if (fast) curl_easy_cleanup(fast);
    if (held) curl_easy_cleanup(held);
    curl_global_cleanup();
    return result;
}
