#include "outside.h"
#include <stdio.h>
#include <stdlib.h>

int main(int argc, char **argv) {
    if (argc != 4) return 2;
    struct outside_reply reply = outside_redis(argv[1], atoi(argv[2]), atoi(argv[3]) != 0);
    printf("%s-%d\n", reply.stage, reply.detail);
    return 0;
}
