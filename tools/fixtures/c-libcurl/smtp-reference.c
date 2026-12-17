#include <stdio.h>
#include "smtp-transfer.h"

int main(int argc, char **argv) {
    if (argc != 2)
        return 2;
    struct smtp_result result = smtp_transfer(argv[1]);
    printf("curl-%d/smtp-%ld/upload-%zu\n", (int)result.code, result.status, result.bytes);
    return 0;
}
