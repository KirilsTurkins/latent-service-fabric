/* SPDX-License-Identifier: GPL-2.0-only */
#ifndef LSF_STREAM_LIFETIME_KUNIT_H
#define LSF_STREAM_LIFETIME_KUNIT_H

#include <linux/gfp_types.h>
#include <net/lsf_stream_lineage_admission.h>

/* Internal to the disposable test kernel. Only registered objects enter the
 * lineage table. The post-free callback consumes a copied generation token. */
struct sock;
struct sk_buff;
struct sk_buff *lsf_kunit_tcp_fclone(struct sock *sk, gfp_t gfp);
struct inet_timewait_sock;
void lsf_kunit_timewait_birth(const struct sock *sk, const struct inet_timewait_sock *tw);
struct lsf_token lsf_kunit_before_free(unsigned int kind, const void *address, u64 cookie);
void lsf_kunit_after_free(struct lsf_token token);

#endif
