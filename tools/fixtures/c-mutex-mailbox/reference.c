#include "session.h"
#include <stdio.h>
int main(void)
{
    for (int api = 0; api < 10; ++api) {
        int value = run_session(api);
        if (value < 0 || printf("%d\n", value) < 0) return 1;
    }
    return 0;
}
