/* Callable from the ordinary greeting and the stock executable. */
#include "mailbox.h"
#include "session.h"

int run_session(int api)
{
    const unsigned seeds[] = {11, 7, 13};
    if (api < 0 || api > 2) return -2;
    return mailbox_exchange(api, seeds[api]);
}
