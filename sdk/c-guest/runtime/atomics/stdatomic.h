/* The captured Clang header supplies all types, initializers, fences and
 * operations outside the single-executor int/unsigned int profile. */
#ifndef LSF_C11_INT_ATOMIC_HEADER
#define LSF_C11_INT_ATOMIC_HEADER
#include_next <stdatomic.h>
#include <stdbool.h>

#define LSF_DECLARE_ATOMIC(type, name) \
    type __lsf_c11_##name##_load(const volatile _Atomic(type) *, memory_order); \
    void __lsf_c11_##name##_store(volatile _Atomic(type) *, type, memory_order); \
    type __lsf_c11_##name##_add(volatile _Atomic(type) *, type, memory_order); \
    type __lsf_c11_##name##_exchange(volatile _Atomic(type) *, type, memory_order); \
    bool __lsf_c11_##name##_cas(volatile _Atomic(type) *, type *, type, memory_order, memory_order)
LSF_DECLARE_ATOMIC(int, integer);
LSF_DECLARE_ATOMIC(unsigned int, unsigned_integer);
#undef LSF_DECLARE_ATOMIC

/* The unselected expression must still type check for other standard types,
 * including structures and pointers. Clang emits only the selected branch. */
int __lsf_c11_unselected(const volatile void *, ...);
#define LSF_C11_TYPES(type, choice) \
    _Atomic(type) *: choice, volatile _Atomic(type) *: choice, \
    const _Atomic(type) *: choice, const volatile _Atomic(type) *: choice
#define LSF_C11_MATCH(object) _Generic((object), \
    LSF_C11_TYPES(int, 1), LSF_C11_TYPES(unsigned int, 1), default: 0)
#define LSF_C11_SELECT(object, op) _Generic((object), \
    LSF_C11_TYPES(int, __lsf_c11_integer_##op), \
    LSF_C11_TYPES(unsigned int, __lsf_c11_unsigned_integer_##op), default: __lsf_c11_unselected)
#define LSF_C11_CALL(object, op, original, ...) __builtin_choose_expr(LSF_C11_MATCH(object), \
    LSF_C11_SELECT(object, op)((object), __VA_ARGS__), original((object), __VA_ARGS__))

#undef atomic_load_explicit
#undef atomic_store_explicit
#undef atomic_fetch_add_explicit
#undef atomic_exchange_explicit
#undef atomic_compare_exchange_strong_explicit
#undef atomic_compare_exchange_weak_explicit
#define atomic_load_explicit(p,o) LSF_C11_CALL(p, load, __c11_atomic_load, (o))
#define atomic_store_explicit(p,v,o) LSF_C11_CALL(p, store, __c11_atomic_store, (v),(o))
#define atomic_fetch_add_explicit(p,v,o) LSF_C11_CALL(p, add, __c11_atomic_fetch_add, (v),(o))
#define atomic_exchange_explicit(p,v,o) LSF_C11_CALL(p, exchange, __c11_atomic_exchange, (v),(o))
#define atomic_compare_exchange_strong_explicit(p,e,v,s,f) \
    LSF_C11_CALL(p, cas, __c11_atomic_compare_exchange_strong, (e),(v),(s),(f))
/* A weak exchange is permitted to use a strong exchange. */
#define atomic_compare_exchange_weak_explicit(p,e,v,s,f) \
    LSF_C11_CALL(p, cas, __c11_atomic_compare_exchange_weak, (e),(v),(s),(f))

#undef atomic_load
#undef atomic_store
#undef atomic_fetch_add
#undef atomic_exchange
#undef atomic_compare_exchange_strong
#undef atomic_compare_exchange_weak
#define atomic_load(p) atomic_load_explicit(p,memory_order_seq_cst)
#define atomic_store(p,v) atomic_store_explicit(p,v,memory_order_seq_cst)
#define atomic_fetch_add(p,v) atomic_fetch_add_explicit(p,v,memory_order_seq_cst)
#define atomic_exchange(p,v) atomic_exchange_explicit(p,v,memory_order_seq_cst)
#define atomic_compare_exchange_strong(p,e,v) \
    atomic_compare_exchange_strong_explicit(p,e,v,memory_order_seq_cst,memory_order_seq_cst)
#define atomic_compare_exchange_weak(p,e,v) \
    atomic_compare_exchange_weak_explicit(p,e,v,memory_order_seq_cst,memory_order_seq_cst)
#endif
