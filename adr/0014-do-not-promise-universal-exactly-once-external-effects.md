# ADR-0014: Do not promise universal exactly-once external effects

- **Status:** Accepted
- **Date:** 2026-08-17

## Current implementation

Immediate capability calls can return an uncertain outcome. For an
[explicit transaction](../docs/architecture/state-and-effects.md), the host
can commit a durable intent and dispatch it later. A remote action may still
succeed before its reply is lost. Follow the [reconciliation guide](../docs/operations/transaction-recovery.md)
before redriving an uncertain effect. [ADR-0025](0025-separate-immediate-capability-operations-from-transactional-effect-intents.md)
defines the two operation modes.

## Context

A remote provider may complete an operation while its response is lost.

## Decision

Promise durable intent and stable idempotency identity; rely on provider deduplication where available.

## Consequences

Clients and workflows must handle uncertain outcomes explicitly.
