"""Lower large, already checked TeaVM exception regions to one jump site per native call.

The C backend's nonlocal jump targets a Java frame and a positive handler
number. The innermost active try checks that number first. A miss in the
original default arm rethrows to the next outer try. Keep those switches,
the stack of lexical scopes, and all VM call-site and GC operations.
"""
import re

START = re.compile(r'^[A-Za-z0-9_* ]+ meth_\w+\([^\n{};]*\) \{\r?\n    TeaVM_LongjmpDesc lsf_teavm_jump_slot_0;', re.M)
SLOT = re.compile(r'    TeaVM_LongjmpDesc lsf_teavm_jump_slot_(\d+);\r?\n')
FRAME = re.compile(r'    (struct \{ TeaVM_StackFrame header; void\* data\[\((\d+)\)\]; \}) teavm_shadowStack; '
                   r'teavm_shadowStack.header.next = teavm_stackTop; teavm_shadowStack.header.size = \(\2\); '
                   r'teavm_stackTop = &teavm_shadowStack.header;')
ENTER = re.compile(r'do \{ \((lsf_teavm_jump_slot_(\d+))\)\.previous = teavm_shadowStack.header.jmpTarget; '
                   r'teavm_shadowStack.header.jmpTarget = &\(\1\); int teavm_exceptionHandler = '
                   r'setjmp\(\(\1\)\.buffer\); if \(teavm_exceptionHandler == 0\) \{')
RESTORE = 'teavm_shadowStack.header.jmpTarget = teavm_shadowStack.header.jmpTarget->previous'
LOCAL = re.compile(r'\b(void\*|TeaVM_Array\*|int32_t|int64_t|float|double) (teavm_local_\d+|teavm_this_)\b')
STACK = re.compile(r'\bteavm_shadowStack\b')


def need(ok):
    if not ok:
        raise ValueError('java-service-exception-layout')


def lower(raw, view):
    """Use byte offsets in the literal-masked view. Never rewrite a C literal."""
    need(len(raw) == len(view))
    pieces = []
    cursor = methods = regions = 0
    for start in START.finditer(view):
        end = view.find('\n}', start.end())
        need(end > 0 and end - start.start() <= 16 * 1024**2)
        code = view[start.start():end]
        count = code.count('int teavm_exceptionHandler = setjmp(')
        if count < 4:
            continue
        need(count <= 1024 and code.count('{') == code.count('}') + 1
             and 'lsf_dispatch_' not in code and code.count('setjmp(') == count
             and code.count('switch (teavm_exceptionHandler)') == count
             and code.count(RESTORE) >= 2 * count and code.count('jmpTarget->previous') == code.count(RESTORE)
             and code.count('longjmp(teavm_shadowStack.header.jmpTarget->buffer, teavm_exceptionHandler);') == count)
        frames = list(FRAME.finditer(code))
        slots = list(SLOT.finditer(code))
        entries = list(ENTER.finditer(code))
        need(len(frames) == 1 and len(entries) == count and 0 < len(slots) <= 128)
        frame = frames[0]
        need([int(s[1]) for s in slots] == list(range(len(slots)))
             and slots[-1].end() <= frame.start() < entries[0].start()
             and all(int(e[2]) < len(slots) for e in entries))
        # The stack frame must survive longjmp with its current root array and
        # call-site ID. Fixed-size stack storage lives until the function returns.
        # Changed parameters and register locals also need defined post-jump values.
        edits = [(m.start(), m.end(), m[1] + ' volatile ' + m[2]) for m in LOCAL.finditer(code)]
        edits += [(slot.start(), slot.end(), '') for slot in slots[1:]]
        tags = ' '.join(f'case {i}: goto lsf_dispatch_try_{i};' for i in range(count))
        # C restricts setjmp to a controlling expression. Preserve the positive
        # Java handler ID through an explicit switch, including nested rethrows.
        ids = sorted(set(map(int, re.findall(r'\bcase ([1-9][0-9]{0,8}):', code))))
        need(0 < len(ids) <= 2048)
        cases = ' '.join(f'case {i}: teavm_exceptionHandler = {i}; break;' for i in ids)
        prologue = f"""    {frame[1]} *const lsf_dispatch_frame = __builtin_alloca(sizeof(*lsf_dispatch_frame));
    lsf_dispatch_frame->header.next = teavm_stackTop;
    lsf_dispatch_frame->header.size = ({frame[2]});
    lsf_dispatch_frame->header.jmpTarget = &lsf_teavm_jump_slot_0;
    teavm_stackTop = &lsf_dispatch_frame->header;
    volatile int lsf_dispatch_tags[{len(slots)}];
    volatile int lsf_dispatch_depth = 0;
    int teavm_exceptionHandler;
    switch (setjmp(lsf_teavm_jump_slot_0.buffer)) {{
        case 0: teavm_exceptionHandler = 0; break; {cases} default: __builtin_trap();
    }}
    if (teavm_exceptionHandler != 0) {{
        if (lsf_dispatch_depth <= 0 || lsf_dispatch_depth > {len(slots)}) __builtin_trap();
        switch (lsf_dispatch_tags[lsf_dispatch_depth-1]) {{ {tags} default: __builtin_trap(); }}
    }}"""
        edits.append((frame.start(), frame.end(), prologue))
        for i, entry in enumerate(entries):
            # The slot index was assigned by the checked lexical nesting pass.
            edits.append((entry.start(), entry.end(),
                          f'do {{ lsf_dispatch_tags[{entry[2]}] = {i}; lsf_dispatch_depth = {int(entry[2]) + 1}; '
                          f'teavm_exceptionHandler = 0; lsf_dispatch_try_{i}:; if (teavm_exceptionHandler == 0) {{'))
        edits += [(m.start(), m.end(), '--lsf_dispatch_depth') for m in re.finditer(re.escape(RESTORE), code)]
        originals = sorted(edits)
        index = 0
        for match in STACK.finditer(code):
            while index < len(originals) and originals[index][1] <= match.start():
                index += 1
            if index == len(originals) or originals[index][0] > match.start():
                edits.append((match.start(), match.end(), '(*lsf_dispatch_frame)'))
        for begin, finish, replacement in sorted(edits):
            left, right = start.start() + begin, start.start() + finish
            need(left >= cursor and raw[left:right] == code[begin:finish].encode('ascii'))
            pieces.extend((raw[cursor:left], replacement.encode('ascii')))
            cursor = right
        methods += 1
        regions += count
    pieces.append(raw[cursor:])
    return b''.join(pieces), {'methods': methods, 'regions': regions}
