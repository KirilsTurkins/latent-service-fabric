/* The captured Clang header owns the types, initializers, fences and builtins. */
#ifndef LSF_C11_ATOMIC_HEADER
#define LSF_C11_ATOMIC_HEADER
#include_next <stdatomic.h>
#include <stdbool.h>
#include "profile-types.h"

#define LSF_C11_DECLARE_SCALAR(type, name, unused) \
    type __lsf_c11_##name##_load(const volatile _Atomic(type) *, memory_order); \
    void __lsf_c11_##name##_store(volatile _Atomic(type) *, type, memory_order); \
    type __lsf_c11_##name##_exchange(volatile _Atomic(type) *, type, memory_order); \
    bool __lsf_c11_##name##_cas(volatile _Atomic(type) *, type *, type, memory_order, memory_order);
#define LSF_C11_DECLARE_FETCH(type, name, op) \
    type __lsf_c11_##name##_##op(volatile _Atomic(type) *, type, memory_order);
LSF_C11_SCALAR_TYPES(LSF_C11_DECLARE_SCALAR, unused)
LSF_C11_INTEGER_TYPES(LSF_C11_DECLARE_FETCH, add)
LSF_C11_INTEGER_TYPES(LSF_C11_DECLARE_FETCH, sub)
LSF_C11_INTEGER_TYPES(LSF_C11_DECLARE_FETCH, bit_and)
LSF_C11_INTEGER_TYPES(LSF_C11_DECLARE_FETCH, bit_or)
LSF_C11_INTEGER_TYPES(LSF_C11_DECLARE_FETCH, bit_xor)
#undef LSF_C11_DECLARE_SCALAR
#undef LSF_C11_DECLARE_FETCH

bool __lsf_c11_flag_test_and_set(volatile atomic_flag *, memory_order);
void __lsf_c11_flag_clear(volatile atomic_flag *, memory_order);

/* Clang type checks both branches and evaluates only the selected expression. */
int __lsf_c11_unselected(const volatile void *, ...);
#define LSF_C11_QUALIFIED(type, choice) \
    _Atomic(type) *: choice, volatile _Atomic(type) *: choice, \
    const _Atomic(type) *: choice, const volatile _Atomic(type) *: choice,
#define LSF_C11_MEMBER(type, name, op) LSF_C11_QUALIFIED(type, 1)
#define LSF_C11_FUNCTION(type, name, op) LSF_C11_QUALIFIED(type, __lsf_c11_##name##_##op)
#define LSF_C11_CALL(family, object, op, original, ...) __builtin_choose_expr( \
    _Generic((object), family(LSF_C11_MEMBER, op) default: 0), \
    _Generic((object), family(LSF_C11_FUNCTION, op) default: __lsf_c11_unselected)((object), __VA_ARGS__), \
    original((object), __VA_ARGS__))

#undef atomic_load_explicit
#undef atomic_store_explicit
#undef atomic_fetch_sub_explicit
#undef atomic_fetch_and_explicit
#undef atomic_fetch_or_explicit
#undef atomic_fetch_xor_explicit
#undef atomic_fetch_add_explicit
#undef atomic_exchange_explicit
#undef atomic_compare_exchange_strong_explicit
#undef atomic_compare_exchange_weak_explicit
#define atomic_load_explicit(p,o) LSF_C11_CALL(LSF_C11_SCALAR_TYPES, p, load, __c11_atomic_load, (o))
#define atomic_store_explicit(p,v,o) LSF_C11_CALL(LSF_C11_SCALAR_TYPES, p, store, __c11_atomic_store, (v),(o))
#define atomic_fetch_add_explicit(p,v,o) LSF_C11_CALL(LSF_C11_INTEGER_TYPES, p, add, __c11_atomic_fetch_add, (v),(o))
#define atomic_fetch_sub_explicit(p,v,o) LSF_C11_CALL(LSF_C11_INTEGER_TYPES, p, sub, __c11_atomic_fetch_sub, (v),(o))
#define atomic_fetch_and_explicit(p,v,o) LSF_C11_CALL(LSF_C11_INTEGER_TYPES, p, bit_and, __c11_atomic_fetch_and, (v),(o))
#define atomic_fetch_or_explicit(p,v,o) LSF_C11_CALL(LSF_C11_INTEGER_TYPES, p, bit_or, __c11_atomic_fetch_or, (v),(o))
#define atomic_fetch_xor_explicit(p,v,o) LSF_C11_CALL(LSF_C11_INTEGER_TYPES, p, bit_xor, __c11_atomic_fetch_xor, (v),(o))
#define atomic_exchange_explicit(p,v,o) LSF_C11_CALL(LSF_C11_SCALAR_TYPES, p, exchange, __c11_atomic_exchange, (v),(o))
#define atomic_compare_exchange_strong_explicit(p,e,v,s,f) \
    LSF_C11_CALL(LSF_C11_SCALAR_TYPES, p, cas, __c11_atomic_compare_exchange_strong, (e),(v),(s),(f))
/* A weak exchange is permitted to use a strong exchange. */
#define atomic_compare_exchange_weak_explicit(p,e,v,s,f) \
    LSF_C11_CALL(LSF_C11_SCALAR_TYPES, p, cas, __c11_atomic_compare_exchange_weak, (e),(v),(s),(f))

#undef atomic_load
#undef atomic_store
#undef atomic_fetch_sub
#undef atomic_fetch_and
#undef atomic_fetch_or
#undef atomic_fetch_xor
#undef atomic_fetch_add
#undef atomic_exchange
#undef atomic_compare_exchange_strong
#undef atomic_compare_exchange_weak
#define atomic_load(p) atomic_load_explicit(p,memory_order_seq_cst)
#define atomic_store(p,v) atomic_store_explicit(p,v,memory_order_seq_cst)
#define atomic_fetch_add(p,v) atomic_fetch_add_explicit(p,v,memory_order_seq_cst)
#define atomic_fetch_sub(p,v) atomic_fetch_sub_explicit(p,v,memory_order_seq_cst)
#define atomic_fetch_and(p,v) atomic_fetch_and_explicit(p,v,memory_order_seq_cst)
#define atomic_fetch_or(p,v) atomic_fetch_or_explicit(p,v,memory_order_seq_cst)
#define atomic_fetch_xor(p,v) atomic_fetch_xor_explicit(p,v,memory_order_seq_cst)
#define atomic_exchange(p,v) atomic_exchange_explicit(p,v,memory_order_seq_cst)
#define atomic_compare_exchange_strong(p,e,v) \
    atomic_compare_exchange_strong_explicit(p,e,v,memory_order_seq_cst,memory_order_seq_cst)
#define atomic_compare_exchange_weak(p,e,v) \
    atomic_compare_exchange_weak_explicit(p,e,v,memory_order_seq_cst,memory_order_seq_cst)
#undef atomic_flag_test_and_set
#undef atomic_flag_test_and_set_explicit
#undef atomic_flag_clear
#undef atomic_flag_clear_explicit
#define atomic_flag_test_and_set_explicit(p,o) __lsf_c11_flag_test_and_set((p),(o))
#define atomic_flag_test_and_set(p) atomic_flag_test_and_set_explicit(p,memory_order_seq_cst)
#define atomic_flag_clear_explicit(p,o) __lsf_c11_flag_clear((p),(o))
#define atomic_flag_clear(p) atomic_flag_clear_explicit(p,memory_order_seq_cst)
#endif
