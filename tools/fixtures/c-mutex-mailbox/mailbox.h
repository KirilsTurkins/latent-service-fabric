int mailbox_exchange(int api, unsigned seed);
int polling_handoff(int operation, unsigned seed);
int atomic_handoff(int mode, unsigned seed);
int integer_handoff(int mode, unsigned seed);
int compiled_progress(int callbacks, unsigned seed);
int periodic_callbacks(int mode);
