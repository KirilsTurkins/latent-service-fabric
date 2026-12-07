// SPDX-License-Identifier: GPL-2.0-only
#include <kunit/test.h>
#include <linux/completion.h>
#include <linux/net.h>
#include <linux/rtnetlink.h>
#include <net/inet_timewait_sock.h>
#include <net/net_namespace.h>
#include <linux/skbuff.h>
#include <linux/sock_diag.h>
#include <net/lsf_stream_lifetime_kunit.h>
#include <net/sock.h>
#include <net/tcp.h>

/* The hooks can run in RCU callbacks. A test registers one live object of each
 * selected kind. Background networking never enters the lineage mechanism. */
static DEFINE_SPINLOCK(observer_lock);
static struct lsf_lineage lineage = { .next_owner = 1, .next_allocation = 1 };
static struct lsf_token watched[LSF_SKB_HEAD + 1];
static struct lsf_key owner;
static DECLARE_COMPLETION(drained);
static unsigned int frees;
static DECLARE_COMPLETION(timewait_created);
static struct lsf_token timewait_reservation;

void lsf_kunit_timewait_birth(const struct sock *sk, const struct inet_timewait_sock *tw)
{
    unsigned long flags;
    struct lsf_token *socket_token = &watched[LSF_SOCKET];
    u64 cookie = atomic64_read(&tw->tw_cookie);

    spin_lock_irqsave(&observer_lock, flags);
    if (timewait_reservation.generation && socket_token->address == (unsigned long)sk &&
        socket_token->cookie == cookie &&
        lsf_birth_commit(&lineage, &timewait_reservation, (unsigned long)tw, cookie)) {
        watched[LSF_TIMEWAIT] = timewait_reservation;
        timewait_reservation = lsf_empty_token();
        complete(&timewait_created);
    }
    spin_unlock_irqrestore(&observer_lock, flags);
}


struct lsf_token lsf_kunit_before_free(unsigned int kind, const void *address, u64 cookie)
{
    struct lsf_token token = lsf_empty_token();
    unsigned long flags;

    spin_lock_irqsave(&observer_lock, flags);
    if (kind < ARRAY_SIZE(watched) && watched[kind].generation &&
        watched[kind].address == (unsigned long)address) {
        token = lsf_capture_free(&lineage, kind, (unsigned long)address, cookie);
        if (token.generation)
            watched[kind] = lsf_empty_token();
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
    if (ok)
        watched[token->kind] = *token;
    spin_unlock_irqrestore(&observer_lock, flags);
    return ok;
}

struct counts {
    unsigned int frees, live;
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
    result = (struct counts){ frees, record->allocations, record->live_bytes,
                              lsf_mechanism_drained(&lineage, owner) };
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
    frees = 0;
    ok = lsf_owner_admit(&lineage, scope, LSF_TCP_BYTES, &owner);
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

static struct kunit_case lifetime_cases[] = {
    KUNIT_CASE(socket_and_packet_final_frees),
    KUNIT_CASE(last_clone_releases_shared_head_and_pair),
    KUNIT_CASE(timewait_outlives_the_connected_socket),
    {}
};

static struct kunit_suite lifetime_suite = {
    .name = "lsf-stream-lifetime",
    .test_cases = lifetime_cases,
};

kunit_test_suite(lifetime_suite);
MODULE_LICENSE("GPL");
