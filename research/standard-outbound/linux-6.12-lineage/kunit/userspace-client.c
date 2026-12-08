// SPDX-License-Identifier: GPL-2.0-only
#define _GNU_SOURCE
#include <arpa/inet.h>
#include <grp.h>
#include <string.h>
#include <sys/socket.h>
#include <unistd.h>

/* The boot image supplies the already-owned TCP descriptor before exec. */
enum { issued_socket = 3 };

int main(void)
{
    struct sockaddr_in local = { .sin_family = AF_INET, .sin_addr.s_addr = htonl(INADDR_LOOPBACK) };
    socklen_t address_size = sizeof(local);
    const char request[] = "owned socket";
    const char reply[] = "accepted";
    char buffer[sizeof(request)];
    int listener, peer, copy;

    alarm(10);
    if (setgroups(0, NULL) || setresgid(65534, 65534, 65534) ||
        setresuid(65534, 65534, 65534) || getuid() != 65534 ||
        geteuid() != 65534 || getgid() != 65534 || getgroups(0, NULL) != 0)
        return 1;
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
    if (send(peer, reply, sizeof(reply), MSG_NOSIGNAL) != sizeof(reply) || shutdown(peer, SHUT_WR) ||
        recv(copy, buffer, sizeof(reply), MSG_WAITALL) != sizeof(reply) ||
        memcmp(buffer, reply, sizeof(reply)) || recv(copy, buffer, 1, 0) != 0)
        return 6;
    if (shutdown(copy, SHUT_WR) || recv(peer, buffer, 1, 0) != 0 || close(copy) || close(peer))
        return 7;
    return 0;
}
