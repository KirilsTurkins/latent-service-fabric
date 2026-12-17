#ifndef SDK_FIXTURE_OUTSIDE_REDIS_H
#define SDK_FIXTURE_OUTSIDE_REDIS_H

#include <stdbool.h>

struct outside_reply {
    const char *stage;
    int detail;
    bool ok;
};

struct outside_reply outside_redis(const char *host, int port, bool mutate);

#endif
