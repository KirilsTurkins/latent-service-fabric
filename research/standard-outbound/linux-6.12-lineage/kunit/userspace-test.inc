/* SPDX-License-Identifier: GPL-2.0-only */
#include <linux/file.h>
#include <linux/umh.h>

static int pass_client_file(struct subprocess_info *info, struct cred *new)
{
    return replace_fd(3, info->data, 0);
}

static void release_client_file(void *file)
{
    __fput_sync(file);
}

static void userspace_tcp_fd_outlives_close(struct kunit *test)
{
    char *argv[] = { "/lsf-stream-client", NULL };
    char *envp[] = { NULL };
    struct net_device *lo = init_net.loopback_dev;
    struct subprocess_info *process;
    struct lsf_token root;
    struct socket *socket;
    struct counts counts;
    struct file *file;
    struct sock *sk;
    int err;

    KUNIT_ASSERT_TRUE(test, begin_owner(13));
    rtnl_lock();
    err = dev_change_flags(lo, lo->flags | IFF_UP, NULL);
    rtnl_unlock();
    KUNIT_ASSERT_EQ(test, err, 0);
    KUNIT_ASSERT_TRUE(test, reserve(lsf_empty_token(), LSF_SOCKET, 8192, &root));
    KUNIT_ASSERT_EQ(test, sock_create(AF_INET, SOCK_STREAM, IPPROTO_TCP, &socket), 0);
    /* sock_alloc_file takes ownership even on allocation failure. */
    file = sock_alloc_file(socket, 0, NULL);
    KUNIT_ASSERT_NOT_ERR_OR_NULL(test, file);
    KUNIT_ASSERT_EQ(test, kunit_add_action_or_reset(test, release_client_file, file), 0);
    sk = socket->sk;
    KUNIT_ASSERT_LE(test, kmem_cache_size(sk->sk_prot->slab), root.bytes);
    KUNIT_ASSERT_TRUE(test, track(&root, sk, sock_gen_cookie(sk)));
    sock_hold(sk);
    KUNIT_ASSERT_EQ(test, kunit_add_action_or_reset(test, release_sock_ref, sk), 0);
    enable_send_accounting();

    process = call_usermodehelper_setup(argv[0], argv, envp, GFP_KERNEL,
                                        pass_client_file, NULL, file);
    KUNIT_ASSERT_NOT_NULL(test, process);
    KUNIT_ASSERT_EQ(test, call_usermodehelper_exec(process, UMH_WAIT_PROC), 0);
    KUNIT_ASSERT_TRUE(test, begin_drain());
    kunit_release_action(test, release_client_file, file);
    rcu_barrier();
    counts = snapshot();
    KUNIT_EXPECT_GT(test, counts.allocator_entries, 0U);
    KUNIT_EXPECT_EQ(test, counts.refused_sends, 0U);
    KUNIT_EXPECT_EQ(test, counts.live, 1U);
    KUNIT_EXPECT_EQ(test, counts.bytes, root.bytes);
    KUNIT_EXPECT_FALSE(test, counts.drained);
    kunit_info(test, "userspace TCP closed all descriptors; retained socket bytes=%llu, transmit allocations=%u",
               counts.bytes, counts.allocator_entries);

    kunit_release_action(test, release_sock_ref, sk);
    KUNIT_ASSERT_NE(test, wait_for_completion_timeout(&drained, 5 * HZ), 0UL);
    counts = snapshot();
    KUNIT_EXPECT_EQ(test, counts.frees, 1U + 2 * counts.allocator_entries);
    KUNIT_EXPECT_EQ(test, counts.live, 0U);
    KUNIT_EXPECT_EQ(test, counts.bytes, 0ULL);
    KUNIT_EXPECT_TRUE(test, counts.drained);
}
