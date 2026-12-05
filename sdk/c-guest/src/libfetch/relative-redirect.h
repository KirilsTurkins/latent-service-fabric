/* One origin-form redirect, selected by the maintained libfetch profile. */
static bool followable_status(uint16_t status, const char *flags) {
    if (status == 301 || status == 308) return true;
    return (status == 302 || status == 307) && (!flags || !strchr(flags, 'A'));
}

static char *relative_redirect_document(const latent_http_streaming_list_header_t *headers) {
    const probe_string_t *location = NULL;
    for (size_t i = 0; i < headers->len; ++i) {
        const latent_http_streaming_header_t *field = &headers->ptr[i];
        if (field->name.len != sizeof("location") - 1 ||
            !ascii_name(field->name.ptr, "location", sizeof("location") - 1)) continue;
        if (location) {
            failure(FETCH_PROTO, EINVAL, "Multiple HTTP redirect locations");
            return NULL;
        }
        location = &field->value;
    }
    if (!location || !location->len || location->len > LSF_FETCH_URL_BYTES ||
        location->ptr[0] != '/' || (location->len > 1 && location->ptr[1] == '/')) {
        failure(FETCH_MOVED, ENOTSUP, "Redirect requires a single root-relative path");
        return NULL;
    }
    for (size_t i = 0; i < location->len; ++i) {
        uint8_t c = location->ptr[i];
        if (c <= 0x20 || c == 0x7f || c == '\\') {
            failure(FETCH_PROTO, EINVAL, "Invalid HTTP redirect location");
            return NULL;
        }
    }
    char *document = malloc(location->len + 1);
    if (!document) { fetch_syserr(); return NULL; }
    memcpy(document, location->ptr, location->len);
    document[location->len] = '\0';
    return document;
}
