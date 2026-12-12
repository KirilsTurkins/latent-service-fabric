// SPDX-License-Identifier: GPL-2.0-only
#define _GNU_SOURCE
#include <arpa/inet.h>
#include <grp.h>
#include <errno.h>
#include <poll.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/ioctl.h>
#include "userspace-observation.h"
#include <unistd.h>

/* The boot image supplies the already-owned TCP descriptor before exec. */
enum { issued_socket = 3, observer_fd = 4 };

static int observe_retirement(unsigned long expected_bytes)
{
    struct lsf_socket_observation held, retired;
    struct pollfd interest = { .fd = observer_fd, .events = POLLIN };

    if (ioctl(observer_fd, LSF_SOCKET_OBSERVE, &held) || held.drained || held.live_allocations != 1 ||
        held.charged_bytes != expected_bytes || !held.owner_generation || !held.socket_generation || held.reserved)
        return 10;
    if (poll(&interest, 1, 4000) != 1 || interest.revents != POLLIN)
        return 11;
    if (ioctl(observer_fd, LSF_SOCKET_OBSERVE, &retired) || retired.drained != 1 ||
        retired.live_allocations || retired.charged_bytes || retired.reserved ||
        retired.owner_generation != held.owner_generation || retired.socket_generation != held.socket_generation ||
        retired.final_frees != held.final_frees + 1)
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

static int observe_stale(void)
{
    struct lsf_socket_observation value;
    struct pollfd interest = { .fd = observer_fd, .events = POLLIN };

    return ioctl(observer_fd, LSF_SOCKET_OBSERVE, &value) == -1 && errno == ESTALE &&
           poll(&interest, 1, 0) == 1 && interest.revents == POLLERR ? 0 : 13;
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
    if (setgroups(0, NULL) || setresgid(65534, 65534, 65534) ||
        setresuid(65534, 65534, 65534) || getuid() != 65534 ||
        geteuid() != 65534 || getgid() != 65534 || getgroups(0, NULL) != 0)
        return 1;
    if (argc != 2)
        return 8;
    if (!strcmp(argv[1], "wait"))
        return observe_retirement(8192);
    if (!strcmp(argv[1], "wait-inode"))
        return observe_retirement(2048);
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
