#ifndef LSF_NEON_REQUEST_H
#define LSF_NEON_REQUEST_H

#include <stdbool.h>
#include <stddef.h>

bool outside_request(char mode, unsigned port, char *summary, size_t capacity);

#endif
