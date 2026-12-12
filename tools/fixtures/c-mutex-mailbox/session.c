/* Shared by the captured dependency and the stock executable. */
#include "mailbox.h"
#include "session.h"
#include <stddef.h>

struct session_case { const char *name; unsigned seed; };
static const struct session_case cases[] = {
    {"scheduling-solo", 11}, {"scheduling-pthread", 7}, {"scheduling-c11", 13},
    {"poll-pthread", 17}, {"poll-c11", 19}, {"poll-read-lock", 23}, {"poll-write-lock", 29},
    {"poll-semaphore", 31}, {"poll-spin", 37}, {"block-spin", 41},
    {"atomic-solo", 43}, {"atomic-publish", 47}, {"atomic-cas", 53},
    {"atomic-integer-widths", 59}, {"atomic-flag-handoff", 61},
    {"atomic-wide-cas", 67}, {"atomic-bit-handoff", 71},
    {"compiled-cpu-rendezvous", 73}, {"compiled-callback-rendezvous", 79},
    {"periodic-library-ticks", 0}, {"periodic-library-stop", 0}, {"periodic-library-rearm", 0}
};

const char *session_name(int api)
{
    return api >= 0 && (unsigned)api < sizeof(cases) / sizeof(cases[0]) ? cases[api].name : NULL;
}

int run_session(int api)
{
    if (!session_name(api)) return -2;
    if (api >= 19) return periodic_callbacks(api - 19);
    if (api >= 17) return compiled_progress(api - 17, cases[api].seed);
    if (api >= 13) return integer_handoff(api - 13, cases[api].seed);
    if (api >= 10) return atomic_handoff(api - 10, cases[api].seed);
    if (api >= 3) return polling_handoff(api - 3, cases[api].seed);
    return mailbox_exchange(api, cases[api].seed);
}
