// SPDX-License-Identifier: GPL-2.0-only
#include "prepaid.h"
#include "stream-operation-private.h"

struct lsf_factory_context {
    struct lsf_prepaid_key key;
    u64 lease;
    struct net *net;
    struct lsf_stream_context stream;
    struct socket *socket;
};

struct lsf_factory_consumer {
    int (*create)(struct net *, int, int, int, struct lsf_factory_context *, struct socket **);
    void (*close)(struct socket *, struct lsf_factory_context *);
};

enum { LSF_FACTORY_BOOTSTRAP_READY = 1 };
static struct loopback_device {
    unsigned int bootstrap_state;
} loopback_device;

static DEFINE_MUTEX(factory_lock);
/* Only the dedicated broker case receives its scope from a sealed
 * session. The next tenant can enter after the original final free. */
static bool broker_case, broker_admitted;
static struct lsf_scope first_broker_scope;
static u64 first_broker_generation, first_broker_bytes;
static unsigned int first_broker_frees;
static char broker_report[2048];
static DEFINE_SPINLOCK(pool_lock);
static struct {
    struct lsf_prepaid pool;
    struct lsf_factory_context contexts[LSF_FACTORY_CONTEXTS];
    struct lsf_stream_request stream_request;
    struct lsf_stream_response stream_response;
    struct net *net;
    struct loopback_device *device;
    struct file *actor;
    u64 last_lease;
    unsigned int uncertain, reply_pending, inflight;
} factory;

static struct {
    struct lsf_prepaid_key key;
    struct lsf_prepaid_ticket ticket;
    struct file *file;
    struct file *previous;
    struct sock *retained;
    u64 overlap_bytes;
    u64 pending_bytes;
    bool pending, returned;
} loan;

/* Test-only sequential handoff. The DNS transport must complete its original
 * retirement poll before the application socket can own a fresh reservation. */
static struct counts dns_final;

static bool uses_resolved_service(unsigned int id)
{
    return (id >= 35 && id <= 37) || id == 39 || id == 40;
}

static bool finish_resolution(struct lsf_factory_context *next)
{
    unsigned int id = admission.scope.identity[7];
    struct lsf_factory_context *dns = &factory.contexts[loan.key.slot];
    u64 generation = owner.generation;

    dns_final = snapshot();
    if (!uses_resolved_service(id) || !loan.pending || !loan.returned || !loan.pending_bytes ||
        loan.previous || loan.file || loan.retained || loan.overlap_bytes != 24576 ||
        !dns_final.drained || dns_final.bytes || dns_final.live || dns_final.refused_sends ||
        !dns_final.allocator_entries || !dns_final.frees || !dns->stream.retired ||
        factory.pool.contexts[loan.key.slot].generation || dns->stream.expiry != next->stream.expiry ||
        next->lease != dns->lease + 1 || !begin_owner(id) || owner.generation <= generation)
        return false;
    memset(&loan, 0, sizeof(loan));
    return true;
}

static int loopback_create(struct net *net, int family, int type, int protocol,
                           struct lsf_factory_context *context, struct socket **result)
{
    struct lsf_token root;
    struct file *file;
    lsf_u64 offset;
    unsigned long flags;
    int ok;
    bool udp = type == SOCK_DGRAM && protocol == IPPROTO_UDP;
    bool tcp = type == SOCK_STREAM && protocol == IPPROTO_TCP;
    bool fallback = tcp && context->stream.purpose == LSF_STREAM_DNS_UDP;

    if (net != &init_net || family != AF_INET || (!udp && !tcp) ||
        (context->key.slot >= 2) != (udp || fallback))
        return -EPERM;
    if (broker_case) {
        struct lsf_scope scope = factory.pool.contexts[0].scope;

        if (broker_admitted || !tcp || fallback || context->key.slot ||
            (first_broker_generation && lsf_scope_equal(first_broker_scope, scope)) ||
            !begin_scoped_owner(scope, LSF_TCP_BYTES))
            return -EPERM;
        broker_admitted = true;
    }
    if (!lsf_scope_equal(factory.pool.contexts[context->key.slot].scope, admission.scope))
        return -EPERM;
    if (fallback) {
        if (!loan.file || loan.previous || sock_from_file(loan.file) != context->socket ||
            context->key.slot != loan.key.slot || context->key.generation != loan.key.generation)
            return -EPERM;
    } else {
        if (loan.ticket.slot && (!tcp || !finish_resolution(context)))
            return -ENOBUFS;
        loan.key = context->key;
        spin_lock_irqsave(&pool_lock, flags);
        ok = lsf_prepaid_allocate(&factory.pool, loan.key, udp ? LSF_DNS_BYTES : LSF_TCP_BYTES, 0,
                                  (struct lsf_prepaid_ticket){0}, &loan.ticket, &offset);
        spin_unlock_irqrestore(&pool_lock, flags);
        if (!ok)
            return -ENOBUFS;
    }
    file = create_socket_file(&root, udp);
    if (IS_ERR(file))
        return PTR_ERR(file);
    loan.previous = loan.file;
    loan.file = file;
    *result = sock_from_file(file);
    if (fallback) {
        loan.overlap_bytes = snapshot().bytes;
    } else {
        loan.retained = (*result)->sk;
        sock_hold(loan.retained);
    }
    if (tcp)
        enable_send_accounting();
    return 0;
}

static void loopback_close(struct socket *socket, struct lsf_factory_context *context)
{
    if (context->key.slot != loan.key.slot || context->key.generation != loan.key.generation) {
        factory.uncertain = 1;
        return;
    }
    if (loan.previous && sock_from_file(loan.previous) == socket) {
        fput(loan.previous);
        loan.previous = NULL;
        return;
    }
    if (!loan.file || sock_from_file(loan.file) != socket || !begin_drain()) {
        factory.uncertain = 1;
        return;
    }
    fput(loan.file);
    loan.file = NULL;
}

static const struct lsf_factory_consumer *lsf_factory_selected_consumer(void)
{
    static const struct lsf_factory_consumer consumer = {
        .create = loopback_create,
        .close = loopback_close,
    };

    return &consumer;
}

static bool lsf_factory_actor(struct file *file)
{
    return file == factory.actor && file->private_data == &factory &&
           uid_eq(current_euid(), KUIDT_INIT(65534));
}

static int lsf_factory_device_firmware_retirement_error(void)
{
    return factory.net == &init_net && netif_running(init_net.loopback_dev) ? 0 : -ENETDOWN;
}

#include "factory-stream-operations.c"

static ssize_t loopback_write_iter(struct kiocb *iocb, struct iov_iter *from)
{
    unsigned long flags;

    if (loan.pending && !loan.returned && snapshot().drained) {
        spin_lock_irqsave(&pool_lock, flags);
        loan.returned = lsf_prepaid_return(&factory.pool, loan.key, loan.ticket);
        spin_unlock_irqrestore(&pool_lock, flags);
        if (!loan.returned)
            return -EIO;
    }
    return lsf_factory_stream_write_iter(iocb, from);
}

/* Only the test consumer can issue the next scope. The previous socket
 * must have reached actual final free and returned its original ticket. */
static struct {
    u64 generation, pending_bytes;
    unsigned int frees;
} recycled[4];

static bool record_recycle(unsigned int id)
{
    unsigned int index = id - 41;
    struct counts final = snapshot();
    u64 generation = owner.generation;

    if (recycled[index].generation || !loan.pending || !loan.pending_bytes || !loan.returned ||
        loan.previous || loan.file || loan.retained || loan.key.slot != 0 ||
        loan.key.generation != 2 * index + 1 || factory.pool.contexts[0].generation ||
        !factory.contexts[0].stream.retired || factory.last_lease != index + 1 ||
        !final.drained || final.bytes || final.live || final.refused_sends ||
        !final.allocator_entries || !final.frees)
        return false;
    recycled[index].generation = generation;
    recycled[index].pending_bytes = loan.pending_bytes;
    recycled[index].frees = final.frees;
    if (index == ARRAY_SIZE(recycled) - 1)
        return true;
    if (!begin_owner(id + 1) || owner.generation <= generation)
        return false;
    memset(&loan, 0, sizeof(loan));
    return true;
}

static ssize_t loopback_read_iter(struct kiocb *iocb, struct iov_iter *to)
{
    ssize_t result = lsf_factory_stream_read_iter(iocb, to);
    unsigned int id = admission.scope.identity[7];

    if (result > 0 && broker_case && !first_broker_generation &&
        le32_to_cpu(factory.stream_response.operation) == LSF_STREAM_RETIRED &&
        le32_to_cpu(factory.stream_response.status) == LSF_STREAM_COMPLETE) {
        struct counts final = snapshot();

        if (!broker_admitted || !loan.pending_bytes || !loan.returned || loan.retained ||
            loan.file || loan.previous || loan.key.generation != 1 || factory.last_lease != 1 ||
            factory.pool.contexts[0].generation || !factory.contexts[0].stream.retired ||
            !final.drained || final.live || final.bytes || !final.frees || final.refused_sends)
            return -EIO;
        first_broker_generation = owner.generation;
        first_broker_scope = admission.scope;
        first_broker_frees = final.frees;
        first_broker_bytes = loan.pending_bytes;
        memset(&loan, 0, sizeof(loan));
        broker_admitted = false;
        return result;
    }

    if (result > 0 && !broker_case && id >= 41 && id <= 44 &&
        le32_to_cpu(factory.stream_response.operation) == LSF_STREAM_RETIRED &&
        le32_to_cpu(factory.stream_response.status) == LSF_STREAM_COMPLETE && !record_recycle(id))
        return -EIO;

    if (result > 0 && loan.retained && !loan.file &&
        le32_to_cpu(factory.stream_response.operation) == LSF_STREAM_RETIRED &&
        le32_to_cpu(factory.stream_response.status) == LSF_STREAM_PENDING) {
        loan.pending_bytes = snapshot().bytes;
        loan.pending = true;
        sock_put(loan.retained);
        loan.retained = NULL;
    }
    return result;
}

static const struct file_operations loopback_operations = {
    .owner = THIS_MODULE,
    .write_iter = loopback_write_iter,
    .read_iter = loopback_read_iter,
};

static void release_loan(void *unused)
{
    if (loan.previous)
        fput(loan.previous);
    if (loan.file)
        fput(loan.file);
    if (loan.retained)
        sock_put(loan.retained);
}

/* Separate, write-only KUnit telemetry. This cannot return a loan or affect
 * the final-free observations on the original factory descriptor. */
static struct lsf_provider_memory measured;

static ssize_t memory_write(struct file *file, const char __user *data, size_t count, loff_t *offset)
{
    if (broker_case)
        return simple_write_to_buffer(broker_report, sizeof(broker_report) - 1, offset, data, count);
    if (count != sizeof(measured) || *offset)
        return -EINVAL;
    return simple_write_to_buffer(&measured, sizeof(measured), offset, data, count);
}

static const struct file_operations memory_operations = {
    .owner = THIS_MODULE,
    .write = memory_write,
};

static void provider_lifetime(struct kunit *test, char *mode, unsigned int generation)
{
    bool named = uses_resolved_service(generation);
    bool resolver = generation == 21 || (generation >= 30 && generation <= 32) || generation == 38;
    bool tls = (generation >= 22 && generation <= 29) || named;
    struct file *file, *report;
    struct counts counts;
    int err;

    memset(&dns_final, 0, sizeof(dns_final));
    memset(recycled, 0, sizeof(recycled));
    broker_case = generation == 45 || generation == 46;
    broker_admitted = false;
    first_broker_generation = 0;
    memset(broker_report, 0, sizeof(broker_report));
    if (!broker_case)
        KUNIT_ASSERT_TRUE(test, begin_owner_with_limit(generation, (resolver || named) ? LSF_DNS_BYTES : LSF_TCP_BYTES));
    rtnl_lock();
    err = dev_change_flags(init_net.loopback_dev, init_net.loopback_dev->flags | IFF_UP, NULL);
    rtnl_unlock();
    KUNIT_ASSERT_EQ(test, err, 0);
    memset(&factory, 0, sizeof(factory));
    memset(&loan, 0, sizeof(loan));
    factory.net = &init_net;
    KUNIT_ASSERT_TRUE(test, lsf_prepaid_initialize(&factory.pool));
    factory.device = &loopback_device;
    factory.device->bootstrap_state = LSF_FACTORY_BOOTSTRAP_READY;
    file = anon_inode_getfile("[lsf-loopback-provider]", &loopback_operations, &factory, O_RDWR);
    KUNIT_ASSERT_NOT_ERR_OR_NULL(test, file);
    KUNIT_ASSERT_EQ(test, kunit_add_action_or_reset(test, release_client_file, file), 0);
    KUNIT_ASSERT_EQ(test, kunit_add_action_or_reset(test, release_loan, &loan), 0);
    memset(&measured, 0, sizeof(measured));
    report = anon_inode_getfile("[lsf-test-memory]", &memory_operations, NULL, O_WRONLY);
    KUNIT_ASSERT_NOT_ERR_OR_NULL(test, report);
    KUNIT_ASSERT_EQ(test, kunit_add_action_or_reset(test, release_client_file, report), 0);
    factory.actor = file;
    err = run_client(mode, file, report);
    factory.actor = NULL;
    if (broker_case && err) {
        const char *location = strstr(broker_report, "panicked at ");

        kunit_info(test, "Broker client stopped with code %d, admitted %d, pending %d, returned %d",
                   err, broker_admitted, loan.pending, loan.returned);
        if (location) {
            size_t length = strcspn(location, "\r\n");

            if (length < 180 && strstr(location, ".rs:"))
                kunit_info(test, "Broker test %.*s", (int)length, location);
        }
    }
    KUNIT_ASSERT_EQ(test, err, 0);
    counts = snapshot();
    KUNIT_EXPECT_TRUE(test, counts.drained);
    KUNIT_EXPECT_EQ(test, counts.live, 0U);
    KUNIT_EXPECT_EQ(test, counts.bytes, 0ULL);
    if (generation == 33)
        KUNIT_EXPECT_EQ(test, counts.allocator_entries, 0U);
    else
        KUNIT_EXPECT_GT(test, counts.allocator_entries, 0U);
    KUNIT_EXPECT_GT(test, loan.pending_bytes, 0ULL);
    KUNIT_EXPECT_EQ(test, counts.refused_sends, 0U);
    KUNIT_EXPECT_TRUE(test, loan.pending && loan.returned);
    KUNIT_EXPECT_EQ(test, loan.overlap_bytes, resolver ? 24576ULL : 0ULL);
    if (generation == 41) {
        unsigned int i;

        KUNIT_EXPECT_EQ(test, factory.pool.next_generation, 9ULL);
        for (i = 0; i < ARRAY_SIZE(recycled); ++i) {
            KUNIT_EXPECT_GT(test, recycled[i].generation, 0ULL);
            kunit_info(test, "LSFREUSE %u %llu %llu %u", i, recycled[i].generation,
                       recycled[i].pending_bytes, recycled[i].frees);
        }
    } else {
        KUNIT_EXPECT_EQ(test, factory.pool.next_generation, (named || broker_case) ? 5ULL : 3ULL);
    }
    KUNIT_EXPECT_EQ(test, dns_final.drained, named);
    if (named)
        kunit_info(test, "DNS retired with %u final frees before TLS admission", dns_final.frees);
    KUNIT_EXPECT_TRUE(test, factory.contexts[loan.key.slot].stream.retired);
    KUNIT_EXPECT_EQ(test, factory.pool.contexts[loan.key.slot].generation, 0ULL);
    KUNIT_EXPECT_EQ(test, factory.uncertain | factory.inflight | factory.reply_pending, 0U);
    if (broker_case) {
        const char *line = strstr(broker_report, "LSFBUDGET ");
        const char *cancel = strstr(broker_report, "LSFCANCEL ");
        const char *bank = strstr(broker_report, "LSFBANK ");
        bool encrypted = generation == 46;
        unsigned long long minimum = encrypted ? 262144ULL : 98304ULL;
        unsigned long long baseline, charged;

        KUNIT_ASSERT_GT(test, first_broker_generation, 0ULL);
        KUNIT_ASSERT_GT(test, owner.generation, first_broker_generation);
        KUNIT_ASSERT_EQ(test, factory.last_lease, 2ULL);
        KUNIT_ASSERT_EQ(test, loan.key.generation, 3ULL);
        KUNIT_ASSERT_NOT_NULL(test, bank);
        KUNIT_ASSERT_TRUE(test, strstarts(bank, "LSFBANK 1 1\n"));
        kunit_info(test, "Root observer unavailable, one bank quarantined with one maintenance owner");
        KUNIT_ASSERT_NOT_NULL(test, cancel);
        KUNIT_ASSERT_EQ(test, sscanf(cancel, "LSFCANCEL %llu %llu", &baseline, &charged), 2);
        KUNIT_ASSERT_GE(test, charged, minimum);
        kunit_info(test, "%s %llu %llu %llu %u", encrypted ? "LSFCRYPTCANCEL" : "LSFCANCEL",
                   baseline, charged, first_broker_bytes, first_broker_frees);
        KUNIT_ASSERT_TRUE(test, broker_admitted);
        KUNIT_ASSERT_NOT_NULL(test, line);
        KUNIT_ASSERT_EQ(test, sscanf(line, "LSFBUDGET %llu %llu", &baseline, &charged), 2);
        KUNIT_ASSERT_GE(test, charged, minimum);
        kunit_info(test, "%s %llu %llu %llu %u", encrypted ? "LSFCRYPT" : "LSFBROKER",
                   baseline, charged, loan.pending_bytes, counts.frees);
        return;
    }
    KUNIT_EXPECT_GT(test, measured.stack_resident, 0ULL);
    KUNIT_EXPECT_LE(test, measured.stack_resident, (u64)LSF_KUNIT_STACK_BYTES);
    KUNIT_EXPECT_EQ(test, measured.roots_peak != 0, tls);
    KUNIT_EXPECT_EQ(test, measured.tls_peak != 0, tls);
    KUNIT_EXPECT_EQ(test, measured.dns_peak != 0, (generation >= 30 && generation <= 32) ||
                    (generation >= 35 && generation <= 40));
    KUNIT_EXPECT_LE(test, measured.roots_peak, 65536ULL);
    KUNIT_EXPECT_LE(test, measured.tls_peak, 262144ULL);
    KUNIT_EXPECT_LE(test, measured.dns_peak, 65536ULL);
    kunit_info(test, "LSFMEM %s %llu %llu %llu %llu %llu %u %u", mode, measured.stack_resident,
               measured.roots_peak, measured.tls_peak, measured.dns_peak, loan.pending_bytes,
               counts.frees, dns_final.frees);
    kunit_info(test, "Rust provider observed pending retirement followed by %u final frees", counts.frees);
    kunit_info(test, "%s retained %llu bytes at first retirement poll", mode, loan.pending_bytes);
}

static void userspace_provider_slot_reuse(struct kunit *test)
{
    provider_lifetime(test, "provider-slot-reuse", 41);
}

static void userspace_provider_broker_session(struct kunit *test)
{
    provider_lifetime(test, "provider-broker", 45);
}

static void userspace_provider_broker_tls(struct kunit *test)
{
    provider_lifetime(test, "provider-broker-tls", 46);
}

static void userspace_provider_named_tls12(struct kunit *test)
{
    provider_lifetime(test, "provider-named-tls12", 35);
}

static void userspace_provider_named_tls13(struct kunit *test)
{
    provider_lifetime(test, "provider-named-tls13", 36);
}

static void userspace_provider_alias_certificate_denied(struct kunit *test)
{
    provider_lifetime(test, "provider-alias-cert-denied", 37);
}

static void userspace_provider_named_address_denied(struct kunit *test)
{
    provider_lifetime(test, "provider-named-address-denied", 38);
}

static void userspace_provider_cancel_tls12(struct kunit *test)
{
    provider_lifetime(test, "provider-cancel-tls12", 39);
}

static void userspace_provider_cancel_tls13(struct kunit *test)
{
    provider_lifetime(test, "provider-cancel-tls13", 40);
}

static void userspace_provider_cancel_before_connect(struct kunit *test)
{
    provider_lifetime(test, "provider-cancel-before-connect", 33);
}

static void userspace_provider_cancel_after_write(struct kunit *test)
{
    provider_lifetime(test, "provider-cancel-after-write", 34);
}

static void userspace_provider_retires_after_final_free(struct kunit *test)
{
    provider_lifetime(test, "provider", 20);
}

static void userspace_provider_dns_fallback_shares_owner(struct kunit *test)
{
    provider_lifetime(test, "provider-dns", 21);
}

static void userspace_provider_dns_cache(struct kunit *test)
{
    provider_lifetime(test, "provider-cache", 30);
}

static void userspace_provider_dns_address_denied(struct kunit *test)
{
    provider_lifetime(test, "provider-address-denied", 31);
}

static void userspace_provider_dns_alias(struct kunit *test)
{
    provider_lifetime(test, "provider-alias", 32);
}

static void userspace_provider_tls12_retires(struct kunit *test)
{
    provider_lifetime(test, "provider-tls12", 22);
}

static void userspace_provider_tls13_retires(struct kunit *test)
{
    provider_lifetime(test, "provider-tls13", 23);
}

static void userspace_provider_tls_name_denied(struct kunit *test)
{
    provider_lifetime(test, "provider-wrong-name", 24);
}

static void userspace_provider_tls_issuer_denied(struct kunit *test)
{
    provider_lifetime(test, "provider-untrusted", 25);
}

static void userspace_provider_tls12_maximum_chain(struct kunit *test)
{
    provider_lifetime(test, "provider-max-tls12", 26);
}

static void userspace_provider_tls13_maximum_chain(struct kunit *test)
{
    provider_lifetime(test, "provider-max-tls13", 27);
}

static void userspace_provider_tls12_missing_notify(struct kunit *test)
{
    provider_lifetime(test, "provider-no-notify", 28);
}

static void userspace_provider_tls13_partial_record(struct kunit *test)
{
    provider_lifetime(test, "provider-partial", 29);
}
