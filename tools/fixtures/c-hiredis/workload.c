#include "outside.h"
#include "message.h"
#include <hiredis.h>
#include <string.h>

struct outside_reply outside_redis(const char *host, int port, bool mutate) {
    const struct timeval timeout = {2, 0};
    redisContext *client = redisConnectWithTimeout(host, port, timeout);
    if (!client) return (struct outside_reply){"connect-memory", REDIS_ERR_OOM, false};
    if (client->err) {
        struct outside_reply result = {"connect", client->err, false};
        redisFree(client);
        return result;
    }

    static const char message[] = {0, MESSAGE_TAG, (char)0xff, 13};
    redisReply *reply = mutate ? redisCommand(client, "SET sdk:owned %b", message, sizeof(message))
                               : redisCommand(client, "ECHO %b", message, sizeof(message));
    struct outside_reply result = {"receive", client->err, false};
    if (reply) {
        result = (struct outside_reply){"unexpected-reply", reply->type, false};
        if (reply->type == REDIS_REPLY_ERROR) {
            result.stage = "server-error";
        } else if (mutate && reply->type == REDIS_REPLY_STATUS && reply->len == 2
                   && !memcmp(reply->str, "OK", 2)) {
            result = (struct outside_reply){"stored", 2, true};
        } else if (!mutate && reply->type == REDIS_REPLY_STRING && reply->len == sizeof(message)
                   && !memcmp(reply->str, message, sizeof(message))) {
            result = (struct outside_reply){"echo", (int)reply->len, true};
        }
    }
    freeReplyObject(reply);
    redisFree(client);
    return result;
}
