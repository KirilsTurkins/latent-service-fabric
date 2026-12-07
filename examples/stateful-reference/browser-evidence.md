# Browser conductor evidence boundary

The existing `tools/run_stateful_reference_browser.py` conductor selects actual
admitted publications, prepares the selected pair and renderer, and asks the
maintained browser journey to run. The browser's observations are not grants,
publication attestation or proof of effect delivery. Original-command and effect
association still require the conductor's current authorized lookups.

## Frames and identities

The private child-process protocol uses newline-terminated UTF-8 JSON objects.
A browser message may contain at most 32,768 bytes before its newline. The shared
node-startup reader has a different 16 KiB contract and is not widened. The
browser reader keeps the existing process owner, cancellation checks, deadline,
262,144-byte cumulative output budget and bounded pipe reads. Leader exit is not
EOF: a complete terminal message may still be buffered across several reads.

Duplicate object members, non-finite numbers, oversized numbers and nesting
deeper than 16 containers are refused. Receipt fields use exact types: booleans
are not accepted as integer counts or HTTP statuses. Revision strings remain
canonical unsigned 64-bit decimals; no floating-point revision conversion occurs.

Every selected backend must produce one waiting event followed by one completion,
in the requested order. The final receipt must use the exact scope and complete
ordered backend inventory. Its publication, component, source, compiler-input,
host-ABI and companion identities must equal the conductor's pinned observation.
The frontend asset digest must equal the selected frontend input. Completion
command IDs must equal the corresponding lost-commit and lost-rejection IDs in
the final receipt. Unexpected fields, omitted fields, reused identities and
trailing stdout after the final receipt are refused before original attestation.

The existing journey still requires five edit POSTs, a three-revision progression,
a no-effect stale abort, two original committed effects, a no-effect recovered
rejection after reload, credential rotation and HTTP 403 for foreign result and
effect access. Validation does not convert an observed effect disposition into
provider-success evidence. The browser's aggregate 256-request bound is retained;
this change neither increases it nor adds retries.

## Qualification and failure retention

A complete browser receipt alone cannot set `passed` or `coreBrowserQualified`.
The browser must exit successfully without trailing stdout, its existing process
owner must finish, current original-command/effect attestation must succeed, and
final close plus evidence retention must succeed. A `closed` flag without a
finished owner is insufficient. Cleanup or evidence failure keeps both flags
false. An earlier exception, including cancellation, is not replaced by a later
cleanup failure. Receipt writing is attempted even when evidence-summary creation
fails; a failing output filesystem cannot guarantee a retained receipt.

Retained failures identify the conductor stage and selected language. Only fixed
protocol reason tokens and exception type names are added, never exception
messages. Unparsed stdout and stderr are not retained because browser call logs
may contain authorization headers. An output summary records the cumulative
byte count plus the sizes and SHA-256 digests of the remaining streams. Accepted,
validated phase and receipt objects remain ordinary evidence records. The
existing protected browser input file is unchanged.

`retryAuthorized` is always false. A 503, timeout, lost response, protocol refusal
or cleanup failure does not authorize submission of a new mutating command.
`phase4ApplicationQualified` remains false and all existing application gates
remain open.

## Focused regression tests

Run from the repository root:

```sh
python -m unittest tools.tests.test_stateful_reference_browser_protocol \
  tools.tests.test_stateful_reference_browser_orchestration -v
```

These are synthetic contract/refusal and orchestration controls, plus a real
subprocess pipe-framing test. The orchestration controls execute the actual
conductor function with explicit doubles at the process and operator boundaries.
They do not run Chromium, signed guests, the node's physical process owner,
provider delivery or the single-install six-guest campaign. They do not diagnose
or fix the previously reported intermittent HTTP 503. Real browser and exact-head
repository CI evidence are still required.
