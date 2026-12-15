package dev.latent.sdk.examples;

import dev.latent.sdk.Management;
import dev.latent.sdk.TransactionClient;
import dev.latent.sdk.Transactions;
import dev.latent.sdk.transport.ClientConfig;
import dev.latent.sdk.transport.RpcClient;

import java.io.IOException;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.util.Map;
import java.util.Optional;
import java.util.UUID;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.TimeUnit;

/** Recover two original commands and read the current view of the signed Order Draft. */
public final class OrderDraftRecovery {
    private static final String TENANT = "examples";
    private static final String ENTITY = "alice";
    private static final String MEDIA_TYPE = "application/vnd.latent.wit-values.v1+json";
    private static final Management.CallOptions OPTIONS = new Management.CallOptions(Optional.of(5000L));

    private OrderDraftRecovery() { }

    private static <T> T await(CompletableFuture<TransactionClient.ClientResponse<T>> pending) throws Exception {
        return pending.get(6, TimeUnit.SECONDS).value();
    }

    private static void require(boolean condition, String stage) {
        if (!condition) throw new IllegalStateException(stage);
    }

    private static String credential() throws IOException {
        var buffer = new byte[8192];
        int length = 0;
        int next;
        while ((next = System.in.read()) != -1 && next != '\n') {
            if (next < 33 || next > 126 || length == buffer.length) {
                throw new IllegalArgumentException("invalid credential line");
            }
            buffer[length++] = (byte) next;
        }
        require(length != 0, "missing credential");
        return new String(buffer, 0, length, StandardCharsets.US_ASCII);
    }

    public static void main(String[] args) {
        if (args.length != 8 && !(args.length == 9 && (args[8].equals("--verify-restored") || args[8].equals("--verify-expired")))) {
            System.err.println("Usage: OrderDraftRecovery ENDPOINT INCARNATION PUBLICATION COMMITTED_KEY REJECTED_KEY COMMAND ATTEMPT ROUTE [--verify-restored | --verify-expired]");
            System.exit(2);
        }
        try {
            run(args, credential(), credential());
            System.out.println("Recovered the original commit, effect receipts and rejection, denied another subject, and queried the current draft.");
        } catch (Exception failure) {
            var transport = TransactionClient.clientFailure(failure).map(TransactionClient.ClientFailure::transport);
            String reason = transport.map(error -> error.grpcStatus().map(code -> "gRPC " + code)
                    .orElseGet(() -> "client category " + error.category().value()))
                    .orElseGet(() -> failure.getClass().getSimpleName());
            System.err.println("Order Draft recovery failed (" + reason + ").");
            System.exit(1);
        }
    }

    private static void expiredBody(Transactions.CommandInspection row) {
        var window = row.retention().orElseThrow();
        require(!window.payloadAvailable() && row.success().isEmpty() && row.businessRejection().isEmpty()
                && window.requiredRecordIds().contains(row.commandId())
                && Long.compareUnsigned(window.payloadExpiresAtUnixMillis().orElseThrow(),
                    window.identityExpiresAtUnixMillis().orElseThrow()) < 0, "expired result with retained identity");
    }

    private static void run(String[] args, String caller, String otherSubject) throws Exception {
        boolean expired = args.length == 9 && args[8].equals("--verify-expired");
        boolean restored = args.length == 9 && args[8].equals("--verify-restored");
        var namespace = new Transactions.NamespaceSelector(TENANT, "order-drafts-alice", args[1]);
        var publication = Optional.of(new Management.PublicationRef(args[2], TENANT));
        var profile = Optional.of(Transactions.currentProfile());
        var committed = new Transactions.CommandSelector(Optional.of(namespace), "edit",
                Optional.of(ENTITY), args[3], Optional.empty());
        var rejected = new Transactions.CommandSelector(Optional.of(namespace), "edit",
                Optional.of(ENTITY), args[4], Optional.empty());
        var keyLookup = new Transactions.LookupCommandRequest(profile, Optional.of(committed), Optional.empty(), publication);

        try (var client = new RpcClient(ClientConfig.loopback(args[0], TENANT, caller));
                var other = new RpcClient(ClientConfig.loopback(args[0], TENANT, otherSubject))) {
            // lsf-example-begin: recover-order-draft
            var original = await(client.lookupCommand(keyLookup, OPTIONS)).command().orElseThrow();
            require(original.outcome().equals(Transactions.CommandOutcome.COMMITTED) && original.metadataDurable()
                    && original.applicationStateCommitted() && original.commandId().equals(args[5])
                    && original.attemptId().equals(args[6]), "original commit");
            if (expired) expiredBody(original);
            var commit = original.commit().orElseThrow();
            var exact = new Transactions.LookupCommitRequest(profile, Optional.of(committed), commit.receiptId(), publication);
            require(await(client.lookupCommit(exact, OPTIONS)).command().orElseThrow()
                    .commit().orElseThrow().equals(commit), "exact commit receipt");

            require(commit.effectIds().size() == 2, "committed notifications");
            for (var effectId : commit.effectIds()) {
                var effectRequest = new Transactions.GetEffectRequest(profile, Optional.of(committed), effectId, publication);
                var effect = await(client.getEffect(effectRequest, OPTIONS)).effect().orElseThrow();
                if (expired) require(effect.disposition().equals(Transactions.EffectDisposition.PENDING), "pending effect");
                require(effect.effectId().equals(effectId) && effect.commandId().equals(original.commandId())
                        && effect.commandAttemptId().equals(original.attemptId()), "original effect");
            }

            var rejectionRequest = new Transactions.LookupCommandRequest(profile, Optional.of(rejected), Optional.empty(), publication);
            var rejection = await(client.lookupCommand(rejectionRequest, OPTIONS)).command().orElseThrow();
            require(rejection.outcome().equals(Transactions.CommandOutcome.REJECTED) && rejection.metadataDurable()
                    && (expired || rejection.businessRejection().isPresent()) && !rejection.applicationStateCommitted()
                    && rejection.commit().isEmpty(), "durable business rejection");
            if (expired) expiredBody(rejection);

            try {
                await(other.lookupCommand(keyLookup, OPTIONS));
                throw new IllegalStateException("another subject received a command result");
            } catch (ExecutionException denied) {
                var error = TransactionClient.clientFailure(denied).orElseThrow();
                require(error.transport().grpcStatus().equals(Optional.of(7)) && error.observed().isEmpty(),
                        "another subject's denial");
            }
            // lsf-example-end: recover-order-draft

            // lsf-example-begin: query-order-draft
            String route = args[7];
            var target = new Management.InvocationTarget(TENANT, TENANT + "/" + route,
                    "examples:order-draft/api@1.0.0", "query", Optional.of(route));
            var budget = new Management.ResourceBudget(1_000_000_000, 67_108_864,
                    0, 0, 1_048_576, 0, 0, 0, 0, 0, Optional.of(10_000L));
            java.util.function.Supplier<Management.InvokeRequest> invocation = () -> new Management.InvokeRequest(Optional.of("java-order-draft-" + UUID.randomUUID()),
                    Optional.empty(), Optional.empty(), Optional.of(target),
                    ByteBuffer.wrap("[\"alice\"]".getBytes(StandardCharsets.UTF_8)), MEDIA_TYPE,
                    Optional.empty(), 0, Optional.empty(), Optional.of(budget), Map.of());
            var query = new Transactions.QueryRequest(profile, Optional.of(invocation.get()),
                    Optional.of(namespace), Optional.of(ENTITY), Optional.of(commit.committedVersion()));
            if (restored) {
                try {
                    await(client.query(query, OPTIONS));
                    throw new IllegalStateException("accepted pre-restore minimum");
                } catch (ExecutionException refused) {
                    var error = TransactionClient.clientFailure(refused).orElseThrow();
                    require(error.transport().grpcStatus().equals(Optional.of(10)) && error.observed().isEmpty(),
                            "expected pre-restore minimum conflict");
                }
                query = new Transactions.QueryRequest(profile, Optional.of(invocation.get()),
                        Optional.of(namespace), Optional.of(ENTITY), Optional.empty());
            }
            var draft = await(client.query(query, OPTIONS));
            var success = draft.invocation().orElseThrow().success().orElseThrow();
            require(draft.source().orElseThrow().publicationId().equals(publication.orElseThrow().id())
                    && draft.view().orElseThrow().namespace().equals(Optional.of(namespace))
                    && (!restored || !draft.view().orElseThrow().version().equals(commit.committedVersion()))
                    && draft.view().orElseThrow().version().hasRemaining() && success.payload().hasRemaining()
                    && success.committedStateVersion().isEmpty() && success.effectIds().isEmpty(), "fresh read-only view");
            // lsf-example-end: query-order-draft
        }
    }
}
