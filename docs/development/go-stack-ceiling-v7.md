# Go v7 stack limits

The `go-component-activation-v7` profile sets a 1,048,576-byte ceiling on each
dynamic Go stack. It also bounds the physical pages Go reserves for all goroutine
stacks in the current Wasm Store. Set `managedStackBytes` in `capsule-project.json`
to a positive integer up to `limits.memoryBytes`. Omitting it uses the original
invocation memory limit. The setting follows the runtime profile selected by the
project or its captured Go module graph. Project and dependency selections must
agree. The project default is `go-component-async-v1`. V1 through v6 keep their
existing stack behavior.

Go charges pages when it acquires a small-stack pool span or a dedicated larger
span. A cached span continues to count. The original Go free and GC paths
release the charge once the allocator returns those pages. Growing a stack can
temporarily charge both allocations during the copy. A refusal traps the current
invocation before allocation. The original Store also limits total guest memory.

## Individual stack ceiling

The [compiler overlay](../../tools/go_guest/stacks.py) checks the authenticated
Go stack allocator before deriving guards for allocation, copying and growth.
A copy is checked before narrowing the size. Go's original layout, GC roots,
pointer adjustment and shrink behavior still apply. A smaller
`runtime/debug.SetMaxStack` can constrain growth. A larger value cannot raise
the v7 ceiling.

## Size for concurrency

Include the root, parked goroutines and workers created by package
initializers. Budget stack pages for concurrent workers at their deepest
live call depth, including cached pages and both sides of a growth copy.
Measure the workload before choosing a tighter limit. An isolated recursive
worker can fit even when several concurrent workers exceed the same budget.

- If one large stack fails, reduce recursion depth or move large local
  values off the stack. Increasing `managedStackBytes` cannot raise the
  individual ceiling.
- If failures start with overlapping workers, compare aggregate stack
  usage before and after GC. Reduce concurrency or increase the aggregate
  budget within the invocation limit.
- If stacks fit, also check [heap, task and queue capacity](../runtime/go-activation.md#size-the-invocation)
  and the total memory remaining in the Store.
