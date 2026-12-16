package dev.latent.sdk.transport;

import dev.latent.sdk.Management;
import dev.latent.sdk.TransactionClient;
import dev.latent.sdk.Transactions;
import dev.latent.sdk.Transactions.*;
import java.nio.ByteBuffer;
import java.time.Duration;
import java.util.Optional;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.TimeUnit;

/** Original effect and private operator probes for the signed node schedule. */
public final class Phase4RealManagement {
    private static final Management.CallOptions OPTIONS = new Management.CallOptions(Optional.of(5000L));
    private static final Optional<TransactionProfile> PROFILE = Optional.of(Transactions.currentProfile());
    private static final InspectDispatcherRequest DISPATCHER =
        new InspectDispatcherRequest(PROFILE, DispatcherScope.NODE);

    private Phase4RealManagement() { }

    private static String field(String key) {
        String value = System.getenv("LSF_401_" + key);
        if (value == null || value.isEmpty()) throw new IllegalArgumentException("missing live field " + key);
        return value;
    }

    private static void check(boolean value, String label) {
        if (!value) throw new IllegalStateException(label);
    }

    private static void link(EffectReceipt row) {
        check(row.commandId().equals(field("ORIGINAL_ID"))
            && row.commandAttemptId().equals(field("ORIGINAL_ATTEMPT"))
            && row.effectId().equals(field("ORIGINAL_EFFECT")), "original effect identity");
    }

    private static void original(RpcClient client, GetEffectRequest target) throws Exception {
        var request = new LookupCommitRequest(PROFILE, target.command(), field("ORIGINAL_RECEIPT"),
            target.authorizationPublication());
        var row = client.lookupCommit(request, OPTIONS).get(10, TimeUnit.SECONDS).value().command().orElseThrow();
        check(row.commandId().equals(field("ORIGINAL_ID")) && row.attemptId().equals(field("ORIGINAL_ATTEMPT"))
            && row.outcome().equals(CommandOutcome.COMMITTED)
            && row.commit().orElseThrow().receiptId().equals(request.receiptId()), "original commit");
        var lookup = new LookupCommandRequest(PROFILE, target.command(), Optional.of(row.attemptId()),
            target.authorizationPublication());
        var cancel = new CancelCommandRequest(Optional.of(lookup), "external-observed-commit");
        var result = client.cancelCommand(cancel, OPTIONS).get(10, TimeUnit.SECONDS).value();
        check(result.disposition().equals(CommandCancelDisposition.ALREADY_COMMITTED)
            && result.command().orElseThrow().commandId().equals(row.commandId()), "postcommit cancellation");
        try {
            client.inspectDispatcher(DISPATCHER, OPTIONS).get(10, TimeUnit.SECONDS);
        } catch (ExecutionException error) {
            var failure = TransactionClient.clientFailure(error).orElseThrow();
            check(failure.transport().grpcStatus().orElseThrow() == 7, "application dispatcher refusal");
            return;
        }
        throw new IllegalStateException("application inspected node dispatcher");
    }

    private static void effect(RpcClient client, InspectNamespaceRequest selector, boolean settled) throws Exception {
        var command = new CommandSelector(selector.namespace(), "update", Optional.empty(),
            field("COMMAND_KEY"), Optional.empty());
        var target = new GetEffectRequest(PROFILE, Optional.of(command), field("ORIGINAL_EFFECT"),
            selector.authorizationPublication());
        if (!settled) original(client, target);
        var row = client.getEffect(target, OPTIONS).get(10, TimeUnit.SECONDS).value().effect().orElseThrow();
        link(row);
        var expected = settled ? EffectDisposition.PROVIDER_ACKNOWLEDGED : EffectDisposition.PENDING;
        check(row.disposition().equals(expected) && row.providerReceipt().isPresent() == settled, "effect disposition");
        Optional<ByteBuffer> cursor = Optional.empty();
        Optional<EffectDisposition> last = Optional.empty();
        for (int i = 0; i < 8; i++) {
            var request = new ListEffectHistoryRequest(Optional.of(target), Optional.of(new PageRequest(1, cursor)));
            var history = client.listEffectHistory(request, OPTIONS).get(10, TimeUnit.SECONDS).value();
            var page = history.page().orElseThrow();
            check(page.returnedCount() == history.receipts().size() && page.returnedCount() <= 1
                && page.encodedBytes() > 0, "bounded history");
            for (var item : history.receipts()) {
                link(item);
                last = Optional.of(item.disposition());
            }
            cursor = page.nextCursor();
            if (cursor.isEmpty()) {
                check(settled ? last.orElseThrow().equals(expected) : last.isEmpty(), "effect history disposition");
                return;
            }
        }
        throw new IllegalStateException("history did not terminate");
    }

    private static void manage(RpcClient client, InspectNamespaceRequest selector) throws Exception {
        var ns = client.inspectNamespace(selector, OPTIONS).get(10, TimeUnit.SECONDS).value().namespace().orElseThrow();
        check(ns.commandCount() == 19 && ns.pendingEffectCount() == 7, "expected namespace");
        var status = client.inspectDispatcher(DISPATCHER, OPTIONS).get(10, TimeUnit.SECONDS).value();
        var owner = status.dispatcher().orElseThrow();
        var before = new DispatcherGeneration(Long.parseUnsignedLong(field("OWNER_EPOCH")),
            Long.parseUnsignedLong(field("REVISION")));
        check(status.auditAck().isPresent() && owner.paused() && owner.pendingEffects() == 7
            && owner.generation().orElseThrow().equals(before), "expected dispatcher");
        var request = new ControlDispatcherRequest(PROFILE, DispatcherScope.NODE, field("CONTROL_ID"),
            DispatcherAction.PAUSE, Optional.of(before));
        var current = PROFILE.orElseThrow();
        var invalid = new TransactionProfile("lsf-transaction-invalid", current.hostAbiDigest(),
            current.preparationProfileDigest());
        var stale = new ControlDispatcherRequest(Optional.of(invalid), request.scope(), request.operationId(),
            request.action(), request.expectedGeneration());
        boolean refused = false;
        try {
            client.controlDispatcher(stale, OPTIONS).get(10, TimeUnit.SECONDS);
        } catch (ExecutionException | IllegalArgumentException expected) {
            refused = true;
        }
        check(refused, "invalid profile accepted");
        var result = client.controlDispatcher(request, OPTIONS).get(10, TimeUnit.SECONDS).value();
        var receipt = result.receipt().orElseThrow();
        check(result.paused() && result.published() && !result.replayed() && result.auditAck().isPresent()
            && receipt.operationId().equals(request.operationId()) && receipt.beforeGeneration().orElseThrow().equals(before)
            && receipt.afterGeneration().orElseThrow().equals(new DispatcherGeneration(before.ownerEpoch(),
                before.revision() + 1)), "guarded pause");
        var get = new GetDispatcherOperationRequest(Optional.of(request));
        var recovered = client.getDispatcherOperation(get, OPTIONS).get(10, TimeUnit.SECONDS).value();
        check(recovered.auditAck().isPresent() && recovered.receipt().orElseThrow().equals(receipt),
            "original pause receipt changed");
    }

    public static void main(String[] args) throws Exception {
        var tenant = field("TENANT");
        var ns = new NamespaceSelector(tenant, field("NAMESPACE"), field("INCARNATION"));
        var publication = new Management.PublicationRef(field("PUBLICATION"), tenant);
        var selector = new InspectNamespaceRequest(PROFILE, Optional.of(ns), Optional.of(publication));
        var client = new RpcClient(ClientConfig.loopback("http://" + field("ENDPOINT"), tenant, field("TOKEN")));
        String marker;
        try {
            marker = switch (field("MODE")) {
                case "pending" -> { effect(client, selector, false); yield "ORIGINAL_EFFECT_PENDING"; }
                case "management" -> { manage(client, selector); yield "GUARDED_PAUSE_RECOVERED"; }
                case "settled" -> { effect(client, selector, true); yield "EFFECT_HISTORY_ACKNOWLEDGED"; }
                default -> throw new IllegalArgumentException("missing explicit mode");
            };
        } finally {
            check(client.shutdown(Duration.ofSeconds(5)).clean(), "client owner retirement");
        }
        System.out.println(marker);
    }
}
