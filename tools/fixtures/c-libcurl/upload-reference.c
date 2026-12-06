/* SPDX-License-Identifier: Apache-2.0 */
#include "http-upload.h"
#include "http-receive.h"
#include "http-allocation.h"
#include "socket-select.h"
#include "multi-http.h"
#include "threaded-http.h"
#include <stdio.h>

int main(int argc, char **argv) {
    if (argc < 3 || !argv[1][0] || !strchr("OMJKSVWZPEBDFYHQR", argv[1][0]) || argv[1][1]) return 2;
    if (strchr("PEB", argv[1][0])) {
        if (argc != 4) return 2;
        char result[96];
        if (!threaded_http(argv[2], argv[3], argv[1][0], result, sizeof(result))) return 1;
        puts(result);
        return 0;
    }
    if (argc != 3) return 2;
    if (argv[1][0] == 'O') {
        unsigned char result[] = "drain-0";
        if (!start_root_request(argv[2], true, &result[6])) return 1;
        puts((const char *)result);
        return result[6] == '1' ? 0 : 1;
    }
    if (strchr("MJK", argv[1][0])) {
        char result[96];
        if (!simultaneous_http(argv[2], argv[1][0], result, sizeof(result))) return 1;
        puts(result);
        return 0;
    }
    if (strchr("YHQR", argv[1][0])) {
        char result[96];
        if (!http_copy_under_limit(argv[2], argv[1][0], result, sizeof(result))) return 1;
        puts(result);
        return 0;
    }
    if (argv[1][0] == 'D' || argv[1][0] == 'F') {
        char result[96];
        http_receive(argv[2], argv[1][0] == 'F', result, sizeof(result));
        puts(result);
        return 0;
    }
    if (argv[1][0] == 'S') {
        const char *reason = socket_selection(argv[2]);
        puts(reason ? reason : "fast-then-held-and-eof");
        return reason ? 1 : 0;
    }
    struct upload_result result = http_upload(argv[2], argv[1][0] != 'W', argv[1][0] == 'Z');
    printf("curl-%d/http-%ld/supplied-%zu/resumed-%d\n",
           (int)result.code, result.status, result.supplied, result.resumed);
    return 0;
}
