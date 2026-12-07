/* Callable from the ordinary greeting and the stock executable. */
#include "mailbox.h"
#include "session.h"

int run_session(int api)
{
    const unsigned seeds[] = {11, 7, 13, 17, 19, 23, 29, 31, 37, 41};
    if (api < 0 || (unsigned)api >= sizeof(seeds) / sizeof(seeds[0])) return -2;
    if (api >= 3) return polling_handoff(api - 3, seeds[api]);
    return mailbox_exchange(api, seeds[api]);
}
