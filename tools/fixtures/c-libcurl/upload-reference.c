/* SPDX-License-Identifier: Apache-2.0 */
#include "http-upload.h"
#include <stdio.h>

int main(int argc, char **argv) {
    if (argc != 3 || !strchr("VWZ", argv[1][0]) || argv[1][1]) return 2;
    struct upload_result result = http_upload(argv[2], argv[1][0] != 'W', argv[1][0] == 'Z');
    printf("curl-%d/http-%ld/supplied-%zu/resumed-%d\n",
           (int)result.code, result.status, result.supplied, result.resumed);
    return 0;
}
