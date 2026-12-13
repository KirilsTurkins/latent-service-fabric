// SPDX-License-Identifier: GPL-2.0-only
#include <kunit/test.h>
#include <linux/completion.h>
#include <linux/net.h>
#include <linux/poll.h>
#include <linux/unaligned.h>
#ifdef CONFIG_LSF_STREAM_LIFETIME_Q35_KUNIT_TEST
#include <linux/delay.h>
#include <linux/etherdevice.h>
#include <linux/pci.h>
#endif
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
#include <net/udp.h>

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
#ifdef CONFIG_LSF_STREAM_LIFETIME_USERSPACE_KUNIT_TEST
static DECLARE_WAIT_QUEUE_HEAD(observer_events);
#endif
static unsigned int frees;
static struct page *watched_fragment_page;
static DECLARE_COMPLETION(timewait_created);
#define TIMEWAIT_ALLOWANCE 2048U
static unsigned int timewait_allocations, timewait_refusals;

struct inet_timewait_sock *lsf_kunit_timewait_alloc(const struct sock *sk)
{
    struct kmem_cache *slab = sk->sk_prot_creator->twsk_prot->twsk_slab;
    const struct lsf_allocation_cost cost = { LSF_TIMEWAIT, TIMEWAIT_ALLOWANCE };
    struct inet_timewait_sock *tw;
    struct lsf_bundle bundle;
    unsigned long flags;
    u64 cookie;

    spin_lock_irqsave(&observer_lock, flags);
    cookie = atomic64_read(&sk->sk_cookie);
    if (watched_socket.address != (unsigned long)sk || watched_socket.cookie != cookie) {
        spin_unlock_irqrestore(&observer_lock, flags);
        return kmem_cache_alloc(slab, GFP_ATOMIC);
    }
    if (kmem_cache_size(slab) > cost.bytes ||
        !lsf_bundle_prepare(&lineage, admission, watched_socket, LSF_CONSTRUCT_TIMEWAIT,
                            &cost, 1, &bundle)) {
        ++timewait_refusals;
        spin_unlock_irqrestore(&observer_lock, flags);
        return NULL;
    }
    ++timewait_allocations;
    spin_unlock_irqrestore(&observer_lock, flags);

    /* inet_twsk_alloc copies the original cookie into this successor before
     * publishing it. The reservation belongs to this allocator invocation. */
    tw = kmem_cache_alloc(slab, GFP_ATOMIC);
    spin_lock_irqsave(&observer_lock, flags);
    if (!tw || !lsf_bundle_commit(&lineage, &bundle, 0, (unsigned long)tw, cookie)) {
        lsf_bundle_uncertain(&lineage, &bundle);
        spin_unlock_irqrestore(&observer_lock, flags);
        if (tw)
            kmem_cache_free(slab, tw);
        return NULL;
    }
    complete(&timewait_created);
    spin_unlock_irqrestore(&observer_lock, flags);
    return tw;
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

/* Compare the page descriptor, never a data-address alias. Most allocator
 * returns belong to unrelated kernel owners and need no observer lock. */
struct lsf_token lsf_kunit_before_fragment_return(struct page *page)
{
    struct lsf_token token = lsf_empty_token();
    unsigned long flags;

    if (READ_ONCE(watched_fragment_page) != page)
        return token;
    spin_lock_irqsave(&observer_lock, flags);
    if (watched_fragment_page == page) {
        token = lsf_capture_free(&lineage, LSF_SKB_HEAD, (unsigned long)page, 0);
        if (token.generation)
            WRITE_ONCE(watched_fragment_page, NULL);
    }
    spin_unlock_irqrestore(&observer_lock, flags);
    return token;
}

static void complete_free_locked(struct lsf_token token)
{
    if (lsf_post_free(&lineage, token)) {
        ++frees;
        if (lsf_mechanism_drained(&lineage, owner)) {
            complete(&drained);
#ifdef CONFIG_LSF_STREAM_LIFETIME_USERSPACE_KUNIT_TEST
            wake_up_interruptible_poll(&observer_events, EPOLLIN | EPOLLRDNORM);
#endif
        }
    }
}

void lsf_kunit_after_free(struct lsf_token token)
{
    unsigned long flags;

    if (!token.generation)
        return;
    spin_lock_irqsave(&observer_lock, flags);
    complete_free_locked(token);
    spin_unlock_irqrestore(&observer_lock, flags);
}

void lsf_kunit_free_skb_bulk(struct kmem_cache *slab, unsigned int count, void **objects)
{
    struct {
        unsigned int slot;
        u64 generation;
    } captured[LSF_KUNIT_SKB_BULK_MAX];
    unsigned int i, used = 0;
    unsigned long flags;

    if (WARN_ON_ONCE(count > ARRAY_SIZE(captured))) {
        /* Unknown groups keep their original charges. */
        kmem_cache_free_bulk(slab, count, objects);
        return;
    }
    for (i = 0; i < count; ++i) {
        struct lsf_token token = lsf_kunit_before_free(LSF_SKB_HEADER, objects[i], 0);
        if (token.generation) {
            captured[used].slot = token.slot;
            captured[used++].generation = token.generation;
        }
    }
    kmem_cache_free_bulk(slab, count, objects);
    /* The allocator may have overwritten the pointer array. The original
     * ledger retains each complete token in FREE_CAPTURED until this call. */
    spin_lock_irqsave(&observer_lock, flags);
    for (i = 0; i < used; ++i) {
        struct lsf_allocation *entry = &lineage.allocations[captured[i].slot];
        if (entry->phase == LSF_FREE_CAPTURED &&
            entry->token.generation == captured[i].generation &&
            entry->token.kind == LSF_SKB_HEADER)
            complete_free_locked(entry->token);
        else
            lineage.poisoned = 1;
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

static bool begin_scoped_owner(struct lsf_scope scope, u64 maximum)
{
    unsigned long flags;
    bool ok;

    spin_lock_irqsave(&observer_lock, flags);
    reinit_completion(&drained);
    reinit_completion(&timewait_created);
    timewait_allocations = timewait_refusals = 0;
    watched_socket = lsf_empty_token();
    prepay_sends = false;
    WRITE_ONCE(watched_fragment_page, NULL);
    frees = allocator_entries = refused_sends = 0;
    ok = lsf_owner_admit(&lineage, scope, maximum, &owner) &&
         lsf_admission_capture(&lineage, owner, scope, &admission);
    spin_unlock_irqrestore(&observer_lock, flags);
#ifdef CONFIG_LSF_STREAM_LIFETIME_USERSPACE_KUNIT_TEST
    if (ok)
        wake_up_interruptible_poll(&observer_events, EPOLLERR);
#endif
    return ok;
}

static bool begin_owner_with_limit(unsigned int test_id, u64 maximum)
{
    struct lsf_scope scope = { .identity = { 1, 2, 3, 4, 5, 6, 7, test_id } };

    return begin_scoped_owner(scope, maximum);
}

static bool begin_owner(unsigned int test_id)
{
    return begin_owner_with_limit(test_id, LSF_TCP_BYTES);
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
    struct lsf_token root;
    struct counts counts;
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
    KUNIT_EXPECT_EQ(test, counts.bytes, (u64)TIMEWAIT_ALLOWANCE);
    KUNIT_EXPECT_FALSE(test, counts.drained);
    KUNIT_ASSERT_NE(test, wait_for_completion_timeout(&drained, 75 * HZ), 0UL);
    counts = snapshot();
    KUNIT_EXPECT_EQ(test, counts.frees, 2U);
    KUNIT_EXPECT_EQ(test, timewait_allocations, 1U);
    KUNIT_EXPECT_EQ(test, timewait_refusals, 0U);
    KUNIT_EXPECT_TRUE(test, counts.drained);
}

static void tcp_timewait_capacity_precedes_allocation(struct kunit *test)
{
    struct inet_timewait_sock *tw;
    struct lsf_token root;
    struct socket *socket;
    struct counts counts;

    KUNIT_ASSERT_TRUE(test, begin_owner(15));
    KUNIT_ASSERT_TRUE(test, reserve(lsf_empty_token(), LSF_SOCKET, LSF_TCP_BYTES, &root));
    socket = tcp_socket(test);
    KUNIT_ASSERT_NOT_NULL(test, socket);
    KUNIT_ASSERT_TRUE(test, track(&root, socket->sk, sock_gen_cookie(socket->sk)));
    tw = inet_twsk_alloc(socket->sk, &sock_net(socket->sk)->ipv4.tcp_death_row, TCP_TIME_WAIT);
    KUNIT_ASSERT_PTR_EQ(test, tw, NULL);
    counts = snapshot();
    KUNIT_EXPECT_EQ(test, timewait_allocations, 0U);
    KUNIT_EXPECT_EQ(test, timewait_refusals, 1U);
    KUNIT_EXPECT_EQ(test, counts.live, 1U);
    KUNIT_EXPECT_EQ(test, counts.bytes, root.bytes);
    KUNIT_ASSERT_TRUE(test, begin_drain());
    kunit_release_action(test, release_socket, socket);
    KUNIT_EXPECT_NE(test, wait_for_completion_timeout(&drained, 5 * HZ), 0UL);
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

#ifdef CONFIG_LSF_STREAM_LIFETIME_Q35_KUNIT_TEST
static void release_pci_ref(void *device) { pci_dev_put(device); }
static void release_netdev_ref(void *device) { dev_put(device); }

static void close_netdev(void *device)
{
    rtnl_lock();
    dev_close(device);
    rtnl_unlock();
}

struct frame_receiver {
    struct packet_type handler;
    struct completion arrived;
};

static const u8 frame_payload[] = "LSF virtio transmit";

static int receive_test_frame(struct sk_buff *skb, struct net_device *dev,
                              struct packet_type *type, struct net_device *original)
{
    struct frame_receiver *receiver = container_of(type, struct frame_receiver, handler);
    u8 bytes[sizeof(frame_payload)];

    if (!skb_copy_bits(skb, 0, bytes, sizeof(bytes)) &&
        !memcmp(bytes, frame_payload, sizeof(bytes)))
        complete(&receiver->arrived);
    consume_skb(skb);
    return NET_RX_SUCCESS;
}

static void remove_receiver(void *type) { dev_remove_pack(type); }

static int open_test_netdev(struct kunit *test, struct net_device *dev)
{
    int err;
    rtnl_lock();
    err = dev_open(dev, NULL);
    rtnl_unlock();
    if (err)
        return err;
    err = kunit_add_action_or_reset(test, close_netdev, dev);
    if (err)
        return err;
    for (unsigned int attempt = 0; attempt < 100 && !netif_carrier_ok(dev); ++attempt)
        msleep(20);
    rtnl_lock();
    linkwatch_sync_dev(dev);
    rtnl_unlock();
    return netif_carrier_ok(dev) ? 0 : -ENOLINK;
}

/* The third virtual device starts with an empty RX ring. Follow the first
 * page from its pre-allocation reservation through posting, unbinding and
 * the independent reference that can outlive the driver. */
static struct net_device *rx_target;
static struct page *rx_held;
static atomic_t rx_posted = ATOMIC_INIT(0);

bool lsf_kunit_virtio_rx_refill(struct net_device *dev, unsigned int size,
                                struct page_frag *frag, gfp_t gfp)
{
    struct lsf_token token;

    if (frag->page || READ_ONCE(rx_target) != dev || cmpxchg(&rx_target, dev, NULL) != dev)
        return skb_page_frag_refill(size, frag, gfp);
    if (!reserve(lsf_empty_token(), LSF_SKB_HEAD, PAGE_SIZE << SKB_FRAG_PAGE_ORDER, &token))
        return false;
    /* A failed or unclassified allocation keeps its reservation for inspection. */
    if (!skb_page_frag_refill(size, frag, gfp) || page_size(frag->page) > token.bytes ||
        !track(&token, frag->page, 0))
        return false;
    get_page(frag->page);
    WRITE_ONCE(watched_fragment_page, frag->page);
    WRITE_ONCE(rx_held, frag->page);
    return true;
}

void lsf_kunit_virtio_rx_posted(struct page *page)
{
    if (READ_ONCE(rx_held) == page)
        atomic_inc(&rx_posted);
}

static void put_virtio_parent(void *parent) { put_device(parent); }

static void release_rx_capture(void *unused)
{
    struct page *page;

    WRITE_ONCE(rx_target, NULL);
    page = xchg(&rx_held, NULL);
    if (page)
        put_page(page);
}

static void virtio_receive_page_survives_driver_removal(struct kunit *test)
{
    struct net_device *dev;
    struct device *parent;
    struct page *page;
    struct counts held;

    KUNIT_ASSERT_TRUE(test, begin_owner(11));
    dev = dev_get_by_name(&init_net, "eth2");
    KUNIT_ASSERT_NOT_NULL(test, dev);
    KUNIT_ASSERT_EQ(test, kunit_add_action_or_reset(test, release_netdev_ref, dev), 0);
    KUNIT_ASSERT_FALSE(test, netif_running(dev));
    parent = get_device(dev->dev.parent);
    KUNIT_ASSERT_NOT_NULL(test, parent);
    KUNIT_ASSERT_EQ(test, kunit_add_action_or_reset(test, put_virtio_parent, parent), 0);
    KUNIT_ASSERT_STREQ(test, dev_driver_string(parent), "virtio_net");
    KUNIT_ASSERT_EQ(test, kunit_add_action_or_reset(test, release_rx_capture, NULL), 0);
    atomic_set(&rx_posted, 0);
    WRITE_ONCE(rx_target, dev);
    KUNIT_ASSERT_EQ(test, open_test_netdev(test, dev), 0);
    page = READ_ONCE(rx_held);
    KUNIT_ASSERT_NOT_NULL(test, page);
    KUNIT_ASSERT_GT(test, atomic_read(&rx_posted), 0);
    KUNIT_ASSERT_GT(test, page_ref_count(page), 1);
    KUNIT_ASSERT_TRUE(test, begin_drain());
    kunit_release_action(test, close_netdev, dev);
    kunit_release_action(test, release_netdev_ref, dev);
    /* Unregistration waits for netdev references. Keep only the parent
     * device and the independent page reference across the normal removal. */
    device_release_driver(parent);
    KUNIT_EXPECT_EQ(test, page_ref_count(page), 1);
    held = snapshot();
    KUNIT_EXPECT_EQ(test, held.live, 1U);
    KUNIT_EXPECT_GE(test, held.bytes, (u64)page_size(page));
    KUNIT_EXPECT_FALSE(test, held.drained);
    kunit_release_action(test, release_rx_capture, NULL);
    KUNIT_ASSERT_NE(test, wait_for_completion_timeout(&drained, HZ), 0UL);
    held = snapshot();
    KUNIT_EXPECT_EQ(test, held.frees, 1U);
    KUNIT_EXPECT_EQ(test, held.bytes, 0ULL);
    KUNIT_EXPECT_TRUE(test, held.drained);
}

static void virtio_xmit_releases_tracked_frame(struct kunit *test)
{
    struct pci_dev *chipset, *transport;
    struct net_device *dev, *peer;
    struct frame_receiver *receiver;
    struct rtnl_link_stats64 stats;
    struct lsf_token header, head;
    struct sk_buff *skb, *followup;
    struct ethhdr *eth;
    struct counts counts;
    unsigned int headroom, capacity;
    u64 sent;

    chipset = pci_get_device(PCI_VENDOR_ID_INTEL, 0x29c0, NULL);
    KUNIT_ASSERT_NOT_NULL(test, chipset);
    pci_dev_put(chipset);
    /* A modern virtio-net PCI function uses 0x1040 + VIRTIO_ID_NET. */
    transport = pci_get_device(0x1af4, 0x1041, NULL);
    KUNIT_ASSERT_NOT_NULL(test, transport);
    KUNIT_ASSERT_EQ(test, kunit_add_action_or_reset(test, release_pci_ref, transport), 0);
    dev = dev_get_by_name(&init_net, "eth0");
    KUNIT_ASSERT_NOT_NULL(test, dev);
    KUNIT_ASSERT_EQ(test, kunit_add_action_or_reset(test, release_netdev_ref, dev), 0);
    KUNIT_ASSERT_NOT_NULL(test, dev->dev.parent);
    KUNIT_ASSERT_PTR_EQ(test, dev->dev.parent->parent, &transport->dev);
    peer = dev_get_by_name(&init_net, "eth1");
    KUNIT_ASSERT_NOT_NULL(test, peer);
    KUNIT_ASSERT_EQ(test, kunit_add_action_or_reset(test, release_netdev_ref, peer), 0);
    KUNIT_ASSERT_EQ(test, open_test_netdev(test, peer), 0);
    KUNIT_ASSERT_EQ(test, open_test_netdev(test, dev), 0);
    receiver = kunit_kzalloc(test, sizeof(*receiver), GFP_KERNEL);
    KUNIT_ASSERT_NOT_NULL(test, receiver);
    init_completion(&receiver->arrived);
    receiver->handler.type = htons(ETH_P_802_EX1);
    receiver->handler.dev = peer;
    receiver->handler.func = receive_test_frame;
    dev_add_pack(&receiver->handler);
    KUNIT_ASSERT_EQ(test, kunit_add_action_or_reset(test, remove_receiver, &receiver->handler), 0);

    KUNIT_ASSERT_TRUE(test, begin_owner(6));
    headroom = LL_RESERVED_SPACE(dev);
    capacity = headroom + ETH_ZLEN;
    KUNIT_ASSERT_TRUE(test, reserve(lsf_empty_token(), LSF_SKB_CLONE,
                                   kmem_cache_size(net_hotdata.skbuff_fclone_cache), &header));
    KUNIT_ASSERT_TRUE(test, reserve(lsf_empty_token(), LSF_SKB_HEAD,
        max_t(size_t, kmem_cache_size(net_hotdata.skb_small_head_cache),
              kmalloc_size_roundup(SKB_HEAD_ALIGN(capacity))), &head));
    skb = alloc_skb_fclone(capacity, GFP_KERNEL);
    KUNIT_ASSERT_NOT_NULL(test, skb);
    KUNIT_ASSERT_EQ(test, kunit_add_action_or_reset(test, release_skb_ref, skb), 0);
    KUNIT_ASSERT_EQ(test, (unsigned int)skb->fclone, (unsigned int)SKB_FCLONE_ORIG);
    KUNIT_ASSERT_FALSE(test, skb->head_frag);
    KUNIT_ASSERT_TRUE(test, track(&header, container_of(skb, struct sk_buff_fclones, skb1), 0));
    KUNIT_ASSERT_TRUE(test, track(&head, skb->head, 0));
    skb_reserve(skb, headroom);
    skb_reset_mac_header(skb);
    eth = skb_put_zero(skb, ETH_ZLEN);
    ether_addr_copy(eth->h_dest, peer->dev_addr);
    ether_addr_copy(eth->h_source, dev->dev_addr);
    eth->h_proto = htons(ETH_P_802_EX1);
    memcpy(eth + 1, frame_payload, sizeof(frame_payload));
    skb->protocol = eth->h_proto;
    skb->dev = dev;
    followup = skb_copy(skb, GFP_KERNEL);
    KUNIT_ASSERT_NOT_NULL(test, followup);
    KUNIT_ASSERT_EQ(test, kunit_add_action_or_reset(test, release_skb_ref, followup), 0);
    sent = dev_get_stats(dev, &stats)->tx_packets;
    KUNIT_ASSERT_TRUE(test, begin_drain());
    counts = snapshot();
    KUNIT_EXPECT_EQ(test, counts.live, 2U);
    KUNIT_EXPECT_EQ(test, counts.bytes, header.bytes + head.bytes);
    /* dev_queue_xmit consumes our sole reference, including on an error. */
    kunit_remove_action(test, release_skb_ref, skb);
    KUNIT_ASSERT_EQ(test, dev_queue_xmit(skb), NET_XMIT_SUCCESS);
    KUNIT_ASSERT_NE(test, wait_for_completion_timeout(&receiver->arrived, 3 * HZ), 0UL);
    /* virtio-net can reclaim completed descriptors on its next transmission. */
    kunit_remove_action(test, release_skb_ref, followup);
    KUNIT_ASSERT_EQ(test, dev_queue_xmit(followup), NET_XMIT_SUCCESS);
    KUNIT_ASSERT_NE(test, wait_for_completion_timeout(&drained, 3 * HZ), 0UL);
    /* virtio-net accounts its completed TX descriptors after consuming the SKB. */
    synchronize_net();
    KUNIT_EXPECT_GT(test, dev_get_stats(dev, &stats)->tx_packets, sent);
    counts = snapshot();
    KUNIT_EXPECT_EQ(test, counts.frees, 2U);
    KUNIT_EXPECT_EQ(test, counts.bytes, 0ULL);
    KUNIT_EXPECT_TRUE(test, counts.drained);
}
#endif

static struct sk_buff *tracked_header_and_head(struct kunit *test)
{
    struct lsf_token header, head;
    struct sk_buff *skb;

    if (!reserve(lsf_empty_token(), LSF_SKB_HEADER,
                 kmem_cache_size(net_hotdata.skbuff_cache), &header) ||
        !reserve(lsf_empty_token(), LSF_SKB_HEAD,
                 max_t(size_t, kmem_cache_size(net_hotdata.skb_small_head_cache),
                       kmalloc_size_roundup(SKB_HEAD_ALIGN(64))), &head))
        return NULL;
    skb = alloc_skb(64, GFP_KERNEL);
    if (!skb || kunit_add_action_or_reset(test, release_skb_ref, skb))
        return NULL;
    if (skb->head_frag || skb->fclone != SKB_FCLONE_UNAVAILABLE ||
        !track(&header, skb, 0) || !track(&head, skb->head, 0))
        return NULL;
    return skb;
}

static void packet_list_releases_full_and_partial_bulk(struct kunit *test)
{
    struct sk_buff *packets[17];
    struct counts counts;
    unsigned int i;

    KUNIT_ASSERT_TRUE(test, begin_owner(7));
    for (i = 0; i < ARRAY_SIZE(packets); ++i) {
        packets[i] = tracked_header_and_head(test);
        KUNIT_ASSERT_NOT_NULL(test, packets[i]);
    }
    KUNIT_ASSERT_TRUE(test, begin_drain());
    KUNIT_EXPECT_EQ(test, snapshot().live, 2U * ARRAY_SIZE(packets));
    for (i = 0; i < ARRAY_SIZE(packets); ++i) {
        kunit_remove_action(test, release_skb_ref, packets[i]);
        if (i)
            packets[i - 1]->next = packets[i];
    }
    /* Linux frees sixteen headers together and the final one in a second batch. */
    kfree_skb_list(packets[0]);
    counts = snapshot();
    KUNIT_EXPECT_EQ(test, counts.frees, 2U * ARRAY_SIZE(packets));
    KUNIT_EXPECT_EQ(test, counts.bytes, 0ULL);
    KUNIT_EXPECT_TRUE(test, counts.drained);
}

struct napi_header_probe {
    struct napi_struct napi;
    struct completion finished;
    struct sk_buff *tracked;
    struct sk_buff *padding[2 * LSF_KUNIT_SKB_BULK_MAX];
    unsigned int used;
    struct counts cached, released;
    bool positioned;
};

static void consume_padding(struct napi_header_probe *probe, int budget)
{
    struct sk_buff *skb = probe->padding[probe->used];
    probe->padding[probe->used++] = NULL;
    napi_consume_skb(skb, budget);
}

static int poll_header_cache(struct napi_struct *napi, int budget)
{
    struct napi_header_probe *probe = container_of(napi, struct napi_header_probe, napi);
    unsigned int i;

    if (!budget)
        return 0;
    /* Position the tracked header in the half returned by the real allocator
     * when the per-CPU cache next fills. Other SKBs have no lineage entries. */
    while (lsf_kunit_napi_header_count() != LSF_KUNIT_SKB_BULK_MAX &&
           probe->used < ARRAY_SIZE(probe->padding))
        consume_padding(probe, budget);
    if (probe->used <= ARRAY_SIZE(probe->padding) - (LSF_KUNIT_SKB_BULK_MAX - 1)) {
        probe->positioned = true;
        napi_consume_skb(probe->tracked, budget);
        probe->tracked = NULL;
        probe->cached = snapshot();
        for (i = 1; i < LSF_KUNIT_SKB_BULK_MAX; ++i)
            consume_padding(probe, budget);
        probe->released = snapshot();
    }
    napi_complete_done(napi, 0);
    complete(&probe->finished);
    return 0;
}

static void release_header_probe(void *data)
{
    struct napi_header_probe *probe = data;
    struct net_device *dev = probe->napi.dev;
    unsigned int i;

    napi_disable(&probe->napi);
    netif_napi_del(&probe->napi);
    synchronize_net();
    free_netdev(dev);
    consume_skb(probe->tracked);
    for (i = 0; i < ARRAY_SIZE(probe->padding); ++i)
        consume_skb(probe->padding[i]);
}

static void napi_cache_retains_header_until_slab_bulk_free(struct kunit *test)
{
    struct napi_header_probe *probe;
    struct net_device *dev;
    struct sk_buff *tracked;
    unsigned int i;

    KUNIT_ASSERT_TRUE(test, begin_owner(8));
    probe = kunit_kzalloc(test, sizeof(*probe), GFP_KERNEL);
    KUNIT_ASSERT_NOT_NULL(test, probe);
    init_completion(&probe->finished);
    dev = alloc_netdev_dummy(0);
    KUNIT_ASSERT_NOT_NULL(test, dev);
    netif_napi_add(dev, &probe->napi, poll_header_cache);
    napi_enable(&probe->napi);
    KUNIT_ASSERT_EQ(test, kunit_add_action_or_reset(test, release_header_probe, probe), 0);
    tracked = tracked_header_and_head(test);
    KUNIT_ASSERT_NOT_NULL(test, tracked);
    kunit_remove_action(test, release_skb_ref, tracked);
    probe->tracked = tracked;
    for (i = 0; i < ARRAY_SIZE(probe->padding); ++i) {
        probe->padding[i] = alloc_skb(64, GFP_KERNEL);
        KUNIT_ASSERT_NOT_NULL(test, probe->padding[i]);
    }
    KUNIT_ASSERT_TRUE(test, begin_drain());
    napi_schedule(&probe->napi);
    KUNIT_ASSERT_NE(test, wait_for_completion_timeout(&probe->finished, 4 * HZ), 0UL);
    KUNIT_ASSERT_TRUE(test, probe->positioned);
    KUNIT_EXPECT_EQ(test, probe->cached.frees, 1U);
    KUNIT_EXPECT_EQ(test, probe->cached.live, 1U);
    KUNIT_EXPECT_EQ(test, probe->cached.bytes, (u64)kmem_cache_size(net_hotdata.skbuff_cache));
    KUNIT_EXPECT_FALSE(test, probe->cached.drained);
    KUNIT_EXPECT_EQ(test, probe->released.frees, 2U);
    KUNIT_EXPECT_EQ(test, probe->released.bytes, 0ULL);
    KUNIT_EXPECT_TRUE(test, probe->released.drained);
}

static void drain_fragment_cache(void *cache) { page_frag_cache_drain(cache); }

static struct sk_buff *receive_fragment(struct kunit *test, struct page_frag_cache *cache)
{
    const unsigned int size = 1024;
    void *data = page_frag_alloc(cache, size, GFP_KERNEL);
    struct sk_buff *skb;

    if (!data)
        return NULL;
    skb = build_skb(data, size);
    if (!skb) {
        page_frag_free(data);
        return NULL;
    }
    if (kunit_add_action_or_reset(test, release_skb_ref, skb))
        return NULL;
    return skb;
}

static void shared_fragment_page(struct kunit *test, bool cache_last)
{
    struct page_frag_cache *cache;
    struct sk_buff *first, *second, *clone;
    struct lsf_token backing;
    struct page *page;
    struct counts held;

    KUNIT_ASSERT_TRUE(test, begin_owner(cache_last ? 10 : 9));
    cache = kunit_kzalloc(test, sizeof(*cache), GFP_KERNEL);
    KUNIT_ASSERT_NOT_NULL(test, cache);
    KUNIT_ASSERT_EQ(test, kunit_add_action_or_reset(test, drain_fragment_cache, cache), 0);
    /* The upstream cache may choose a compound allocation or an order-zero
     * fallback. Prepay its maximum before it obtains either backing. */
    KUNIT_ASSERT_TRUE(test, reserve(lsf_empty_token(), LSF_SKB_HEAD,
                                   PAGE_FRAG_CACHE_MAX_SIZE, &backing));
    first = receive_fragment(test, cache);
    KUNIT_ASSERT_NOT_NULL(test, first);
    KUNIT_ASSERT_TRUE(test, first->head_frag);
    page = virt_to_head_page(first->head);
    KUNIT_ASSERT_LE(test, page_size(page), (unsigned long)backing.bytes);
    KUNIT_ASSERT_TRUE(test, track(&backing, page, 0));
    WRITE_ONCE(watched_fragment_page, page);

    second = receive_fragment(test, cache);
    KUNIT_ASSERT_NOT_NULL(test, second);
    KUNIT_ASSERT_PTR_NE(test, first->head, second->head);
    KUNIT_ASSERT_PTR_EQ(test, page, virt_to_head_page(second->head));
    clone = skb_clone(first, GFP_KERNEL);
    KUNIT_ASSERT_NOT_NULL(test, clone);
    KUNIT_ASSERT_EQ(test, kunit_add_action_or_reset(test, release_skb_ref, clone), 0);
    KUNIT_ASSERT_TRUE(test, begin_drain());
    kunit_release_action(test, release_skb_ref, first);
    kunit_release_action(test, release_skb_ref, second);
    if (cache_last)
        kunit_release_action(test, release_skb_ref, clone);
    else
        kunit_release_action(test, drain_fragment_cache, cache);
    held = snapshot();
    KUNIT_EXPECT_EQ(test, held.live, 1U);
    KUNIT_EXPECT_EQ(test, held.bytes, backing.bytes);
    KUNIT_EXPECT_EQ(test, held.frees, 0U);
    KUNIT_EXPECT_FALSE(test, held.drained);

    if (cache_last)
        kunit_release_action(test, drain_fragment_cache, cache);
    else
        kunit_release_action(test, release_skb_ref, clone);
    KUNIT_ASSERT_NE(test, wait_for_completion_timeout(&drained, HZ), 0UL);
    held = snapshot();
    KUNIT_EXPECT_EQ(test, held.frees, 1U);
    KUNIT_EXPECT_EQ(test, held.bytes, 0ULL);
    KUNIT_EXPECT_TRUE(test, held.drained);
}

static void fragment_page_outlives_receive_cache(struct kunit *test)
{
    shared_fragment_page(test, false);
}

static void fragment_page_outlives_packet_clones(struct kunit *test)
{
    shared_fragment_page(test, true);
}

static struct socket *udp_loopback_socket(struct kunit *test, struct sockaddr_in *address)
{
    struct socket *socket;
    int err;

    err = sock_create_kern(&init_net, AF_INET, SOCK_DGRAM, IPPROTO_UDP, &socket);
    if (err || kunit_add_action_or_reset(test, release_socket, socket))
        return NULL;
    socket->sk->sk_rcvtimeo = 2 * HZ;
    *address = (struct sockaddr_in){ .sin_family = AF_INET, .sin_addr.s_addr = htonl(INADDR_LOOPBACK) };
    if (kernel_bind(socket, (struct sockaddr *)address, sizeof(*address)) ||
        kernel_getsockname(socket, (struct sockaddr *)address) != sizeof(*address))
        return NULL;
    return socket;
}

#ifdef CONFIG_LSF_STREAM_LIFETIME_USERSPACE_KUNIT_TEST
#include "lsf_stream_lifetime_userspace.inc"
#include "lsf_stream_provider_test.inc"
#endif

static void dns_reply_lifetime(struct kunit *test, bool userspace)
{
    /* A lookup for lookup.sdk.test with EDNS(0) and a 1232-byte UDP limit. */
    static const u8 query[] = {
        0x4c, 0x53, 0x01, 0, 0, 1, 0, 0, 0, 0, 0, 1,
        6, 'l','o','o','k','u','p', 3, 's','d','k', 4, 't','e','s','t', 0,
        0, 1, 0, 1, 0, 0, 41, 0x04, 0xd0, 0, 0, 0, 0, 0, 0,
    };
    static const u8 answer[] = {
        0xc0, 0x0c, 0, 1, 0, 1, 0, 0, 0, 60, 0, 4, 192, 0, 2, 1,
    };
    enum { reply_bytes = 1232, opt_bytes = 11 };
    const size_t question_end = sizeof(query) - opt_bytes;
    const size_t opt_at = question_end + sizeof(answer);
    const size_t padding = reply_bytes - opt_at - opt_bytes - 4;
    struct sockaddr_in client_addr, server_addr;
    struct lsf_token root, header, head;
    struct socket *client, *server;
    struct sk_buff *skb;
    struct counts held;
    struct msghdr message = {};
    struct kvec data;
    u8 *reply, *received;
    int err;
#ifdef CONFIG_LSF_STREAM_LIFETIME_USERSPACE_KUNIT_TEST
    struct file *file = NULL, *observer = NULL;
#endif

    KUNIT_ASSERT_TRUE(test, begin_owner_with_limit(userspace ? 19 : 12, LSF_DNS_BYTES));
    rtnl_lock();
    err = dev_change_flags(init_net.loopback_dev, init_net.loopback_dev->flags | IFF_UP, NULL);
    rtnl_unlock();
    KUNIT_ASSERT_EQ(test, err, 0);
    server = udp_loopback_socket(test, &server_addr);
    KUNIT_ASSERT_NOT_NULL(test, server);
#ifdef CONFIG_LSF_STREAM_LIFETIME_USERSPACE_KUNIT_TEST
    if (userspace) {
        file = create_socket_file(&root, true);
        KUNIT_ASSERT_NOT_ERR_OR_NULL(test, file);
        KUNIT_ASSERT_EQ(test, kunit_add_action_or_reset(test, release_client_file, file), 0);
        observer = open_observer(root);
        KUNIT_ASSERT_NOT_ERR_OR_NULL(test, observer);
        KUNIT_ASSERT_EQ(test, kunit_add_action_or_reset(test, release_client_file, observer), 0);
        client = sock_from_file(file);
        client->sk->sk_rcvtimeo = 2 * HZ;
        client_addr = (struct sockaddr_in){ .sin_family = AF_INET, .sin_addr.s_addr = htonl(INADDR_LOOPBACK) };
        KUNIT_ASSERT_EQ(test, kernel_bind(client, (struct sockaddr *)&client_addr, sizeof(client_addr)), 0);
        KUNIT_ASSERT_EQ(test, kernel_getsockname(client, (struct sockaddr *)&client_addr), (int)sizeof(client_addr));
    } else
#endif
    {
        KUNIT_ASSERT_TRUE(test, reserve(lsf_empty_token(), LSF_SOCKET, 8192, &root));
        client = udp_loopback_socket(test, &client_addr);
        KUNIT_ASSERT_NOT_NULL(test, client);
        KUNIT_ASSERT_LE(test, kmem_cache_size(client->sk->sk_prot->slab), root.bytes);
        KUNIT_ASSERT_TRUE(test, track(&root, client->sk, sock_gen_cookie(client->sk)));
    }
    KUNIT_ASSERT_EQ(test, kernel_connect(client, (struct sockaddr *)&server_addr, sizeof(server_addr), 0), 0);
    KUNIT_ASSERT_EQ(test, kernel_connect(server, (struct sockaddr *)&client_addr, sizeof(client_addr), 0), 0);

    reply = kunit_kzalloc(test, reply_bytes, GFP_KERNEL);
    received = kunit_kmalloc(test, reply_bytes, GFP_KERNEL);
    KUNIT_ASSERT_NOT_NULL(test, reply);
    KUNIT_ASSERT_NOT_NULL(test, received);
#ifdef CONFIG_LSF_STREAM_LIFETIME_USERSPACE_KUNIT_TEST
    if (userspace) {
        KUNIT_ASSERT_EQ(test, run_client("dns-query", file, observer), 0);
    } else
#endif
    {
        data = (struct kvec){ (void *)query, sizeof(query) };
        KUNIT_ASSERT_EQ(test, kernel_sendmsg(client, &message, &data, 1, sizeof(query)), (int)sizeof(query));
    }
    data = (struct kvec){ received, reply_bytes };
    KUNIT_ASSERT_EQ(test, kernel_recvmsg(server, &message, &data, 1, reply_bytes, 0), (int)sizeof(query));
    KUNIT_ASSERT_MEMEQ(test, received, query, sizeof(query));

    memcpy(reply, received, question_end);
    reply[2] = 0x81;
    reply[3] = 0x80;
    reply[7] = 1;
    memcpy(reply + question_end, answer, sizeof(answer));
    memcpy(reply + opt_at, query + question_end, opt_bytes);
    put_unaligned_be16(padding + 4, reply + opt_at + 9);  /* OPT RDLEN */
    put_unaligned_be16(12, reply + opt_at + opt_bytes);  /* EDNS Padding */
    put_unaligned_be16(padding, reply + opt_at + opt_bytes + 2);

    KUNIT_ASSERT_TRUE(test, reserve(root, LSF_SKB_HEADER, 1024, &header));
    KUNIT_ASSERT_TRUE(test, reserve(root, LSF_SKB_HEAD, 4096, &head));
    data = (struct kvec){ reply, reply_bytes };
    KUNIT_ASSERT_EQ(test, kernel_sendmsg(server, &message, &data, 1, reply_bytes), reply_bytes);
    skb = skb_recv_udp(client->sk, MSG_PEEK, &err);
    KUNIT_ASSERT_NOT_NULL(test, skb);
    /* Preserve an independent reference before balancing the UDP peek. */
    skb_get(skb);
    skb_consume_udp(client->sk, skb, 0);
    KUNIT_ASSERT_EQ(test, kunit_add_action_or_reset(test, release_skb_ref, skb), 0);
    KUNIT_ASSERT_EQ(test, (unsigned int)skb->fclone, (unsigned int)SKB_FCLONE_UNAVAILABLE);
    KUNIT_ASSERT_FALSE(test, skb->head_frag);
    KUNIT_ASSERT_LE(test, kmem_cache_size(net_hotdata.skbuff_cache), header.bytes);
    KUNIT_ASSERT_LE(test, ksize(skb->head), head.bytes);
    KUNIT_ASSERT_TRUE(test, track(&header, skb, 0));
    KUNIT_ASSERT_TRUE(test, track(&head, skb->head, 0));

#ifdef CONFIG_LSF_STREAM_LIFETIME_USERSPACE_KUNIT_TEST
    if (userspace) {
        KUNIT_ASSERT_EQ(test, run_client("dns-reply", file, observer), 0);
        KUNIT_ASSERT_TRUE(test, begin_drain());
        kunit_release_action(test, release_client_file, file);
    } else
#endif
    {
        data = (struct kvec){ received, reply_bytes };
        KUNIT_ASSERT_EQ(test, kernel_recvmsg(client, &message, &data, 1, reply_bytes, 0), reply_bytes);
        KUNIT_ASSERT_MEMEQ(test, received, reply, reply_bytes);
        KUNIT_ASSERT_TRUE(test, begin_drain());
        kunit_release_action(test, release_socket, client);
    }
    rcu_barrier();
    held = snapshot();
    KUNIT_EXPECT_EQ(test, held.frees, userspace ? 4U : 1U);
    KUNIT_EXPECT_EQ(test, held.live, 2U);
    KUNIT_EXPECT_EQ(test, held.bytes, header.bytes + head.bytes);
    KUNIT_EXPECT_FALSE(test, held.drained);

#ifdef CONFIG_LSF_STREAM_LIFETIME_USERSPACE_KUNIT_TEST
    if (userspace) {
        struct pending_retirement retirement = { .reply = skb, .observer = observer->private_data };

        INIT_WORK(&retirement.work, release_after_poll);
        kunit_remove_action(test, release_skb_ref, skb);
        schedule_work(&retirement.work);
        err = run_client("wait-dns", NULL, observer);
        flush_work(&retirement.work);
        KUNIT_EXPECT_TRUE(test, retirement.registered);
        KUNIT_ASSERT_EQ(test, err, 0);
    } else
#endif
        kunit_release_action(test, release_skb_ref, skb);
    KUNIT_ASSERT_NE(test, wait_for_completion_timeout(&drained, 2 * HZ), 0UL);
    held = snapshot();
    KUNIT_EXPECT_EQ(test, held.frees, userspace ? 6U : 3U);
    KUNIT_EXPECT_EQ(test, held.bytes, 0ULL);
    KUNIT_EXPECT_TRUE(test, held.drained);
}

static void dns_reply_outlives_resolver_socket(struct kunit *test)
{
    dns_reply_lifetime(test, false);
}

#ifdef CONFIG_LSF_STREAM_LIFETIME_USERSPACE_KUNIT_TEST
static void userspace_dns_reply_outlives_file(struct kunit *test)
{
    dns_reply_lifetime(test, true);
}
#endif

static struct kunit_case lifetime_cases[] = {
    KUNIT_CASE(socket_and_packet_final_frees),
    KUNIT_CASE(last_clone_releases_shared_head_and_pair),
    KUNIT_CASE(timewait_outlives_the_connected_socket),
    KUNIT_CASE(tcp_timewait_capacity_precedes_allocation),
    KUNIT_CASE(tcp_send_capacity_precedes_allocation),
    KUNIT_CASE(loopback_send_uses_prepaid_buffers),
#ifdef CONFIG_LSF_STREAM_LIFETIME_Q35_KUNIT_TEST
    KUNIT_CASE(virtio_xmit_releases_tracked_frame),
    KUNIT_CASE(virtio_receive_page_survives_driver_removal),
#endif
    KUNIT_CASE(packet_list_releases_full_and_partial_bulk),
    KUNIT_CASE(napi_cache_retains_header_until_slab_bulk_free),
    KUNIT_CASE(fragment_page_outlives_receive_cache),
    KUNIT_CASE(fragment_page_outlives_packet_clones),
    KUNIT_CASE(dns_reply_outlives_resolver_socket),
#ifdef CONFIG_LSF_STREAM_LIFETIME_USERSPACE_KUNIT_TEST
    KUNIT_CASE(userspace_tcp_fd_outlives_close),
    KUNIT_CASE(userspace_tcp_active_close_waits_for_timewait),
    KUNIT_CASE(userspace_tcp_inode_outlives_file),
    KUNIT_CASE(userspace_tcp_refuses_partial_file_budget),
    KUNIT_CASE(userspace_dns_reply_outlives_file),
    KUNIT_CASE(userspace_provider_retires_after_final_free),
    KUNIT_CASE(userspace_provider_dns_fallback_shares_owner),
    KUNIT_CASE(userspace_provider_dns_cache),
    KUNIT_CASE(userspace_provider_dns_address_denied),
    KUNIT_CASE(userspace_provider_dns_alias),
    KUNIT_CASE(userspace_provider_tls12_retires),
    KUNIT_CASE(userspace_provider_tls13_retires),
    KUNIT_CASE(userspace_provider_tls_name_denied),
    KUNIT_CASE(userspace_provider_tls_issuer_denied),
    KUNIT_CASE(userspace_provider_tls12_maximum_chain),
    KUNIT_CASE(userspace_provider_tls13_maximum_chain),
    KUNIT_CASE(userspace_provider_tls12_missing_notify),
    KUNIT_CASE(userspace_provider_tls13_partial_record),
    KUNIT_CASE(userspace_provider_cancel_before_connect),
    KUNIT_CASE(userspace_provider_cancel_after_write),
    KUNIT_CASE(userspace_provider_named_tls12),
    KUNIT_CASE(userspace_provider_named_tls13),
    KUNIT_CASE(userspace_provider_alias_certificate_denied),
    KUNIT_CASE(userspace_provider_named_address_denied),
    KUNIT_CASE(userspace_provider_cancel_tls12),
    KUNIT_CASE(userspace_provider_cancel_tls13),
    KUNIT_CASE(userspace_provider_slot_reuse),
    KUNIT_CASE(userspace_provider_broker_session),
    KUNIT_CASE(userspace_provider_broker_tls),
#endif
    {}
};

static struct kunit_suite lifetime_suite = {
    .name = "lsf-stream-lifetime",
    .test_cases = lifetime_cases,
};

kunit_test_suite(lifetime_suite);
MODULE_LICENSE("GPL");
