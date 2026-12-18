#include "request.h"
#include <stdio.h>
#include <stdlib.h>

int main(int argc, char **argv) {
    if (argc != 3 || !argv[1][0] || argv[1][1]) return 2;
    char summary[64];
    bool ok = outside_request(argv[1][0], (unsigned)strtoul(argv[2], NULL, 10), summary, sizeof(summary));
    puts(summary);
    return ok ? 0 : 3;
}
