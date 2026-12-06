/* SPDX-License-Identifier: Apache-2.0 */
#include "tls-transfer.h"
#include <stdlib.h>

int main(int argc, char **argv) {
    if (argc != 5) return 2;
    unsigned long port = strtoul(argv[1], NULL, 10);
    if (!port || port > 65535) return 2;
    FILE *file = fopen(argv[4], "rb");
    if (!file) return 2;
    unsigned char ca[4096];
    size_t length = fread(ca, 1, sizeof(ca), file);
    int complete = feof(file) && !ferror(file);
    fclose(file);
    if (!length || !complete) return 2;
    char entry[68];
    snprintf(entry, sizeof(entry), "second.test:%lu:127.0.0.1", port);
    struct curl_slist *resolve = curl_slist_append(NULL, entry);
    if (!resolve) return 2;
    struct tls_response response = tls_fetch((unsigned)port, !strcmp(argv[2], "3"),
                                              argv[3], ca, length, resolve);
    curl_slist_free_all(resolve);
    printf("curl-%d/http-%ld/%.*s\n", (int)response.code, response.status,
           (int)response.body_size, response.body);
    return 0;
}
