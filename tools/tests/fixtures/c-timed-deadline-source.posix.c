#define _POSIX_C_SOURCE 200809L
#include <errno.h>
#include <stdio.h>
#include <time.h>

int main(void) {
    const struct timespec relative = {0, 1000000L};
    struct timespec deadline, after;
    if (clock_gettime(CLOCK_MONOTONIC, &deadline)) return 1;
    deadline.tv_nsec += 1000000L;
    if (deadline.tv_nsec >= 1000000000L) { ++deadline.tv_sec; deadline.tv_nsec -= 1000000000L; }
    errno = EBUSY;
    if (clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME, &deadline, NULL) || errno != EBUSY) return 2;
    if (clock_gettime(CLOCK_MONOTONIC, &after)) return 3;
    if (after.tv_sec < deadline.tv_sec || (after.tv_sec == deadline.tv_sec && after.tv_nsec < deadline.tv_nsec)) return 4;
    if (clock_nanosleep(CLOCK_REALTIME, 0, &relative, NULL) || errno != EBUSY) return 5;
    if (clock_nanosleep(CLOCK_MONOTONIC, 0, &relative, NULL) || errno != EBUSY) return 6;
    puts("monotonic-absolute monotonic-relative realtime-relative");
    return 0;
}
