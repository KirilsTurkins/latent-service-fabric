/* Built separately by the pinned Clang for private wasm32 linear memory.
 * A Store runs one canonical thread at a time. The only possible change of
 * thread here precedes the complete builtin, including failed CAS write-back.
 * The application and dependency retain their regular TLS-enabled target. */
#include <stdatomic.h>
#include <stdbool.h>
#include "atomics/profile-types.h"

_Static_assert(sizeof(char) == 1 && sizeof(short) == 2 && sizeof(int) == 4 &&
               sizeof(long) == 4 && sizeof(long long) == 8, "wasm32 integer sizes");
_Static_assert(_Alignof(atomic_llong) == 8, "wasm32 atomic long long alignment");
void __lsf_c11_atomic_checkpoint(void);

#define LSF_DEFINE_SCALAR(type, name, unused) \
type __lsf_c11_##name##_load(const volatile _Atomic(type) *value, memory_order order) \
{ \
    __lsf_c11_atomic_checkpoint(); \
    return __c11_atomic_load(value, order); \
} \
void __lsf_c11_##name##_store(volatile _Atomic(type) *value, type next, memory_order order) \
{ \
    __lsf_c11_atomic_checkpoint(); \
    __c11_atomic_store(value, next, order); \
} \
type __lsf_c11_##name##_exchange(volatile _Atomic(type) *value, type next, memory_order order) \
{ \
    __lsf_c11_atomic_checkpoint(); \
    return __c11_atomic_exchange(value, next, order); \
} \
bool __lsf_c11_##name##_cas(volatile _Atomic(type) *value, type *expected, type next, \
                             memory_order success, memory_order failure) \
{ \
    __lsf_c11_atomic_checkpoint(); \
    return __c11_atomic_compare_exchange_strong(value, expected, next, success, failure); \
}

#define LSF_C11_BUILTIN_add __c11_atomic_fetch_add
#define LSF_C11_BUILTIN_sub __c11_atomic_fetch_sub
#define LSF_C11_BUILTIN_bit_and __c11_atomic_fetch_and
#define LSF_C11_BUILTIN_bit_or __c11_atomic_fetch_or
#define LSF_C11_BUILTIN_bit_xor __c11_atomic_fetch_xor
#define LSF_DEFINE_FETCH(type, name, op) \
type __lsf_c11_##name##_##op(volatile _Atomic(type) *value, type delta, memory_order order) \
{ \
    __lsf_c11_atomic_checkpoint(); \
    return LSF_C11_BUILTIN_##op(value, delta, order); \
}
LSF_C11_SCALAR_TYPES(LSF_DEFINE_SCALAR, unused)
LSF_C11_INTEGER_TYPES(LSF_DEFINE_FETCH, add)
LSF_C11_INTEGER_TYPES(LSF_DEFINE_FETCH, sub)
LSF_C11_INTEGER_TYPES(LSF_DEFINE_FETCH, bit_and)
LSF_C11_INTEGER_TYPES(LSF_DEFINE_FETCH, bit_or)
LSF_C11_INTEGER_TYPES(LSF_DEFINE_FETCH, bit_xor)

bool __lsf_c11_flag_test_and_set(volatile atomic_flag *flag, memory_order order)
{
    __lsf_c11_atomic_checkpoint();
    return atomic_flag_test_and_set_explicit(flag, order);
}

void __lsf_c11_flag_clear(volatile atomic_flag *flag, memory_order order)
{
    __lsf_c11_atomic_checkpoint();
    atomic_flag_clear_explicit(flag, order);
}
