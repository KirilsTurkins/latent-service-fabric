// SPDX-License-Identifier: GPL-2.0-only
#include <kunit/test.h>
#include <linux/completion.h>
#include <linux/net.h>
#include <linux/slab.h>
#include <net/hotdata.h>
#include <linux/rtnetlink.h>
#include <net/inet_timewait_sock.h>
#include <net/net_namespace.h>
#include <linux/skbuff.h>
#include <linux/sock_diag.h>
#include <net/lsf_stream_lifetime_kunit.h>
#include <net/sock.h>
#include <net/tcp.h>

/* Boot tests run serially. Only the selected socket and its registered
 * allocations enter the table. The hooks also run from softirq/RCU context. */
static DEFINE_SPINLOCK(observer_lock);
static struct lsf_lineage lineage = { .next_owner = 1, .next_allocation = 1 };
static struct lsf_token watched_socket;
static struct lsf_admission admission;
static bool prepay_sends;
static unsigned int allocator_entries, refused_sends;
static struct lsf_key owner;
static DECLARE_COMPLETION(drained);
static unsigned int frees;
static DECLARE_COMPLETION(timewait_created);
static struct lsf_token timewait_reservation;

void lsf_kunit_timewait_birth(const struct sock *sk, const struct inet_timewait_sock *tw)
{
    unsigned long flags;
    struct lsf_token *socket_token = &watched_socket;
    u64 cookie = atomic64_read(&tw->tw_cookie);

    spin_lock_irqsave(&observer_lock, flags);
    if (timewait_reservation.generation && socket_token->address == (unsigned long)sk &&
        socket_token->cookie == cookie &&
        lsf_birth_commit(&lineage, &timewait_reservation, (unsigned long)tw, cookie)) {
        timewait_reservation = lsf_empty_token();
        complete(&timewait_created);
    }
    spin_unlock_irqrestore(&observer_lock, flags);
}


struct lsf_token lsf_kunit_before_free(unsigned int kind, const void *address, u64 cookie)
{
    struct lsf_token token = lsf_empty_token();
    unsigned long flags;

    unsigned int i;

    spin_lock_irqsave(&observer_lock, flags);
    for (i = 0; i < LSF_ALLOCATION_SLOTS; ++i) {
        const struct lsf_allocation *entry = &lineage.allocations[i];
        if (entry->phase != LSF_LIVE || entry->token.address != (unsigned long)address)
            continue;
        token = lsf_capture_free(&lineage, kind, (unsigned long)address, cookie);
        if (token.generation && kind == LSF_SOCKET && token.generation == watched_socket.generation)
            watched_socket = lsf_empty_token();
        break;
    }
    spin_unlock_irqrestore(&observer_lock, flags);
    return token;
}

void lsf_kunit_after_free(struct lsf_token token)
{
    unsigned long flags;

    if (!token.generation)
        return;
    spin_lock_irqsave(&observer_lock, flags);
    if (lsf_post_free(&lineage, token)) {
        ++frees;
        if (lsf_mechanism_drained(&lineage, owner))
            complete(&drained);
    }
    spin_unlock_irqrestore(&observer_lock, flags);
}

static bool reserve(struct lsf_token parent, unsigned int kind, size_t cost, struct lsf_token *result)
{
    unsigned long flags;
    bool ok;

    spin_lock_irqsave(&observer_lock, flags);
    ok = lsf_birth_prepare(&lineage, owner, parent, kind, cost, result);
    spin_unlock_irqrestore(&observer_lock, flags);
    return ok;
}

static bool track(struct lsf_token *token, const void *address, u64 cookie)
{
    unsigned long flags;
    bool ok;

    spin_lock_irqsave(&observer_lock, flags);
    ok = lsf_birth_commit(&lineage, token, (unsigned long)address, cookie);
    if (ok && token->kind == LSF_SOCKET)
        watched_socket = *token;
    spin_unlock_irqrestore(&observer_lock, flags);
    return ok;
}

struct counts {
    unsigned int frees, live, allocator_entries, refused_sends;
    u64 bytes;
    bool drained;
};

static struct counts snapshot(void)
{
    struct counts result;
    struct lsf_owner *record;
    unsigned long flags;

    spin_lock_irqsave(&observer_lock, flags);
    record = lsf_owner_for(&lineage, owner);
    result = (struct counts){
        .frees = frees, .live = record->allocations, .bytes = record->live_bytes,
        .allocator_entries = allocator_entries, .refused_sends = refused_sends,
        .drained = lsf_mechanism_drained(&lineage, owner),
    };
    spin_unlock_irqrestore(&observer_lock, flags);
    return result;
}

static void release_socket(void *socket) { sock_release(socket); }
static void release_sock_ref(void *sk) { sock_put(sk); }
static void release_skb_ref(void *skb) { consume_skb(skb); }

static bool begin_owner(unsigned int test_id)
{
    struct lsf_scope scope = { .identity = { 1, 2, 3, 4, 5, 6, 7, test_id } };
    unsigned long flags;
    bool ok;

    spin_lock_irqsave(&observer_lock, flags);
    reinit_completion(&drained);
    reinit_completion(&timewait_created);
    timewait_reservation = lsf_empty_token();
    watched_socket = lsf_empty_token();
    prepay_sends = false;
    frees = allocator_entries = refused_sends = 0;
    ok = lsf_owner_admit(&lineage, scope, LSF_TCP_BYTES, &owner) &&
         lsf_admission_capture(&lineage, owner, scope, &admission);
    spin_unlock_irqrestore(&observer_lock, flags);
    return ok;
}

static bool begin_drain(void)
{
    unsigned long flags;
    bool ok;

    spin_lock_irqsave(&observer_lock, flags);
    ok = lsf_begin_drain(&lineage, owner);
    spin_unlock_irqrestore(&observer_lock, flags);
    return ok;
}

static void socket_and_packet_final_frees(struct kunit *test)
{
    struct lsf_token root, header, head;
    struct socket *socket;
    struct sock *sk;
    struct sk_buff *skb;
    struct counts counts;

    KUNIT_ASSERT_TRUE(test, begin_owner(1));
    KUNIT_ASSERT_TRUE(test, reserve(lsf_empty_token(), LSF_SOCKET, 8192, &root));
    KUNIT_ASSERT_EQ(test, sock_create_kern(&init_net, AF_INET, SOCK_STREAM, IPPROTO_TCP, &socket), 0);
    KUNIT_ASSERT_EQ(test, kunit_add_action_or_reset(test, release_socket, socket), 0);
    sk = socket->sk;
    KUNIT_ASSERT_LE(test, kmem_cache_size(sk->sk_prot->slab), root.bytes);
    KUNIT_ASSERT_TRUE(test, track(&root, sk, sock_gen_cookie(sk)));

    /* This real socket reference remains after its file/descriptor owner closes. */
    sock_hold(sk);
    KUNIT_ASSERT_EQ(test, kunit_add_action_or_reset(test, release_sock_ref, sk), 0);
    KUNIT_ASSERT_TRUE(test, reserve(root, LSF_SKB_HEADER, 1024, &header));
    KUNIT_ASSERT_TRUE(test, reserve(root, LSF_SKB_HEAD, 32768, &head));
    skb = alloc_skb(8192, GFP_KERNEL);
    KUNIT_ASSERT_NOT_NULL(test, skb);
    KUNIT_ASSERT_EQ(test, kunit_add_action_or_reset(test, release_skb_ref, skb), 0);
    KUNIT_ASSERT_EQ(test, (unsigned int)skb->fclone, (unsigned int)SKB_FCLONE_UNAVAILABLE);
    KUNIT_ASSERT_FALSE(test, skb->head_frag);
    KUNIT_ASSERT_LE(test, sizeof(*skb), header.bytes);
    KUNIT_ASSERT_LE(test, ksize(skb->head), head.bytes);
    skb_set_owner_w(skb, sk);
    KUNIT_ASSERT_TRUE(test, track(&header, skb, 0));
    KUNIT_ASSERT_TRUE(test, track(&head, skb->head, 0));
    KUNIT_EXPECT_NE(test, root.generation, header.generation);
    KUNIT_EXPECT_NE(test, header.generation, head.generation);
    skb_get(skb);
    KUNIT_ASSERT_EQ(test, kunit_add_action_or_reset(test, release_skb_ref, skb), 0);

    KUNIT_ASSERT_TRUE(test, begin_drain());
    kunit_release_action(test, release_socket, socket);
    kunit_release_action(test, release_skb_ref, skb);
    counts = snapshot();
    KUNIT_EXPECT_EQ(test, counts.frees, 0U);
    KUNIT_EXPECT_EQ(test, counts.live, 3U);
    KUNIT_EXPECT_EQ(test, counts.bytes, root.bytes + header.bytes + head.bytes);
    KUNIT_EXPECT_FALSE(test, counts.drained);

    kunit_release_action(test, release_skb_ref, skb);
    counts = snapshot();
    KUNIT_EXPECT_EQ(test, counts.frees, 2U);
    KUNIT_EXPECT_EQ(test, counts.live, 1U);
    KUNIT_EXPECT_EQ(test, counts.bytes, root.bytes);
    KUNIT_EXPECT_FALSE(test, counts.drained);
    kunit_release_action(test, release_sock_ref, sk);
    KUNIT_ASSERT_NE(test, wait_for_completion_timeout(&drained, 5 * HZ), 0UL);
    counts = snapshot();
    KUNIT_EXPECT_EQ(test, counts.frees, 3U);
    KUNIT_EXPECT_EQ(test, counts.live, 0U);
    KUNIT_EXPECT_EQ(test, counts.bytes, 0ULL);
    KUNIT_EXPECT_TRUE(test, counts.drained);
}

static void last_clone_releases_shared_head_and_pair(struct kunit *test)
{
    struct lsf_token pair, head;
    struct sk_buff *original, *clone;
    struct counts counts;

    KUNIT_ASSERT_TRUE(test, begin_owner(2));
    KUNIT_ASSERT_TRUE(test, reserve(lsf_empty_token(), LSF_SKB_CLONE, 2048, &pair));
    KUNIT_ASSERT_TRUE(test, reserve(lsf_empty_token(), LSF_SKB_HEAD, 32768, &head));
    original = alloc_skb_fclone(8192, GFP_KERNEL);
    KUNIT_ASSERT_NOT_NULL(test, original);
    KUNIT_ASSERT_EQ(test, kunit_add_action_or_reset(test, release_skb_ref, original), 0);
    KUNIT_ASSERT_EQ(test, (unsigned int)original->fclone, (unsigned int)SKB_FCLONE_ORIG);
    KUNIT_ASSERT_TRUE(test, track(&pair, container_of(original, struct sk_buff_fclones, skb1), 0));
    KUNIT_ASSERT_TRUE(test, track(&head, original->head, 0));
    clone = skb_clone(original, GFP_KERNEL);
    KUNIT_ASSERT_NOT_NULL(test, clone);
    KUNIT_ASSERT_EQ(test, kunit_add_action_or_reset(test, release_skb_ref, clone), 0);
    KUNIT_ASSERT_EQ(test, (unsigned int)clone->fclone, (unsigned int)SKB_FCLONE_CLONE);
    KUNIT_ASSERT_TRUE(test, begin_drain());
    kunit_release_action(test, release_skb_ref, original);
    counts = snapshot();
    KUNIT_EXPECT_EQ(test, counts.frees, 0U);
    KUNIT_EXPECT_EQ(test, counts.bytes, pair.bytes + head.bytes);
    KUNIT_EXPECT_FALSE(test, counts.drained);
    kunit_release_action(test, release_skb_ref, clone);
    counts = snapshot();
    KUNIT_EXPECT_EQ(test, counts.frees, 2U);
    KUNIT_EXPECT_TRUE(test, counts.drained);
}

static struct socket *tcp_socket(struct kunit *test)
{
    struct socket *socket;
    if (sock_create_kern(&init_net, AF_INET, SOCK_STREAM, IPPROTO_TCP, &socket))
        return NULL;
    if (kunit_add_action_or_reset(test, release_socket, socket))
        return NULL;
    return socket;
}

static void timewait_outlives_the_connected_socket(struct kunit *test)
{
    struct sockaddr_in addr = { .sin_family = AF_INET, .sin_addr.s_addr = htonl(INADDR_LOOPBACK) };
    struct socket *listener, *client, *peer;
    struct net_device *lo = init_net.loopback_dev;
    struct lsf_token root, child;
    struct counts counts;
    unsigned long flags;
    int err;

    KUNIT_ASSERT_TRUE(test, begin_owner(3));
    rtnl_lock();
    err = dev_change_flags(lo, lo->flags | IFF_UP, NULL);
    rtnl_unlock();
    KUNIT_ASSERT_EQ(test, err, 0);
    listener = tcp_socket(test);
    KUNIT_ASSERT_NOT_NULL(test, listener);
    KUNIT_ASSERT_EQ(test, kernel_bind(listener, (struct sockaddr *)&addr, sizeof(addr)), 0);
    KUNIT_ASSERT_EQ(test, kernel_listen(listener, 1), 0);
    KUNIT_ASSERT_GT(test, kernel_getsockname(listener, (struct sockaddr *)&addr), 0);
    KUNIT_ASSERT_TRUE(test, reserve(lsf_empty_token(), LSF_SOCKET, 8192, &root));
    client = tcp_socket(test);
    KUNIT_ASSERT_NOT_NULL(test, client);
    KUNIT_ASSERT_TRUE(test, track(&root, client->sk, sock_gen_cookie(client->sk)));
    KUNIT_ASSERT_EQ(test, kernel_connect(client, (struct sockaddr *)&addr, sizeof(addr), 0), 0);
    KUNIT_ASSERT_EQ(test, kernel_accept(listener, &peer, 0), 0);
    KUNIT_ASSERT_EQ(test, kunit_add_action_or_reset(test, release_socket, peer), 0);
    KUNIT_ASSERT_TRUE(test, reserve(root, LSF_TIMEWAIT, 2048, &child));
    spin_lock_irqsave(&observer_lock, flags);
    timewait_reservation = child;
    spin_unlock_irqrestore(&observer_lock, flags);
    KUNIT_ASSERT_TRUE(test, begin_drain());
    /* Ordinary FIN processing creates the real TIME_WAIT successor. Its
     * independent reference, death-row timer and allocator run unchanged. */
    KUNIT_ASSERT_EQ(test, kernel_sock_shutdown(client, SHUT_WR), 0);
    KUNIT_ASSERT_EQ(test, kernel_sock_shutdown(peer, SHUT_WR), 0);
    KUNIT_ASSERT_NE(test, wait_for_completion_timeout(&timewait_created, 5 * HZ), 0UL);
    kunit_release_action(test, release_socket, client);
    kunit_release_action(test, release_socket, peer);
    rcu_barrier();
    counts = snapshot();
    KUNIT_EXPECT_EQ(test, counts.frees, 1U);
    KUNIT_EXPECT_EQ(test, counts.live, 1U);
    KUNIT_EXPECT_EQ(test, counts.bytes, child.bytes);
    KUNIT_EXPECT_FALSE(test, counts.drained);
    KUNIT_ASSERT_NE(test, wait_for_completion_timeout(&drained, 75 * HZ), 0UL);
    counts = snapshot();
    KUNIT_EXPECT_EQ(test, counts.frees, 2U);
    KUNIT_EXPECT_TRUE(test, counts.drained);
}

/* This is the original TCP send allocator. Only the selected test socket
 * takes the prepaid path. Other sockets keep Linux's normal allocation.
 * The two costs cover the shared fclone slab object and linear data head.
 * Fragment pages and the socket's separate TCP forward allocation have
 * different lifetimes and are outside this constructor. */
struct sk_buff *lsf_kunit_tcp_fclone(struct sock *sk, gfp_t gfp)
{
    struct lsf_allocation_cost costs[2];
    struct sk_buff_fclones *pair;
    struct lsf_bundle bundle;
    unsigned long flags;
    struct sk_buff *skb;

    spin_lock_irqsave(&observer_lock, flags);
    if (!prepay_sends || watched_socket.address != (unsigned long)sk ||
        watched_socket.cookie != atomic64_read(&sk->sk_cookie)) {
        spin_unlock_irqrestore(&observer_lock, flags);
        return alloc_skb_fclone(MAX_TCP_HEADER, gfp);
    }

    costs[0] = (struct lsf_allocation_cost){ LSF_SKB_CLONE,
        kmem_cache_size(net_hotdata.skbuff_fclone_cache) };
    /* kmalloc_reserve can select either the dedicated small-head cache or
     * the kmalloc class for this request, depending on the GFP flags. */
    costs[1] = (struct lsf_allocation_cost){ LSF_SKB_HEAD,
        max_t(size_t, kmem_cache_size(net_hotdata.skb_small_head_cache),
              kmalloc_size_roundup(SKB_HEAD_ALIGN(MAX_TCP_HEADER))) };
    if (!lsf_bundle_prepare(&lineage, admission, watched_socket, LSF_CONSTRUCT_FCLONE,
                            costs, ARRAY_SIZE(costs), &bundle)) {
        ++refused_sends;
        spin_unlock_irqrestore(&observer_lock, flags);
        return NULL;
    }
    ++allocator_entries;
    spin_unlock_irqrestore(&observer_lock, flags);

    skb = alloc_skb_fclone(MAX_TCP_HEADER, gfp);
    spin_lock_irqsave(&observer_lock, flags);
    if (!skb || skb->fclone != SKB_FCLONE_ORIG || skb->head_frag ||
        skb_end_offset(skb) + SKB_DATA_ALIGN(sizeof(struct skb_shared_info)) > costs[1].bytes) {
        /* Allocator entry occurred. An unclassified failure retains its
         * reservations. It cannot certify retirement or turn into a refund. */
        lsf_bundle_uncertain(&lineage, &bundle);
        spin_unlock_irqrestore(&observer_lock, flags);
        kfree_skb(skb);
        return NULL;
    }
    pair = container_of(skb, struct sk_buff_fclones, skb1);
    if (!lsf_bundle_commit(&lineage, &bundle, 0, (unsigned long)pair, 0) ||
        !lsf_bundle_commit(&lineage, &bundle, 1, (unsigned long)skb->head, 0)) {
        lsf_bundle_uncertain(&lineage, &bundle);
        spin_unlock_irqrestore(&observer_lock, flags);
        kfree_skb(skb);
        return NULL;
    }
    spin_unlock_irqrestore(&observer_lock, flags);
    return skb;
}

static void enable_send_accounting(void)
{
    unsigned long flags;

    spin_lock_irqsave(&observer_lock, flags);
    prepay_sends = true;
    spin_unlock_irqrestore(&observer_lock, flags);
}

static struct sk_buff *allocate_tcp_send(struct sock *sk)
{
    struct sk_buff *skb;

    lock_sock(sk);
    skb = tcp_stream_alloc_skb(sk, GFP_KERNEL, true);
    /* These packets are held before enqueue. TCP normally clears this
     * union when unlinking the packet from its retransmit/write queue. */
    if (skb)
        tcp_skb_tsorted_anchor_cleanup(skb);
    release_sock(sk);
    return skb;
}

static void tcp_send_capacity_precedes_allocation(struct kunit *test)
{
    struct lsf_token root;
    struct socket *socket;
    struct sk_buff **packets, *next;
    struct counts full, refused, after;
    unsigned int count = 0;

    KUNIT_ASSERT_TRUE(test, begin_owner(4));
    KUNIT_ASSERT_TRUE(test, reserve(lsf_empty_token(), LSF_SOCKET, 8192, &root));
    socket = tcp_socket(test);
    KUNIT_ASSERT_NOT_NULL(test, socket);
    KUNIT_ASSERT_TRUE(test, track(&root, socket->sk, sock_gen_cookie(socket->sk)));
    packets = kunit_kcalloc(test, LSF_ALLOCATION_SLOTS / 2, sizeof(*packets), GFP_KERNEL);
    KUNIT_ASSERT_NOT_NULL(test, packets);
    enable_send_accounting();
    while (count < LSF_ALLOCATION_SLOTS / 2) {
        next = allocate_tcp_send(socket->sk);
        if (!next)
            break;
        KUNIT_ASSERT_EQ(test, kunit_add_action_or_reset(test, release_skb_ref, next), 0);
        packets[count++] = next;
    }
    KUNIT_ASSERT_GT(test, count, 1U);
    KUNIT_ASSERT_LT(test, count, LSF_ALLOCATION_SLOTS / 2);
    full = snapshot();
    KUNIT_EXPECT_EQ(test, full.live, 1U + 2 * count);
    KUNIT_EXPECT_EQ(test, full.allocator_entries, count);
    KUNIT_EXPECT_EQ(test, full.refused_sends, 1U);
    KUNIT_EXPECT_LE(test, full.bytes, (u64)LSF_TCP_BYTES);
    KUNIT_ASSERT_NULL(test, allocate_tcp_send(socket->sk));
    refused = snapshot();
    KUNIT_EXPECT_EQ(test, refused.bytes, full.bytes);
    KUNIT_EXPECT_EQ(test, refused.allocator_entries, count);
    KUNIT_EXPECT_EQ(test, refused.refused_sends, 2U);

    kunit_release_action(test, release_skb_ref, packets[--count]);
    next = allocate_tcp_send(socket->sk);
    KUNIT_ASSERT_NOT_NULL(test, next);
    KUNIT_ASSERT_EQ(test, kunit_add_action_or_reset(test, release_skb_ref, next), 0);
    after = snapshot();
    KUNIT_EXPECT_EQ(test, after.allocator_entries, full.allocator_entries + 1);
    KUNIT_EXPECT_EQ(test, after.bytes, full.bytes);
    KUNIT_ASSERT_TRUE(test, begin_drain());
    kunit_release_action(test, release_skb_ref, next);
    while (count)
        kunit_release_action(test, release_skb_ref, packets[--count]);
    kunit_release_action(test, release_socket, socket);
    KUNIT_ASSERT_NE(test, wait_for_completion_timeout(&drained, 5 * HZ), 0UL);
    KUNIT_EXPECT_TRUE(test, snapshot().drained);
}

static void loopback_send_uses_prepaid_buffers(struct kunit *test)
{
    struct sockaddr_in addr = { .sin_family = AF_INET, .sin_addr.s_addr = htonl(INADDR_LOOPBACK) };
    struct socket *listener, *client, *peer;
    struct net_device *lo = init_net.loopback_dev;
    struct lsf_token root;
    struct msghdr message = {};
    char sent[] = "bounded TCP", received[sizeof(sent)];
    struct kvec tx = { sent, sizeof(sent) }, rx = { received, sizeof(received) };
    struct counts result;
    int err;

    KUNIT_ASSERT_TRUE(test, begin_owner(5));
    rtnl_lock();
    err = dev_change_flags(lo, lo->flags | IFF_UP, NULL);
    rtnl_unlock();
    KUNIT_ASSERT_EQ(test, err, 0);
    listener = tcp_socket(test);
    KUNIT_ASSERT_NOT_NULL(test, listener);
    KUNIT_ASSERT_EQ(test, kernel_bind(listener, (struct sockaddr *)&addr, sizeof(addr)), 0);
    KUNIT_ASSERT_EQ(test, kernel_listen(listener, 1), 0);
    KUNIT_ASSERT_GT(test, kernel_getsockname(listener, (struct sockaddr *)&addr), 0);
    KUNIT_ASSERT_TRUE(test, reserve(lsf_empty_token(), LSF_SOCKET, 8192, &root));
    client = tcp_socket(test);
    KUNIT_ASSERT_NOT_NULL(test, client);
    KUNIT_ASSERT_TRUE(test, track(&root, client->sk, sock_gen_cookie(client->sk)));
    KUNIT_ASSERT_EQ(test, kernel_connect(client, (struct sockaddr *)&addr, sizeof(addr), 0), 0);
    KUNIT_ASSERT_EQ(test, kernel_accept(listener, &peer, 0), 0);
    KUNIT_ASSERT_EQ(test, kunit_add_action_or_reset(test, release_socket, peer), 0);
    enable_send_accounting();
    KUNIT_ASSERT_EQ(test, kernel_sendmsg(client, &message, &tx, 1, sizeof(sent)), (int)sizeof(sent));
    KUNIT_ASSERT_EQ(test, kernel_recvmsg(peer, &message, &rx, 1, sizeof(received), MSG_WAITALL), (int)sizeof(sent));
    KUNIT_EXPECT_MEMEQ(test, sent, received, sizeof(sent));
    KUNIT_ASSERT_TRUE(test, begin_drain());
    kunit_release_action(test, release_socket, peer);
    kunit_release_action(test, release_socket, client);
    KUNIT_ASSERT_NE(test, wait_for_completion_timeout(&drained, 5 * HZ), 0UL);
    result = snapshot();
    KUNIT_EXPECT_GT(test, result.allocator_entries, 0U);
    KUNIT_EXPECT_EQ(test, result.refused_sends, 0U);
    KUNIT_EXPECT_EQ(test, result.frees, 1U + 2 * result.allocator_entries);
    KUNIT_EXPECT_TRUE(test, result.drained);
}

static struct kunit_case lifetime_cases[] = {
    KUNIT_CASE(socket_and_packet_final_frees),
    KUNIT_CASE(last_clone_releases_shared_head_and_pair),
    KUNIT_CASE(timewait_outlives_the_connected_socket),
    KUNIT_CASE(tcp_send_capacity_precedes_allocation),
    KUNIT_CASE(loopback_send_uses_prepaid_buffers),
    {}
};

static struct kunit_suite lifetime_suite = {
    .name = "lsf-stream-lifetime",
    .test_cases = lifetime_cases,
};

kunit_test_suite(lifetime_suite);
MODULE_LICENSE("GPL");
