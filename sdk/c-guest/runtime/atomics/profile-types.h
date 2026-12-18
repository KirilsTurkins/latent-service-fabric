/* Keep the public generic selection and the private Clang definitions in step. */
#ifndef LSF_C11_ATOMIC_PROFILE_TYPES
#define LSF_C11_ATOMIC_PROFILE_TYPES
#define LSF_C11_INTEGER_TYPES(apply, op) \
    apply(char, character, op) \
    apply(signed char, signed_character, op) \
    apply(unsigned char, unsigned_character, op) \
    apply(short, short_integer, op) \
    apply(unsigned short, unsigned_short_integer, op) \
    apply(int, integer, op) \
    apply(unsigned int, unsigned_integer, op) \
    apply(long, long_integer, op) \
    apply(unsigned long, unsigned_long_integer, op) \
    apply(long long, long_long_integer, op) \
    apply(unsigned long long, unsigned_long_long_integer, op)
#define LSF_C11_SCALAR_TYPES(apply, op) \
    LSF_C11_INTEGER_TYPES(apply, op) \
    apply(_Bool, boolean, op)
#endif
