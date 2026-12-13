// SPDX-License-Identifier: GPL-2.0-only
#define _GNU_SOURCE
#include <arpa/inet.h>
#include <grp.h>
#include <errno.h>
#include <poll.h>
#include <stdint.h>
#include <string.h>
#include <time.h>
#include <sys/socket.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <ucontext.h>
#include "userspace-observation.h"
#include <unistd.h>

enum { issued_socket = 3, observer_fd = 4 };

static int observe_retirement(unsigned long expected_bytes, unsigned int allocations)
{
    struct lsf_socket_observation held, retired;
    struct pollfd interest = { .fd = observer_fd, .events = POLLIN };

    if (ioctl(observer_fd, LSF_SOCKET_OBSERVE, &held) || held.drained || held.live_allocations != allocations ||
        held.charged_bytes != expected_bytes || !held.owner_generation || !held.socket_generation || held.reserved)
        return 10;
    if (poll(&interest, 1, 4000) != 1 || interest.revents != POLLIN)
        return 11;
    if (ioctl(observer_fd, LSF_SOCKET_OBSERVE, &retired) || retired.drained != 1 ||
        retired.live_allocations || retired.charged_bytes || retired.reserved ||
        retired.owner_generation != held.owner_generation || retired.socket_generation != held.socket_generation ||
        retired.final_frees != held.final_frees + allocations)
        return 12;
    return 0;
}

static int observe_timewait(void)
{
    struct lsf_socket_observation held, retired;
    struct pollfd interest = { .fd = observer_fd, .events = POLLIN };

    if (ioctl(observer_fd, LSF_SOCKET_OBSERVE, &held) || held.drained ||
        held.live_allocations != 1 || held.charged_bytes != 2048 ||
        !held.owner_generation || !held.socket_generation || held.reserved || !held.final_frees)
        return 14;
    if (poll(&interest, 1, 75000) != 1 || interest.revents != POLLIN)
        return 15;
    if (ioctl(observer_fd, LSF_SOCKET_OBSERVE, &retired) || retired.drained != 1 ||
        retired.live_allocations || retired.charged_bytes || retired.reserved ||
        retired.owner_generation != held.owner_generation || retired.socket_generation != held.socket_generation ||
        retired.final_frees != held.final_frees + 1)
        return 16;
    return 0;
}

static int dns_exchange(int query)
{
    const unsigned char question[] = {
        0x4c, 0x53, 0x01, 0, 0, 1, 0, 0, 0, 0, 0, 1,
        6, 'l','o','o','k','u','p', 3, 's','d','k', 4, 't','e','s','t', 0,
        0, 1, 0, 1, 0, 0, 41, 0x04, 0xd0, 0, 0, 0, 0, 0, 0,
    };
    const unsigned char answer[] = {
        0xc0, 0x0c, 0, 1, 0, 1, 0, 0, 0, 60, 0, 4, 192, 0, 2, 1,
    };
    struct lsf_socket_observation value;
    unsigned char reply[1232];
    struct pollfd interest = { .fd = issued_socket, .events = POLLIN };
    int copy;

    if (ioctl(observer_fd, LSF_SOCKET_OBSERVE, &value) || value.drained || value.final_frees ||
        !value.owner_generation || !value.socket_generation ||
        value.live_allocations != (query ? 4U : 6U) || value.charged_bytes != (query ? 12288U : 17408U))
        return 20;
    if (query)
        return send(issued_socket, question, sizeof(question), 0) == sizeof(question) ? 0 : 21;
    if (poll(&interest, 1, 2000) != 1 || interest.revents != POLLIN)
        return 22;
    copy = dup(issued_socket);
    if (copy < 0 || close(issued_socket) || recv(copy, reply, sizeof(reply), MSG_TRUNC) != sizeof(reply) ||
        close(copy))
        return 23;
    if (memcmp(reply, question, 2) || reply[2] != 0x81 || reply[3] != 0x80 || reply[7] != 1 ||
        memcmp(reply + 12, question + 12, sizeof(question) - 23) ||
        memcmp(reply + sizeof(question) - 11, answer, sizeof(answer)))
        return 24;
    return 0;
}

static int observe_stale(void)
{
    struct lsf_socket_observation value;
    struct pollfd interest = { .fd = observer_fd, .events = POLLIN };

    return ioctl(observer_fd, LSF_SOCKET_OBSERVE, &value) == -1 && errno == ESTALE &&
           poll(&interest, 1, 0) == 1 && interest.revents == POLLERR ? 0 : 13;
}

extern int lsf_provider_roundtrip(uint64_t expiry, int mode);
extern uint64_t lsf_provider_peak(uint32_t index);

/* Each process runs one exchange. A separate mapping excludes startup,
 * credential setup and the reporting code from the stack sample. */
static ucontext_t caller, exchange;
static int selected_mode, outcome = 44;
static uint64_t expiry;

static void run_exchange(void)
{
    outcome = lsf_provider_roundtrip(expiry, selected_mode);
}

static int measured_exchange(uint64_t deadline, int mode)
{
    enum { page = 4096, bytes = LSF_KUNIT_STACK_BYTES, total = bytes + 2 * page };
    unsigned char resident[bytes / page];
    struct lsf_provider_memory sample = {0};
    unsigned char *mapping = mmap(NULL, total, PROT_NONE,
                                  MAP_PRIVATE | MAP_ANONYMOUS | MAP_STACK, -1, 0);

    if (mapping == MAP_FAILED || sysconf(_SC_PAGESIZE) != page)
        return 45;
    if (mprotect(mapping + page, bytes, PROT_READ | PROT_WRITE) ||
        mincore(mapping + page, bytes, resident))
        return 46;
    for (unsigned int i = 0; i < sizeof(resident); i++)
        if (resident[i] & 1)
            return 47;
    expiry = deadline;
    selected_mode = mode;
    if (getcontext(&exchange))
        return 48;
    exchange.uc_stack.ss_sp = mapping + page;
    exchange.uc_stack.ss_size = bytes;
    exchange.uc_stack.ss_flags = 0;
    exchange.uc_link = &caller;
    makecontext(&exchange, run_exchange, 0);
    if (swapcontext(&caller, &exchange) || mincore(mapping + page, bytes, resident))
        return 49;
    for (unsigned int i = 0; i < sizeof(resident); i++)
        if (resident[i] & 1)
            sample.stack_resident += page;
    if (munmap(mapping, total) || mincore(mapping + page, bytes, resident) != -1 || errno != ENOMEM)
        return 111;
    if (outcome)
        return outcome;
    sample.roots_peak = lsf_provider_peak(0);
    sample.tls_peak = lsf_provider_peak(1);
    sample.dns_peak = lsf_provider_peak(2);
    return write(observer_fd, &sample, sizeof(sample)) == (ssize_t)sizeof(sample) ? 0 : 112;
}

int main(int argc, char **argv)
{
    struct sockaddr_in local = { .sin_family = AF_INET, .sin_addr.s_addr = htonl(INADDR_LOOPBACK) };
    socklen_t address_size = sizeof(local);
    const char request[] = "owned socket";
    const char reply[] = "accepted";
    char buffer[sizeof(request)];
    int listener, peer, copy, active;

    alarm(10);
    /* Only the fresh initramfs gets this private test directory. Never
     * change the owner of an existing entry or create files as root. */
    if (!mkdir("/lsf-roots", 0700)) {
        if (chown("/lsf-roots", 65534, 65534))
            return 113;
    } else if (errno != EEXIST) {
        return 114;
    }
    if (setgroups(0, NULL) || setresgid(65534, 65534, 65534) ||
        setresuid(65534, 65534, 65534) || getuid() != 65534 ||
        geteuid() != 65534 || getgid() != 65534 || getgroups(0, NULL) != 0)
        return 1;
    if (argc != 2)
        return 8;
    if (!strcmp(argv[1], "provider-broker") || !strcmp(argv[1], "provider-broker-tls")) {
        char *const env[] = {"TMPDIR=/lsf-roots", "RUST_BACKTRACE=0", NULL};
        const char *test_name = !strcmp(argv[1], "provider-broker-tls") ?
            "kernel::native::tests::broker_session_retires_encrypted_transport" :
            "kernel::native::tests::broker_session_retires_loopback_transport";

        if (dup2(issued_socket, STDIN_FILENO) < 0 ||
            dup2(observer_fd, STDOUT_FILENO) < 0 || dup2(observer_fd, STDERR_FILENO) < 0)
            return 115;
        close(issued_socket);
        close(observer_fd);
        execle("/lsf-broker", "lsf-broker", "--test-threads=1", "--exact",
               test_name, "--nocapture", (char *)NULL, env);
        return 116;
    }
    const char *profiles[] = {"provider", "provider-dns", "provider-tls12", "provider-tls13",
                              "provider-wrong-name", "provider-untrusted",
                              "provider-max-tls12", "provider-max-tls13",
                              "provider-no-notify", "provider-partial",
                              "provider-cache", "provider-address-denied", "provider-alias",
                              "provider-cancel-before-connect", "provider-cancel-after-write",
                              "provider-named-tls12", "provider-named-tls13",
                              "provider-alias-cert-denied", "provider-named-address-denied",
                              "provider-cancel-tls12", "provider-cancel-tls13", "provider-slot-reuse"};
    for (unsigned int mode = 0; mode < sizeof(profiles) / sizeof(*profiles); ++mode) {
        struct timespec now;
        if (strcmp(argv[1], profiles[mode]))
            continue;
        if (clock_gettime(CLOCK_MONOTONIC, &now))
            return 30;
        return measured_exchange((now.tv_sec + 10ULL) * 1000000000ULL + now.tv_nsec, mode);
    }
    if (!strcmp(argv[1], "wait"))
        return observe_retirement(8192, 1);
    if (!strcmp(argv[1], "wait-inode"))
        return observe_retirement(2048, 1);
    if (!strcmp(argv[1], "dns-query"))
        return dns_exchange(1);
    if (!strcmp(argv[1], "dns-reply"))
        return dns_exchange(0);
    if (!strcmp(argv[1], "wait-dns"))
        return observe_retirement(5120, 2);
    if (!strcmp(argv[1], "stale"))
        return observe_stale();
    if (!strcmp(argv[1], "wait-timewait")) {
        alarm(80);
        return observe_timewait();
    }
    active = !strcmp(argv[1], "exchange-active");
    if (!active && strcmp(argv[1], "exchange"))
        return 9;
    listener = socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
    if (listener < 0 || bind(listener, (struct sockaddr *)&local, sizeof(local)) ||
        listen(listener, 1) || getsockname(listener, (struct sockaddr *)&local, &address_size))
        return 2;
    if (connect(issued_socket, (struct sockaddr *)&local, sizeof(local)))
        return 3;
    peer = accept(listener, NULL, NULL);
    copy = dup(issued_socket);
    if (peer < 0 || copy < 0 || close(issued_socket) || close(listener))
        return 4;
    if (send(copy, request, sizeof(request), MSG_NOSIGNAL) != sizeof(request) ||
        recv(peer, buffer, sizeof(request), MSG_WAITALL) != sizeof(request) ||
        memcmp(buffer, request, sizeof(request)))
        return 5;
    if (active && (shutdown(copy, SHUT_WR) || recv(peer, buffer, 1, 0) != 0))
        return 17;
    if (send(peer, reply, sizeof(reply), MSG_NOSIGNAL) != sizeof(reply) || shutdown(peer, SHUT_WR) ||
        recv(copy, buffer, sizeof(reply), MSG_WAITALL) != sizeof(reply) ||
        memcmp(buffer, reply, sizeof(reply)) || recv(copy, buffer, 1, 0) != 0)
        return 6;
    if ((!active && (shutdown(copy, SHUT_WR) || recv(peer, buffer, 1, 0) != 0)) || close(copy) || close(peer))
        return 7;
    return 0;
}
