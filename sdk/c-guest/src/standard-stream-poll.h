/* SPDX-License-Identifier: Apache-2.0
 * Included only by the optional C stream profile. Snapshot inputs before a
 * suspension and publish revents only after a successful observation.
 */
enum { MAX_POLL_TARGETS = 2, MAX_POLL_WATCHES = 8, MAX_POLL_INTERVAL_MS = 10000 };

struct stream_poll {
    struct descriptor *slots[MAX_POLL_WATCHES];
    struct descriptor *owners[MAX_POLL_TARGETS];
    nfds_t indices[MAX_POLL_WATCHES];
    short requested[MAX_POLL_WATCHES];
    short returned[MAX_INACTIVE_POLL_FDS];
    size_t entries;
    size_t owners_used;
    bool immediate;
};

static int collect_poll(struct stream_poll *polling, const struct pollfd *fds, nfds_t count) {
    for (nfds_t i = 0; i < count; ++i) {
        struct pollfd item = fds[i];
        if (item.fd < 0) continue;
        /* The stream adapter does not observe the separate libc stdio handles. */
        if (item.fd < FIRST_FD) return fail(ENOTSUP);
        struct descriptor *slot = find_descriptor(item.fd);
        if (!slot) {
            polling->returned[i] = POLLNVAL;
            polling->immediate = true;
            continue;
        }
        if (slot->busy) return fail(EBUSY);
        /* Linux TCP exposes normal bytes and urgent data. STREAMS read/write
         * bands never become ready on this transport, even when requested. */
        if (item.events & ~(POLLIN | POLLRDNORM | POLLRDBAND | POLLOUT | POLLWRNORM |
                            POLLWRBAND | POLLPRI | POLLERR | POLLHUP | POLLNVAL))
            return fail(ENOTSUP);
        if (slot->socket_error) {
            polling->returned[i] = POLLERR;
            polling->immediate = true;
            continue;
        }
        if (slot->failed) return fail(EIO);
        if (!slot->connecting && !slot->has_connection) return fail(ENOTSUP);
        size_t owner = 0;
        while (owner < polling->owners_used && polling->owners[owner] != slot) ++owner;
        if (owner == polling->owners_used) {
            if (owner == MAX_POLL_TARGETS) return fail(ENOTSUP);
            polling->owners[polling->owners_used++] = slot;
        }
        if (polling->entries == MAX_POLL_WATCHES) return fail(ENOTSUP);
        size_t n = polling->entries++;
        polling->slots[n] = slot;
        polling->indices[n] = i;
        polling->requested[n] = item.events;
    }
    return 0;
}

static latent_network_nonblocking_streams_interest_t poll_interest(short flags) {
    latent_network_nonblocking_streams_interest_t result = 0;
    if (flags & (POLLIN | POLLRDNORM)) result |= LATENT_NETWORK_NONBLOCKING_STREAMS_INTEREST_READABLE;
    if (flags & (POLLOUT | POLLWRNORM)) result |= LATENT_NETWORK_NONBLOCKING_STREAMS_INTEREST_WRITABLE;
    if (flags & POLLPRI) result |= LATENT_NETWORK_NONBLOCKING_STREAMS_INTEREST_PRIORITY;
    return result;
}

static short poll_events(latent_network_nonblocking_streams_events_t events, short requested) {
    short result = 0;
    if (events & LATENT_NETWORK_NONBLOCKING_STREAMS_EVENTS_READABLE) result |= requested & (POLLIN | POLLRDNORM);
    if (events & LATENT_NETWORK_NONBLOCKING_STREAMS_EVENTS_WRITABLE) result |= requested & (POLLOUT | POLLWRNORM);
    if (events & LATENT_NETWORK_NONBLOCKING_STREAMS_EVENTS_PRIORITY) result |= requested & POLLPRI;
    if (events & LATENT_NETWORK_NONBLOCKING_STREAMS_EVENTS_ERROR) result |= POLLERR;
    if (events & LATENT_NETWORK_NONBLOCKING_STREAMS_EVENTS_HANGUP) result |= POLLHUP;
    return result;
}

static int poll_now(uint64_t *nanos) {
    struct timespec now;
    if (clock_gettime(CLOCK_MONOTONIC, &now) != 0) return -1;
    *nanos = (uint64_t)now.tv_sec * 1000000000u + (uint64_t)now.tv_nsec;
    return 0;
}

static int observe_poll(struct stream_poll *polling, int timeout) {
    uint64_t start = 0;
    if (timeout > 0 && !polling->immediate && poll_now(&start)) return -1;
    for (;;) {
        latent_network_nonblocking_streams_watch_t watches[MAX_POLL_WATCHES];
        size_t entries[MAX_POLL_WATCHES];
        size_t used = 0;
        for (size_t n = 0; n < polling->entries; ++n) {
            struct descriptor *slot = polling->slots[n];
            if (slot->socket_error) {
                polling->returned[polling->indices[n]] |= POLLERR;
                polling->immediate = true;
                continue;
            }
            latent_network_nonblocking_streams_watch_t *watch = &watches[used];
            entries[used++] = n;
            watch->interest = poll_interest(polling->requested[n]);
            if (slot->connecting) {
                watch->target.tag = LATENT_NETWORK_NONBLOCKING_STREAMS_WATCH_TARGET_CONNECTING;
                watch->target.val.connecting = latent_network_nonblocking_streams_borrow_connect_attempt(slot->attempt);
            } else {
                watch->target.tag = LATENT_NETWORK_NONBLOCKING_STREAMS_WATCH_TARGET_ESTABLISHED;
                watch->target.val.established = borrow(slot);
            }
        }
        if (!used) return 0;
        uint32_t interval = 0;
        uint32_t *limit = NULL;
        bool more_intervals = false;
        if (polling->immediate || timeout >= 0) {
            limit = &interval;
            if (!polling->immediate && timeout > 0) {
                uint64_t now;
                if (poll_now(&now)) return -1;
                if (now < start) return fail(EIO);
                uint64_t elapsed = (now - start) / 1000000u;
                if (elapsed < (uint64_t)timeout) interval = (uint32_t)timeout - (uint32_t)elapsed;
                if (interval > MAX_POLL_INTERVAL_MS) {
                    interval = MAX_POLL_INTERVAL_MS;
                    more_intervals = true;
                }
            }
        }
        latent_network_nonblocking_streams_list_watch_t list = { .ptr = watches, .len = used };
        latent_network_nonblocking_streams_observation_t observation;
        latent_network_streams_stream_error_t error;
        if (!latent_network_nonblocking_streams_observe(&list, limit, &observation, &error))
            return fail(error_number(error.code));
        if (observation.tag == LATENT_NETWORK_NONBLOCKING_STREAMS_OBSERVATION_ELAPSED) {
            if (more_intervals) continue;
            return 0;
        }
        if (observation.val.ready.len != used || !observation.val.ready.ptr) {
            latent_network_nonblocking_streams_observation_free(&observation);
            return fail(EIO);
        }
        /* Release the returned list before another canonical call can suspend.
         * Established observations remain valid if another watch completes. */
        latent_network_nonblocking_streams_events_t events[MAX_POLL_WATCHES];
        memcpy(events, observation.val.ready.ptr, used * sizeof(*events));
        latent_network_nonblocking_streams_observation_free(&observation);
        bool changed = false;
        for (size_t i = 0; i < used; ++i) {
            size_t n = entries[i];
            struct descriptor *slot = polling->slots[n];
            if (watches[i].target.tag == LATENT_NETWORK_NONBLOCKING_STREAMS_WATCH_TARGET_CONNECTING) {
                if (!(events[i] & LATENT_NETWORK_NONBLOCKING_STREAMS_EVENTS_CONNECT_COMPLETE)) continue;
                if (slot->connecting) {
                    enum attempt_state state = refresh_attempt(slot);
                    if (state == ATTEMPT_ERROR) return -1;
                    if (state == ATTEMPT_PENDING) return fail(EIO);
                    changed = true;
                }
            } else {
                short ready = poll_events(events[i], polling->requested[n]);
                polling->returned[polling->indices[n]] |= ready;
                if (ready) polling->immediate = true;
            }
        }
        /* Only the transferred socket can report writable/readable/hangup.
         * A completed attempt is revisited under this call's original timer. */
        if (!changed) return 0;
    }
}

static int poll_streams(struct pollfd *fds, nfds_t count, int timeout) {
    struct stream_poll polling = {0};
    if (collect_poll(&polling, fds, count)) return -1;
    for (size_t i = 0; i < polling.owners_used; ++i) polling.owners[i]->busy = true;
    int status = observe_poll(&polling, timeout);
    for (size_t i = 0; i < polling.owners_used; ++i) polling.owners[i]->busy = false;
    if (status < 0) return -1;
    int ready = 0;
    for (nfds_t i = 0; i < count; ++i) {
        fds[i].revents = polling.returned[i];
        ready += fds[i].revents != 0;
    }
    return ready;
}
