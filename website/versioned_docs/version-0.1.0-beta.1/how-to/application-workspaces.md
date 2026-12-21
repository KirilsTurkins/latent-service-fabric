# Build two capsules in one project

Start with the [installed command](install-lsf.md). This example runs a
checkout that asks a pricing capsule for a quote. Both use TypeScript.

```sh
lsf workspace new orders
cd orders
lsf workspace list
lsf workspace plan
lsf run 2
lsf test --all
```

Read the plan before accepting the build, private test node and local call.
A successful call prints `Total 6`. The provider doubles as a directly
testable service. Try `lsf test --member prices` or run `lsf test` from
`prices/src`. Select a member by its declared name or exact relative path.
At the root, `lsf run` uses the entry. Each invocation gets fresh guest state.

## Change the price

Edit `prices/src/main.ts` to multiply by four. Update the expectations in
`prices/tests/cases.toml` and `checkout/tests/cases.toml` to `8` and
`"Total 8"`. Run `lsf test --member prices --affected`. LSF checks the
provider first and stops on a failure. The group journal in `lsf status`
lists the completed members. `lsf run --watch 2` keeps the previous tested
pair during a new build. Use `lsf stop` from a second terminal at the root.

The root `lsf.toml` lists members explicitly. A path defaults to the member
name. In the example, `provides = "contracts/pricing.wit"` on `prices` owns
one versioned contract and `calls = "prices.quote"` on `checkout` selects an
export. Run `lsf api inspect --member prices` to see the WIT path, method
signature and the `checkout` consumer. Compare with a saved contract using
`lsf api diff --member prices --against ../previous.wit`. The private builder generates the provider binding and `@lsf/local`
client from those same bytes. To change the contract, edit the WIT, review
`lsf workspace lock`, apply with `lsf workspace lock --apply`, update both
handlers and run the affected tests. Commit the one root lock.

To use C for prices, run `lsf workspace new shop --provider c` in the
parent directory. Change into `shop` and run `lsf run 2`. The two SDKs
compile independently. The caller takes only the exact reviewed pricing build,
checks its source, recipe, packaging tool, component and package, then signs
and publishes both services on one disposable node. The C service does
not need network access.

The local call profile supports a TypeScript consumer with one TypeScript or
C leaf provider per selected pair. It binds a local grant to the selected
service, contract, function, publication and revision. It uses isolated
activations, the caller's child-call allowance and bounded time and byte
limits. A failed binding has no network fallback. Unsupported language
pairs, cycles, nested projects, overlapping sources and incompatible pins
stop before startup.

## Open a teammate’s clone

From the new root, run `lsf restore --frozen`. Use
`lsf restore --offline --frozen` when both toolkits are already available.
Run `lsf review --all` to see what each member needs. The first
`lsf run 2` can ask about both builds, even when the two prompts name the
same kind of access. Check the member and inputs each time. In a script,
inspect `lsf review --all --json` and pass a separate `--approve SCOPE=IDENTITY`
for each decision you accept. One member’s approval cannot authorize another.

To work on just the caller, use `lsf editor --member checkout --prepare --tasks --apply`.
Open the workspace it prints. Its tasks point at this clone. Remove the
private projection with `lsf editor clean --member checkout --apply`.
The shared contract and the root lock stay in Git.

## Add an independent member

```sh
lsf workspace add stock --lang rust
lsf workspace add stock --lang rust --apply
lsf workspace add cart --lang typescript --apply
lsf restore --frozen
lsf build --all
```

Use `--path services/stock` to place a member below an existing directory.
After an interrupted edit, inspect `lsf workspace recover` and repeat with
`--apply` to finish the reviewed files. Each member has private approvals,
builds and cleanup. Use `lsf stop --all` to stop only this workspace's
members. Use standalone projects for persistent data and additional library
graphs.

These example sizes count every generated project file including Git
attributes and the lock. Exact byte counts vary with names and toolkit pins.

| Example | Files | Bytes | Lock bytes |
| --- | ---: | ---: | ---: |
| Standalone TypeScript `checkout` | 5 | 1,339 | 691 |
| `orders` with TypeScript and C | 8 | 2,115 | 1,147 |
| `orders` with two TypeScript members | 8 | 1,853 | 892 |
| Add Rust `stock` | 12 | 3,304 | 1,186 |
| Add TypeScript `cart` | 14 | 3,943 | 1,215 |

The private SDK store, compiler caches and running node are separate
from these source sizes. See [small projects](small-application-projects.md)
and [application interfaces](application-interfaces.md).
