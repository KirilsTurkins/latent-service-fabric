/* SPDX-License-Identifier: Elastic-2.0 */
#define LSF_C_GUEST_TLS 1
#include "tls-pair.h"
#include "smtp-transfer.h"
#include <stdlib.h>

int main(int argc, char **argv) {
    if (argc != 5 && argc != 6) return 2;
    int starttls = argc == 6 && !strcmp(argv[5], "starttls");
    int follow = argc == 6 && !strcmp(argv[5], "redirect");
    char pair = 0;
    if (argc == 6 && !strncmp(argv[5], "pair-", 5) && strlen(argv[5]) == 6
        && strchr(LSF_TLS_PAIR_MODES, argv[5][5])) pair = argv[5][5];
    if (argc == 6 && !starttls && !follow && !pair) return 2;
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
    if (follow || pair) {
        const char *additional[] = {"redirect.test", "denied.test"};
        for (size_t i = 0; i < sizeof(additional) / sizeof(additional[0]); ++i) {
            snprintf(entry, sizeof(entry), "%s:%lu:127.0.0.1", additional[i], port);
            struct curl_slist *next = curl_slist_append(resolve, entry);
            if (!next) {
                curl_slist_free_all(resolve);
                return 2;
            }
            resolve = next;
        }
    }
    struct tls_peer peer = {!strcmp(argv[2], "3"), argv[3], ca, length, resolve};
    if (pair) {
        struct tls_pair result = tls_pair_fetch((unsigned)port, &peer, pair);
        char summary[64];
        tls_pair_summary(summary, sizeof(summary), &result);
        puts(summary);
    } else if (starttls) {
        struct smtp_result response = smtp_starttls((unsigned)port, &peer);
        printf("curl-%d/smtp-%ld/upload-%zu\n", (int)response.code, response.status, response.bytes);
    } else {
        struct tls_response response = tls_fetch((unsigned)port, &peer, follow);
        printf("curl-%d/http-%ld/%.*s\n", (int)response.code, response.status,
               (int)response.body_size, response.body);
    }
    curl_slist_free_all(resolve);
    return 0;
}
