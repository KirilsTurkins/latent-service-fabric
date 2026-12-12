/* SPDX-License-Identifier: GPL-2.0-only */
#include <linux/anon_inodes.h>
#include <linux/file.h>
#include <linux/umh.h>
#include "userspace-observation.h"

enum {
    socket_allowance = 8192,
    inode_allowance = 2048,
    dentry_allowance = 1024,
    file_allowance = 1024,
};

static void *watched_vfs[2][LSF_SOCKET_FILE + 1];
static unsigned int socket_entries;

void lsf_kunit_vfs_free(struct kmem_cache *slab, void *object, unsigned int kind)
{
    struct lsf_token token = lsf_empty_token();

    for (unsigned int i = 0; i < ARRAY_SIZE(watched_vfs); ++i) {
        if (READ_ONCE(watched_vfs[i][kind]) == object) {
            token = lsf_kunit_before_free(kind, object, 0);
            WRITE_ONCE(watched_vfs[i][kind], NULL);
            break;
        }
    }
    kmem_cache_free(slab, object);
    lsf_kunit_after_free(token);
}

static struct file *create_socket_file(struct lsf_token *root, bool resolver)
{
    const struct lsf_allocation_cost costs[] = {
        { LSF_SOCKET, socket_allowance },
        { LSF_SOCKET_INODE, inode_allowance },
        { LSF_SOCKET_DENTRY, dentry_allowance },
        { LSF_SOCKET_FILE, file_allowance },
    };
    struct lsf_bundle bundle;
    struct kmem_cache *slab = resolver ? udp_prot.slab : tcp_prot.slab;
    struct socket_alloc *allocation;
    struct socket *socket;
    struct file *file;
    unsigned long flags;
    u64 cookie;
    int err;

    if (!slab || kmem_cache_size(slab) > socket_allowance ||
        lsf_kunit_inode_size() > inode_allowance || lsf_kunit_dentry_size() > dentry_allowance ||
        lsf_kunit_file_size() > file_allowance)
        return ERR_PTR(-EOVERFLOW);
    spin_lock_irqsave(&observer_lock, flags);
    if (READ_ONCE(watched_vfs[resolver][LSF_SOCKET_INODE]) || READ_ONCE(watched_vfs[resolver][LSF_SOCKET_DENTRY]) ||
        READ_ONCE(watched_vfs[resolver][LSF_SOCKET_FILE]) ||
        !lsf_bundle_prepare(&lineage, admission, lsf_empty_token(), LSF_CONSTRUCT_SOCKET_FILE,
                            costs, ARRAY_SIZE(costs), &bundle)) {
        spin_unlock_irqrestore(&observer_lock, flags);
        return ERR_PTR(-ENOSPC);
    }
    socket_entries++;
    spin_unlock_irqrestore(&observer_lock, flags);

    err = resolver ? sock_create(AF_INET, SOCK_DGRAM, IPPROTO_UDP, &socket) :
                     sock_create(AF_INET, SOCK_STREAM, IPPROTO_TCP, &socket);
    file = err ? ERR_PTR(err) : sock_alloc_file(socket, 0, NULL);
    if (IS_ERR(file)) {
        spin_lock_irqsave(&observer_lock, flags);
        lsf_bundle_uncertain(&lineage, &bundle);
        spin_unlock_irqrestore(&observer_lock, flags);
        return file;
    }
    allocation = container_of(file_inode(file), struct socket_alloc, vfs_inode);
    cookie = sock_gen_cookie(socket->sk);
    spin_lock_irqsave(&observer_lock, flags);
    if (socket->sk->sk_prot->slab != slab ||
        file->f_path.dentry->d_name.name != file->f_path.dentry->d_iname ||
        !lsf_bundle_commit(&lineage, &bundle, 0, (unsigned long)socket->sk, cookie) ||
        !lsf_bundle_commit(&lineage, &bundle, 1, (unsigned long)allocation, 0) ||
        !lsf_bundle_commit(&lineage, &bundle, 2, (unsigned long)file->f_path.dentry, 0) ||
        !lsf_bundle_commit(&lineage, &bundle, 3, (unsigned long)file, 0)) {
        lsf_bundle_uncertain(&lineage, &bundle);
        spin_unlock_irqrestore(&observer_lock, flags);
        __fput_sync(file);
        return ERR_PTR(-EIO);
    }
    watched_socket = *root = bundle.tokens[0];
    WRITE_ONCE(watched_vfs[resolver][LSF_SOCKET_INODE], allocation);
    WRITE_ONCE(watched_vfs[resolver][LSF_SOCKET_DENTRY], file->f_path.dentry);
    WRITE_ONCE(watched_vfs[resolver][LSF_SOCKET_FILE], file);
    spin_unlock_irqrestore(&observer_lock, flags);
    return file;
}

struct observer_file {
    struct lsf_key bound;
    u64 socket_generation;
    struct completion poll_registered;
};

static int inspect_socket(struct observer_file *observer, struct lsf_socket_observation *value)
{
    struct lsf_owner *record;
    unsigned long flags;
    int error = 0;

    spin_lock_irqsave(&observer_lock, flags);
    record = lsf_owner_for(&lineage, observer->bound);
    if (!record || owner.slot != observer->bound.slot || owner.generation != observer->bound.generation)
        error = -ESTALE;
    else if (lineage.poisoned || record->poisoned)
        error = -EIO;
    else
        *value = (struct lsf_socket_observation){
            .owner_generation = observer->bound.generation,
            .socket_generation = observer->socket_generation,
            .charged_bytes = record->live_bytes,
            .live_allocations = record->allocations,
            .final_frees = frees,
            .drained = lsf_mechanism_drained(&lineage, observer->bound),
        };
    spin_unlock_irqrestore(&observer_lock, flags);
    return error;
}

static long observer_ioctl(struct file *file, unsigned int command, unsigned long arg)
{
    struct lsf_socket_observation value;
    int error;

    if (command != LSF_SOCKET_OBSERVE)
        return -ENOTTY;
    error = inspect_socket(file->private_data, &value);
    if (error)
        return error;
    return copy_to_user((void __user *)arg, &value, sizeof(value)) ? -EFAULT : 0;
}

static __poll_t observer_poll(struct file *file, struct poll_table_struct *wait)
{
    struct observer_file *observer = file->private_data;
    struct lsf_socket_observation value;

    poll_wait(file, &observer_events, wait);
    if (!poll_does_not_wait(wait))
        complete(&observer->poll_registered);
    if (inspect_socket(observer, &value))
        return EPOLLERR;
    return value.drained ? EPOLLIN | EPOLLRDNORM : 0;
}

static int observer_release(struct inode *inode, struct file *file)
{
    kfree(file->private_data);
    return 0;
}

static const struct file_operations observer_operations = {
    .owner = THIS_MODULE,
    .unlocked_ioctl = observer_ioctl,
    .poll = observer_poll,
    .release = observer_release,
};

static struct file *open_observer(struct lsf_token root)
{
    struct observer_file *observer;
    struct file *file;

    observer = kzalloc(sizeof(*observer), GFP_KERNEL);
    if (!observer)
        return ERR_PTR(-ENOMEM);
    observer->bound = (struct lsf_key){root.owner, root.owner_generation};
    observer->socket_generation = root.generation;
    init_completion(&observer->poll_registered);
    file = anon_inode_getfile("[lsf-test-socket-observer]", &observer_operations, observer, O_RDONLY);
    if (IS_ERR(file))
        kfree(observer);
    return file;
}

struct client_files {
    struct file *socket, *observer;
};

static int pass_client_files(struct subprocess_info *info, struct cred *new)
{
    struct client_files *files = info->data;
    int error = files->observer ? replace_fd(4, files->observer, 0) : 0;

    if (error || !files->socket)
        return error;
    return replace_fd(3, files->socket, 0);
}

static int run_client(char *mode, struct file *socket, struct file *observer)
{
    char *argv[] = { "/lsf-stream-client", mode, NULL };
    char *envp[] = { NULL };
    struct client_files files = { socket, observer };
    struct subprocess_info *process;

    process = call_usermodehelper_setup(argv[0], argv, envp, GFP_KERNEL,
                                        pass_client_files, NULL, &files);
    return process ? call_usermodehelper_exec(process, UMH_WAIT_PROC) : -ENOMEM;
}

struct pending_retirement {
    struct work_struct work;
    struct sock *sk;
    struct inode *inode;
    struct sk_buff *reply;
    struct observer_file *observer;
    bool registered;
};

static void release_after_poll(struct work_struct *work)
{
    struct pending_retirement *retirement = container_of(work, struct pending_retirement, work);

    retirement->registered = !!wait_for_completion_timeout(&retirement->observer->poll_registered, 5 * HZ);
    if (retirement->reply)
        consume_skb(retirement->reply);
    else if (retirement->inode)
        iput(retirement->inode);
    else
        sock_put(retirement->sk);
}

static void release_client_file(void *file)
{
    __fput_sync(file);
}

static void userspace_tcp_close(struct kunit *test, bool active)
{
    struct net_device *lo = init_net.loopback_dev;
    struct pending_retirement retirement = {};
    struct file *observer;
    struct lsf_token root;
    struct counts counts;
    struct file *file;
    struct sock *sk;
    int err;

    KUNIT_ASSERT_TRUE(test, begin_owner(active ? 16 : 13));
    rtnl_lock();
    err = dev_change_flags(lo, lo->flags | IFF_UP, NULL);
    rtnl_unlock();
    KUNIT_ASSERT_EQ(test, err, 0);
    file = create_socket_file(&root, false);
    KUNIT_ASSERT_NOT_ERR_OR_NULL(test, file);
    KUNIT_ASSERT_EQ(test, kunit_add_action_or_reset(test, release_client_file, file), 0);
    sk = sock_from_file(file)->sk;
    if (!active) {
        sock_hold(sk);
        KUNIT_ASSERT_EQ(test, kunit_add_action_or_reset(test, release_sock_ref, sk), 0);
    }
    enable_send_accounting();

    observer = open_observer(root);
    KUNIT_ASSERT_NOT_ERR_OR_NULL(test, observer);
    KUNIT_ASSERT_EQ(test, kunit_add_action_or_reset(test, release_client_file, observer), 0);
    KUNIT_ASSERT_EQ(test, run_client(active ? "exchange-active" : "exchange", file, observer), 0);
    KUNIT_ASSERT_TRUE(test, begin_drain());
    kunit_release_action(test, release_client_file, file);
    rcu_barrier();
    counts = snapshot();
    KUNIT_EXPECT_GT(test, counts.allocator_entries, 0U);
    KUNIT_EXPECT_EQ(test, counts.refused_sends, 0U);
    KUNIT_EXPECT_EQ(test, counts.live, 1U);
    if (active) {
        KUNIT_ASSERT_EQ(test, timewait_allocations, 1U);
        KUNIT_ASSERT_EQ(test, timewait_refusals, 0U);
        KUNIT_ASSERT_EQ(test, counts.bytes, (u64)TIMEWAIT_ALLOWANCE);
        KUNIT_ASSERT_FALSE(test, counts.drained);
        KUNIT_ASSERT_EQ(test, run_client("wait-timewait", NULL, observer), 0);
        counts = snapshot();
        KUNIT_EXPECT_EQ(test, counts.bytes, 0ULL);
        KUNIT_EXPECT_EQ(test, counts.frees, 5U + 2 * counts.allocator_entries);
        KUNIT_EXPECT_TRUE(test, counts.drained);
        kunit_info(test, "userspace TCP active close retained %u TIME_WAIT bytes until the kernel timer released its successor",
                   TIMEWAIT_ALLOWANCE);
        return;
    }
    KUNIT_EXPECT_EQ(test, counts.bytes, root.bytes);
    KUNIT_EXPECT_FALSE(test, counts.drained);
    kunit_info(test, "userspace TCP closed all descriptors; retained socket bytes=%llu, transmit allocations=%u",
               counts.bytes, counts.allocator_entries);

    retirement.sk = sk;
    retirement.observer = observer->private_data;
    reinit_completion(&retirement.observer->poll_registered);
    INIT_WORK(&retirement.work, release_after_poll);
    kunit_remove_action(test, release_sock_ref, sk);
    schedule_work(&retirement.work);
    err = run_client("wait", NULL, observer);
    flush_work(&retirement.work);
    KUNIT_EXPECT_TRUE(test, retirement.registered);
    KUNIT_ASSERT_EQ(test, err, 0);
    KUNIT_ASSERT_NE(test, wait_for_completion_timeout(&drained, 5 * HZ), 0UL);
    counts = snapshot();
    KUNIT_EXPECT_EQ(test, counts.frees, 4U + 2 * counts.allocator_entries);
    KUNIT_EXPECT_EQ(test, counts.live, 0U);
    KUNIT_EXPECT_EQ(test, counts.bytes, 0ULL);
    KUNIT_EXPECT_TRUE(test, counts.drained);
    KUNIT_ASSERT_TRUE(test, begin_owner(14));
    KUNIT_EXPECT_EQ(test, run_client("stale", NULL, observer), 0);
    KUNIT_EXPECT_TRUE(test, begin_drain());
    kunit_info(test, "userspace observed held and retired allocation generations; retired descriptor refused the new owner");
}

static void userspace_tcp_fd_outlives_close(struct kunit *test)
{
    userspace_tcp_close(test, false);
}

static void userspace_tcp_active_close_waits_for_timewait(struct kunit *test)
{
    userspace_tcp_close(test, true);
}

static void release_path_inode(void *inode)
{
    iput(inode);
}

static void release_path_dentry(void *dentry)
{
    dput(dentry);
}

static void userspace_tcp_inode_outlives_file(struct kunit *test)
{
    struct pending_retirement retirement = {};
    struct file *file, *observer;
    struct lsf_token root;
    struct counts counts;
    struct dentry *dentry;
    int err;

    KUNIT_ASSERT_TRUE(test, begin_owner(17));
    file = create_socket_file(&root, false);
    KUNIT_ASSERT_NOT_ERR_OR_NULL(test, file);
    KUNIT_ASSERT_EQ(test, kunit_add_action_or_reset(test, release_client_file, file), 0);
    counts = snapshot();
    KUNIT_ASSERT_EQ(test, counts.live, 4U);
    KUNIT_ASSERT_EQ(test, counts.bytes, (u64)(socket_allowance + inode_allowance +
                                             dentry_allowance + file_allowance));
    observer = open_observer(root);
    KUNIT_ASSERT_NOT_ERR_OR_NULL(test, observer);
    KUNIT_ASSERT_EQ(test, kunit_add_action_or_reset(test, release_client_file, observer), 0);
    dentry = dget(file->f_path.dentry);
    KUNIT_ASSERT_EQ(test, kunit_add_action_or_reset(test, release_path_dentry, dentry), 0);
    retirement.inode = file_inode(file);
    ihold(retirement.inode);
    KUNIT_ASSERT_EQ(test, kunit_add_action_or_reset(test, release_path_inode, retirement.inode), 0);
    KUNIT_ASSERT_TRUE(test, begin_drain());
    kunit_release_action(test, release_client_file, file);
    rcu_barrier();
    counts = snapshot();
    KUNIT_ASSERT_EQ(test, counts.live, 2U);
    KUNIT_ASSERT_EQ(test, counts.bytes, (u64)(inode_allowance + dentry_allowance));
    KUNIT_ASSERT_FALSE(test, counts.drained);
    kunit_release_action(test, release_path_dentry, dentry);
    rcu_barrier();
    counts = snapshot();
    KUNIT_ASSERT_EQ(test, counts.live, 1U);
    KUNIT_ASSERT_EQ(test, counts.bytes, (u64)inode_allowance);
    KUNIT_ASSERT_FALSE(test, counts.drained);

    retirement.observer = observer->private_data;
    INIT_WORK(&retirement.work, release_after_poll);
    kunit_remove_action(test, release_path_inode, retirement.inode);
    schedule_work(&retirement.work);
    err = run_client("wait-inode", NULL, observer);
    flush_work(&retirement.work);
    KUNIT_EXPECT_TRUE(test, retirement.registered);
    KUNIT_ASSERT_EQ(test, err, 0);
    counts = snapshot();
    KUNIT_EXPECT_EQ(test, counts.frees, 4U);
    KUNIT_EXPECT_EQ(test, counts.bytes, 0ULL);
    KUNIT_EXPECT_TRUE(test, counts.drained);
    kunit_info(test, "socket file closed with dentry and inode retained, final inode free woke userspace");
}

static void userspace_tcp_refuses_partial_file_budget(struct kunit *test)
{
    struct lsf_token pressure, root;
    struct socket *socket;
    struct counts counts;
    struct file *file;
    unsigned int before = socket_entries;

    KUNIT_ASSERT_TRUE(test, begin_owner(18));
    KUNIT_ASSERT_TRUE(test, reserve(lsf_empty_token(), LSF_SOCKET,
                                   LSF_TCP_BYTES - socket_allowance - inode_allowance - dentry_allowance,
                                   &pressure));
    socket = tcp_socket(test);
    KUNIT_ASSERT_NOT_NULL(test, socket);
    KUNIT_ASSERT_TRUE(test, track(&pressure, socket->sk, sock_gen_cookie(socket->sk)));
    file = create_socket_file(&root, false);
    if (!IS_ERR(file))
        __fput_sync(file);
    KUNIT_ASSERT_TRUE(test, IS_ERR(file));
    KUNIT_EXPECT_EQ(test, PTR_ERR(file), -ENOSPC);
    KUNIT_EXPECT_EQ(test, socket_entries, before);
    counts = snapshot();
    KUNIT_EXPECT_EQ(test, counts.live, 1U);
    KUNIT_EXPECT_EQ(test, counts.bytes, pressure.bytes);
    KUNIT_ASSERT_TRUE(test, begin_drain());
    kunit_release_action(test, release_socket, socket);
    KUNIT_ASSERT_NE(test, wait_for_completion_timeout(&drained, 5 * HZ), 0UL);
    KUNIT_EXPECT_TRUE(test, snapshot().drained);
}
