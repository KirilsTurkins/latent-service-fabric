# Chaos test specification

Exercise failure paths in the [activation lifecycle](../../docs/activation-lifecycle.md), [rollout recovery](../../docs/deployment-rollouts.md) and [command recovery](../../docs/operations/transaction-recovery.md). Record the original operation identity before injecting a fault.

Inject node termination, execution-host termination, state-backend disconnects, provider timeouts, route-watch interruption, partial artifact downloads, AOT cache corruption, response loss after commit, and response loss after provider completion.
