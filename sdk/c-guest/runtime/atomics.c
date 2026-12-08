/* Built separately by the pinned Clang for private wasm32 linear memory.
 * A Store runs one canonical thread at a time. The only possible change of
 * thread here precedes the complete builtin, including failed CAS write-back.
 * The application and dependency retain their regular TLS-enabled target. */
#include <stdatomic.h>
#include <stdbool.h>

_Static_assert(sizeof(int) == 4 && _Alignof(atomic_int) == 4, "wasm32 atomic int layout");
void __lsf_c11_atomic_checkpoint(void);

#define LSF_DEFINE_ATOMIC(type, name) \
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
type __lsf_c11_##name##_add(volatile _Atomic(type) *value, type delta, memory_order order) \
{ \
    __lsf_c11_atomic_checkpoint(); \
    return __c11_atomic_fetch_add(value, delta, order); \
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

LSF_DEFINE_ATOMIC(int, integer)
LSF_DEFINE_ATOMIC(unsigned int, unsigned_integer)
