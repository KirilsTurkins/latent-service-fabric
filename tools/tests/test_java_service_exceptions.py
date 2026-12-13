"""Exercise the same nested generated pattern before and after exception dispatch lowering."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from tools.java_guest.enum_guard import _token_view
from tools.java_guest.service_exceptions import lower

FRAME = ('    struct { TeaVM_StackFrame header; void* data[(1)]; } teavm_shadowStack; '
         'teavm_shadowStack.header.next = teavm_stackTop; teavm_shadowStack.header.size = (1); '
         'teavm_stackTop = &teavm_shadowStack.header;')
POP = 'teavm_shadowStack.header.jmpTarget = teavm_shadowStack.header.jmpTarget->previous'
PRELUDE = """#include <setjmp.h>
#include <stdint.h>
#include <stdlib.h>
typedef struct Target { jmp_buf buffer; struct Target *previous; } TeaVM_LongjmpDesc;
typedef struct Frame {
    struct Frame *next;
    TeaVM_LongjmpDesc *jmpTarget;
    int size;
} TeaVM_StackFrame;
static TeaVM_StackFrame *teavm_stackTop;
static void raise_id(int id) { longjmp(teavm_stackTop->jmpTarget->buffer, id); }
"""


def region(slot, handler, body, caught):
    s = 'lsf_teavm_jump_slot_' + str(slot)
    return (f'do {{ ({s}).previous = teavm_shadowStack.header.jmpTarget; '
            f'teavm_shadowStack.header.jmpTarget = &({s}); int teavm_exceptionHandler = '
            f'setjmp(({s}).buffer); if (teavm_exceptionHandler == 0) {{\n'
            f'{body}\n{POP}; }} else {{ {POP}; switch (teavm_exceptionHandler) {{\n'
            f'case {handler}: {{ {caught} break; }}\n'
            'default: longjmp(teavm_shadowStack.header.jmpTarget->buffer, teavm_exceptionHandler); break; '
            '} } } while (0);')


def programme():
    inner = region(1, 2, 'raise_id(teavm_local_1);',
                   'teavm_spill_1 += 2; if (teavm_local_2) raise_id(1);')
    outer = region(0, 1, inner, 'teavm_spill_1 += 10;')
    follow = region(0, 3, 'raise_id(3);', 'teavm_spill_1 += 100;')
    body = f"""int32_t meth_test(int32_t teavm_local_1, int32_t teavm_local_2) {{
    TeaVM_LongjmpDesc lsf_teavm_jump_slot_0;
    TeaVM_LongjmpDesc lsf_teavm_jump_slot_1;
    volatile int32_t teavm_spill_1 = 0;
    void* teavm_local_3;
{FRAME}
    teavm_local_3 = "teavm_shadowStack";
    teavm_shadowStack.data[0] = teavm_local_3;
    {outer}
    {follow}
    {follow}
    if (teavm_shadowStack.data[0] != teavm_local_3) abort();
    teavm_stackTop = teavm_shadowStack.header.next;
    return teavm_spill_1;
}}
"""
    return body.encode('ascii')


class ServiceExceptions(unittest.TestCase):
    def test_scoped_rewrite_and_refusals(self):
        body = programme()
        changed, counters = lower(body, _token_view(body))
        self.assertEqual(counters, {'methods': 1, 'regions': 4})
        self.assertEqual(changed.count(b'setjmp('), 1)
        self.assertIn(b'"teavm_shadowStack"', changed)
        self.assertIn(b'void* volatile teavm_local_3;', changed)
        self.assertIn(b'int32_t volatile teavm_local_1', changed)
        for malformed in (body.replace(b'data[(1)]', b'data[(2)]'),
                          body.replace(b'jmpTarget = &(', b'jmpTarget =  &(', 1),
                          body.replace(b'lsf_teavm_jump_slot_1', b'lsf_teavm_jump_slot_2')):
            with self.assertRaisesRegex(ValueError, 'service-exception-layout'):
                lower(malformed, _token_view(malformed))

    @unittest.skipUnless(shutil.which('cc'), 'requires the runner C compiler')
    def test_nested_catch_rethrow_and_subsequent_reuse(self):
        body = programme()
        with tempfile.TemporaryDirectory() as name:
            binary = Path(name) / 'control'
            baseline = body.replace(FRAME.encode(), (FRAME + ' teavm_shadowStack.header.jmpTarget = 0;').encode())
            for variant in (baseline, lower(body, _token_view(body))[0]):
                source = PRELUDE + variant.decode() + """
int main(void) {
    if (meth_test(1, 0) != 210 || meth_test(2, 0) != 202 ||
        meth_test(2, 1) != 212 || meth_test(1, 1) != 210 || teavm_stackTop) return 1;
    return 0;
}
"""
                subprocess.run(['cc', '-std=c11', '-O2', '-x', 'c', '-', '-o', str(binary)],
                               input=source.encode(), check=True, timeout=15)
                subprocess.run([str(binary)], check=True, timeout=5)
