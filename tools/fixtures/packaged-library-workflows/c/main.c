#include "lsf/text.h"
#define JSMN_STATIC
#define JSMN_STRICT
#include "third_party/jsmn.h"

bool exports_examples_greeting_api_greet(probe_string_t *input, probe_string_t *value,
                                         probe_string_t *error) {
    jsmn_parser parser;
    jsmntok_t tokens[3];
    jsmn_init(&parser);
    int count = input->len <= 512
        ? jsmn_parse(&parser, (const char *)input->ptr, input->len, tokens, 3) : -1;
    if (count != 2 || tokens[0].type != JSMN_ARRAY || tokens[0].size != 1
            || tokens[1].type != JSMN_STRING || tokens[1].end < tokens[1].start) {
        probe_string_free(input);
        lsf_text_error(error, "Provide one string in an array.");
        return false;
    }
    size_t size = (size_t)(tokens[1].end - tokens[1].start);
    lsf_scope_t scope;
    lsf_scope_init(&scope, 512);
    uint8_t *copy = lsf_scope_alloc(&scope, size ? size : 1, 1);
    lsf_require(copy != NULL);
    memcpy(copy, input->ptr + tokens[1].start, size);
    probe_string_free(input);
    *value = (probe_string_t){copy, size};
    lsf_string_return(&scope, value);
    lsf_scope_close(&scope);
    return true;
}
