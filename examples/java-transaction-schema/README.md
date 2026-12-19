# Java aggregate format variants

These ordinary application projects keep the existing `aggregate/count` key,
namespace, State/Intent resources, WIT exports and opaque version/view tokens.
They use the maintained Java → TeaVM C → component recipe. `AggregateCodec` is
application encoding code and supplies no persistence or migration authority.

All three variants return the Aggregate's original `view-version` (NV2) and
optional original `key-version` (SV2) from the same key read. An update returns
its pre-write observations alongside the new count; it does not return a
committed token. The [shared guide](../../docs/component-development/transactional-authoring.md)
explains query and HTTP precondition use without decoding either opaque token.

```sh
python tools/java_transaction_schema.py --variant legacy-v1 --project "$FreshV1"
python tools/java_transaction_schema.py --variant compatible-v2 --project "$FreshCompatibleV2"
python tools/java_transaction_schema.py --variant writer-v2 --project "$FreshWriterV2"
```

Add `--effect put-once` to each command for the deferred HTTP qualification
variant. It stages one `qualified-http` / `put-once` intent with the same fixed
27-byte synthetic body, octet-stream media and empty metadata. Its immediate
HTTP and child-call budgets remain zero. The finite original host ceiling
governs lifetime; the guest supplies no URL, credential or retry loop.

The captured `deferred-http-requirements.json` is included as an ordinary signed
package Asset beside the byte-identical transaction companion. It records the
required native contract and limits, with installation, rule and execution
claims explicitly false. The [current reconciliation](https://github.com/KirilsTurkins/latent-service-fabric/blob/200c17c26b24d6bf06d8d28102362ea714c1f4eb/docs/development/phase4-handoffs/2026-10-10/pr802-reconciliation.md)
records the maintained compiler path and remaining installed qualification.

The original writer stores an eight-byte unsigned little-endian count with v1
media. The compatible v2 reader accepts that format and the exact tagged twelve
bytes with v2 media, while continuing to write v1 during canary. The v2 writer
uses `41 47 02 00` followed by the same eight-byte count. It is selected only
after host-reviewed, quiesced namespace migration; an old v1 reader cannot
decode its records. Both exact schema definition files are captured unchanged.

Build each project using the delivered `tools/java_capsule.py build` command and
retain its independent original source/component/package/compiler receipts.
`application-schema-inputs.json` describes reader/writer definitions only. The
common host review must separately bind a real package and conformance proof;
these inputs authorize no deployment, rollback, restore or migration. Node
execution, retained command/effect identities, compatibility review and paused
older-history restoration are qualified through the shared transaction owners.

The bounded `EncodingVectors` JVM schedule checks byte formats and full-width
integers. It supplies no Java component, transaction, query or intent execution
evidence.
