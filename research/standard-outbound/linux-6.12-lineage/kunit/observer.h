/* SPDX-License-Identifier: GPL-2.0-only */
#ifndef LSF_STREAM_LIFETIME_KUNIT_H
#define LSF_STREAM_LIFETIME_KUNIT_H

#include <linux/gfp_types.h>
#include <net/lsf_stream_lineage_admission.h>

/* Internal to the disposable test kernel. Only registered objects enter the
 * lineage table. The post-free callback consumes a copied generation token. */
/* Linux 6.12 releases up to half of its 64-entry NAPI header cache at once. */
#define LSF_KUNIT_SKB_BULK_MAX 32
struct kmem_cache;
void lsf_kunit_free_skb_bulk(struct kmem_cache *slab, unsigned int count, void **objects);
unsigned int lsf_kunit_napi_header_count(void);
struct page;
struct lsf_token lsf_kunit_before_fragment_return(struct page *page);
#ifdef CONFIG_LSF_STREAM_LIFETIME_Q35_KUNIT_TEST
struct net_device;
struct page_frag;
bool lsf_kunit_virtio_rx_refill(struct net_device *dev, unsigned int size,
                                struct page_frag *frag, gfp_t gfp);
void lsf_kunit_virtio_rx_posted(struct page *page);
#endif
struct sock;
struct sk_buff;
struct sk_buff *lsf_kunit_tcp_fclone(struct sock *sk, gfp_t gfp);
struct inet_timewait_sock;
void lsf_kunit_timewait_birth(const struct sock *sk, const struct inet_timewait_sock *tw);
struct lsf_token lsf_kunit_before_free(unsigned int kind, const void *address, u64 cookie);
void lsf_kunit_after_free(struct lsf_token token);

#endif
