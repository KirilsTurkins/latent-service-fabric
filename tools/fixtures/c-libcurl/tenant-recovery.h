#include <pthread.h>
#include "compiled_resource.h"

struct resource_call {
    unsigned mode;
    char *output;
    int result;
};

static void *read_resource(void *argument) {
    struct resource_call *call = argument;
    call->result = compiled_resource(call->mode, call->output);
    return argument;
}

static int read_on_worker(unsigned mode, char output[128]) {
    struct resource_call call = {mode, output, 0};
    pthread_t thread;
    void *result = NULL;
    if (pthread_create(&thread, NULL, read_resource, &call) != 0) return 0;
    if (pthread_join(thread, &result) != 0) return 0;
    return result == &call && call.result;
}
