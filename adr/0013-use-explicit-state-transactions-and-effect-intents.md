# ADR-0013: Use explicit state transactions and effect intents

- **Status:** Accepted
- **Date:** 2026-08-17

## Current implementation

[ADR-0062](0062-host-own-serializable-transactions-and-durable-outcomes.md)
supersedes the original guest-controlled transaction lifecycle. The
[installed host](../docs/development/installed-transaction-rpc.md) owns
validation, commit and durable dispatch. [ADR-0025](0025-separate-immediate-capability-operations-from-transactional-effect-intents.md)
separates immediate capability operations from transactional intents.

## Context

Implicit process memory and immediate external writes are unsafe under eviction, retry, and node failure.

## Decision

Represent durable state through explicit transactions and external effects through journaled intents.

## Consequences

Component authors must design state and side effects for retries and conflicts.
