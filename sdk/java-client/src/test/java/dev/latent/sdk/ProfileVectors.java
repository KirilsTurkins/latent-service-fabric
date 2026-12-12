package dev.latent.sdk;

import java.nio.ByteBuffer;
import java.util.List;
import java.util.Map;
import java.util.Optional;

final class ProfileVectors {
    private ProfileVectors() { }
    private static void check(boolean value, String message) {
        if (!value) throw new AssertionError(message);
    }
    static void run() {
        {
            Management.ActivationDiagnostic value = new Management.ActivationDiagnostic(Integer.parseUnsignedInt("1"), new Management.DiagnosticStage(7), new Management.DiagnosticReason(27), Optional.empty(), Optional.empty(), Optional.of(Long.parseUnsignedLong("0")), Optional.of(Long.parseUnsignedLong("9")), Optional.empty(), Optional.empty(), Optional.empty(), Optional.of(new Management.RuntimeOwnerCounts(Integer.parseUnsignedInt("2"), Integer.parseUnsignedInt("1"), Integer.parseUnsignedInt("1"), Integer.parseUnsignedInt("2"), Integer.parseUnsignedInt("1"), Integer.parseUnsignedInt("1"), Integer.parseUnsignedInt("1"))));
            check(value.schemaVersion() == Integer.parseUnsignedInt("1"), "diagnostic-original-outstanding-runtime-owners.schema_version");
            check(value.stage().value() == 7, "diagnostic-original-outstanding-runtime-owners.stage");
            check(value.reason().value() == 27, "diagnostic-original-outstanding-runtime-owners.reason");
            check(!(value.profile().isPresent()), "diagnostic-original-outstanding-runtime-owners.profile.presence");
            check(!(value.profileDigest().isPresent()), "diagnostic-original-outstanding-runtime-owners.profile_digest.presence");
            check(value.configuredBound().isPresent(), "diagnostic-original-outstanding-runtime-owners.configured_bound.presence");
            check(value.configuredBound().get() == Long.parseUnsignedLong("0"), "diagnostic-original-outstanding-runtime-owners.configured_bound");
            check(value.calculatedRequirement().isPresent(), "diagnostic-original-outstanding-runtime-owners.calculated_requirement.presence");
            check(value.calculatedRequirement().get() == Long.parseUnsignedLong("9"), "diagnostic-original-outstanding-runtime-owners.calculated_requirement");
            check(!(value.fixedBytes().isPresent()), "diagnostic-original-outstanding-runtime-owners.fixed_bytes.presence");
            check(!(value.liftingFuel().isPresent()), "diagnostic-original-outstanding-runtime-owners.lifting_fuel.presence");
            check(!(value.liftMultiplier().isPresent()), "diagnostic-original-outstanding-runtime-owners.lift_multiplier.presence");
            check(value.outstandingOwners().isPresent(), "diagnostic-original-outstanding-runtime-owners.outstanding_owners.presence");
            check(value.outstandingOwners().get().tasks() == Integer.parseUnsignedInt("2"), "diagnostic-original-outstanding-runtime-owners.outstanding_owners.tasks");
            check(value.outstandingOwners().get().executors() == Integer.parseUnsignedInt("1"), "diagnostic-original-outstanding-runtime-owners.outstanding_owners.executors");
            check(value.outstandingOwners().get().queuedWork() == Integer.parseUnsignedInt("1"), "diagnostic-original-outstanding-runtime-owners.outstanding_owners.queued_work");
            check(value.outstandingOwners().get().waits() == Integer.parseUnsignedInt("2"), "diagnostic-original-outstanding-runtime-owners.outstanding_owners.waits");
            check(value.outstandingOwners().get().timers() == Integer.parseUnsignedInt("1"), "diagnostic-original-outstanding-runtime-owners.outstanding_owners.timers");
            check(value.outstandingOwners().get().results() == Integer.parseUnsignedInt("1"), "diagnostic-original-outstanding-runtime-owners.outstanding_owners.results");
            check(value.outstandingOwners().get().nativeOwners() == Integer.parseUnsignedInt("1"), "diagnostic-original-outstanding-runtime-owners.outstanding_owners.native");
        }
        {
            Management.ActivationDiagnostic value = new Management.ActivationDiagnostic(Integer.parseUnsignedInt("1"), new Management.DiagnosticStage(3), new Management.DiagnosticReason(1), Optional.empty(), Optional.empty(), Optional.empty(), Optional.empty(), Optional.empty(), Optional.empty(), Optional.empty(), Optional.empty());
            check(value.schemaVersion() == Integer.parseUnsignedInt("1"), "diagnostic-absent-profile-and-bound.schema_version");
            check(value.stage().value() == 3, "diagnostic-absent-profile-and-bound.stage");
            check(value.reason().value() == 1, "diagnostic-absent-profile-and-bound.reason");
            check(!(value.profile().isPresent()), "diagnostic-absent-profile-and-bound.profile.presence");
            check(!(value.profileDigest().isPresent()), "diagnostic-absent-profile-and-bound.profile_digest.presence");
            check(!(value.configuredBound().isPresent()), "diagnostic-absent-profile-and-bound.configured_bound.presence");
            check(!(value.calculatedRequirement().isPresent()), "diagnostic-absent-profile-and-bound.calculated_requirement.presence");
            check(!(value.fixedBytes().isPresent()), "diagnostic-absent-profile-and-bound.fixed_bytes.presence");
            check(!(value.liftingFuel().isPresent()), "diagnostic-absent-profile-and-bound.lifting_fuel.presence");
            check(!(value.liftMultiplier().isPresent()), "diagnostic-absent-profile-and-bound.lift_multiplier.presence");
            check(!(value.outstandingOwners().isPresent()), "diagnostic-absent-profile-and-bound.outstanding_owners.presence");
        }
        {
            Management.ActivationDiagnostic value = new Management.ActivationDiagnostic(Integer.parseUnsignedInt("1"), new Management.DiagnosticStage(2147483647), new Management.DiagnosticReason(-1), Optional.of(new Management.DiagnosticProfile(999)), Optional.of("aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"), Optional.of(Long.parseUnsignedLong("0")), Optional.of(Long.parseUnsignedLong("18446744073709551615")), Optional.of(Long.parseUnsignedLong("9223372036854775808")), Optional.of(Long.parseUnsignedLong("0")), Optional.of(Long.parseUnsignedLong("18446744073709551615")), Optional.empty());
            check(value.schemaVersion() == Integer.parseUnsignedInt("1"), "diagnostic-unknown-enums-and-present-zero.schema_version");
            check(value.stage().value() == 2147483647, "diagnostic-unknown-enums-and-present-zero.stage");
            check(value.reason().value() == -1, "diagnostic-unknown-enums-and-present-zero.reason");
            check(value.profile().isPresent(), "diagnostic-unknown-enums-and-present-zero.profile.presence");
            check(value.profile().get().value() == 999, "diagnostic-unknown-enums-and-present-zero.profile");
            check(value.profileDigest().isPresent(), "diagnostic-unknown-enums-and-present-zero.profile_digest.presence");
            check(value.profileDigest().get().equals("aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"), "diagnostic-unknown-enums-and-present-zero.profile_digest");
            check(value.configuredBound().isPresent(), "diagnostic-unknown-enums-and-present-zero.configured_bound.presence");
            check(value.configuredBound().get() == Long.parseUnsignedLong("0"), "diagnostic-unknown-enums-and-present-zero.configured_bound");
            check(value.calculatedRequirement().isPresent(), "diagnostic-unknown-enums-and-present-zero.calculated_requirement.presence");
            check(value.calculatedRequirement().get() == Long.parseUnsignedLong("18446744073709551615"), "diagnostic-unknown-enums-and-present-zero.calculated_requirement");
            check(value.fixedBytes().isPresent(), "diagnostic-unknown-enums-and-present-zero.fixed_bytes.presence");
            check(value.fixedBytes().get() == Long.parseUnsignedLong("9223372036854775808"), "diagnostic-unknown-enums-and-present-zero.fixed_bytes");
            check(value.liftingFuel().isPresent(), "diagnostic-unknown-enums-and-present-zero.lifting_fuel.presence");
            check(value.liftingFuel().get() == Long.parseUnsignedLong("0"), "diagnostic-unknown-enums-and-present-zero.lifting_fuel");
            check(value.liftMultiplier().isPresent(), "diagnostic-unknown-enums-and-present-zero.lift_multiplier.presence");
            check(value.liftMultiplier().get() == Long.parseUnsignedLong("18446744073709551615"), "diagnostic-unknown-enums-and-present-zero.lift_multiplier");
            check(!(value.outstandingOwners().isPresent()), "diagnostic-unknown-enums-and-present-zero.outstanding_owners.presence");
        }
        {
            Management.InspectActivationTreeRequest value = new Management.InspectActivationTreeRequest("activation-a", Optional.empty(), Optional.empty(), Optional.empty());
            check(value.activationId().equals("activation-a"), "activation-tree-default-page.activation_id");
            check(!(value.page().isPresent()), "activation-tree-default-page.page.presence");
            check(!(value.service().isPresent()), "activation-tree-default-page.service.presence");
            check(!(value.fromUnixMillis().isPresent()), "activation-tree-default-page.from_unix_millis.presence");
        }
        {
            Management.InspectActivationTreeRequest value = new Management.InspectActivationTreeRequest("", Optional.of(new Management.PageRequest(Integer.parseUnsignedInt("128"), Optional.empty())), Optional.of("examples/java-http-adapter"), Optional.of(Long.parseUnsignedLong("18446744073709551615")));
            check(value.activationId().equals(""), "activation-roots-service-time-selector.activation_id");
            check(value.page().isPresent(), "activation-roots-service-time-selector.page.presence");
            check(value.page().get().pageSize() == Integer.parseUnsignedInt("128"), "activation-roots-service-time-selector.page.page_size");
            check(!(value.page().get().pageToken().isPresent()), "activation-roots-service-time-selector.page.page_token.presence");
            check(value.service().isPresent(), "activation-roots-service-time-selector.service.presence");
            check(value.service().get().equals("examples/java-http-adapter"), "activation-roots-service-time-selector.service");
            check(value.fromUnixMillis().isPresent(), "activation-roots-service-time-selector.from_unix_millis.presence");
            check(value.fromUnixMillis().get() == Long.parseUnsignedLong("18446744073709551615"), "activation-roots-service-time-selector.from_unix_millis");
        }
        {
            Management.InspectActivationTreeResponse value = new Management.InspectActivationTreeResponse(Integer.parseUnsignedInt("1"), List.of(new Management.ActivationTreeNode("host-generated-root", Optional.empty(), "host-generated-root", "running", Optional.empty(), Long.parseUnsignedLong("0"), Optional.empty(), "trigger", Optional.empty(), Optional.empty(), Optional.empty(), false, "examples/java-http-adapter", Long.parseUnsignedLong("18446744073709551615"), Optional.empty())), Optional.of(new Management.PageResponse(Optional.empty())), true, false, true);
            check(value.schemaVersion() == Integer.parseUnsignedInt("1"), "activation-root-real-ingress-identity.schema_version");
            check(value.nodes().size() == 1, "activation-root-real-ingress-identity.nodes.count");
            check(value.nodes().get(0).activationId().equals("host-generated-root"), "activation-root-real-ingress-identity.nodes.0.activation_id");
            check(!(value.nodes().get(0).parentActivationId().isPresent()), "activation-root-real-ingress-identity.nodes.0.parent_activation_id.presence");
            check(value.nodes().get(0).rootActivationId().equals("host-generated-root"), "activation-root-real-ingress-identity.nodes.0.root_activation_id");
            check(value.nodes().get(0).phase().equals("running"), "activation-root-real-ingress-identity.nodes.0.phase");
            check(!(value.nodes().get(0).terminalState().isPresent()), "activation-root-real-ingress-identity.nodes.0.terminal_state.presence");
            check(value.nodes().get(0).lastUpdatedUnixMillis() == Long.parseUnsignedLong("0"), "activation-root-real-ingress-identity.nodes.0.last_updated_unix_millis");
            check(!(value.nodes().get(0).diagnostic().isPresent()), "activation-root-real-ingress-identity.nodes.0.diagnostic.presence");
            check(value.nodes().get(0).principalKind().equals("trigger"), "activation-root-real-ingress-identity.nodes.0.principal_kind");
            check(!(value.nodes().get(0).callerService().isPresent()), "activation-root-real-ingress-identity.nodes.0.caller_service.presence");
            check(!(value.nodes().get(0).grantedBudget().isPresent()), "activation-root-real-ingress-identity.nodes.0.granted_budget.presence");
            check(!(value.nodes().get(0).effectiveDeadlineUnixMillis().isPresent()), "activation-root-real-ingress-identity.nodes.0.effective_deadline_unix_millis.presence");
            check(value.nodes().get(0).diagnosticIsTerminal() == false, "activation-root-real-ingress-identity.nodes.0.diagnostic_is_terminal");
            check(value.nodes().get(0).targetService().equals("examples/java-http-adapter"), "activation-root-real-ingress-identity.nodes.0.target_service");
            check(value.nodes().get(0).receivedAtUnixMillis() == Long.parseUnsignedLong("18446744073709551615"), "activation-root-real-ingress-identity.nodes.0.received_at_unix_millis");
            check(!(value.nodes().get(0).transactionStaging().isPresent()), "activation-root-real-ingress-identity.nodes.0.transaction_staging.presence");
            check(value.page().isPresent(), "activation-root-real-ingress-identity.page.presence");
            check(!(value.page().get().nextPageToken().isPresent()), "activation-root-real-ingress-identity.page.next_page_token.presence");
            check(value.historyAvailable() == true, "activation-root-real-ingress-identity.history_available");
            check(value.cursorExpired() == false, "activation-root-real-ingress-identity.cursor_expired");
            check(value.retainedHistoryOnly() == true, "activation-root-real-ingress-identity.retained_history_only");
        }
        {
            Management.InspectActivationTreeResponse value = new Management.InspectActivationTreeResponse(Integer.parseUnsignedInt("1"), List.of(), Optional.of(new Management.PageResponse(Optional.empty())), false, true, true);
            check(value.schemaVersion() == Integer.parseUnsignedInt("1"), "activation-tree-expired-is-not-absence-proof.schema_version");
            check(value.nodes().size() == 0, "activation-tree-expired-is-not-absence-proof.nodes.count");
            check(value.page().isPresent(), "activation-tree-expired-is-not-absence-proof.page.presence");
            check(!(value.page().get().nextPageToken().isPresent()), "activation-tree-expired-is-not-absence-proof.page.next_page_token.presence");
            check(value.historyAvailable() == false, "activation-tree-expired-is-not-absence-proof.history_available");
            check(value.cursorExpired() == true, "activation-tree-expired-is-not-absence-proof.cursor_expired");
            check(value.retainedHistoryOnly() == true, "activation-tree-expired-is-not-absence-proof.retained_history_only");
        }
        {
            Management.InspectActivationTreeResponse value = new Management.InspectActivationTreeResponse(Integer.parseUnsignedInt("1"), List.of(new Management.ActivationTreeNode("child-a", Optional.of("root-a"), "root-a", "received", Optional.of("resource_exhausted"), Long.parseUnsignedLong("18446744073709551615"), Optional.of(new Management.ActivationDiagnostic(Integer.parseUnsignedInt("1"), new Management.DiagnosticStage(3), new Management.DiagnosticReason(1), Optional.of(new Management.DiagnosticProfile(1)), Optional.empty(), Optional.of(Long.parseUnsignedLong("16777216")), Optional.of(Long.parseUnsignedLong("67108864")), Optional.empty(), Optional.empty(), Optional.empty(), Optional.empty())), "service", Optional.of("adapter"), Optional.empty(), Optional.empty(), true, "", Long.parseUnsignedLong("0"), Optional.empty())), Optional.of(new Management.PageResponse(Optional.of("opaque-scoped-cursor"))), true, false, true);
            check(value.schemaVersion() == Integer.parseUnsignedInt("1"), "activation-tree-failed-preparation-before-guest.schema_version");
            check(value.nodes().size() == 1, "activation-tree-failed-preparation-before-guest.nodes.count");
            check(value.nodes().get(0).activationId().equals("child-a"), "activation-tree-failed-preparation-before-guest.nodes.0.activation_id");
            check(value.nodes().get(0).parentActivationId().isPresent(), "activation-tree-failed-preparation-before-guest.nodes.0.parent_activation_id.presence");
            check(value.nodes().get(0).parentActivationId().get().equals("root-a"), "activation-tree-failed-preparation-before-guest.nodes.0.parent_activation_id");
            check(value.nodes().get(0).rootActivationId().equals("root-a"), "activation-tree-failed-preparation-before-guest.nodes.0.root_activation_id");
            check(value.nodes().get(0).phase().equals("received"), "activation-tree-failed-preparation-before-guest.nodes.0.phase");
            check(value.nodes().get(0).terminalState().isPresent(), "activation-tree-failed-preparation-before-guest.nodes.0.terminal_state.presence");
            check(value.nodes().get(0).terminalState().get().equals("resource_exhausted"), "activation-tree-failed-preparation-before-guest.nodes.0.terminal_state");
            check(value.nodes().get(0).lastUpdatedUnixMillis() == Long.parseUnsignedLong("18446744073709551615"), "activation-tree-failed-preparation-before-guest.nodes.0.last_updated_unix_millis");
            check(value.nodes().get(0).diagnostic().isPresent(), "activation-tree-failed-preparation-before-guest.nodes.0.diagnostic.presence");
            check(value.nodes().get(0).diagnostic().get().schemaVersion() == Integer.parseUnsignedInt("1"), "activation-tree-failed-preparation-before-guest.nodes.0.diagnostic.schema_version");
            check(value.nodes().get(0).diagnostic().get().stage().value() == 3, "activation-tree-failed-preparation-before-guest.nodes.0.diagnostic.stage");
            check(value.nodes().get(0).diagnostic().get().reason().value() == 1, "activation-tree-failed-preparation-before-guest.nodes.0.diagnostic.reason");
            check(value.nodes().get(0).diagnostic().get().profile().isPresent(), "activation-tree-failed-preparation-before-guest.nodes.0.diagnostic.profile.presence");
            check(value.nodes().get(0).diagnostic().get().profile().get().value() == 1, "activation-tree-failed-preparation-before-guest.nodes.0.diagnostic.profile");
            check(!(value.nodes().get(0).diagnostic().get().profileDigest().isPresent()), "activation-tree-failed-preparation-before-guest.nodes.0.diagnostic.profile_digest.presence");
            check(value.nodes().get(0).diagnostic().get().configuredBound().isPresent(), "activation-tree-failed-preparation-before-guest.nodes.0.diagnostic.configured_bound.presence");
            check(value.nodes().get(0).diagnostic().get().configuredBound().get() == Long.parseUnsignedLong("16777216"), "activation-tree-failed-preparation-before-guest.nodes.0.diagnostic.configured_bound");
            check(value.nodes().get(0).diagnostic().get().calculatedRequirement().isPresent(), "activation-tree-failed-preparation-before-guest.nodes.0.diagnostic.calculated_requirement.presence");
            check(value.nodes().get(0).diagnostic().get().calculatedRequirement().get() == Long.parseUnsignedLong("67108864"), "activation-tree-failed-preparation-before-guest.nodes.0.diagnostic.calculated_requirement");
            check(!(value.nodes().get(0).diagnostic().get().fixedBytes().isPresent()), "activation-tree-failed-preparation-before-guest.nodes.0.diagnostic.fixed_bytes.presence");
            check(!(value.nodes().get(0).diagnostic().get().liftingFuel().isPresent()), "activation-tree-failed-preparation-before-guest.nodes.0.diagnostic.lifting_fuel.presence");
            check(!(value.nodes().get(0).diagnostic().get().liftMultiplier().isPresent()), "activation-tree-failed-preparation-before-guest.nodes.0.diagnostic.lift_multiplier.presence");
            check(!(value.nodes().get(0).diagnostic().get().outstandingOwners().isPresent()), "activation-tree-failed-preparation-before-guest.nodes.0.diagnostic.outstanding_owners.presence");
            check(value.nodes().get(0).principalKind().equals("service"), "activation-tree-failed-preparation-before-guest.nodes.0.principal_kind");
            check(value.nodes().get(0).callerService().isPresent(), "activation-tree-failed-preparation-before-guest.nodes.0.caller_service.presence");
            check(value.nodes().get(0).callerService().get().equals("adapter"), "activation-tree-failed-preparation-before-guest.nodes.0.caller_service");
            check(!(value.nodes().get(0).grantedBudget().isPresent()), "activation-tree-failed-preparation-before-guest.nodes.0.granted_budget.presence");
            check(!(value.nodes().get(0).effectiveDeadlineUnixMillis().isPresent()), "activation-tree-failed-preparation-before-guest.nodes.0.effective_deadline_unix_millis.presence");
            check(value.nodes().get(0).diagnosticIsTerminal() == true, "activation-tree-failed-preparation-before-guest.nodes.0.diagnostic_is_terminal");
            check(value.nodes().get(0).targetService().equals(""), "activation-tree-failed-preparation-before-guest.nodes.0.target_service");
            check(value.nodes().get(0).receivedAtUnixMillis() == Long.parseUnsignedLong("0"), "activation-tree-failed-preparation-before-guest.nodes.0.received_at_unix_millis");
            check(!(value.nodes().get(0).transactionStaging().isPresent()), "activation-tree-failed-preparation-before-guest.nodes.0.transaction_staging.presence");
            check(value.page().isPresent(), "activation-tree-failed-preparation-before-guest.page.presence");
            check(value.page().get().nextPageToken().isPresent(), "activation-tree-failed-preparation-before-guest.page.next_page_token.presence");
            check(value.page().get().nextPageToken().get().equals("opaque-scoped-cursor"), "activation-tree-failed-preparation-before-guest.page.next_page_token");
            check(value.historyAvailable() == true, "activation-tree-failed-preparation-before-guest.history_available");
            check(value.cursorExpired() == false, "activation-tree-failed-preparation-before-guest.cursor_expired");
            check(value.retainedHistoryOnly() == true, "activation-tree-failed-preparation-before-guest.retained_history_only");
        }
        {
            Management.InvokeRequest value = new Management.InvokeRequest(Optional.empty(), Optional.empty(), Optional.empty(), Optional.of(new Management.InvocationTarget("tenant-a", "echo", "example:echo/api@1.0.0", "echo", Optional.empty())), ByteBuffer.wrap(new byte[]{(byte)0, (byte)1, (byte)2, (byte)255}), "application/octet-stream", Optional.empty(), Integer.parseUnsignedInt("0"), Optional.empty(), Optional.of(new Management.ResourceBudget(Long.parseUnsignedLong("18446744073709551615"), Long.parseUnsignedLong("9223372036854775808"), Integer.parseUnsignedInt("0"), Integer.parseUnsignedInt("0"), Long.parseUnsignedLong("0"), Long.parseUnsignedLong("0"), Long.parseUnsignedLong("0"), Long.parseUnsignedLong("0"), Long.parseUnsignedLong("0"), Integer.parseUnsignedInt("0"), Optional.empty())), Map.ofEntries(Map.entry("trace", "redacted")));
            check(!(value.activationId().isPresent()), "invoke-absent-identity-and-deadlines.activation_id.presence");
            check(!(value.parentActivationId().isPresent()), "invoke-absent-identity-and-deadlines.parent_activation_id.presence");
            check(!(value.rootActivationId().isPresent()), "invoke-absent-identity-and-deadlines.root_activation_id.presence");
            check(value.target().isPresent(), "invoke-absent-identity-and-deadlines.target.presence");
            check(value.target().get().tenant().equals("tenant-a"), "invoke-absent-identity-and-deadlines.target.tenant");
            check(value.target().get().service().equals("echo"), "invoke-absent-identity-and-deadlines.target.service");
            check(value.target().get().contract().equals("example:echo/api@1.0.0"), "invoke-absent-identity-and-deadlines.target.contract");
            check(value.target().get().function().equals("echo"), "invoke-absent-identity-and-deadlines.target.function");
            check(!(value.target().get().route().isPresent()), "invoke-absent-identity-and-deadlines.target.route.presence");
            check(value.payload().remaining() == 4, "invoke-absent-identity-and-deadlines.payload.length");
            check((value.payload().get(0) & 255) == 0, "invoke-absent-identity-and-deadlines.payload.0");
            check((value.payload().get(1) & 255) == 1, "invoke-absent-identity-and-deadlines.payload.1");
            check((value.payload().get(2) & 255) == 2, "invoke-absent-identity-and-deadlines.payload.2");
            check((value.payload().get(3) & 255) == 255, "invoke-absent-identity-and-deadlines.payload.3");
            check(value.mediaType().equals("application/octet-stream"), "invoke-absent-identity-and-deadlines.media_type");
            check(!(value.deadlineUnixMillis().isPresent()), "invoke-absent-identity-and-deadlines.deadline_unix_millis.presence");
            check(value.priority() == Integer.parseUnsignedInt("0"), "invoke-absent-identity-and-deadlines.priority");
            check(!(value.idempotencyKey().isPresent()), "invoke-absent-identity-and-deadlines.idempotency_key.presence");
            check(value.budget().isPresent(), "invoke-absent-identity-and-deadlines.budget.presence");
            check(value.budget().get().cpuFuel() == Long.parseUnsignedLong("18446744073709551615"), "invoke-absent-identity-and-deadlines.budget.cpu_fuel");
            check(value.budget().get().memoryBytes() == Long.parseUnsignedLong("9223372036854775808"), "invoke-absent-identity-and-deadlines.budget.memory_bytes");
            check(value.budget().get().childCalls() == Integer.parseUnsignedInt("0"), "invoke-absent-identity-and-deadlines.budget.child_calls");
            check(value.budget().get().outboundRequests() == Integer.parseUnsignedInt("0"), "invoke-absent-identity-and-deadlines.budget.outbound_requests");
            check(value.budget().get().stateReadBytes() == Long.parseUnsignedLong("0"), "invoke-absent-identity-and-deadlines.budget.state_read_bytes");
            check(value.budget().get().stateWriteBytes() == Long.parseUnsignedLong("0"), "invoke-absent-identity-and-deadlines.budget.state_write_bytes");
            check(value.budget().get().blobReadBytes() == Long.parseUnsignedLong("0"), "invoke-absent-identity-and-deadlines.budget.blob_read_bytes");
            check(value.budget().get().blobWriteBytes() == Long.parseUnsignedLong("0"), "invoke-absent-identity-and-deadlines.budget.blob_write_bytes");
            check(value.budget().get().logBytes() == Long.parseUnsignedLong("0"), "invoke-absent-identity-and-deadlines.budget.log_bytes");
            check(value.budget().get().effectCount() == Integer.parseUnsignedInt("0"), "invoke-absent-identity-and-deadlines.budget.effect_count");
            check(!(value.budget().get().wallTimeLimitMillis().isPresent()), "invoke-absent-identity-and-deadlines.budget.wall_time_limit_millis.presence");
            check(value.metadata().size() == 1, "invoke-absent-identity-and-deadlines.metadata.count");
            check(value.metadata().get("trace").equals("redacted"), "invoke-absent-identity-and-deadlines.metadata.0");
        }
        {
            Management.InvokeRequest value = new Management.InvokeRequest(Optional.of(""), Optional.of("parent-a"), Optional.of(""), Optional.of(new Management.InvocationTarget("", "", "", "", Optional.of(""))), ByteBuffer.wrap(new byte[]{}), "", Optional.of(Long.parseUnsignedLong("0")), Integer.parseUnsignedInt("0"), Optional.of(""), Optional.of(new Management.ResourceBudget(Long.parseUnsignedLong("0"), Long.parseUnsignedLong("0"), Integer.parseUnsignedInt("0"), Integer.parseUnsignedInt("0"), Long.parseUnsignedLong("0"), Long.parseUnsignedLong("0"), Long.parseUnsignedLong("0"), Long.parseUnsignedLong("0"), Long.parseUnsignedLong("0"), Integer.parseUnsignedInt("0"), Optional.of(Long.parseUnsignedLong("0")))), Map.ofEntries());
            check(value.activationId().isPresent(), "invoke-present-invalid-and-zero-not-absence.activation_id.presence");
            check(value.activationId().get().equals(""), "invoke-present-invalid-and-zero-not-absence.activation_id");
            check(value.parentActivationId().isPresent(), "invoke-present-invalid-and-zero-not-absence.parent_activation_id.presence");
            check(value.parentActivationId().get().equals("parent-a"), "invoke-present-invalid-and-zero-not-absence.parent_activation_id");
            check(value.rootActivationId().isPresent(), "invoke-present-invalid-and-zero-not-absence.root_activation_id.presence");
            check(value.rootActivationId().get().equals(""), "invoke-present-invalid-and-zero-not-absence.root_activation_id");
            check(value.target().isPresent(), "invoke-present-invalid-and-zero-not-absence.target.presence");
            check(value.target().get().tenant().equals(""), "invoke-present-invalid-and-zero-not-absence.target.tenant");
            check(value.target().get().service().equals(""), "invoke-present-invalid-and-zero-not-absence.target.service");
            check(value.target().get().contract().equals(""), "invoke-present-invalid-and-zero-not-absence.target.contract");
            check(value.target().get().function().equals(""), "invoke-present-invalid-and-zero-not-absence.target.function");
            check(value.target().get().route().isPresent(), "invoke-present-invalid-and-zero-not-absence.target.route.presence");
            check(value.target().get().route().get().equals(""), "invoke-present-invalid-and-zero-not-absence.target.route");
            check(value.payload().remaining() == 0, "invoke-present-invalid-and-zero-not-absence.payload.length");
            check(value.mediaType().equals(""), "invoke-present-invalid-and-zero-not-absence.media_type");
            check(value.deadlineUnixMillis().isPresent(), "invoke-present-invalid-and-zero-not-absence.deadline_unix_millis.presence");
            check(value.deadlineUnixMillis().get() == Long.parseUnsignedLong("0"), "invoke-present-invalid-and-zero-not-absence.deadline_unix_millis");
            check(value.priority() == Integer.parseUnsignedInt("0"), "invoke-present-invalid-and-zero-not-absence.priority");
            check(value.idempotencyKey().isPresent(), "invoke-present-invalid-and-zero-not-absence.idempotency_key.presence");
            check(value.idempotencyKey().get().equals(""), "invoke-present-invalid-and-zero-not-absence.idempotency_key");
            check(value.budget().isPresent(), "invoke-present-invalid-and-zero-not-absence.budget.presence");
            check(value.budget().get().cpuFuel() == Long.parseUnsignedLong("0"), "invoke-present-invalid-and-zero-not-absence.budget.cpu_fuel");
            check(value.budget().get().memoryBytes() == Long.parseUnsignedLong("0"), "invoke-present-invalid-and-zero-not-absence.budget.memory_bytes");
            check(value.budget().get().childCalls() == Integer.parseUnsignedInt("0"), "invoke-present-invalid-and-zero-not-absence.budget.child_calls");
            check(value.budget().get().outboundRequests() == Integer.parseUnsignedInt("0"), "invoke-present-invalid-and-zero-not-absence.budget.outbound_requests");
            check(value.budget().get().stateReadBytes() == Long.parseUnsignedLong("0"), "invoke-present-invalid-and-zero-not-absence.budget.state_read_bytes");
            check(value.budget().get().stateWriteBytes() == Long.parseUnsignedLong("0"), "invoke-present-invalid-and-zero-not-absence.budget.state_write_bytes");
            check(value.budget().get().blobReadBytes() == Long.parseUnsignedLong("0"), "invoke-present-invalid-and-zero-not-absence.budget.blob_read_bytes");
            check(value.budget().get().blobWriteBytes() == Long.parseUnsignedLong("0"), "invoke-present-invalid-and-zero-not-absence.budget.blob_write_bytes");
            check(value.budget().get().logBytes() == Long.parseUnsignedLong("0"), "invoke-present-invalid-and-zero-not-absence.budget.log_bytes");
            check(value.budget().get().effectCount() == Integer.parseUnsignedInt("0"), "invoke-present-invalid-and-zero-not-absence.budget.effect_count");
            check(value.budget().get().wallTimeLimitMillis().isPresent(), "invoke-present-invalid-and-zero-not-absence.budget.wall_time_limit_millis.presence");
            check(value.budget().get().wallTimeLimitMillis().get() == Long.parseUnsignedLong("0"), "invoke-present-invalid-and-zero-not-absence.budget.wall_time_limit_millis");
            check(value.metadata().size() == 0, "invoke-present-invalid-and-zero-not-absence.metadata.count");
        }
        {
            Management.InvokeRequest value = new Management.InvokeRequest(Optional.of("activation-a"), Optional.of("parent-a"), Optional.of("root-a"), Optional.empty(), ByteBuffer.wrap(new byte[]{}), "", Optional.of(Long.parseUnsignedLong("18446744073709551615")), Integer.parseUnsignedInt("4294967295"), Optional.of("not-an-authority-or-retry-key"), Optional.empty(), Map.ofEntries());
            check(value.activationId().isPresent(), "invoke-known-identity-full-width-deadline-and-priority.activation_id.presence");
            check(value.activationId().get().equals("activation-a"), "invoke-known-identity-full-width-deadline-and-priority.activation_id");
            check(value.parentActivationId().isPresent(), "invoke-known-identity-full-width-deadline-and-priority.parent_activation_id.presence");
            check(value.parentActivationId().get().equals("parent-a"), "invoke-known-identity-full-width-deadline-and-priority.parent_activation_id");
            check(value.rootActivationId().isPresent(), "invoke-known-identity-full-width-deadline-and-priority.root_activation_id.presence");
            check(value.rootActivationId().get().equals("root-a"), "invoke-known-identity-full-width-deadline-and-priority.root_activation_id");
            check(!(value.target().isPresent()), "invoke-known-identity-full-width-deadline-and-priority.target.presence");
            check(value.payload().remaining() == 0, "invoke-known-identity-full-width-deadline-and-priority.payload.length");
            check(value.mediaType().equals(""), "invoke-known-identity-full-width-deadline-and-priority.media_type");
            check(value.deadlineUnixMillis().isPresent(), "invoke-known-identity-full-width-deadline-and-priority.deadline_unix_millis.presence");
            check(value.deadlineUnixMillis().get() == Long.parseUnsignedLong("18446744073709551615"), "invoke-known-identity-full-width-deadline-and-priority.deadline_unix_millis");
            check(value.priority() == Integer.parseUnsignedInt("4294967295"), "invoke-known-identity-full-width-deadline-and-priority.priority");
            check(value.idempotencyKey().isPresent(), "invoke-known-identity-full-width-deadline-and-priority.idempotency_key.presence");
            check(value.idempotencyKey().get().equals("not-an-authority-or-retry-key"), "invoke-known-identity-full-width-deadline-and-priority.idempotency_key");
            check(!(value.budget().isPresent()), "invoke-known-identity-full-width-deadline-and-priority.budget.presence");
            check(value.metadata().size() == 0, "invoke-known-identity-full-width-deadline-and-priority.metadata.count");
        }
        {
            Management.ResourceBudget value = new Management.ResourceBudget(Long.parseUnsignedLong("18446744073709551615"), Long.parseUnsignedLong("18446744073709551615"), Integer.parseUnsignedInt("4294967295"), Integer.parseUnsignedInt("4294967295"), Long.parseUnsignedLong("18446744073709551615"), Long.parseUnsignedLong("18446744073709551615"), Long.parseUnsignedLong("18446744073709551615"), Long.parseUnsignedLong("18446744073709551615"), Long.parseUnsignedLong("18446744073709551615"), Integer.parseUnsignedInt("4294967295"), Optional.of(Long.parseUnsignedLong("18446744073709551615")));
            check(value.cpuFuel() == Long.parseUnsignedLong("18446744073709551615"), "full-resource-budget.cpu_fuel");
            check(value.memoryBytes() == Long.parseUnsignedLong("18446744073709551615"), "full-resource-budget.memory_bytes");
            check(value.childCalls() == Integer.parseUnsignedInt("4294967295"), "full-resource-budget.child_calls");
            check(value.outboundRequests() == Integer.parseUnsignedInt("4294967295"), "full-resource-budget.outbound_requests");
            check(value.stateReadBytes() == Long.parseUnsignedLong("18446744073709551615"), "full-resource-budget.state_read_bytes");
            check(value.stateWriteBytes() == Long.parseUnsignedLong("18446744073709551615"), "full-resource-budget.state_write_bytes");
            check(value.blobReadBytes() == Long.parseUnsignedLong("18446744073709551615"), "full-resource-budget.blob_read_bytes");
            check(value.blobWriteBytes() == Long.parseUnsignedLong("18446744073709551615"), "full-resource-budget.blob_write_bytes");
            check(value.logBytes() == Long.parseUnsignedLong("18446744073709551615"), "full-resource-budget.log_bytes");
            check(value.effectCount() == Integer.parseUnsignedInt("4294967295"), "full-resource-budget.effect_count");
            check(value.wallTimeLimitMillis().isPresent(), "full-resource-budget.wall_time_limit_millis.presence");
            check(value.wallTimeLimitMillis().get() == Long.parseUnsignedLong("18446744073709551615"), "full-resource-budget.wall_time_limit_millis");
        }
        {
            Management.InvokeResponse value = new Management.InvokeResponse("activation-a", "revision-a", "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", Long.parseUnsignedLong("18446744073709551615"), Optional.of(new Management.Success(ByteBuffer.wrap(new byte[]{(byte)0, (byte)1, (byte)2, (byte)255}), "application/octet-stream", Optional.of(""), List.of("effect-a", "effect-b"), Map.ofEntries(Map.entry("result", "redacted")))), Optional.empty(), Optional.empty(), Optional.of(new Management.BudgetConsumption(Long.parseUnsignedLong("18446744073709551615"), Long.parseUnsignedLong("0"), Long.parseUnsignedLong("9007199254740993"), Integer.parseUnsignedInt("0"), Integer.parseUnsignedInt("0"), Long.parseUnsignedLong("0"), Long.parseUnsignedLong("0"), Long.parseUnsignedLong("0"), Long.parseUnsignedLong("0"), Long.parseUnsignedLong("0"), Integer.parseUnsignedInt("0"))), Optional.of("publication:sha256:1111111111111111111111111111111111111111111111111111111111111111"));
            check(value.activationId().equals("activation-a"), "invoke-success-retains-publication-and-component.activation_id");
            check(value.revisionId().equals("revision-a"), "invoke-success-retains-publication-and-component.revision_id");
            check(value.releaseDigest().equals("sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"), "invoke-success-retains-publication-and-component.release_digest");
            check(value.routeGeneration() == Long.parseUnsignedLong("18446744073709551615"), "invoke-success-retains-publication-and-component.route_generation");
            check(value.success().isPresent(), "invoke-success-retains-publication-and-component.success.presence");
            check(value.success().get().payload().remaining() == 4, "invoke-success-retains-publication-and-component.success.payload.length");
            check((value.success().get().payload().get(0) & 255) == 0, "invoke-success-retains-publication-and-component.success.payload.0");
            check((value.success().get().payload().get(1) & 255) == 1, "invoke-success-retains-publication-and-component.success.payload.1");
            check((value.success().get().payload().get(2) & 255) == 2, "invoke-success-retains-publication-and-component.success.payload.2");
            check((value.success().get().payload().get(3) & 255) == 255, "invoke-success-retains-publication-and-component.success.payload.3");
            check(value.success().get().mediaType().equals("application/octet-stream"), "invoke-success-retains-publication-and-component.success.media_type");
            check(value.success().get().committedStateVersion().isPresent(), "invoke-success-retains-publication-and-component.success.committed_state_version.presence");
            check(value.success().get().committedStateVersion().get().equals(""), "invoke-success-retains-publication-and-component.success.committed_state_version");
            check(value.success().get().effectIds().size() == 2, "invoke-success-retains-publication-and-component.success.effect_ids.count");
            check(value.success().get().effectIds().get(0).equals("effect-a"), "invoke-success-retains-publication-and-component.success.effect_ids.0");
            check(value.success().get().effectIds().get(1).equals("effect-b"), "invoke-success-retains-publication-and-component.success.effect_ids.1");
            check(value.success().get().metadata().size() == 1, "invoke-success-retains-publication-and-component.success.metadata.count");
            check(value.success().get().metadata().get("result").equals("redacted"), "invoke-success-retains-publication-and-component.success.metadata.0");
            check(!(value.declaredError().isPresent()), "invoke-success-retains-publication-and-component.declared_error.presence");
            check(!(value.platformFailure().isPresent()), "invoke-success-retains-publication-and-component.platform_failure.presence");
            check(value.consumption().isPresent(), "invoke-success-retains-publication-and-component.consumption.presence");
            check(value.consumption().get().cpuFuel() == Long.parseUnsignedLong("18446744073709551615"), "invoke-success-retains-publication-and-component.consumption.cpu_fuel");
            check(value.consumption().get().peakMemoryBytes() == Long.parseUnsignedLong("0"), "invoke-success-retains-publication-and-component.consumption.peak_memory_bytes");
            check(value.consumption().get().wallTimeMicros() == Long.parseUnsignedLong("9007199254740993"), "invoke-success-retains-publication-and-component.consumption.wall_time_micros");
            check(value.consumption().get().childCalls() == Integer.parseUnsignedInt("0"), "invoke-success-retains-publication-and-component.consumption.child_calls");
            check(value.consumption().get().outboundRequests() == Integer.parseUnsignedInt("0"), "invoke-success-retains-publication-and-component.consumption.outbound_requests");
            check(value.consumption().get().stateReadBytes() == Long.parseUnsignedLong("0"), "invoke-success-retains-publication-and-component.consumption.state_read_bytes");
            check(value.consumption().get().stateWriteBytes() == Long.parseUnsignedLong("0"), "invoke-success-retains-publication-and-component.consumption.state_write_bytes");
            check(value.consumption().get().blobReadBytes() == Long.parseUnsignedLong("0"), "invoke-success-retains-publication-and-component.consumption.blob_read_bytes");
            check(value.consumption().get().blobWriteBytes() == Long.parseUnsignedLong("0"), "invoke-success-retains-publication-and-component.consumption.blob_write_bytes");
            check(value.consumption().get().logBytes() == Long.parseUnsignedLong("0"), "invoke-success-retains-publication-and-component.consumption.log_bytes");
            check(value.consumption().get().effectCount() == Integer.parseUnsignedInt("0"), "invoke-success-retains-publication-and-component.consumption.effect_count");
            check(value.publicationId().isPresent(), "invoke-success-retains-publication-and-component.publication_id.presence");
            check(value.publicationId().get().equals("publication:sha256:1111111111111111111111111111111111111111111111111111111111111111"), "invoke-success-retains-publication-and-component.publication_id");
        }
        {
            Management.InvokeResponse value = new Management.InvokeResponse("activation-a", "revision-a", "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", Long.parseUnsignedLong("9223372036854775808"), Optional.empty(), Optional.of(new Management.DeclaredError("uncertain", "provider outcome unknown", ByteBuffer.wrap(new byte[]{(byte)0, (byte)1, (byte)2, (byte)255}), "application/octet-stream", Map.ofEntries(Map.entry("contract", "latent:http/streaming@0.3.0")))), Optional.empty(), Optional.of(new Management.BudgetConsumption(Long.parseUnsignedLong("0"), Long.parseUnsignedLong("0"), Long.parseUnsignedLong("0"), Integer.parseUnsignedInt("0"), Integer.parseUnsignedInt("0"), Long.parseUnsignedLong("0"), Long.parseUnsignedLong("0"), Long.parseUnsignedLong("0"), Long.parseUnsignedLong("18446744073709551615"), Long.parseUnsignedLong("0"), Integer.parseUnsignedInt("0"))), Optional.of("publication:sha256:1111111111111111111111111111111111111111111111111111111111111111"));
            check(value.activationId().equals("activation-a"), "typed-declared-provider-uncertainty-retains-receipt.activation_id");
            check(value.revisionId().equals("revision-a"), "typed-declared-provider-uncertainty-retains-receipt.revision_id");
            check(value.releaseDigest().equals("sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"), "typed-declared-provider-uncertainty-retains-receipt.release_digest");
            check(value.routeGeneration() == Long.parseUnsignedLong("9223372036854775808"), "typed-declared-provider-uncertainty-retains-receipt.route_generation");
            check(!(value.success().isPresent()), "typed-declared-provider-uncertainty-retains-receipt.success.presence");
            check(value.declaredError().isPresent(), "typed-declared-provider-uncertainty-retains-receipt.declared_error.presence");
            check(value.declaredError().get().code().equals("uncertain"), "typed-declared-provider-uncertainty-retains-receipt.declared_error.code");
            check(value.declaredError().get().message().equals("provider outcome unknown"), "typed-declared-provider-uncertainty-retains-receipt.declared_error.message");
            check(value.declaredError().get().payload().remaining() == 4, "typed-declared-provider-uncertainty-retains-receipt.declared_error.payload.length");
            check((value.declaredError().get().payload().get(0) & 255) == 0, "typed-declared-provider-uncertainty-retains-receipt.declared_error.payload.0");
            check((value.declaredError().get().payload().get(1) & 255) == 1, "typed-declared-provider-uncertainty-retains-receipt.declared_error.payload.1");
            check((value.declaredError().get().payload().get(2) & 255) == 2, "typed-declared-provider-uncertainty-retains-receipt.declared_error.payload.2");
            check((value.declaredError().get().payload().get(3) & 255) == 255, "typed-declared-provider-uncertainty-retains-receipt.declared_error.payload.3");
            check(value.declaredError().get().mediaType().equals("application/octet-stream"), "typed-declared-provider-uncertainty-retains-receipt.declared_error.media_type");
            check(value.declaredError().get().metadata().size() == 1, "typed-declared-provider-uncertainty-retains-receipt.declared_error.metadata.count");
            check(value.declaredError().get().metadata().get("contract").equals("latent:http/streaming@0.3.0"), "typed-declared-provider-uncertainty-retains-receipt.declared_error.metadata.0");
            check(!(value.platformFailure().isPresent()), "typed-declared-provider-uncertainty-retains-receipt.platform_failure.presence");
            check(value.consumption().isPresent(), "typed-declared-provider-uncertainty-retains-receipt.consumption.presence");
            check(value.consumption().get().cpuFuel() == Long.parseUnsignedLong("0"), "typed-declared-provider-uncertainty-retains-receipt.consumption.cpu_fuel");
            check(value.consumption().get().peakMemoryBytes() == Long.parseUnsignedLong("0"), "typed-declared-provider-uncertainty-retains-receipt.consumption.peak_memory_bytes");
            check(value.consumption().get().wallTimeMicros() == Long.parseUnsignedLong("0"), "typed-declared-provider-uncertainty-retains-receipt.consumption.wall_time_micros");
            check(value.consumption().get().childCalls() == Integer.parseUnsignedInt("0"), "typed-declared-provider-uncertainty-retains-receipt.consumption.child_calls");
            check(value.consumption().get().outboundRequests() == Integer.parseUnsignedInt("0"), "typed-declared-provider-uncertainty-retains-receipt.consumption.outbound_requests");
            check(value.consumption().get().stateReadBytes() == Long.parseUnsignedLong("0"), "typed-declared-provider-uncertainty-retains-receipt.consumption.state_read_bytes");
            check(value.consumption().get().stateWriteBytes() == Long.parseUnsignedLong("0"), "typed-declared-provider-uncertainty-retains-receipt.consumption.state_write_bytes");
            check(value.consumption().get().blobReadBytes() == Long.parseUnsignedLong("0"), "typed-declared-provider-uncertainty-retains-receipt.consumption.blob_read_bytes");
            check(value.consumption().get().blobWriteBytes() == Long.parseUnsignedLong("18446744073709551615"), "typed-declared-provider-uncertainty-retains-receipt.consumption.blob_write_bytes");
            check(value.consumption().get().logBytes() == Long.parseUnsignedLong("0"), "typed-declared-provider-uncertainty-retains-receipt.consumption.log_bytes");
            check(value.consumption().get().effectCount() == Integer.parseUnsignedInt("0"), "typed-declared-provider-uncertainty-retains-receipt.consumption.effect_count");
            check(value.publicationId().isPresent(), "typed-declared-provider-uncertainty-retains-receipt.publication_id.presence");
            check(value.publicationId().get().equals("publication:sha256:1111111111111111111111111111111111111111111111111111111111111111"), "typed-declared-provider-uncertainty-retains-receipt.publication_id");
        }
        {
            Management.InvokeResponse value = new Management.InvokeResponse("activation-a", "", "", Long.parseUnsignedLong("0"), Optional.empty(), Optional.empty(), Optional.of(new Management.PlatformError("permission-denied", "capability-provider-failed", false, List.of(new Management.ErrorDetail("capability-observation", Map.ofEntries(Map.entry("capability", "latent:http/streaming@0.3.0"), Map.entry("state", "policy-revoked"))), new Management.ErrorDetail("future-detail", Map.ofEntries(Map.entry("bounded", "preserved")))))), Optional.of(new Management.BudgetConsumption(Long.parseUnsignedLong("0"), Long.parseUnsignedLong("0"), Long.parseUnsignedLong("0"), Integer.parseUnsignedInt("0"), Integer.parseUnsignedInt("0"), Long.parseUnsignedLong("0"), Long.parseUnsignedLong("0"), Long.parseUnsignedLong("0"), Long.parseUnsignedLong("0"), Long.parseUnsignedLong("18446744073709551615"), Integer.parseUnsignedInt("0"))), Optional.empty());
            check(value.activationId().equals("activation-a"), "typed-platform-capability-failure-retains-detail-items.activation_id");
            check(value.revisionId().equals(""), "typed-platform-capability-failure-retains-detail-items.revision_id");
            check(value.releaseDigest().equals(""), "typed-platform-capability-failure-retains-detail-items.release_digest");
            check(value.routeGeneration() == Long.parseUnsignedLong("0"), "typed-platform-capability-failure-retains-detail-items.route_generation");
            check(!(value.success().isPresent()), "typed-platform-capability-failure-retains-detail-items.success.presence");
            check(!(value.declaredError().isPresent()), "typed-platform-capability-failure-retains-detail-items.declared_error.presence");
            check(value.platformFailure().isPresent(), "typed-platform-capability-failure-retains-detail-items.platform_failure.presence");
            check(value.platformFailure().get().code().equals("permission-denied"), "typed-platform-capability-failure-retains-detail-items.platform_failure.code");
            check(value.platformFailure().get().message().equals("capability-provider-failed"), "typed-platform-capability-failure-retains-detail-items.platform_failure.message");
            check(value.platformFailure().get().retryable() == false, "typed-platform-capability-failure-retains-detail-items.platform_failure.retryable");
            check(value.platformFailure().get().detailItems().size() == 2, "typed-platform-capability-failure-retains-detail-items.platform_failure.detail_items.count");
            check(value.platformFailure().get().detailItems().get(0).kind().equals("capability-observation"), "typed-platform-capability-failure-retains-detail-items.platform_failure.detail_items.0.kind");
            check(value.platformFailure().get().detailItems().get(0).fields().size() == 2, "typed-platform-capability-failure-retains-detail-items.platform_failure.detail_items.0.fields.count");
            check(value.platformFailure().get().detailItems().get(0).fields().get("capability").equals("latent:http/streaming@0.3.0"), "typed-platform-capability-failure-retains-detail-items.platform_failure.detail_items.0.fields.0");
            check(value.platformFailure().get().detailItems().get(0).fields().get("state").equals("policy-revoked"), "typed-platform-capability-failure-retains-detail-items.platform_failure.detail_items.0.fields.1");
            check(value.platformFailure().get().detailItems().get(1).kind().equals("future-detail"), "typed-platform-capability-failure-retains-detail-items.platform_failure.detail_items.1.kind");
            check(value.platformFailure().get().detailItems().get(1).fields().size() == 1, "typed-platform-capability-failure-retains-detail-items.platform_failure.detail_items.1.fields.count");
            check(value.platformFailure().get().detailItems().get(1).fields().get("bounded").equals("preserved"), "typed-platform-capability-failure-retains-detail-items.platform_failure.detail_items.1.fields.0");
            check(value.consumption().isPresent(), "typed-platform-capability-failure-retains-detail-items.consumption.presence");
            check(value.consumption().get().cpuFuel() == Long.parseUnsignedLong("0"), "typed-platform-capability-failure-retains-detail-items.consumption.cpu_fuel");
            check(value.consumption().get().peakMemoryBytes() == Long.parseUnsignedLong("0"), "typed-platform-capability-failure-retains-detail-items.consumption.peak_memory_bytes");
            check(value.consumption().get().wallTimeMicros() == Long.parseUnsignedLong("0"), "typed-platform-capability-failure-retains-detail-items.consumption.wall_time_micros");
            check(value.consumption().get().childCalls() == Integer.parseUnsignedInt("0"), "typed-platform-capability-failure-retains-detail-items.consumption.child_calls");
            check(value.consumption().get().outboundRequests() == Integer.parseUnsignedInt("0"), "typed-platform-capability-failure-retains-detail-items.consumption.outbound_requests");
            check(value.consumption().get().stateReadBytes() == Long.parseUnsignedLong("0"), "typed-platform-capability-failure-retains-detail-items.consumption.state_read_bytes");
            check(value.consumption().get().stateWriteBytes() == Long.parseUnsignedLong("0"), "typed-platform-capability-failure-retains-detail-items.consumption.state_write_bytes");
            check(value.consumption().get().blobReadBytes() == Long.parseUnsignedLong("0"), "typed-platform-capability-failure-retains-detail-items.consumption.blob_read_bytes");
            check(value.consumption().get().blobWriteBytes() == Long.parseUnsignedLong("0"), "typed-platform-capability-failure-retains-detail-items.consumption.blob_write_bytes");
            check(value.consumption().get().logBytes() == Long.parseUnsignedLong("18446744073709551615"), "typed-platform-capability-failure-retains-detail-items.consumption.log_bytes");
            check(value.consumption().get().effectCount() == Integer.parseUnsignedInt("0"), "typed-platform-capability-failure-retains-detail-items.consumption.effect_count");
            check(!(value.publicationId().isPresent()), "typed-platform-capability-failure-retains-detail-items.publication_id.presence");
        }
        {
            Management.InvokeResponse value = new Management.InvokeResponse("activation-a", "", "", Long.parseUnsignedLong("0"), Optional.of(new Management.Success(ByteBuffer.wrap(new byte[]{}), "", Optional.empty(), List.of(), Map.ofEntries())), Optional.empty(), Optional.empty(), Optional.empty(), Optional.of(""));
            check(value.activationId().equals("activation-a"), "present-invalid-publication-not-legacy.activation_id");
            check(value.revisionId().equals(""), "present-invalid-publication-not-legacy.revision_id");
            check(value.releaseDigest().equals(""), "present-invalid-publication-not-legacy.release_digest");
            check(value.routeGeneration() == Long.parseUnsignedLong("0"), "present-invalid-publication-not-legacy.route_generation");
            check(value.success().isPresent(), "present-invalid-publication-not-legacy.success.presence");
            check(value.success().get().payload().remaining() == 0, "present-invalid-publication-not-legacy.success.payload.length");
            check(value.success().get().mediaType().equals(""), "present-invalid-publication-not-legacy.success.media_type");
            check(!(value.success().get().committedStateVersion().isPresent()), "present-invalid-publication-not-legacy.success.committed_state_version.presence");
            check(value.success().get().effectIds().size() == 0, "present-invalid-publication-not-legacy.success.effect_ids.count");
            check(value.success().get().metadata().size() == 0, "present-invalid-publication-not-legacy.success.metadata.count");
            check(!(value.declaredError().isPresent()), "present-invalid-publication-not-legacy.declared_error.presence");
            check(!(value.platformFailure().isPresent()), "present-invalid-publication-not-legacy.platform_failure.presence");
            check(!(value.consumption().isPresent()), "present-invalid-publication-not-legacy.consumption.presence");
            check(value.publicationId().isPresent(), "present-invalid-publication-not-legacy.publication_id.presence");
            check(value.publicationId().get().equals(""), "present-invalid-publication-not-legacy.publication_id");
        }
        {
            Management.InvokeResponse value = new Management.InvokeResponse("activation-a", "", "", Long.parseUnsignedLong("0"), Optional.of(new Management.Success(ByteBuffer.wrap(new byte[]{}), "", Optional.empty(), List.of(), Map.ofEntries())), Optional.empty(), Optional.of(new Management.PlatformError("internal", "", false, List.of())), Optional.empty(), Optional.empty());
            check(value.activationId().equals("activation-a"), "contradictory-outcome-retained-for-rejection.activation_id");
            check(value.revisionId().equals(""), "contradictory-outcome-retained-for-rejection.revision_id");
            check(value.releaseDigest().equals(""), "contradictory-outcome-retained-for-rejection.release_digest");
            check(value.routeGeneration() == Long.parseUnsignedLong("0"), "contradictory-outcome-retained-for-rejection.route_generation");
            check(value.success().isPresent(), "contradictory-outcome-retained-for-rejection.success.presence");
            check(value.success().get().payload().remaining() == 0, "contradictory-outcome-retained-for-rejection.success.payload.length");
            check(value.success().get().mediaType().equals(""), "contradictory-outcome-retained-for-rejection.success.media_type");
            check(!(value.success().get().committedStateVersion().isPresent()), "contradictory-outcome-retained-for-rejection.success.committed_state_version.presence");
            check(value.success().get().effectIds().size() == 0, "contradictory-outcome-retained-for-rejection.success.effect_ids.count");
            check(value.success().get().metadata().size() == 0, "contradictory-outcome-retained-for-rejection.success.metadata.count");
            check(!(value.declaredError().isPresent()), "contradictory-outcome-retained-for-rejection.declared_error.presence");
            check(value.platformFailure().isPresent(), "contradictory-outcome-retained-for-rejection.platform_failure.presence");
            check(value.platformFailure().get().code().equals("internal"), "contradictory-outcome-retained-for-rejection.platform_failure.code");
            check(value.platformFailure().get().message().equals(""), "contradictory-outcome-retained-for-rejection.platform_failure.message");
            check(value.platformFailure().get().retryable() == false, "contradictory-outcome-retained-for-rejection.platform_failure.retryable");
            check(value.platformFailure().get().detailItems().size() == 0, "contradictory-outcome-retained-for-rejection.platform_failure.detail_items.count");
            check(!(value.consumption().isPresent()), "contradictory-outcome-retained-for-rejection.consumption.presence");
            check(!(value.publicationId().isPresent()), "contradictory-outcome-retained-for-rejection.publication_id.presence");
        }
        {
            Management.CancelRequest value = new Management.CancelRequest("activation-a", "caller-requested");
            check(value.activationId().equals("activation-a"), "cancel-request-known-id.activation_id");
            check(value.reason().equals("caller-requested"), "cancel-request-known-id.reason");
        }
        {
            Management.CancelResponse value = new Management.CancelResponse(new Management.CancelDisposition(1), Optional.empty());
            check(value.disposition().value() == 1, "cancel-accepted-not-cleanup.disposition");
            check(!(value.terminalState().isPresent()), "cancel-accepted-not-cleanup.terminal_state.presence");
        }
        {
            Management.CancelResponse value = new Management.CancelResponse(new Management.CancelDisposition(2), Optional.of("completed"));
            check(value.disposition().value() == 2, "cancel-already-terminal.disposition");
            check(value.terminalState().isPresent(), "cancel-already-terminal.terminal_state.presence");
            check(value.terminalState().get().equals("completed"), "cancel-already-terminal.terminal_state");
        }
        {
            Management.CancelResponse value = new Management.CancelResponse(new Management.CancelDisposition(3), Optional.empty());
            check(value.disposition().value() == 3, "cancel-not-found-not-nonexecution.disposition");
            check(!(value.terminalState().isPresent()), "cancel-not-found-not-nonexecution.terminal_state.presence");
        }
        {
            Management.CancelResponse value = new Management.CancelResponse(new Management.CancelDisposition(0), Optional.of(""));
            check(value.disposition().value() == 0, "cancel-unspecified-not-accepted.disposition");
            check(value.terminalState().isPresent(), "cancel-unspecified-not-accepted.terminal_state.presence");
            check(value.terminalState().get().equals(""), "cancel-unspecified-not-accepted.terminal_state");
        }
        {
            Management.CancelResponse value = new Management.CancelResponse(new Management.CancelDisposition(91), Optional.of("future-terminal-state"));
            check(value.disposition().value() == 91, "cancel-unknown-enum.disposition");
            check(value.terminalState().isPresent(), "cancel-unknown-enum.terminal_state.presence");
            check(value.terminalState().get().equals("future-terminal-state"), "cancel-unknown-enum.terminal_state");
        }
        {
            Management.CancelResponse value = new Management.CancelResponse(new Management.CancelDisposition(-2147483648), Optional.empty());
            check(value.disposition().value() == -2147483648, "cancel-negative-enum.disposition");
            check(!(value.terminalState().isPresent()), "cancel-negative-enum.terminal_state.presence");
        }
        {
            Management.GetActivationRequest value = new Management.GetActivationRequest("activation-a");
            check(value.activationId().equals("activation-a"), "get-activation-recovery.activation_id");
        }
        {
            Management.ActivationStatus value = new Management.ActivationStatus("activation-a", "running", Optional.empty(), Long.parseUnsignedLong("18446744073709551615"), Map.ofEntries(), Optional.empty(), Optional.empty(), Optional.empty(), Optional.empty(), Optional.empty());
            check(value.activationId().equals("activation-a"), "activation-running-absent-terminal.activation_id");
            check(value.phase().equals("running"), "activation-running-absent-terminal.phase");
            check(!(value.terminalState().isPresent()), "activation-running-absent-terminal.terminal_state.presence");
            check(value.lastUpdatedUnixMillis() == Long.parseUnsignedLong("18446744073709551615"), "activation-running-absent-terminal.last_updated_unix_millis");
            check(value.metadata().size() == 0, "activation-running-absent-terminal.metadata.count");
            check(!(value.succeeded().isPresent()), "activation-running-absent-terminal.succeeded.presence");
            check(!(value.declaredError().isPresent()), "activation-running-absent-terminal.declared_error.presence");
            check(!(value.platformFailure().isPresent()), "activation-running-absent-terminal.platform_failure.presence");
            check(!(value.finalConsumption().isPresent()), "activation-running-absent-terminal.final_consumption.presence");
            check(!(value.terminalAtUnixMillis().isPresent()), "activation-running-absent-terminal.terminal_at_unix_millis.presence");
        }
        {
            Management.ActivationStatus value = new Management.ActivationStatus("activation-a", "terminal", Optional.of("failed"), Long.parseUnsignedLong("0"), Map.ofEntries(), Optional.empty(), Optional.empty(), Optional.of(new Management.PlatformError("resource-exhausted", "capability-capacity", false, List.of(new Management.ErrorDetail("budget", Map.ofEntries(Map.entry("resource", "buffer-bytes")))))), Optional.of(new Management.BudgetConsumption(Long.parseUnsignedLong("0"), Long.parseUnsignedLong("18446744073709551615"), Long.parseUnsignedLong("0"), Integer.parseUnsignedInt("0"), Integer.parseUnsignedInt("0"), Long.parseUnsignedLong("0"), Long.parseUnsignedLong("0"), Long.parseUnsignedLong("0"), Long.parseUnsignedLong("0"), Long.parseUnsignedLong("0"), Integer.parseUnsignedInt("0"))), Optional.of(Long.parseUnsignedLong("0")));
            check(value.activationId().equals("activation-a"), "activation-terminal-typed-failure.activation_id");
            check(value.phase().equals("terminal"), "activation-terminal-typed-failure.phase");
            check(value.terminalState().isPresent(), "activation-terminal-typed-failure.terminal_state.presence");
            check(value.terminalState().get().equals("failed"), "activation-terminal-typed-failure.terminal_state");
            check(value.lastUpdatedUnixMillis() == Long.parseUnsignedLong("0"), "activation-terminal-typed-failure.last_updated_unix_millis");
            check(value.metadata().size() == 0, "activation-terminal-typed-failure.metadata.count");
            check(!(value.succeeded().isPresent()), "activation-terminal-typed-failure.succeeded.presence");
            check(!(value.declaredError().isPresent()), "activation-terminal-typed-failure.declared_error.presence");
            check(value.platformFailure().isPresent(), "activation-terminal-typed-failure.platform_failure.presence");
            check(value.platformFailure().get().code().equals("resource-exhausted"), "activation-terminal-typed-failure.platform_failure.code");
            check(value.platformFailure().get().message().equals("capability-capacity"), "activation-terminal-typed-failure.platform_failure.message");
            check(value.platformFailure().get().retryable() == false, "activation-terminal-typed-failure.platform_failure.retryable");
            check(value.platformFailure().get().detailItems().size() == 1, "activation-terminal-typed-failure.platform_failure.detail_items.count");
            check(value.platformFailure().get().detailItems().get(0).kind().equals("budget"), "activation-terminal-typed-failure.platform_failure.detail_items.0.kind");
            check(value.platformFailure().get().detailItems().get(0).fields().size() == 1, "activation-terminal-typed-failure.platform_failure.detail_items.0.fields.count");
            check(value.platformFailure().get().detailItems().get(0).fields().get("resource").equals("buffer-bytes"), "activation-terminal-typed-failure.platform_failure.detail_items.0.fields.0");
            check(value.finalConsumption().isPresent(), "activation-terminal-typed-failure.final_consumption.presence");
            check(value.finalConsumption().get().cpuFuel() == Long.parseUnsignedLong("0"), "activation-terminal-typed-failure.final_consumption.cpu_fuel");
            check(value.finalConsumption().get().peakMemoryBytes() == Long.parseUnsignedLong("18446744073709551615"), "activation-terminal-typed-failure.final_consumption.peak_memory_bytes");
            check(value.finalConsumption().get().wallTimeMicros() == Long.parseUnsignedLong("0"), "activation-terminal-typed-failure.final_consumption.wall_time_micros");
            check(value.finalConsumption().get().childCalls() == Integer.parseUnsignedInt("0"), "activation-terminal-typed-failure.final_consumption.child_calls");
            check(value.finalConsumption().get().outboundRequests() == Integer.parseUnsignedInt("0"), "activation-terminal-typed-failure.final_consumption.outbound_requests");
            check(value.finalConsumption().get().stateReadBytes() == Long.parseUnsignedLong("0"), "activation-terminal-typed-failure.final_consumption.state_read_bytes");
            check(value.finalConsumption().get().stateWriteBytes() == Long.parseUnsignedLong("0"), "activation-terminal-typed-failure.final_consumption.state_write_bytes");
            check(value.finalConsumption().get().blobReadBytes() == Long.parseUnsignedLong("0"), "activation-terminal-typed-failure.final_consumption.blob_read_bytes");
            check(value.finalConsumption().get().blobWriteBytes() == Long.parseUnsignedLong("0"), "activation-terminal-typed-failure.final_consumption.blob_write_bytes");
            check(value.finalConsumption().get().logBytes() == Long.parseUnsignedLong("0"), "activation-terminal-typed-failure.final_consumption.log_bytes");
            check(value.finalConsumption().get().effectCount() == Integer.parseUnsignedInt("0"), "activation-terminal-typed-failure.final_consumption.effect_count");
            check(value.terminalAtUnixMillis().isPresent(), "activation-terminal-typed-failure.terminal_at_unix_millis.presence");
            check(value.terminalAtUnixMillis().get() == Long.parseUnsignedLong("0"), "activation-terminal-typed-failure.terminal_at_unix_millis");
        }
        {
            Management.ActivationStatus value = new Management.ActivationStatus("activation-a", "terminal", Optional.of("completed"), Long.parseUnsignedLong("0"), Map.ofEntries(), Optional.of(new Management.ActivationSuccessSummary(Optional.of("state-a"), List.of("effect-a"), Map.ofEntries(Map.entry("retained", "true")))), Optional.empty(), Optional.empty(), Optional.of(new Management.BudgetConsumption(Long.parseUnsignedLong("0"), Long.parseUnsignedLong("0"), Long.parseUnsignedLong("0"), Integer.parseUnsignedInt("0"), Integer.parseUnsignedInt("0"), Long.parseUnsignedLong("0"), Long.parseUnsignedLong("0"), Long.parseUnsignedLong("0"), Long.parseUnsignedLong("0"), Long.parseUnsignedLong("0"), Integer.parseUnsignedInt("4294967295"))), Optional.of(Long.parseUnsignedLong("18446744073709551615")));
            check(value.activationId().equals("activation-a"), "activation-terminal-success-summary.activation_id");
            check(value.phase().equals("terminal"), "activation-terminal-success-summary.phase");
            check(value.terminalState().isPresent(), "activation-terminal-success-summary.terminal_state.presence");
            check(value.terminalState().get().equals("completed"), "activation-terminal-success-summary.terminal_state");
            check(value.lastUpdatedUnixMillis() == Long.parseUnsignedLong("0"), "activation-terminal-success-summary.last_updated_unix_millis");
            check(value.metadata().size() == 0, "activation-terminal-success-summary.metadata.count");
            check(value.succeeded().isPresent(), "activation-terminal-success-summary.succeeded.presence");
            check(value.succeeded().get().committedStateVersion().isPresent(), "activation-terminal-success-summary.succeeded.committed_state_version.presence");
            check(value.succeeded().get().committedStateVersion().get().equals("state-a"), "activation-terminal-success-summary.succeeded.committed_state_version");
            check(value.succeeded().get().effectIds().size() == 1, "activation-terminal-success-summary.succeeded.effect_ids.count");
            check(value.succeeded().get().effectIds().get(0).equals("effect-a"), "activation-terminal-success-summary.succeeded.effect_ids.0");
            check(value.succeeded().get().metadata().size() == 1, "activation-terminal-success-summary.succeeded.metadata.count");
            check(value.succeeded().get().metadata().get("retained").equals("true"), "activation-terminal-success-summary.succeeded.metadata.0");
            check(!(value.declaredError().isPresent()), "activation-terminal-success-summary.declared_error.presence");
            check(!(value.platformFailure().isPresent()), "activation-terminal-success-summary.platform_failure.presence");
            check(value.finalConsumption().isPresent(), "activation-terminal-success-summary.final_consumption.presence");
            check(value.finalConsumption().get().cpuFuel() == Long.parseUnsignedLong("0"), "activation-terminal-success-summary.final_consumption.cpu_fuel");
            check(value.finalConsumption().get().peakMemoryBytes() == Long.parseUnsignedLong("0"), "activation-terminal-success-summary.final_consumption.peak_memory_bytes");
            check(value.finalConsumption().get().wallTimeMicros() == Long.parseUnsignedLong("0"), "activation-terminal-success-summary.final_consumption.wall_time_micros");
            check(value.finalConsumption().get().childCalls() == Integer.parseUnsignedInt("0"), "activation-terminal-success-summary.final_consumption.child_calls");
            check(value.finalConsumption().get().outboundRequests() == Integer.parseUnsignedInt("0"), "activation-terminal-success-summary.final_consumption.outbound_requests");
            check(value.finalConsumption().get().stateReadBytes() == Long.parseUnsignedLong("0"), "activation-terminal-success-summary.final_consumption.state_read_bytes");
            check(value.finalConsumption().get().stateWriteBytes() == Long.parseUnsignedLong("0"), "activation-terminal-success-summary.final_consumption.state_write_bytes");
            check(value.finalConsumption().get().blobReadBytes() == Long.parseUnsignedLong("0"), "activation-terminal-success-summary.final_consumption.blob_read_bytes");
            check(value.finalConsumption().get().blobWriteBytes() == Long.parseUnsignedLong("0"), "activation-terminal-success-summary.final_consumption.blob_write_bytes");
            check(value.finalConsumption().get().logBytes() == Long.parseUnsignedLong("0"), "activation-terminal-success-summary.final_consumption.log_bytes");
            check(value.finalConsumption().get().effectCount() == Integer.parseUnsignedInt("4294967295"), "activation-terminal-success-summary.final_consumption.effect_count");
            check(value.terminalAtUnixMillis().isPresent(), "activation-terminal-success-summary.terminal_at_unix_millis.presence");
            check(value.terminalAtUnixMillis().get() == Long.parseUnsignedLong("18446744073709551615"), "activation-terminal-success-summary.terminal_at_unix_millis");
        }
        {
            Management.GetPolicyResponse value = new Management.GetPolicyResponse(Optional.empty());
            check(!(value.policy().isPresent()), "policy-absence.policy.presence");
        }
        {
            Management.GetPolicyRequest value = new Management.GetPolicyRequest("policy-a", new Management.CapabilityPolicyRecordKind(1));
            check(value.id().equals("policy-a"), "policy-record-kind.id");
            check(value.recordKind().value() == 1, "policy-record-kind.record_kind");
        }
        {
            Management.GetPolicyRequest value = new Management.GetPolicyRequest("binding-a", new Management.CapabilityPolicyRecordKind(2));
            check(value.id().equals("binding-a"), "provider-binding-record-kind.id");
            check(value.recordKind().value() == 2, "provider-binding-record-kind.record_kind");
        }
        {
            Management.Policy value = new Management.Policy("future-record", Optional.of(new Management.ObjectMetadata("future-record", Optional.of(""), Optional.of(""), Map.ofEntries(Map.entry("sampled", "true")), Map.ofEntries(Map.entry("descriptive", "not-authority")))), "", Long.parseUnsignedLong("18446744073709551615"), "", new Management.CapabilityPolicyRecordKind(2147483647), "", true);
            check(value.id().equals("future-record"), "unknown-policy-kind.id");
            check(value.metadata().isPresent(), "unknown-policy-kind.metadata.presence");
            check(value.metadata().get().name().equals("future-record"), "unknown-policy-kind.metadata.name");
            check(value.metadata().get().tenant().isPresent(), "unknown-policy-kind.metadata.tenant.presence");
            check(value.metadata().get().tenant().get().equals(""), "unknown-policy-kind.metadata.tenant");
            check(value.metadata().get().namespace().isPresent(), "unknown-policy-kind.metadata.namespace.presence");
            check(value.metadata().get().namespace().get().equals(""), "unknown-policy-kind.metadata.namespace");
            check(value.metadata().get().labels().size() == 1, "unknown-policy-kind.metadata.labels.count");
            check(value.metadata().get().labels().get("sampled").equals("true"), "unknown-policy-kind.metadata.labels.0");
            check(value.metadata().get().annotations().size() == 1, "unknown-policy-kind.metadata.annotations.count");
            check(value.metadata().get().annotations().get("descriptive").equals("not-authority"), "unknown-policy-kind.metadata.annotations.0");
            check(value.document().equals(""), "unknown-policy-kind.document");
            check(value.generation() == Long.parseUnsignedLong("18446744073709551615"), "unknown-policy-kind.generation");
            check(value.language().equals(""), "unknown-policy-kind.language");
            check(value.recordKind().value() == 2147483647, "unknown-policy-kind.record_kind");
            check(value.contentDigest().equals(""), "unknown-policy-kind.content_digest");
            check(value.revoked() == true, "unknown-policy-kind.revoked");
        }
        {
            Management.ApplyPolicyRequest value = new Management.ApplyPolicyRequest(Optional.empty(), Optional.empty(), "operation-a");
            check(!(value.policy().isPresent()), "apply-missing-generation.policy.presence");
            check(!(value.expectedGeneration().isPresent()), "apply-missing-generation.expected_generation.presence");
            check(value.operationId().equals("operation-a"), "apply-missing-generation.operation_id");
        }
        {
            Management.ApplyPolicyRequest value = new Management.ApplyPolicyRequest(Optional.empty(), Optional.of(Long.parseUnsignedLong("0")), "");
            check(!(value.policy().isPresent()), "apply-present-empty-operation.policy.presence");
            check(value.expectedGeneration().isPresent(), "apply-present-empty-operation.expected_generation.presence");
            check(value.expectedGeneration().get() == Long.parseUnsignedLong("0"), "apply-present-empty-operation.expected_generation");
            check(value.operationId().equals(""), "apply-present-empty-operation.operation_id");
        }
        {
            Management.ApplyPolicyRequest value = new Management.ApplyPolicyRequest(Optional.of(new Management.Policy("policy-a", Optional.of(new Management.ObjectMetadata("policy-a", Optional.of("tenant-a"), Optional.empty(), Map.ofEntries(), Map.ofEntries())), "{\"formatVersion\":1,\"tenant\":\"tenant-a\",\"rules\":[{\"id\":\"deny\",\"effect\":\"deny\",\"principals\":[{\"kind\":\"user\",\"subject\":\"fixture-user\"}],\"services\":[\"echo\"],\"publications\":[\"publication:sha256:1111111111111111111111111111111111111111111111111111111111111111\"],\"capability\":\"latent:secrets/reader@0.1.0\",\"operations\":[\"read\"],\"resources\":{\"kind\":\"secrets\",\"references\":[\"fixture-selector\"]},\"ceiling\":{\"operations\":0,\"inputBytes\":0,\"outputBytes\":0,\"wallTimeMillis\":0}}]}", Long.parseUnsignedLong("0"), "lsf-capability-policy-v1", new Management.CapabilityPolicyRecordKind(1), "", false)), Optional.of(Long.parseUnsignedLong("0")), "operation-a");
            check(value.policy().isPresent(), "apply-create-policy-zero-generation.policy.presence");
            check(value.policy().get().id().equals("policy-a"), "apply-create-policy-zero-generation.policy.id");
            check(value.policy().get().metadata().isPresent(), "apply-create-policy-zero-generation.policy.metadata.presence");
            check(value.policy().get().metadata().get().name().equals("policy-a"), "apply-create-policy-zero-generation.policy.metadata.name");
            check(value.policy().get().metadata().get().tenant().isPresent(), "apply-create-policy-zero-generation.policy.metadata.tenant.presence");
            check(value.policy().get().metadata().get().tenant().get().equals("tenant-a"), "apply-create-policy-zero-generation.policy.metadata.tenant");
            check(!(value.policy().get().metadata().get().namespace().isPresent()), "apply-create-policy-zero-generation.policy.metadata.namespace.presence");
            check(value.policy().get().metadata().get().labels().size() == 0, "apply-create-policy-zero-generation.policy.metadata.labels.count");
            check(value.policy().get().metadata().get().annotations().size() == 0, "apply-create-policy-zero-generation.policy.metadata.annotations.count");
            check(value.policy().get().document().equals("{\"formatVersion\":1,\"tenant\":\"tenant-a\",\"rules\":[{\"id\":\"deny\",\"effect\":\"deny\",\"principals\":[{\"kind\":\"user\",\"subject\":\"fixture-user\"}],\"services\":[\"echo\"],\"publications\":[\"publication:sha256:1111111111111111111111111111111111111111111111111111111111111111\"],\"capability\":\"latent:secrets/reader@0.1.0\",\"operations\":[\"read\"],\"resources\":{\"kind\":\"secrets\",\"references\":[\"fixture-selector\"]},\"ceiling\":{\"operations\":0,\"inputBytes\":0,\"outputBytes\":0,\"wallTimeMillis\":0}}]}"), "apply-create-policy-zero-generation.policy.document");
            check(value.policy().get().generation() == Long.parseUnsignedLong("0"), "apply-create-policy-zero-generation.policy.generation");
            check(value.policy().get().language().equals("lsf-capability-policy-v1"), "apply-create-policy-zero-generation.policy.language");
            check(value.policy().get().recordKind().value() == 1, "apply-create-policy-zero-generation.policy.record_kind");
            check(value.policy().get().contentDigest().equals(""), "apply-create-policy-zero-generation.policy.content_digest");
            check(value.policy().get().revoked() == false, "apply-create-policy-zero-generation.policy.revoked");
            check(value.expectedGeneration().isPresent(), "apply-create-policy-zero-generation.expected_generation.presence");
            check(value.expectedGeneration().get() == Long.parseUnsignedLong("0"), "apply-create-policy-zero-generation.expected_generation");
            check(value.operationId().equals("operation-a"), "apply-create-policy-zero-generation.operation_id");
        }
        {
            Management.ApplyPolicyRequest value = new Management.ApplyPolicyRequest(Optional.of(new Management.Policy("binding-a", Optional.of(new Management.ObjectMetadata("binding-a", Optional.of("tenant-a"), Optional.empty(), Map.ofEntries(), Map.ofEntries())), "{\"formatVersion\":1,\"tenant\":\"tenant-a\",\"capability\":\"latent:secrets/reader@0.1.0\",\"providerProfile\":\"local-secrets-v1\",\"configurationDigest\":\"sha256:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb\",\"configurationEpoch\":18446744073709551615,\"restriction\":{\"operations\":[],\"ceiling\":{\"operations\":0,\"inputBytes\":18446744073709551615,\"outputBytes\":0,\"wallTimeMillis\":0}}}", Long.parseUnsignedLong("0"), "lsf-provider-binding-v1", new Management.CapabilityPolicyRecordKind(2), "", false)), Optional.of(Long.parseUnsignedLong("18446744073709551615")), "operation-binding");
            check(value.policy().isPresent(), "apply-binding-max-precondition-and-opaque-limit-document.policy.presence");
            check(value.policy().get().id().equals("binding-a"), "apply-binding-max-precondition-and-opaque-limit-document.policy.id");
            check(value.policy().get().metadata().isPresent(), "apply-binding-max-precondition-and-opaque-limit-document.policy.metadata.presence");
            check(value.policy().get().metadata().get().name().equals("binding-a"), "apply-binding-max-precondition-and-opaque-limit-document.policy.metadata.name");
            check(value.policy().get().metadata().get().tenant().isPresent(), "apply-binding-max-precondition-and-opaque-limit-document.policy.metadata.tenant.presence");
            check(value.policy().get().metadata().get().tenant().get().equals("tenant-a"), "apply-binding-max-precondition-and-opaque-limit-document.policy.metadata.tenant");
            check(!(value.policy().get().metadata().get().namespace().isPresent()), "apply-binding-max-precondition-and-opaque-limit-document.policy.metadata.namespace.presence");
            check(value.policy().get().metadata().get().labels().size() == 0, "apply-binding-max-precondition-and-opaque-limit-document.policy.metadata.labels.count");
            check(value.policy().get().metadata().get().annotations().size() == 0, "apply-binding-max-precondition-and-opaque-limit-document.policy.metadata.annotations.count");
            check(value.policy().get().document().equals("{\"formatVersion\":1,\"tenant\":\"tenant-a\",\"capability\":\"latent:secrets/reader@0.1.0\",\"providerProfile\":\"local-secrets-v1\",\"configurationDigest\":\"sha256:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb\",\"configurationEpoch\":18446744073709551615,\"restriction\":{\"operations\":[],\"ceiling\":{\"operations\":0,\"inputBytes\":18446744073709551615,\"outputBytes\":0,\"wallTimeMillis\":0}}}"), "apply-binding-max-precondition-and-opaque-limit-document.policy.document");
            check(value.policy().get().generation() == Long.parseUnsignedLong("0"), "apply-binding-max-precondition-and-opaque-limit-document.policy.generation");
            check(value.policy().get().language().equals("lsf-provider-binding-v1"), "apply-binding-max-precondition-and-opaque-limit-document.policy.language");
            check(value.policy().get().recordKind().value() == 2, "apply-binding-max-precondition-and-opaque-limit-document.policy.record_kind");
            check(value.policy().get().contentDigest().equals(""), "apply-binding-max-precondition-and-opaque-limit-document.policy.content_digest");
            check(value.policy().get().revoked() == false, "apply-binding-max-precondition-and-opaque-limit-document.policy.revoked");
            check(value.expectedGeneration().isPresent(), "apply-binding-max-precondition-and-opaque-limit-document.expected_generation.presence");
            check(value.expectedGeneration().get() == Long.parseUnsignedLong("18446744073709551615"), "apply-binding-max-precondition-and-opaque-limit-document.expected_generation");
            check(value.operationId().equals("operation-binding"), "apply-binding-max-precondition-and-opaque-limit-document.operation_id");
        }
        {
            Management.ListPoliciesRequest value = new Management.ListPoliciesRequest(new Management.CapabilityPolicyRecordKind(1), Optional.empty());
            check(value.recordKind().value() == 1, "policy-page-absent.record_kind");
            check(!(value.page().isPresent()), "policy-page-absent.page.presence");
        }
        {
            Management.ListPoliciesRequest value = new Management.ListPoliciesRequest(new Management.CapabilityPolicyRecordKind(2), Optional.of(new Management.PageRequest(Integer.parseUnsignedInt("0"), Optional.empty())));
            check(value.recordKind().value() == 2, "policy-page-zero-invalid.record_kind");
            check(value.page().isPresent(), "policy-page-zero-invalid.page.presence");
            check(value.page().get().pageSize() == Integer.parseUnsignedInt("0"), "policy-page-zero-invalid.page.page_size");
            check(!(value.page().get().pageToken().isPresent()), "policy-page-zero-invalid.page.page_token.presence");
        }
        {
            Management.ListPoliciesRequest value = new Management.ListPoliciesRequest(new Management.CapabilityPolicyRecordKind(1), Optional.of(new Management.PageRequest(Integer.parseUnsignedInt("1"), Optional.of(""))));
            check(value.recordKind().value() == 1, "policy-page-empty-token-invalid.record_kind");
            check(value.page().isPresent(), "policy-page-empty-token-invalid.page.presence");
            check(value.page().get().pageSize() == Integer.parseUnsignedInt("1"), "policy-page-empty-token-invalid.page.page_size");
            check(value.page().get().pageToken().isPresent(), "policy-page-empty-token-invalid.page.page_token.presence");
            check(value.page().get().pageToken().get().equals(""), "policy-page-empty-token-invalid.page.page_token");
        }
        {
            Management.ListPoliciesResponse value = new Management.ListPoliciesResponse(List.of(new Management.Policy("policy-a", Optional.empty(), "", Long.parseUnsignedLong("18446744073709551615"), "", new Management.CapabilityPolicyRecordKind(1), "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", true)), Long.parseUnsignedLong("18446744073709551615"), Optional.of(new Management.PageResponse(Optional.of("opaque-policy-cursor"))));
            check(value.policies().size() == 1, "policy-page-first.policies.count");
            check(value.policies().get(0).id().equals("policy-a"), "policy-page-first.policies.0.id");
            check(!(value.policies().get(0).metadata().isPresent()), "policy-page-first.policies.0.metadata.presence");
            check(value.policies().get(0).document().equals(""), "policy-page-first.policies.0.document");
            check(value.policies().get(0).generation() == Long.parseUnsignedLong("18446744073709551615"), "policy-page-first.policies.0.generation");
            check(value.policies().get(0).language().equals(""), "policy-page-first.policies.0.language");
            check(value.policies().get(0).recordKind().value() == 1, "policy-page-first.policies.0.record_kind");
            check(value.policies().get(0).contentDigest().equals("sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"), "policy-page-first.policies.0.content_digest");
            check(value.policies().get(0).revoked() == true, "policy-page-first.policies.0.revoked");
            check(value.catalogGeneration() == Long.parseUnsignedLong("18446744073709551615"), "policy-page-first.catalog_generation");
            check(value.page().isPresent(), "policy-page-first.page.presence");
            check(value.page().get().nextPageToken().isPresent(), "policy-page-first.page.next_page_token.presence");
            check(value.page().get().nextPageToken().get().equals("opaque-policy-cursor"), "policy-page-first.page.next_page_token");
        }
        {
            Management.ListPoliciesResponse value = new Management.ListPoliciesResponse(List.of(), Long.parseUnsignedLong("18446744073709551615"), Optional.of(new Management.PageResponse(Optional.empty())));
            check(value.policies().size() == 0, "policy-page-last.policies.count");
            check(value.catalogGeneration() == Long.parseUnsignedLong("18446744073709551615"), "policy-page-last.catalog_generation");
            check(value.page().isPresent(), "policy-page-last.page.presence");
            check(!(value.page().get().nextPageToken().isPresent()), "policy-page-last.page.next_page_token.presence");
        }
        {
            Management.ListPoliciesRequest value = new Management.ListPoliciesRequest(new Management.CapabilityPolicyRecordKind(1), Optional.of(new Management.PageRequest(Integer.parseUnsignedInt("1"), Optional.of("opaque-policy-cursor"))));
            check(value.recordKind().value() == 1, "policy-next-page-request.record_kind");
            check(value.page().isPresent(), "policy-next-page-request.page.presence");
            check(value.page().get().pageSize() == Integer.parseUnsignedInt("1"), "policy-next-page-request.page.page_size");
            check(value.page().get().pageToken().isPresent(), "policy-next-page-request.page.page_token.presence");
            check(value.page().get().pageToken().get().equals("opaque-policy-cursor"), "policy-next-page-request.page.page_token");
        }
        {
            Management.ApplyPolicyResponse value = new Management.ApplyPolicyResponse(Optional.of(new Management.Policy("policy-a", Optional.empty(), "", Long.parseUnsignedLong("18446744073709551615"), "", new Management.CapabilityPolicyRecordKind(1), "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", false)), Optional.of(new Management.CapabilityPolicyOperation("operation-a", "tenant-a", "policy-a", new Management.CapabilityPolicyRecordKind(1), Long.parseUnsignedLong("18446744073709551615"), "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", false)));
            check(value.policy().isPresent(), "apply-retains-original-receipt.policy.presence");
            check(value.policy().get().id().equals("policy-a"), "apply-retains-original-receipt.policy.id");
            check(!(value.policy().get().metadata().isPresent()), "apply-retains-original-receipt.policy.metadata.presence");
            check(value.policy().get().document().equals(""), "apply-retains-original-receipt.policy.document");
            check(value.policy().get().generation() == Long.parseUnsignedLong("18446744073709551615"), "apply-retains-original-receipt.policy.generation");
            check(value.policy().get().language().equals(""), "apply-retains-original-receipt.policy.language");
            check(value.policy().get().recordKind().value() == 1, "apply-retains-original-receipt.policy.record_kind");
            check(value.policy().get().contentDigest().equals("sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"), "apply-retains-original-receipt.policy.content_digest");
            check(value.policy().get().revoked() == false, "apply-retains-original-receipt.policy.revoked");
            check(value.receipt().isPresent(), "apply-retains-original-receipt.receipt.presence");
            check(value.receipt().get().operationId().equals("operation-a"), "apply-retains-original-receipt.receipt.operation_id");
            check(value.receipt().get().tenant().equals("tenant-a"), "apply-retains-original-receipt.receipt.tenant");
            check(value.receipt().get().id().equals("policy-a"), "apply-retains-original-receipt.receipt.id");
            check(value.receipt().get().recordKind().value() == 1, "apply-retains-original-receipt.receipt.record_kind");
            check(value.receipt().get().generation() == Long.parseUnsignedLong("18446744073709551615"), "apply-retains-original-receipt.receipt.generation");
            check(value.receipt().get().contentDigest().equals("sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"), "apply-retains-original-receipt.receipt.content_digest");
            check(value.receipt().get().revoked() == false, "apply-retains-original-receipt.receipt.revoked");
        }
        {
            Management.GetPolicyOperationRequest value = new Management.GetPolicyOperationRequest("operation-a");
            check(value.operationId().equals("operation-a"), "get-policy-operation-known-id.operation_id");
        }
        {
            Management.GetPolicyOperationResponse value = new Management.GetPolicyOperationResponse(Optional.empty());
            check(!(value.receipt().isPresent()), "operation-recovery-not-retained-is-unknown.receipt.presence");
        }
        {
            Management.GetPolicyOperationResponse value = new Management.GetPolicyOperationResponse(Optional.of(new Management.CapabilityPolicyOperation("operation-a", "tenant-a", "policy-a", new Management.CapabilityPolicyRecordKind(1), Long.parseUnsignedLong("18446744073709551615"), "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", false)));
            check(value.receipt().isPresent(), "operation-recovery-original-receipt.receipt.presence");
            check(value.receipt().get().operationId().equals("operation-a"), "operation-recovery-original-receipt.receipt.operation_id");
            check(value.receipt().get().tenant().equals("tenant-a"), "operation-recovery-original-receipt.receipt.tenant");
            check(value.receipt().get().id().equals("policy-a"), "operation-recovery-original-receipt.receipt.id");
            check(value.receipt().get().recordKind().value() == 1, "operation-recovery-original-receipt.receipt.record_kind");
            check(value.receipt().get().generation() == Long.parseUnsignedLong("18446744073709551615"), "operation-recovery-original-receipt.receipt.generation");
            check(value.receipt().get().contentDigest().equals("sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"), "operation-recovery-original-receipt.receipt.content_digest");
            check(value.receipt().get().revoked() == false, "operation-recovery-original-receipt.receipt.revoked");
        }
        {
            Management.ListCapabilitiesRequest value = new Management.ListCapabilitiesRequest(Optional.empty(), Optional.empty(), Optional.empty(), "deployment-a", false);
            check(!(value.contractPrefix().isPresent()), "capabilities-absent-page-default.contract_prefix.presence");
            check(!(value.provider().isPresent()), "capabilities-absent-page-default.provider.presence");
            check(!(value.page().isPresent()), "capabilities-absent-page-default.page.presence");
            check(value.deploymentId().equals("deployment-a"), "capabilities-absent-page-default.deployment_id");
            check(value.includeNodeUsage() == false, "capabilities-absent-page-default.include_node_usage");
        }
        {
            Management.ListCapabilitiesRequest value = new Management.ListCapabilitiesRequest(Optional.empty(), Optional.empty(), Optional.of(new Management.PageRequest(Integer.parseUnsignedInt("0"), Optional.empty())), "deployment-a", false);
            check(!(value.contractPrefix().isPresent()), "capabilities-zero-page-default.contract_prefix.presence");
            check(!(value.provider().isPresent()), "capabilities-zero-page-default.provider.presence");
            check(value.page().isPresent(), "capabilities-zero-page-default.page.presence");
            check(value.page().get().pageSize() == Integer.parseUnsignedInt("0"), "capabilities-zero-page-default.page.page_size");
            check(!(value.page().get().pageToken().isPresent()), "capabilities-zero-page-default.page.page_token.presence");
            check(value.deploymentId().equals("deployment-a"), "capabilities-zero-page-default.deployment_id");
            check(value.includeNodeUsage() == false, "capabilities-zero-page-default.include_node_usage");
        }
        {
            Management.ListCapabilitiesRequest value = new Management.ListCapabilitiesRequest(Optional.of(""), Optional.of(""), Optional.of(new Management.PageRequest(Integer.parseUnsignedInt("128"), Optional.empty())), "deployment-a", true);
            check(value.contractPrefix().isPresent(), "capabilities-present-empty-filters.contract_prefix.presence");
            check(value.contractPrefix().get().equals(""), "capabilities-present-empty-filters.contract_prefix");
            check(value.provider().isPresent(), "capabilities-present-empty-filters.provider.presence");
            check(value.provider().get().equals(""), "capabilities-present-empty-filters.provider");
            check(value.page().isPresent(), "capabilities-present-empty-filters.page.presence");
            check(value.page().get().pageSize() == Integer.parseUnsignedInt("128"), "capabilities-present-empty-filters.page.page_size");
            check(!(value.page().get().pageToken().isPresent()), "capabilities-present-empty-filters.page.page_token.presence");
            check(value.deploymentId().equals("deployment-a"), "capabilities-present-empty-filters.deployment_id");
            check(value.includeNodeUsage() == true, "capabilities-present-empty-filters.include_node_usage");
        }
        {
            Management.ListCapabilitiesRequest value = new Management.ListCapabilitiesRequest(Optional.empty(), Optional.empty(), Optional.of(new Management.PageRequest(Integer.parseUnsignedInt("1"), Optional.empty())), "", false);
            check(!(value.contractPrefix().isPresent()), "capabilities-explicit-deployment-required.contract_prefix.presence");
            check(!(value.provider().isPresent()), "capabilities-explicit-deployment-required.provider.presence");
            check(value.page().isPresent(), "capabilities-explicit-deployment-required.page.presence");
            check(value.page().get().pageSize() == Integer.parseUnsignedInt("1"), "capabilities-explicit-deployment-required.page.page_size");
            check(!(value.page().get().pageToken().isPresent()), "capabilities-explicit-deployment-required.page.page_token.presence");
            check(value.deploymentId().equals(""), "capabilities-explicit-deployment-required.deployment_id");
            check(value.includeNodeUsage() == false, "capabilities-explicit-deployment-required.include_node_usage");
        }
        {
            Management.ListCapabilitiesRequest value = new Management.ListCapabilitiesRequest(Optional.empty(), Optional.empty(), Optional.of(new Management.PageRequest(Integer.parseUnsignedInt("4294967295"), Optional.empty())), "deployment-a", false);
            check(!(value.contractPrefix().isPresent()), "capabilities-page-too-large.contract_prefix.presence");
            check(!(value.provider().isPresent()), "capabilities-page-too-large.provider.presence");
            check(value.page().isPresent(), "capabilities-page-too-large.page.presence");
            check(value.page().get().pageSize() == Integer.parseUnsignedInt("4294967295"), "capabilities-page-too-large.page.page_size");
            check(!(value.page().get().pageToken().isPresent()), "capabilities-page-too-large.page.page_token.presence");
            check(value.deploymentId().equals("deployment-a"), "capabilities-page-too-large.deployment_id");
            check(value.includeNodeUsage() == false, "capabilities-page-too-large.include_node_usage");
        }
        {
            Management.ListCapabilitiesResponse value = new Management.ListCapabilitiesResponse(List.of(new Management.CapabilityDescriptor("latent:secrets/reader@0.1.0", "latent:secrets/reader@0.1.0", "local-secrets-v1", List.of("read"), Map.ofEntries(), Optional.of(new Management.CapabilityBindingInspection(Optional.of(""), Optional.of(new Management.CapabilityInspectionPolicy("binding-a", Long.parseUnsignedLong("18446744073709551615"), "sha256:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb")), List.of(new Management.CapabilityInspectionPolicy("policy-a", Long.parseUnsignedLong("9223372036854775808"), "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa")), "local-secrets-v1", "sha256:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb", Long.parseUnsignedLong("18446744073709551615"), "provider-configuration-changed"))), new Management.CapabilityDescriptor("future-capability", "future-contract", "future-provider", List.of(), Map.ofEntries(Map.entry("descriptive", "not-authority")), Optional.empty())), Optional.of(new Management.PageResponse(Optional.of("opaque-capability-cursor"))), Optional.of(new Management.CapabilityInspectionRevision("deployment-a", "revision-a", "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", Optional.of("publication:sha256:1111111111111111111111111111111111111111111111111111111111111111"), Long.parseUnsignedLong("18446744073709551615"), Long.parseUnsignedLong("9223372036854775808"))), Optional.of(new Management.CapabilityResourceUsage("tenant", Map.ofEntries(Map.entry("sessions", Long.parseUnsignedLong("18446744073709551615")), Map.entry("calls", Long.parseUnsignedLong("0"))), List.of("fixture-owner-unavailable"), Optional.empty(), Optional.empty(), Optional.empty())), Optional.empty(), "sampled");
            check(value.capabilities().size() == 2, "redacted-capability-provider-inspection.capabilities.count");
            check(value.capabilities().get(0).id().equals("latent:secrets/reader@0.1.0"), "redacted-capability-provider-inspection.capabilities.0.id");
            check(value.capabilities().get(0).contract().equals("latent:secrets/reader@0.1.0"), "redacted-capability-provider-inspection.capabilities.0.contract");
            check(value.capabilities().get(0).provider().equals("local-secrets-v1"), "redacted-capability-provider-inspection.capabilities.0.provider");
            check(value.capabilities().get(0).operations().size() == 1, "redacted-capability-provider-inspection.capabilities.0.operations.count");
            check(value.capabilities().get(0).operations().get(0).equals("read"), "redacted-capability-provider-inspection.capabilities.0.operations.0");
            check(value.capabilities().get(0).attributes().size() == 0, "redacted-capability-provider-inspection.capabilities.0.attributes.count");
            check(value.capabilities().get(0).inspection().isPresent(), "redacted-capability-provider-inspection.capabilities.0.inspection.presence");
            check(value.capabilities().get(0).inspection().get().definitionDigest().isPresent(), "redacted-capability-provider-inspection.capabilities.0.inspection.definition_digest.presence");
            check(value.capabilities().get(0).inspection().get().definitionDigest().get().equals(""), "redacted-capability-provider-inspection.capabilities.0.inspection.definition_digest");
            check(value.capabilities().get(0).inspection().get().providerBinding().isPresent(), "redacted-capability-provider-inspection.capabilities.0.inspection.provider_binding.presence");
            check(value.capabilities().get(0).inspection().get().providerBinding().get().id().equals("binding-a"), "redacted-capability-provider-inspection.capabilities.0.inspection.provider_binding.id");
            check(value.capabilities().get(0).inspection().get().providerBinding().get().revision() == Long.parseUnsignedLong("18446744073709551615"), "redacted-capability-provider-inspection.capabilities.0.inspection.provider_binding.revision");
            check(value.capabilities().get(0).inspection().get().providerBinding().get().digest().equals("sha256:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"), "redacted-capability-provider-inspection.capabilities.0.inspection.provider_binding.digest");
            check(value.capabilities().get(0).inspection().get().policies().size() == 1, "redacted-capability-provider-inspection.capabilities.0.inspection.policies.count");
            check(value.capabilities().get(0).inspection().get().policies().get(0).id().equals("policy-a"), "redacted-capability-provider-inspection.capabilities.0.inspection.policies.0.id");
            check(value.capabilities().get(0).inspection().get().policies().get(0).revision() == Long.parseUnsignedLong("9223372036854775808"), "redacted-capability-provider-inspection.capabilities.0.inspection.policies.0.revision");
            check(value.capabilities().get(0).inspection().get().policies().get(0).digest().equals("sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"), "redacted-capability-provider-inspection.capabilities.0.inspection.policies.0.digest");
            check(value.capabilities().get(0).inspection().get().providerProfile().equals("local-secrets-v1"), "redacted-capability-provider-inspection.capabilities.0.inspection.provider_profile");
            check(value.capabilities().get(0).inspection().get().providerConfigurationDigest().equals("sha256:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"), "redacted-capability-provider-inspection.capabilities.0.inspection.provider_configuration_digest");
            check(value.capabilities().get(0).inspection().get().providerConfigurationEpoch() == Long.parseUnsignedLong("18446744073709551615"), "redacted-capability-provider-inspection.capabilities.0.inspection.provider_configuration_epoch");
            check(value.capabilities().get(0).inspection().get().state().equals("provider-configuration-changed"), "redacted-capability-provider-inspection.capabilities.0.inspection.state");
            check(value.capabilities().get(1).id().equals("future-capability"), "redacted-capability-provider-inspection.capabilities.1.id");
            check(value.capabilities().get(1).contract().equals("future-contract"), "redacted-capability-provider-inspection.capabilities.1.contract");
            check(value.capabilities().get(1).provider().equals("future-provider"), "redacted-capability-provider-inspection.capabilities.1.provider");
            check(value.capabilities().get(1).operations().size() == 0, "redacted-capability-provider-inspection.capabilities.1.operations.count");
            check(value.capabilities().get(1).attributes().size() == 1, "redacted-capability-provider-inspection.capabilities.1.attributes.count");
            check(value.capabilities().get(1).attributes().get("descriptive").equals("not-authority"), "redacted-capability-provider-inspection.capabilities.1.attributes.0");
            check(!(value.capabilities().get(1).inspection().isPresent()), "redacted-capability-provider-inspection.capabilities.1.inspection.presence");
            check(value.page().isPresent(), "redacted-capability-provider-inspection.page.presence");
            check(value.page().get().nextPageToken().isPresent(), "redacted-capability-provider-inspection.page.next_page_token.presence");
            check(value.page().get().nextPageToken().get().equals("opaque-capability-cursor"), "redacted-capability-provider-inspection.page.next_page_token");
            check(value.revision().isPresent(), "redacted-capability-provider-inspection.revision.presence");
            check(value.revision().get().deploymentId().equals("deployment-a"), "redacted-capability-provider-inspection.revision.deployment_id");
            check(value.revision().get().revisionId().equals("revision-a"), "redacted-capability-provider-inspection.revision.revision_id");
            check(value.revision().get().componentDigest().equals("sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"), "redacted-capability-provider-inspection.revision.component_digest");
            check(value.revision().get().publicationId().isPresent(), "redacted-capability-provider-inspection.revision.publication_id.presence");
            check(value.revision().get().publicationId().get().equals("publication:sha256:1111111111111111111111111111111111111111111111111111111111111111"), "redacted-capability-provider-inspection.revision.publication_id");
            check(value.revision().get().routeGeneration() == Long.parseUnsignedLong("18446744073709551615"), "redacted-capability-provider-inspection.revision.route_generation");
            check(value.revision().get().catalogTransaction() == Long.parseUnsignedLong("9223372036854775808"), "redacted-capability-provider-inspection.revision.catalog_transaction");
            check(value.tenantUsage().isPresent(), "redacted-capability-provider-inspection.tenant_usage.presence");
            check(value.tenantUsage().get().scope().equals("tenant"), "redacted-capability-provider-inspection.tenant_usage.scope");
            check(value.tenantUsage().get().counters().size() == 2, "redacted-capability-provider-inspection.tenant_usage.counters.count");
            check(value.tenantUsage().get().counters().get("sessions") == Long.parseUnsignedLong("18446744073709551615"), "redacted-capability-provider-inspection.tenant_usage.counters.0");
            check(value.tenantUsage().get().counters().get("calls") == Long.parseUnsignedLong("0"), "redacted-capability-provider-inspection.tenant_usage.counters.1");
            check(value.tenantUsage().get().unavailable().size() == 1, "redacted-capability-provider-inspection.tenant_usage.unavailable.count");
            check(value.tenantUsage().get().unavailable().get(0).equals("fixture-owner-unavailable"), "redacted-capability-provider-inspection.tenant_usage.unavailable.0");
            check(!(value.tenantUsage().get().streamQuarantinedConnections().isPresent()), "redacted-capability-provider-inspection.tenant_usage.stream_quarantined_connections.presence");
            check(!(value.tenantUsage().get().streamWaitingReads().isPresent()), "redacted-capability-provider-inspection.tenant_usage.stream_waiting_reads.presence");
            check(!(value.tenantUsage().get().streamAvailableConnectionSlots().isPresent()), "redacted-capability-provider-inspection.tenant_usage.stream_available_connection_slots.presence");
            check(!(value.nodeUsage().isPresent()), "redacted-capability-provider-inspection.node_usage.presence");
            check(value.state().equals("sampled"), "redacted-capability-provider-inspection.state");
        }
        {
            Management.ListCapabilitiesResponse value = new Management.ListCapabilitiesResponse(List.of(), Optional.empty(), Optional.empty(), Optional.empty(), Optional.of(new Management.CapabilityResourceUsage("node", Map.ofEntries(), List.of("provider-pools-no-retained-owner", "audit-owner-not-configured"), Optional.empty(), Optional.empty(), Optional.empty())), "binding-plan-unavailable");
            check(value.capabilities().size() == 0, "missing-provider-plan-not-zero-usage.capabilities.count");
            check(!(value.page().isPresent()), "missing-provider-plan-not-zero-usage.page.presence");
            check(!(value.revision().isPresent()), "missing-provider-plan-not-zero-usage.revision.presence");
            check(!(value.tenantUsage().isPresent()), "missing-provider-plan-not-zero-usage.tenant_usage.presence");
            check(value.nodeUsage().isPresent(), "missing-provider-plan-not-zero-usage.node_usage.presence");
            check(value.nodeUsage().get().scope().equals("node"), "missing-provider-plan-not-zero-usage.node_usage.scope");
            check(value.nodeUsage().get().counters().size() == 0, "missing-provider-plan-not-zero-usage.node_usage.counters.count");
            check(value.nodeUsage().get().unavailable().size() == 2, "missing-provider-plan-not-zero-usage.node_usage.unavailable.count");
            check(value.nodeUsage().get().unavailable().get(0).equals("provider-pools-no-retained-owner"), "missing-provider-plan-not-zero-usage.node_usage.unavailable.0");
            check(value.nodeUsage().get().unavailable().get(1).equals("audit-owner-not-configured"), "missing-provider-plan-not-zero-usage.node_usage.unavailable.1");
            check(!(value.nodeUsage().get().streamQuarantinedConnections().isPresent()), "missing-provider-plan-not-zero-usage.node_usage.stream_quarantined_connections.presence");
            check(!(value.nodeUsage().get().streamWaitingReads().isPresent()), "missing-provider-plan-not-zero-usage.node_usage.stream_waiting_reads.presence");
            check(!(value.nodeUsage().get().streamAvailableConnectionSlots().isPresent()), "missing-provider-plan-not-zero-usage.node_usage.stream_available_connection_slots.presence");
            check(value.state().equals("binding-plan-unavailable"), "missing-provider-plan-not-zero-usage.state");
        }
        {
            Management.ListCapabilitiesResponse value = new Management.ListCapabilitiesResponse(List.of(), Optional.empty(), Optional.empty(), Optional.empty(), Optional.of(new Management.CapabilityResourceUsage("node", Map.ofEntries(Map.entry("stream_owners", Long.parseUnsignedLong("0")), Map.entry("stream_connections", Long.parseUnsignedLong("0"))), List.of(), Optional.of(Long.parseUnsignedLong("0")), Optional.empty(), Optional.empty())), "binding-plan-unavailable");
            check(value.capabilities().size() == 0, "observed-stream-quarantine-zero.capabilities.count");
            check(!(value.page().isPresent()), "observed-stream-quarantine-zero.page.presence");
            check(!(value.revision().isPresent()), "observed-stream-quarantine-zero.revision.presence");
            check(!(value.tenantUsage().isPresent()), "observed-stream-quarantine-zero.tenant_usage.presence");
            check(value.nodeUsage().isPresent(), "observed-stream-quarantine-zero.node_usage.presence");
            check(value.nodeUsage().get().scope().equals("node"), "observed-stream-quarantine-zero.node_usage.scope");
            check(value.nodeUsage().get().counters().size() == 2, "observed-stream-quarantine-zero.node_usage.counters.count");
            check(value.nodeUsage().get().counters().get("stream_owners") == Long.parseUnsignedLong("0"), "observed-stream-quarantine-zero.node_usage.counters.0");
            check(value.nodeUsage().get().counters().get("stream_connections") == Long.parseUnsignedLong("0"), "observed-stream-quarantine-zero.node_usage.counters.1");
            check(value.nodeUsage().get().unavailable().size() == 0, "observed-stream-quarantine-zero.node_usage.unavailable.count");
            check(value.nodeUsage().get().streamQuarantinedConnections().isPresent(), "observed-stream-quarantine-zero.node_usage.stream_quarantined_connections.presence");
            check(value.nodeUsage().get().streamQuarantinedConnections().get() == Long.parseUnsignedLong("0"), "observed-stream-quarantine-zero.node_usage.stream_quarantined_connections");
            check(!(value.nodeUsage().get().streamWaitingReads().isPresent()), "observed-stream-quarantine-zero.node_usage.stream_waiting_reads.presence");
            check(!(value.nodeUsage().get().streamAvailableConnectionSlots().isPresent()), "observed-stream-quarantine-zero.node_usage.stream_available_connection_slots.presence");
            check(value.state().equals("binding-plan-unavailable"), "observed-stream-quarantine-zero.state");
        }
        {
            Management.ListCapabilitiesResponse value = new Management.ListCapabilitiesResponse(List.of(), Optional.empty(), Optional.empty(), Optional.empty(), Optional.of(new Management.CapabilityResourceUsage("node", Map.ofEntries(Map.entry("stream_owners", Long.parseUnsignedLong("3")), Map.entry("stream_connections", Long.parseUnsignedLong("2"))), List.of(), Optional.of(Long.parseUnsignedLong("1")), Optional.empty(), Optional.empty())), "binding-plan-unavailable");
            check(value.capabilities().size() == 0, "observed-stream-quarantine-retained.capabilities.count");
            check(!(value.page().isPresent()), "observed-stream-quarantine-retained.page.presence");
            check(!(value.revision().isPresent()), "observed-stream-quarantine-retained.revision.presence");
            check(!(value.tenantUsage().isPresent()), "observed-stream-quarantine-retained.tenant_usage.presence");
            check(value.nodeUsage().isPresent(), "observed-stream-quarantine-retained.node_usage.presence");
            check(value.nodeUsage().get().scope().equals("node"), "observed-stream-quarantine-retained.node_usage.scope");
            check(value.nodeUsage().get().counters().size() == 2, "observed-stream-quarantine-retained.node_usage.counters.count");
            check(value.nodeUsage().get().counters().get("stream_owners") == Long.parseUnsignedLong("3"), "observed-stream-quarantine-retained.node_usage.counters.0");
            check(value.nodeUsage().get().counters().get("stream_connections") == Long.parseUnsignedLong("2"), "observed-stream-quarantine-retained.node_usage.counters.1");
            check(value.nodeUsage().get().unavailable().size() == 0, "observed-stream-quarantine-retained.node_usage.unavailable.count");
            check(value.nodeUsage().get().streamQuarantinedConnections().isPresent(), "observed-stream-quarantine-retained.node_usage.stream_quarantined_connections.presence");
            check(value.nodeUsage().get().streamQuarantinedConnections().get() == Long.parseUnsignedLong("1"), "observed-stream-quarantine-retained.node_usage.stream_quarantined_connections");
            check(!(value.nodeUsage().get().streamWaitingReads().isPresent()), "observed-stream-quarantine-retained.node_usage.stream_waiting_reads.presence");
            check(!(value.nodeUsage().get().streamAvailableConnectionSlots().isPresent()), "observed-stream-quarantine-retained.node_usage.stream_available_connection_slots.presence");
            check(value.state().equals("binding-plan-unavailable"), "observed-stream-quarantine-retained.state");
        }
        {
            Management.ListCapabilitiesResponse value = new Management.ListCapabilitiesResponse(List.of(), Optional.empty(), Optional.empty(), Optional.empty(), Optional.of(new Management.CapabilityResourceUsage("node", Map.ofEntries(Map.entry("stream_connections", Long.parseUnsignedLong("1")), Map.entry("stream_pending_operations", Long.parseUnsignedLong("1"))), List.of(), Optional.empty(), Optional.of(Long.parseUnsignedLong("1")), Optional.empty())), "binding-plan-unavailable");
            check(value.capabilities().size() == 0, "observed-stream-waiting-read.capabilities.count");
            check(!(value.page().isPresent()), "observed-stream-waiting-read.page.presence");
            check(!(value.revision().isPresent()), "observed-stream-waiting-read.revision.presence");
            check(!(value.tenantUsage().isPresent()), "observed-stream-waiting-read.tenant_usage.presence");
            check(value.nodeUsage().isPresent(), "observed-stream-waiting-read.node_usage.presence");
            check(value.nodeUsage().get().scope().equals("node"), "observed-stream-waiting-read.node_usage.scope");
            check(value.nodeUsage().get().counters().size() == 2, "observed-stream-waiting-read.node_usage.counters.count");
            check(value.nodeUsage().get().counters().get("stream_connections") == Long.parseUnsignedLong("1"), "observed-stream-waiting-read.node_usage.counters.0");
            check(value.nodeUsage().get().counters().get("stream_pending_operations") == Long.parseUnsignedLong("1"), "observed-stream-waiting-read.node_usage.counters.1");
            check(value.nodeUsage().get().unavailable().size() == 0, "observed-stream-waiting-read.node_usage.unavailable.count");
            check(!(value.nodeUsage().get().streamQuarantinedConnections().isPresent()), "observed-stream-waiting-read.node_usage.stream_quarantined_connections.presence");
            check(value.nodeUsage().get().streamWaitingReads().isPresent(), "observed-stream-waiting-read.node_usage.stream_waiting_reads.presence");
            check(value.nodeUsage().get().streamWaitingReads().get() == Long.parseUnsignedLong("1"), "observed-stream-waiting-read.node_usage.stream_waiting_reads");
            check(!(value.nodeUsage().get().streamAvailableConnectionSlots().isPresent()), "observed-stream-waiting-read.node_usage.stream_available_connection_slots.presence");
            check(value.state().equals("binding-plan-unavailable"), "observed-stream-waiting-read.state");
        }
        {
            Management.ListCapabilitiesResponse value = new Management.ListCapabilitiesResponse(List.of(), Optional.empty(), Optional.empty(), Optional.empty(), Optional.of(new Management.CapabilityResourceUsage("node", Map.ofEntries(Map.entry("stream_configuration_epoch", Long.parseUnsignedLong("1")), Map.entry("stream_stopped", Long.parseUnsignedLong("0"))), List.of(), Optional.empty(), Optional.empty(), Optional.of(Long.parseUnsignedLong("0")))), "binding-plan-unavailable");
            check(value.capabilities().size() == 0, "observed-stream-full.capabilities.count");
            check(!(value.page().isPresent()), "observed-stream-full.page.presence");
            check(!(value.revision().isPresent()), "observed-stream-full.revision.presence");
            check(!(value.tenantUsage().isPresent()), "observed-stream-full.tenant_usage.presence");
            check(value.nodeUsage().isPresent(), "observed-stream-full.node_usage.presence");
            check(value.nodeUsage().get().scope().equals("node"), "observed-stream-full.node_usage.scope");
            check(value.nodeUsage().get().counters().size() == 2, "observed-stream-full.node_usage.counters.count");
            check(value.nodeUsage().get().counters().get("stream_configuration_epoch") == Long.parseUnsignedLong("1"), "observed-stream-full.node_usage.counters.0");
            check(value.nodeUsage().get().counters().get("stream_stopped") == Long.parseUnsignedLong("0"), "observed-stream-full.node_usage.counters.1");
            check(value.nodeUsage().get().unavailable().size() == 0, "observed-stream-full.node_usage.unavailable.count");
            check(!(value.nodeUsage().get().streamQuarantinedConnections().isPresent()), "observed-stream-full.node_usage.stream_quarantined_connections.presence");
            check(!(value.nodeUsage().get().streamWaitingReads().isPresent()), "observed-stream-full.node_usage.stream_waiting_reads.presence");
            check(value.nodeUsage().get().streamAvailableConnectionSlots().isPresent(), "observed-stream-full.node_usage.stream_available_connection_slots.presence");
            check(value.nodeUsage().get().streamAvailableConnectionSlots().get() == Long.parseUnsignedLong("0"), "observed-stream-full.node_usage.stream_available_connection_slots");
            check(value.state().equals("binding-plan-unavailable"), "observed-stream-full.state");
        }
        {
            Management.ListCapabilitiesResponse value = new Management.ListCapabilitiesResponse(List.of(), Optional.empty(), Optional.empty(), Optional.empty(), Optional.of(new Management.CapabilityResourceUsage("node", Map.ofEntries(Map.entry("stream_configuration_epoch", Long.parseUnsignedLong("2")), Map.entry("stream_stopped", Long.parseUnsignedLong("0")), Map.entry("stream_retired_generations", Long.parseUnsignedLong("1"))), List.of(), Optional.empty(), Optional.empty(), Optional.of(Long.parseUnsignedLong("3")))), "binding-plan-unavailable");
            check(value.capabilities().size() == 0, "observed-stream-available.capabilities.count");
            check(!(value.page().isPresent()), "observed-stream-available.page.presence");
            check(!(value.revision().isPresent()), "observed-stream-available.revision.presence");
            check(!(value.tenantUsage().isPresent()), "observed-stream-available.tenant_usage.presence");
            check(value.nodeUsage().isPresent(), "observed-stream-available.node_usage.presence");
            check(value.nodeUsage().get().scope().equals("node"), "observed-stream-available.node_usage.scope");
            check(value.nodeUsage().get().counters().size() == 3, "observed-stream-available.node_usage.counters.count");
            check(value.nodeUsage().get().counters().get("stream_configuration_epoch") == Long.parseUnsignedLong("2"), "observed-stream-available.node_usage.counters.0");
            check(value.nodeUsage().get().counters().get("stream_stopped") == Long.parseUnsignedLong("0"), "observed-stream-available.node_usage.counters.1");
            check(value.nodeUsage().get().counters().get("stream_retired_generations") == Long.parseUnsignedLong("1"), "observed-stream-available.node_usage.counters.2");
            check(value.nodeUsage().get().unavailable().size() == 0, "observed-stream-available.node_usage.unavailable.count");
            check(!(value.nodeUsage().get().streamQuarantinedConnections().isPresent()), "observed-stream-available.node_usage.stream_quarantined_connections.presence");
            check(!(value.nodeUsage().get().streamWaitingReads().isPresent()), "observed-stream-available.node_usage.stream_waiting_reads.presence");
            check(value.nodeUsage().get().streamAvailableConnectionSlots().isPresent(), "observed-stream-available.node_usage.stream_available_connection_slots.presence");
            check(value.nodeUsage().get().streamAvailableConnectionSlots().get() == Long.parseUnsignedLong("3"), "observed-stream-available.node_usage.stream_available_connection_slots");
            check(value.state().equals("binding-plan-unavailable"), "observed-stream-available.state");
        }
        {
            Management.CapabilityInspectionCeiling value = new Management.CapabilityInspectionCeiling(Integer.parseUnsignedInt("0"), Long.parseUnsignedLong("18446744073709551615"), Long.parseUnsignedLong("0"), Long.parseUnsignedLong("18446744073709551615"));
            check(value.operations() == Integer.parseUnsignedInt("0"), "typed-ceiling-zero-and-max-not-grant.operations");
            check(value.inputBytes() == Long.parseUnsignedLong("18446744073709551615"), "typed-ceiling-zero-and-max-not-grant.input_bytes");
            check(value.outputBytes() == Long.parseUnsignedLong("0"), "typed-ceiling-zero-and-max-not-grant.output_bytes");
            check(value.wallTimeMillis() == Long.parseUnsignedLong("18446744073709551615"), "typed-ceiling-zero-and-max-not-grant.wall_time_millis");
        }
        {
            Management.CallOptions value = new Management.CallOptions(Optional.empty());
            check(!(value.timeoutMillis().isPresent()), "local-timeout-absent.timeout_millis.presence");
        }
        {
            Management.CallOptions value = new Management.CallOptions(Optional.of(Long.parseUnsignedLong("0")));
            check(value.timeoutMillis().isPresent(), "local-timeout-zero.timeout_millis.presence");
            check(value.timeoutMillis().get() == Long.parseUnsignedLong("0"), "local-timeout-zero.timeout_millis");
        }
        {
            Management.CallOptions value = new Management.CallOptions(Optional.of(Long.parseUnsignedLong("18446744073709551615")));
            check(value.timeoutMillis().isPresent(), "local-timeout-max-not-wrapped.timeout_millis.presence");
            check(value.timeoutMillis().get() == Long.parseUnsignedLong("18446744073709551615"), "local-timeout-max-not-wrapped.timeout_millis");
        }
        {
            Management.ClientFailure value = new Management.ClientFailure(new Management.FailureCategory(1), "local-cancelled", Optional.empty(), Optional.empty(), false, new Management.OutcomeKnowledge(1), new Management.RequestIdentity(Optional.of("activation-a"), Optional.empty()), Optional.empty(), Optional.empty(), Optional.empty(), Optional.empty());
            check(value.category().value() == 1, "local-cancel-before-dispatch.category");
            check(value.message().equals("local-cancelled"), "local-cancel-before-dispatch.message");
            check(!(value.grpcStatus().isPresent()), "local-cancel-before-dispatch.grpc_status.presence");
            check(!(value.platformError().isPresent()), "local-cancel-before-dispatch.platform_error.presence");
            check(value.dispatched() == false, "local-cancel-before-dispatch.dispatched");
            check(value.outcome().value() == 1, "local-cancel-before-dispatch.outcome");
            check(value.identity().activationId().isPresent(), "local-cancel-before-dispatch.identity.activation_id.presence");
            check(value.identity().activationId().get().equals("activation-a"), "local-cancel-before-dispatch.identity.activation_id");
            check(!(value.identity().operationId().isPresent()), "local-cancel-before-dispatch.identity.operation_id.presence");
            check(!(value.auditAck().isPresent()), "local-cancel-before-dispatch.audit_ack.presence");
            check(!(value.auditStatus().isPresent()), "local-cancel-before-dispatch.audit_status.presence");
            check(!(value.unsupportedWireValue().isPresent()), "local-cancel-before-dispatch.unsupported_wire_value.presence");
            check(!(value.auditAttemptSequence().isPresent()), "local-cancel-before-dispatch.audit_attempt_sequence.presence");
        }
        {
            Management.ClientFailure value = new Management.ClientFailure(new Management.FailureCategory(2), "deadline", Optional.of(4), Optional.empty(), true, new Management.OutcomeKnowledge(2), new Management.RequestIdentity(Optional.empty(), Optional.of("operation-a")), Optional.of(new Management.AuditAck(new Management.AuditAckStatus(2), Optional.of(Long.parseUnsignedLong("18446744073709551615")))), Optional.of("outcome-unknown"), Optional.empty(), Optional.of(Long.parseUnsignedLong("18446744073709551615")));
            check(value.category().value() == 2, "deadline-after-dispatch-is-uncertain.category");
            check(value.message().equals("deadline"), "deadline-after-dispatch-is-uncertain.message");
            check(value.grpcStatus().isPresent(), "deadline-after-dispatch-is-uncertain.grpc_status.presence");
            check(value.grpcStatus().get() == 4, "deadline-after-dispatch-is-uncertain.grpc_status");
            check(!(value.platformError().isPresent()), "deadline-after-dispatch-is-uncertain.platform_error.presence");
            check(value.dispatched() == true, "deadline-after-dispatch-is-uncertain.dispatched");
            check(value.outcome().value() == 2, "deadline-after-dispatch-is-uncertain.outcome");
            check(!(value.identity().activationId().isPresent()), "deadline-after-dispatch-is-uncertain.identity.activation_id.presence");
            check(value.identity().operationId().isPresent(), "deadline-after-dispatch-is-uncertain.identity.operation_id.presence");
            check(value.identity().operationId().get().equals("operation-a"), "deadline-after-dispatch-is-uncertain.identity.operation_id");
            check(value.auditAck().isPresent(), "deadline-after-dispatch-is-uncertain.audit_ack.presence");
            check(value.auditAck().get().status().value() == 2, "deadline-after-dispatch-is-uncertain.audit_ack.status");
            check(value.auditAck().get().attemptSequence().isPresent(), "deadline-after-dispatch-is-uncertain.audit_ack.attempt_sequence.presence");
            check(value.auditAck().get().attemptSequence().get() == Long.parseUnsignedLong("18446744073709551615"), "deadline-after-dispatch-is-uncertain.audit_ack.attempt_sequence");
            check(value.auditStatus().isPresent(), "deadline-after-dispatch-is-uncertain.audit_status.presence");
            check(value.auditStatus().get().equals("outcome-unknown"), "deadline-after-dispatch-is-uncertain.audit_status");
            check(!(value.unsupportedWireValue().isPresent()), "deadline-after-dispatch-is-uncertain.unsupported_wire_value.presence");
            check(value.auditAttemptSequence().isPresent(), "deadline-after-dispatch-is-uncertain.audit_attempt_sequence.presence");
            check(value.auditAttemptSequence().get() == Long.parseUnsignedLong("18446744073709551615"), "deadline-after-dispatch-is-uncertain.audit_attempt_sequence");
        }
        {
            Management.ClientFailure value = new Management.ClientFailure(new Management.FailureCategory(4), "capability-policy-conflict", Optional.of(9), Optional.of(new Management.PlatformError("state-conflict", "capability-policy-conflict", false, List.of(new Management.ErrorDetail("future-detail", Map.ofEntries(Map.entry("value", "retained")))))), true, new Management.OutcomeKnowledge(3), new Management.RequestIdentity(Optional.empty(), Optional.of("operation-a")), Optional.empty(), Optional.empty(), Optional.empty(), Optional.empty());
            check(value.category().value() == 4, "rpc-conflict-retains-request-identity.category");
            check(value.message().equals("capability-policy-conflict"), "rpc-conflict-retains-request-identity.message");
            check(value.grpcStatus().isPresent(), "rpc-conflict-retains-request-identity.grpc_status.presence");
            check(value.grpcStatus().get() == 9, "rpc-conflict-retains-request-identity.grpc_status");
            check(value.platformError().isPresent(), "rpc-conflict-retains-request-identity.platform_error.presence");
            check(value.platformError().get().code().equals("state-conflict"), "rpc-conflict-retains-request-identity.platform_error.code");
            check(value.platformError().get().message().equals("capability-policy-conflict"), "rpc-conflict-retains-request-identity.platform_error.message");
            check(value.platformError().get().retryable() == false, "rpc-conflict-retains-request-identity.platform_error.retryable");
            check(value.platformError().get().detailItems().size() == 1, "rpc-conflict-retains-request-identity.platform_error.detail_items.count");
            check(value.platformError().get().detailItems().get(0).kind().equals("future-detail"), "rpc-conflict-retains-request-identity.platform_error.detail_items.0.kind");
            check(value.platformError().get().detailItems().get(0).fields().size() == 1, "rpc-conflict-retains-request-identity.platform_error.detail_items.0.fields.count");
            check(value.platformError().get().detailItems().get(0).fields().get("value").equals("retained"), "rpc-conflict-retains-request-identity.platform_error.detail_items.0.fields.0");
            check(value.dispatched() == true, "rpc-conflict-retains-request-identity.dispatched");
            check(value.outcome().value() == 3, "rpc-conflict-retains-request-identity.outcome");
            check(!(value.identity().activationId().isPresent()), "rpc-conflict-retains-request-identity.identity.activation_id.presence");
            check(value.identity().operationId().isPresent(), "rpc-conflict-retains-request-identity.identity.operation_id.presence");
            check(value.identity().operationId().get().equals("operation-a"), "rpc-conflict-retains-request-identity.identity.operation_id");
            check(!(value.auditAck().isPresent()), "rpc-conflict-retains-request-identity.audit_ack.presence");
            check(!(value.auditStatus().isPresent()), "rpc-conflict-retains-request-identity.audit_status.presence");
            check(!(value.unsupportedWireValue().isPresent()), "rpc-conflict-retains-request-identity.unsupported_wire_value.presence");
            check(!(value.auditAttemptSequence().isPresent()), "rpc-conflict-retains-request-identity.audit_attempt_sequence.presence");
        }
        {
            Management.ClientFailure value = new Management.ClientFailure(new Management.FailureCategory(5), "invalid-response", Optional.empty(), Optional.empty(), true, new Management.OutcomeKnowledge(2), new Management.RequestIdentity(Optional.of("activation-a"), Optional.of("operation-a")), Optional.empty(), Optional.empty(), Optional.of(new Management.UnsupportedWireValue("phase", "future-phase-not-authority")), Optional.empty());
            check(value.category().value() == 5, "decode-failure-retains-known-identity.category");
            check(value.message().equals("invalid-response"), "decode-failure-retains-known-identity.message");
            check(!(value.grpcStatus().isPresent()), "decode-failure-retains-known-identity.grpc_status.presence");
            check(!(value.platformError().isPresent()), "decode-failure-retains-known-identity.platform_error.presence");
            check(value.dispatched() == true, "decode-failure-retains-known-identity.dispatched");
            check(value.outcome().value() == 2, "decode-failure-retains-known-identity.outcome");
            check(value.identity().activationId().isPresent(), "decode-failure-retains-known-identity.identity.activation_id.presence");
            check(value.identity().activationId().get().equals("activation-a"), "decode-failure-retains-known-identity.identity.activation_id");
            check(value.identity().operationId().isPresent(), "decode-failure-retains-known-identity.identity.operation_id.presence");
            check(value.identity().operationId().get().equals("operation-a"), "decode-failure-retains-known-identity.identity.operation_id");
            check(!(value.auditAck().isPresent()), "decode-failure-retains-known-identity.audit_ack.presence");
            check(!(value.auditStatus().isPresent()), "decode-failure-retains-known-identity.audit_status.presence");
            check(value.unsupportedWireValue().isPresent(), "decode-failure-retains-known-identity.unsupported_wire_value.presence");
            check(value.unsupportedWireValue().get().field().equals("phase"), "decode-failure-retains-known-identity.unsupported_wire_value.field");
            check(value.unsupportedWireValue().get().value().equals("future-phase-not-authority"), "decode-failure-retains-known-identity.unsupported_wire_value.value");
            check(!(value.auditAttemptSequence().isPresent()), "decode-failure-retains-known-identity.audit_attempt_sequence.presence");
        }
        {
            Management.ResponseMetadata value = new Management.ResponseMetadata(new Management.RequestIdentity(Optional.empty(), Optional.of("operation-a")), new Management.OutcomeKnowledge(3), Optional.of(new Management.AuditAck(new Management.AuditAckStatus(2), Optional.of(Long.parseUnsignedLong("18446744073709551615")))), Optional.of("outcome-unknown"), Optional.of(Long.parseUnsignedLong("18446744073709551615")));
            check(!(value.identity().activationId().isPresent()), "observed-receipt-audit-outcome-independent.identity.activation_id.presence");
            check(value.identity().operationId().isPresent(), "observed-receipt-audit-outcome-independent.identity.operation_id.presence");
            check(value.identity().operationId().get().equals("operation-a"), "observed-receipt-audit-outcome-independent.identity.operation_id");
            check(value.outcome().value() == 3, "observed-receipt-audit-outcome-independent.outcome");
            check(value.auditAck().isPresent(), "observed-receipt-audit-outcome-independent.audit_ack.presence");
            check(value.auditAck().get().status().value() == 2, "observed-receipt-audit-outcome-independent.audit_ack.status");
            check(value.auditAck().get().attemptSequence().isPresent(), "observed-receipt-audit-outcome-independent.audit_ack.attempt_sequence.presence");
            check(value.auditAck().get().attemptSequence().get() == Long.parseUnsignedLong("18446744073709551615"), "observed-receipt-audit-outcome-independent.audit_ack.attempt_sequence");
            check(value.auditStatus().isPresent(), "observed-receipt-audit-outcome-independent.audit_status.presence");
            check(value.auditStatus().get().equals("outcome-unknown"), "observed-receipt-audit-outcome-independent.audit_status");
            check(value.auditAttemptSequence().isPresent(), "observed-receipt-audit-outcome-independent.audit_attempt_sequence.presence");
            check(value.auditAttemptSequence().get() == Long.parseUnsignedLong("18446744073709551615"), "observed-receipt-audit-outcome-independent.audit_attempt_sequence");
        }
        {
            Management.ResponseMetadata value = new Management.ResponseMetadata(new Management.RequestIdentity(Optional.empty(), Optional.of("operation-a")), new Management.OutcomeKnowledge(3), Optional.empty(), Optional.empty(), Optional.empty());
            check(!(value.identity().activationId().isPresent()), "policy-response-has-no-fabricated-audit.identity.activation_id.presence");
            check(value.identity().operationId().isPresent(), "policy-response-has-no-fabricated-audit.identity.operation_id.presence");
            check(value.identity().operationId().get().equals("operation-a"), "policy-response-has-no-fabricated-audit.identity.operation_id");
            check(value.outcome().value() == 3, "policy-response-has-no-fabricated-audit.outcome");
            check(!(value.auditAck().isPresent()), "policy-response-has-no-fabricated-audit.audit_ack.presence");
            check(!(value.auditStatus().isPresent()), "policy-response-has-no-fabricated-audit.audit_status.presence");
            check(!(value.auditAttemptSequence().isPresent()), "policy-response-has-no-fabricated-audit.audit_attempt_sequence.presence");
        }
        {
            Management.ResponseMetadata value = new Management.ResponseMetadata(new Management.RequestIdentity(Optional.empty(), Optional.of("operation-a")), new Management.OutcomeKnowledge(2), Optional.empty(), Optional.empty(), Optional.empty());
            check(!(value.identity().activationId().isPresent()), "missing-recovery-keeps-outcome-unknown.identity.activation_id.presence");
            check(value.identity().operationId().isPresent(), "missing-recovery-keeps-outcome-unknown.identity.operation_id.presence");
            check(value.identity().operationId().get().equals("operation-a"), "missing-recovery-keeps-outcome-unknown.identity.operation_id");
            check(value.outcome().value() == 2, "missing-recovery-keeps-outcome-unknown.outcome");
            check(!(value.auditAck().isPresent()), "missing-recovery-keeps-outcome-unknown.audit_ack.presence");
            check(!(value.auditStatus().isPresent()), "missing-recovery-keeps-outcome-unknown.audit_status.presence");
            check(!(value.auditAttemptSequence().isPresent()), "missing-recovery-keeps-outcome-unknown.audit_attempt_sequence.presence");
        }
        {
            Management.ResponseMetadata value = new Management.ResponseMetadata(new Management.RequestIdentity(Optional.empty(), Optional.of("operation-a")), new Management.OutcomeKnowledge(91), Optional.of(new Management.AuditAck(new Management.AuditAckStatus(91), Optional.of(Long.parseUnsignedLong("0")))), Optional.of("future-audit-status"), Optional.of(Long.parseUnsignedLong("0")));
            check(!(value.identity().activationId().isPresent()), "unknown-audit-enum-and-status.identity.activation_id.presence");
            check(value.identity().operationId().isPresent(), "unknown-audit-enum-and-status.identity.operation_id.presence");
            check(value.identity().operationId().get().equals("operation-a"), "unknown-audit-enum-and-status.identity.operation_id");
            check(value.outcome().value() == 91, "unknown-audit-enum-and-status.outcome");
            check(value.auditAck().isPresent(), "unknown-audit-enum-and-status.audit_ack.presence");
            check(value.auditAck().get().status().value() == 91, "unknown-audit-enum-and-status.audit_ack.status");
            check(value.auditAck().get().attemptSequence().isPresent(), "unknown-audit-enum-and-status.audit_ack.attempt_sequence.presence");
            check(value.auditAck().get().attemptSequence().get() == Long.parseUnsignedLong("0"), "unknown-audit-enum-and-status.audit_ack.attempt_sequence");
            check(value.auditStatus().isPresent(), "unknown-audit-enum-and-status.audit_status.presence");
            check(value.auditStatus().get().equals("future-audit-status"), "unknown-audit-enum-and-status.audit_status");
            check(value.auditAttemptSequence().isPresent(), "unknown-audit-enum-and-status.audit_attempt_sequence.presence");
            check(value.auditAttemptSequence().get() == Long.parseUnsignedLong("0"), "unknown-audit-enum-and-status.audit_attempt_sequence");
        }
        {
            Management.ResponseMetadata value = new Management.ResponseMetadata(new Management.RequestIdentity(Optional.empty(), Optional.of("operation-a")), new Management.OutcomeKnowledge(3), Optional.empty(), Optional.of("future-state"), Optional.of(Long.parseUnsignedLong("18446744073709551615")));
            check(!(value.identity().activationId().isPresent()), "unknown-audit-header-and-max-attempt.identity.activation_id.presence");
            check(value.identity().operationId().isPresent(), "unknown-audit-header-and-max-attempt.identity.operation_id.presence");
            check(value.identity().operationId().get().equals("operation-a"), "unknown-audit-header-and-max-attempt.identity.operation_id");
            check(value.outcome().value() == 3, "unknown-audit-header-and-max-attempt.outcome");
            check(!(value.auditAck().isPresent()), "unknown-audit-header-and-max-attempt.audit_ack.presence");
            check(value.auditStatus().isPresent(), "unknown-audit-header-and-max-attempt.audit_status.presence");
            check(value.auditStatus().get().equals("future-state"), "unknown-audit-header-and-max-attempt.audit_status");
            check(value.auditAttemptSequence().isPresent(), "unknown-audit-header-and-max-attempt.audit_attempt_sequence.presence");
            check(value.auditAttemptSequence().get() == Long.parseUnsignedLong("18446744073709551615"), "unknown-audit-header-and-max-attempt.audit_attempt_sequence");
        }
        {
            Management.ClientFailure value = new Management.ClientFailure(new Management.FailureCategory(4), "rpc-failure", Optional.of(13), Optional.empty(), true, new Management.OutcomeKnowledge(2), new Management.RequestIdentity(Optional.empty(), Optional.of("operation-a")), Optional.empty(), Optional.of("future-state"), Optional.empty(), Optional.of(Long.parseUnsignedLong("18446744073709551615")));
            check(value.category().value() == 4, "failed-rpc-unknown-audit-header-and-max-attempt.category");
            check(value.message().equals("rpc-failure"), "failed-rpc-unknown-audit-header-and-max-attempt.message");
            check(value.grpcStatus().isPresent(), "failed-rpc-unknown-audit-header-and-max-attempt.grpc_status.presence");
            check(value.grpcStatus().get() == 13, "failed-rpc-unknown-audit-header-and-max-attempt.grpc_status");
            check(!(value.platformError().isPresent()), "failed-rpc-unknown-audit-header-and-max-attempt.platform_error.presence");
            check(value.dispatched() == true, "failed-rpc-unknown-audit-header-and-max-attempt.dispatched");
            check(value.outcome().value() == 2, "failed-rpc-unknown-audit-header-and-max-attempt.outcome");
            check(!(value.identity().activationId().isPresent()), "failed-rpc-unknown-audit-header-and-max-attempt.identity.activation_id.presence");
            check(value.identity().operationId().isPresent(), "failed-rpc-unknown-audit-header-and-max-attempt.identity.operation_id.presence");
            check(value.identity().operationId().get().equals("operation-a"), "failed-rpc-unknown-audit-header-and-max-attempt.identity.operation_id");
            check(!(value.auditAck().isPresent()), "failed-rpc-unknown-audit-header-and-max-attempt.audit_ack.presence");
            check(value.auditStatus().isPresent(), "failed-rpc-unknown-audit-header-and-max-attempt.audit_status.presence");
            check(value.auditStatus().get().equals("future-state"), "failed-rpc-unknown-audit-header-and-max-attempt.audit_status");
            check(!(value.unsupportedWireValue().isPresent()), "failed-rpc-unknown-audit-header-and-max-attempt.unsupported_wire_value.presence");
            check(value.auditAttemptSequence().isPresent(), "failed-rpc-unknown-audit-header-and-max-attempt.audit_attempt_sequence.presence");
            check(value.auditAttemptSequence().get() == Long.parseUnsignedLong("18446744073709551615"), "failed-rpc-unknown-audit-header-and-max-attempt.audit_attempt_sequence");
        }
        {
            Management.AuditAck value = new Management.AuditAck(new Management.AuditAckStatus(1), Optional.empty());
            check(value.status().value() == 1, "audit-durable-attempt-absent.status");
            check(!(value.attemptSequence().isPresent()), "audit-durable-attempt-absent.attempt_sequence.presence");
        }
        {
            Management.AuditAck value = new Management.AuditAck(new Management.AuditAckStatus(3), Optional.of(Long.parseUnsignedLong("0")));
            check(value.status().value() == 3, "audit-unavailable-attempt-zero.status");
            check(value.attemptSequence().isPresent(), "audit-unavailable-attempt-zero.attempt_sequence.presence");
            check(value.attemptSequence().get() == Long.parseUnsignedLong("0"), "audit-unavailable-attempt-zero.attempt_sequence");
        }
        {
            Management.AuditAck value = new Management.AuditAck(new Management.AuditAckStatus(4), Optional.empty());
            check(value.status().value() == 4, "audit-disabled-distinct-from-absence.status");
            check(!(value.attemptSequence().isPresent()), "audit-disabled-distinct-from-absence.attempt_sequence.presence");
        }
        {
            Management.PublicationRef value = new Management.PublicationRef("", "tenant-a");
            check(value.id().equals(""), "publication-reference-invalid-id.id");
            check(value.tenant().equals("tenant-a"), "publication-reference-invalid-id.tenant");
        }
        {
            Management.PublicationRef value = new Management.PublicationRef("publication:sha256:1111111111111111111111111111111111111111111111111111111111111111", "tenant-b");
            check(value.id().equals("publication:sha256:1111111111111111111111111111111111111111111111111111111111111111"), "publication-reference-tenant-scope.id");
            check(value.tenant().equals("tenant-b"), "publication-reference-tenant-scope.tenant");
        }
        {
            Management.PublicationIdentity value = new Management.PublicationIdentity(new Management.PublicationRef("publication:sha256:1111111111111111111111111111111111111111111111111111111111111111", "tenant-a"), "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", "sha256:1111111111111111111111111111111111111111111111111111111111111111");
            check(value.publication().id().equals("publication:sha256:1111111111111111111111111111111111111111111111111111111111111111"), "publication-original-package.publication.id");
            check(value.publication().tenant().equals("tenant-a"), "publication-original-package.publication.tenant");
            check(value.componentDigest().equals("sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"), "publication-original-package.component_digest");
            check(value.packageDigest().equals("sha256:1111111111111111111111111111111111111111111111111111111111111111"), "publication-original-package.package_digest");
        }
        {
            Management.PublicationIdentity value = new Management.PublicationIdentity(new Management.PublicationRef("publication:sha256:2222222222222222222222222222222222222222222222222222222222222222", "tenant-a"), "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", "sha256:2222222222222222222222222222222222222222222222222222222222222222");
            check(value.publication().id().equals("publication:sha256:2222222222222222222222222222222222222222222222222222222222222222"), "publication-corrected-package-same-component.publication.id");
            check(value.publication().tenant().equals("tenant-a"), "publication-corrected-package-same-component.publication.tenant");
            check(value.componentDigest().equals("sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"), "publication-corrected-package-same-component.component_digest");
            check(value.packageDigest().equals("sha256:2222222222222222222222222222222222222222222222222222222222222222"), "publication-corrected-package-same-component.package_digest");
        }
        {
            Management.PublicationIdentity value = new Management.PublicationIdentity(new Management.PublicationRef("publication:sha256:3333333333333333333333333333333333333333333333333333333333333333", "tenant-b"), "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", "sha256:2222222222222222222222222222222222222222222222222222222222222222");
            check(value.publication().id().equals("publication:sha256:3333333333333333333333333333333333333333333333333333333333333333"), "publication-other-tenant-same-package.publication.id");
            check(value.publication().tenant().equals("tenant-b"), "publication-other-tenant-same-package.publication.tenant");
            check(value.componentDigest().equals("sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"), "publication-other-tenant-same-package.component_digest");
            check(value.packageDigest().equals("sha256:2222222222222222222222222222222222222222222222222222222222222222"), "publication-other-tenant-same-package.package_digest");
        }
        {
            Management.InspectHttpTargetRequest value = new Management.InspectHttpTargetRequest("service-a", "latent:web/application@0.1.0", "handle", Optional.of("web"), Optional.of("revision-a"), Optional.of(new Management.PublicationRef("publication:sha256:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb", "tenant-a")), Optional.of("reviewed-key"), true, Long.parseUnsignedLong("30000"));
            check(value.service().equals("service-a"), "target-inspection-exact-bounded-publication-selector.service");
            check(value.contract().equals("latent:web/application@0.1.0"), "target-inspection-exact-bounded-publication-selector.contract");
            check(value.function().equals("handle"), "target-inspection-exact-bounded-publication-selector.function");
            check(value.route().isPresent(), "target-inspection-exact-bounded-publication-selector.route.presence");
            check(value.route().get().equals("web"), "target-inspection-exact-bounded-publication-selector.route");
            check(value.revisionId().isPresent(), "target-inspection-exact-bounded-publication-selector.revision_id.presence");
            check(value.revisionId().get().equals("revision-a"), "target-inspection-exact-bounded-publication-selector.revision_id");
            check(value.publication().isPresent(), "target-inspection-exact-bounded-publication-selector.publication.presence");
            check(value.publication().get().id().equals("publication:sha256:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"), "target-inspection-exact-bounded-publication-selector.publication.id");
            check(value.publication().get().tenant().equals("tenant-a"), "target-inspection-exact-bounded-publication-selector.publication.tenant");
            check(value.routingKey().isPresent(), "target-inspection-exact-bounded-publication-selector.routing_key.presence");
            check(value.routingKey().get().equals("reviewed-key"), "target-inspection-exact-bounded-publication-selector.routing_key");
            check(value.includePreparation() == true, "target-inspection-exact-bounded-publication-selector.include_preparation");
            check(value.maximumWaitMillis() == Long.parseUnsignedLong("30000"), "target-inspection-exact-bounded-publication-selector.maximum_wait_millis");
        }
        {
            Management.InspectHttpTargetResponse value = new Management.InspectHttpTargetResponse(Integer.parseUnsignedInt("1"), "tenant-a", "service-a", "latent:web/application@0.1.0", "handle", "web", new Management.TargetObservationState(1), Long.parseUnsignedLong("18446744073709551615"), Long.parseUnsignedLong("18446744073709551615"), Long.parseUnsignedLong("18446744073709551615"), Optional.of(Long.parseUnsignedLong("0")), List.of(new Management.TargetCandidate("deployment-a", Long.parseUnsignedLong("18446744073709551615"), "revision-a", "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", Optional.of(new Management.PublicationRef("publication:sha256:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb", "tenant-a")), Optional.of(new Management.PublicationRef("publication:sha256:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb", "tenant-a")), Optional.of("sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"), Optional.of(Long.parseUnsignedLong("18446744073709551615")), Integer.parseUnsignedInt("100"), true, true, true, List.of(new Management.TargetReason(1)), List.of(new Management.TargetDependency("latent:runtime/clocks@0.1.0", "configured-current", "eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee", Long.parseUnsignedLong("18446744073709551615"), Optional.of(new Management.TargetDependencyRevision("binding-a", "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", Long.parseUnsignedLong("18446744073709551615"))), List.of(new Management.TargetDependencyRevision("policy-a", "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", Long.parseUnsignedLong("0"))), "host-runtime-v1", "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa")), Optional.of(new Management.TargetPreparation(new Management.TargetPreparationState(1), Optional.empty(), Optional.of(new Management.DiagnosticProfile(2)), Optional.of("wasmtime-42"), Optional.of("blake3:cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc"), Optional.of("x86_64-unknown-linux-gnu"), Optional.of("baseline"), Optional.of("dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd"), Optional.of(Long.parseUnsignedLong("2")), Optional.of(Long.parseUnsignedLong("1")), Optional.of(Long.parseUnsignedLong("18446744073709551615")), Optional.of(Long.parseUnsignedLong("67108864")), Optional.of(Long.parseUnsignedLong("65536")), Optional.of(new Management.ResourceBudget(Long.parseUnsignedLong("18446744073709551615"), Long.parseUnsignedLong("18446744073709551615"), Integer.parseUnsignedInt("4294967295"), Integer.parseUnsignedInt("0"), Long.parseUnsignedLong("18446744073709551615"), Long.parseUnsignedLong("0"), Long.parseUnsignedLong("0"), Long.parseUnsignedLong("0"), Long.parseUnsignedLong("0"), Integer.parseUnsignedInt("0"), Optional.of(Long.parseUnsignedLong("0")))), List.of("latent:runtime/clocks@0.1.0"), List.of(new Management.PreparedTargetExport("latent:web/application@0.1.0", "handle")), List.of("examples:java-http-domain/types@1.0.0"))), Optional.of("capsule"), List.of(new Management.InspectedHttpBinding("trigger-a", Long.parseUnsignedLong("18446744073709551615"), Long.parseUnsignedLong("18446744073709551615"), "configured-current")))), Optional.of("revision-a"), false);
            check(value.schemaVersion() == Integer.parseUnsignedInt("1"), "target-inspection-ready-keeps-full-width-owner-identities.schema_version");
            check(value.tenant().equals("tenant-a"), "target-inspection-ready-keeps-full-width-owner-identities.tenant");
            check(value.service().equals("service-a"), "target-inspection-ready-keeps-full-width-owner-identities.service");
            check(value.contract().equals("latent:web/application@0.1.0"), "target-inspection-ready-keeps-full-width-owner-identities.contract");
            check(value.function().equals("handle"), "target-inspection-ready-keeps-full-width-owner-identities.function");
            check(value.route().equals("web"), "target-inspection-ready-keeps-full-width-owner-identities.route");
            check(value.state().value() == 1, "target-inspection-ready-keeps-full-width-owner-identities.state");
            check(value.catalogTransaction() == Long.parseUnsignedLong("18446744073709551615"), "target-inspection-ready-keeps-full-width-owner-identities.catalog_transaction");
            check(value.routeGeneration() == Long.parseUnsignedLong("18446744073709551615"), "target-inspection-ready-keeps-full-width-owner-identities.route_generation");
            check(value.bindingGeneration() == Long.parseUnsignedLong("18446744073709551615"), "target-inspection-ready-keeps-full-width-owner-identities.binding_generation");
            check(value.policyStoreGeneration().isPresent(), "target-inspection-ready-keeps-full-width-owner-identities.policy_store_generation.presence");
            check(value.policyStoreGeneration().get() == Long.parseUnsignedLong("0"), "target-inspection-ready-keeps-full-width-owner-identities.policy_store_generation");
            check(value.candidates().size() == 1, "target-inspection-ready-keeps-full-width-owner-identities.candidates.count");
            check(value.candidates().get(0).deploymentId().equals("deployment-a"), "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.deployment_id");
            check(value.candidates().get(0).deploymentGeneration() == Long.parseUnsignedLong("18446744073709551615"), "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.deployment_generation");
            check(value.candidates().get(0).revisionId().equals("revision-a"), "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.revision_id");
            check(value.candidates().get(0).componentDigest().equals("sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"), "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.component_digest");
            check(value.candidates().get(0).publication().isPresent(), "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.publication.presence");
            check(value.candidates().get(0).publication().get().id().equals("publication:sha256:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"), "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.publication.id");
            check(value.candidates().get(0).publication().get().tenant().equals("tenant-a"), "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.publication.tenant");
            check(value.candidates().get(0).requestedPublication().isPresent(), "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.requested_publication.presence");
            check(value.candidates().get(0).requestedPublication().get().id().equals("publication:sha256:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"), "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.requested_publication.id");
            check(value.candidates().get(0).requestedPublication().get().tenant().equals("tenant-a"), "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.requested_publication.tenant");
            check(value.candidates().get(0).packageDigest().isPresent(), "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.package_digest.presence");
            check(value.candidates().get(0).packageDigest().get().equals("sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"), "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.package_digest");
            check(value.candidates().get(0).publicationGeneration().isPresent(), "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.publication_generation.presence");
            check(value.candidates().get(0).publicationGeneration().get() == Long.parseUnsignedLong("18446744073709551615"), "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.publication_generation");
            check(value.candidates().get(0).routingWeight() == Integer.parseUnsignedInt("100"), "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.routing_weight");
            check(value.candidates().get(0).exportCompatible() == true, "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.export_compatible");
            check(value.candidates().get(0).httpCompatible() == true, "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.http_compatible");
            check(value.candidates().get(0).eligible() == true, "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.eligible");
            check(value.candidates().get(0).reasons().size() == 1, "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.reasons.count");
            check(value.candidates().get(0).reasons().get(0).value() == 1, "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.reasons.0");
            check(value.candidates().get(0).dependencies().size() == 1, "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.dependencies.count");
            check(value.candidates().get(0).dependencies().get(0).capability().equals("latent:runtime/clocks@0.1.0"), "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.dependencies.0.capability");
            check(value.candidates().get(0).dependencies().get(0).state().equals("configured-current"), "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.dependencies.0.state");
            check(value.candidates().get(0).dependencies().get(0).policyIdentityDigest().equals("eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee"), "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.dependencies.0.policy_identity_digest");
            check(value.candidates().get(0).dependencies().get(0).providerConfigurationEpoch() == Long.parseUnsignedLong("18446744073709551615"), "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.dependencies.0.provider_configuration_epoch");
            check(value.candidates().get(0).dependencies().get(0).binding().isPresent(), "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.dependencies.0.binding.presence");
            check(value.candidates().get(0).dependencies().get(0).binding().get().id().equals("binding-a"), "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.dependencies.0.binding.id");
            check(value.candidates().get(0).dependencies().get(0).binding().get().digest().equals("sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"), "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.dependencies.0.binding.digest");
            check(value.candidates().get(0).dependencies().get(0).binding().get().revision() == Long.parseUnsignedLong("18446744073709551615"), "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.dependencies.0.binding.revision");
            check(value.candidates().get(0).dependencies().get(0).policies().size() == 1, "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.dependencies.0.policies.count");
            check(value.candidates().get(0).dependencies().get(0).policies().get(0).id().equals("policy-a"), "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.dependencies.0.policies.0.id");
            check(value.candidates().get(0).dependencies().get(0).policies().get(0).digest().equals("sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"), "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.dependencies.0.policies.0.digest");
            check(value.candidates().get(0).dependencies().get(0).policies().get(0).revision() == Long.parseUnsignedLong("0"), "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.dependencies.0.policies.0.revision");
            check(value.candidates().get(0).dependencies().get(0).providerProfile().equals("host-runtime-v1"), "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.dependencies.0.provider_profile");
            check(value.candidates().get(0).dependencies().get(0).configurationDigest().equals("sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"), "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.dependencies.0.configuration_digest");
            check(value.candidates().get(0).preparation().isPresent(), "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.preparation.presence");
            check(value.candidates().get(0).preparation().get().state().value() == 1, "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.preparation.state");
            check(!(value.candidates().get(0).preparation().get().diagnostic().isPresent()), "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.preparation.diagnostic.presence");
            check(value.candidates().get(0).preparation().get().profile().isPresent(), "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.preparation.profile.presence");
            check(value.candidates().get(0).preparation().get().profile().get().value() == 2, "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.preparation.profile");
            check(value.candidates().get(0).preparation().get().engineVersion().isPresent(), "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.preparation.engine_version.presence");
            check(value.candidates().get(0).preparation().get().engineVersion().get().equals("wasmtime-42"), "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.preparation.engine_version");
            check(value.candidates().get(0).preparation().get().engineConfigurationDigest().isPresent(), "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.preparation.engine_configuration_digest.presence");
            check(value.candidates().get(0).preparation().get().engineConfigurationDigest().get().equals("blake3:cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc"), "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.preparation.engine_configuration_digest");
            check(value.candidates().get(0).preparation().get().targetTriple().isPresent(), "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.preparation.target_triple.presence");
            check(value.candidates().get(0).preparation().get().targetTriple().get().equals("x86_64-unknown-linux-gnu"), "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.preparation.target_triple");
            check(value.candidates().get(0).preparation().get().cpuFeatureSet().isPresent(), "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.preparation.cpu_feature_set.presence");
            check(value.candidates().get(0).preparation().get().cpuFeatureSet().get().equals("baseline"), "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.preparation.cpu_feature_set");
            check(value.candidates().get(0).preparation().get().sealedMetadataFingerprint().isPresent(), "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.preparation.sealed_metadata_fingerprint.presence");
            check(value.candidates().get(0).preparation().get().sealedMetadataFingerprint().get().equals("dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd"), "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.preparation.sealed_metadata_fingerprint");
            check(value.candidates().get(0).preparation().get().importCount().isPresent(), "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.preparation.import_count.presence");
            check(value.candidates().get(0).preparation().get().importCount().get() == Long.parseUnsignedLong("2"), "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.preparation.import_count");
            check(value.candidates().get(0).preparation().get().functionCount().isPresent(), "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.preparation.function_count.presence");
            check(value.candidates().get(0).preparation().get().functionCount().get() == Long.parseUnsignedLong("1"), "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.preparation.function_count");
            check(value.candidates().get(0).preparation().get().hostcallFuel().isPresent(), "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.preparation.hostcall_fuel.presence");
            check(value.candidates().get(0).preparation().get().hostcallFuel().get() == Long.parseUnsignedLong("18446744073709551615"), "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.preparation.hostcall_fuel");
            check(value.candidates().get(0).preparation().get().maximumLiftedBytes().isPresent(), "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.preparation.maximum_lifted_bytes.presence");
            check(value.candidates().get(0).preparation().get().maximumLiftedBytes().get() == Long.parseUnsignedLong("67108864"), "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.preparation.maximum_lifted_bytes");
            check(value.candidates().get(0).preparation().get().maximumTypeNodes().isPresent(), "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.preparation.maximum_type_nodes.presence");
            check(value.candidates().get(0).preparation().get().maximumTypeNodes().get() == Long.parseUnsignedLong("65536"), "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.preparation.maximum_type_nodes");
            check(value.candidates().get(0).preparation().get().declaredBudget().isPresent(), "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.preparation.declared_budget.presence");
            check(value.candidates().get(0).preparation().get().declaredBudget().get().cpuFuel() == Long.parseUnsignedLong("18446744073709551615"), "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.preparation.declared_budget.cpu_fuel");
            check(value.candidates().get(0).preparation().get().declaredBudget().get().memoryBytes() == Long.parseUnsignedLong("18446744073709551615"), "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.preparation.declared_budget.memory_bytes");
            check(value.candidates().get(0).preparation().get().declaredBudget().get().childCalls() == Integer.parseUnsignedInt("4294967295"), "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.preparation.declared_budget.child_calls");
            check(value.candidates().get(0).preparation().get().declaredBudget().get().outboundRequests() == Integer.parseUnsignedInt("0"), "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.preparation.declared_budget.outbound_requests");
            check(value.candidates().get(0).preparation().get().declaredBudget().get().stateReadBytes() == Long.parseUnsignedLong("18446744073709551615"), "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.preparation.declared_budget.state_read_bytes");
            check(value.candidates().get(0).preparation().get().declaredBudget().get().stateWriteBytes() == Long.parseUnsignedLong("0"), "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.preparation.declared_budget.state_write_bytes");
            check(value.candidates().get(0).preparation().get().declaredBudget().get().blobReadBytes() == Long.parseUnsignedLong("0"), "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.preparation.declared_budget.blob_read_bytes");
            check(value.candidates().get(0).preparation().get().declaredBudget().get().blobWriteBytes() == Long.parseUnsignedLong("0"), "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.preparation.declared_budget.blob_write_bytes");
            check(value.candidates().get(0).preparation().get().declaredBudget().get().logBytes() == Long.parseUnsignedLong("0"), "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.preparation.declared_budget.log_bytes");
            check(value.candidates().get(0).preparation().get().declaredBudget().get().effectCount() == Integer.parseUnsignedInt("0"), "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.preparation.declared_budget.effect_count");
            check(value.candidates().get(0).preparation().get().declaredBudget().get().wallTimeLimitMillis().isPresent(), "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.preparation.declared_budget.wall_time_limit_millis.presence");
            check(value.candidates().get(0).preparation().get().declaredBudget().get().wallTimeLimitMillis().get() == Long.parseUnsignedLong("0"), "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.preparation.declared_budget.wall_time_limit_millis");
            check(value.candidates().get(0).preparation().get().imports().size() == 1, "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.preparation.imports.count");
            check(value.candidates().get(0).preparation().get().imports().get(0).equals("latent:runtime/clocks@0.1.0"), "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.preparation.imports.0");
            check(value.candidates().get(0).preparation().get().exports().size() == 1, "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.preparation.exports.count");
            check(value.candidates().get(0).preparation().get().exports().get(0).contract().equals("latent:web/application@0.1.0"), "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.preparation.exports.0.contract");
            check(value.candidates().get(0).preparation().get().exports().get(0).function().equals("handle"), "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.preparation.exports.0.function");
            check(value.candidates().get(0).preparation().get().typeImports().size() == 1, "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.preparation.type_imports.count");
            check(value.candidates().get(0).preparation().get().typeImports().get(0).equals("examples:java-http-domain/types@1.0.0"), "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.preparation.type_imports.0");
            check(value.candidates().get(0).publicationKind().isPresent(), "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.publication_kind.presence");
            check(value.candidates().get(0).publicationKind().get().equals("capsule"), "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.publication_kind");
            check(value.candidates().get(0).httpBindings().size() == 1, "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.http_bindings.count");
            check(value.candidates().get(0).httpBindings().get(0).id().equals("trigger-a"), "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.http_bindings.0.id");
            check(value.candidates().get(0).httpBindings().get(0).generation() == Long.parseUnsignedLong("18446744073709551615"), "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.http_bindings.0.generation");
            check(value.candidates().get(0).httpBindings().get(0).selectedDeploymentGeneration() == Long.parseUnsignedLong("18446744073709551615"), "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.http_bindings.0.selected_deployment_generation");
            check(value.candidates().get(0).httpBindings().get(0).state().equals("configured-current"), "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.http_bindings.0.state");
            check(value.selectedRevisionId().isPresent(), "target-inspection-ready-keeps-full-width-owner-identities.selected_revision_id.presence");
            check(value.selectedRevisionId().get().equals("revision-a"), "target-inspection-ready-keeps-full-width-owner-identities.selected_revision_id");
            check(value.liveGrantsChecked() == false, "target-inspection-ready-keeps-full-width-owner-identities.live_grants_checked");
        }
        {
            Management.InspectHttpTargetResponse value = new Management.InspectHttpTargetResponse(Integer.parseUnsignedInt("1"), "tenant-a", "service-a", "domain:application/api@1.0.0", "get", "domain", new Management.TargetObservationState(777), Long.parseUnsignedLong("0"), Long.parseUnsignedLong("0"), Long.parseUnsignedLong("0"), Optional.empty(), List.of(new Management.TargetCandidate("deployment-a", Long.parseUnsignedLong("0"), "revision-a", "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", Optional.empty(), Optional.empty(), Optional.empty(), Optional.empty(), Integer.parseUnsignedInt("0"), false, false, false, List.of(new Management.TargetReason(-2147483648), new Management.TargetReason(778)), List.of(), Optional.of(new Management.TargetPreparation(new Management.TargetPreparationState(779), Optional.of(new Management.ActivationDiagnostic(Integer.parseUnsignedInt("1"), new Management.DiagnosticStage(780), new Management.DiagnosticReason(781), Optional.empty(), Optional.empty(), Optional.of(Long.parseUnsignedLong("0")), Optional.of(Long.parseUnsignedLong("18446744073709551615")), Optional.empty(), Optional.empty(), Optional.empty(), Optional.empty())), Optional.empty(), Optional.empty(), Optional.empty(), Optional.empty(), Optional.empty(), Optional.empty(), Optional.empty(), Optional.empty(), Optional.empty(), Optional.empty(), Optional.empty(), Optional.empty(), List.of(), List.of(), List.of())), Optional.empty(), List.of())), Optional.empty(), false);
            check(value.schemaVersion() == Integer.parseUnsignedInt("1"), "target-inspection-future-states-remain-descriptive.schema_version");
            check(value.tenant().equals("tenant-a"), "target-inspection-future-states-remain-descriptive.tenant");
            check(value.service().equals("service-a"), "target-inspection-future-states-remain-descriptive.service");
            check(value.contract().equals("domain:application/api@1.0.0"), "target-inspection-future-states-remain-descriptive.contract");
            check(value.function().equals("get"), "target-inspection-future-states-remain-descriptive.function");
            check(value.route().equals("domain"), "target-inspection-future-states-remain-descriptive.route");
            check(value.state().value() == 777, "target-inspection-future-states-remain-descriptive.state");
            check(value.catalogTransaction() == Long.parseUnsignedLong("0"), "target-inspection-future-states-remain-descriptive.catalog_transaction");
            check(value.routeGeneration() == Long.parseUnsignedLong("0"), "target-inspection-future-states-remain-descriptive.route_generation");
            check(value.bindingGeneration() == Long.parseUnsignedLong("0"), "target-inspection-future-states-remain-descriptive.binding_generation");
            check(!(value.policyStoreGeneration().isPresent()), "target-inspection-future-states-remain-descriptive.policy_store_generation.presence");
            check(value.candidates().size() == 1, "target-inspection-future-states-remain-descriptive.candidates.count");
            check(value.candidates().get(0).deploymentId().equals("deployment-a"), "target-inspection-future-states-remain-descriptive.candidates.0.deployment_id");
            check(value.candidates().get(0).deploymentGeneration() == Long.parseUnsignedLong("0"), "target-inspection-future-states-remain-descriptive.candidates.0.deployment_generation");
            check(value.candidates().get(0).revisionId().equals("revision-a"), "target-inspection-future-states-remain-descriptive.candidates.0.revision_id");
            check(value.candidates().get(0).componentDigest().equals("sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"), "target-inspection-future-states-remain-descriptive.candidates.0.component_digest");
            check(!(value.candidates().get(0).publication().isPresent()), "target-inspection-future-states-remain-descriptive.candidates.0.publication.presence");
            check(!(value.candidates().get(0).requestedPublication().isPresent()), "target-inspection-future-states-remain-descriptive.candidates.0.requested_publication.presence");
            check(!(value.candidates().get(0).packageDigest().isPresent()), "target-inspection-future-states-remain-descriptive.candidates.0.package_digest.presence");
            check(!(value.candidates().get(0).publicationGeneration().isPresent()), "target-inspection-future-states-remain-descriptive.candidates.0.publication_generation.presence");
            check(value.candidates().get(0).routingWeight() == Integer.parseUnsignedInt("0"), "target-inspection-future-states-remain-descriptive.candidates.0.routing_weight");
            check(value.candidates().get(0).exportCompatible() == false, "target-inspection-future-states-remain-descriptive.candidates.0.export_compatible");
            check(value.candidates().get(0).httpCompatible() == false, "target-inspection-future-states-remain-descriptive.candidates.0.http_compatible");
            check(value.candidates().get(0).eligible() == false, "target-inspection-future-states-remain-descriptive.candidates.0.eligible");
            check(value.candidates().get(0).reasons().size() == 2, "target-inspection-future-states-remain-descriptive.candidates.0.reasons.count");
            check(value.candidates().get(0).reasons().get(0).value() == -2147483648, "target-inspection-future-states-remain-descriptive.candidates.0.reasons.0");
            check(value.candidates().get(0).reasons().get(1).value() == 778, "target-inspection-future-states-remain-descriptive.candidates.0.reasons.1");
            check(value.candidates().get(0).dependencies().size() == 0, "target-inspection-future-states-remain-descriptive.candidates.0.dependencies.count");
            check(value.candidates().get(0).preparation().isPresent(), "target-inspection-future-states-remain-descriptive.candidates.0.preparation.presence");
            check(value.candidates().get(0).preparation().get().state().value() == 779, "target-inspection-future-states-remain-descriptive.candidates.0.preparation.state");
            check(value.candidates().get(0).preparation().get().diagnostic().isPresent(), "target-inspection-future-states-remain-descriptive.candidates.0.preparation.diagnostic.presence");
            check(value.candidates().get(0).preparation().get().diagnostic().get().schemaVersion() == Integer.parseUnsignedInt("1"), "target-inspection-future-states-remain-descriptive.candidates.0.preparation.diagnostic.schema_version");
            check(value.candidates().get(0).preparation().get().diagnostic().get().stage().value() == 780, "target-inspection-future-states-remain-descriptive.candidates.0.preparation.diagnostic.stage");
            check(value.candidates().get(0).preparation().get().diagnostic().get().reason().value() == 781, "target-inspection-future-states-remain-descriptive.candidates.0.preparation.diagnostic.reason");
            check(!(value.candidates().get(0).preparation().get().diagnostic().get().profile().isPresent()), "target-inspection-future-states-remain-descriptive.candidates.0.preparation.diagnostic.profile.presence");
            check(!(value.candidates().get(0).preparation().get().diagnostic().get().profileDigest().isPresent()), "target-inspection-future-states-remain-descriptive.candidates.0.preparation.diagnostic.profile_digest.presence");
            check(value.candidates().get(0).preparation().get().diagnostic().get().configuredBound().isPresent(), "target-inspection-future-states-remain-descriptive.candidates.0.preparation.diagnostic.configured_bound.presence");
            check(value.candidates().get(0).preparation().get().diagnostic().get().configuredBound().get() == Long.parseUnsignedLong("0"), "target-inspection-future-states-remain-descriptive.candidates.0.preparation.diagnostic.configured_bound");
            check(value.candidates().get(0).preparation().get().diagnostic().get().calculatedRequirement().isPresent(), "target-inspection-future-states-remain-descriptive.candidates.0.preparation.diagnostic.calculated_requirement.presence");
            check(value.candidates().get(0).preparation().get().diagnostic().get().calculatedRequirement().get() == Long.parseUnsignedLong("18446744073709551615"), "target-inspection-future-states-remain-descriptive.candidates.0.preparation.diagnostic.calculated_requirement");
            check(!(value.candidates().get(0).preparation().get().diagnostic().get().fixedBytes().isPresent()), "target-inspection-future-states-remain-descriptive.candidates.0.preparation.diagnostic.fixed_bytes.presence");
            check(!(value.candidates().get(0).preparation().get().diagnostic().get().liftingFuel().isPresent()), "target-inspection-future-states-remain-descriptive.candidates.0.preparation.diagnostic.lifting_fuel.presence");
            check(!(value.candidates().get(0).preparation().get().diagnostic().get().liftMultiplier().isPresent()), "target-inspection-future-states-remain-descriptive.candidates.0.preparation.diagnostic.lift_multiplier.presence");
            check(!(value.candidates().get(0).preparation().get().diagnostic().get().outstandingOwners().isPresent()), "target-inspection-future-states-remain-descriptive.candidates.0.preparation.diagnostic.outstanding_owners.presence");
            check(!(value.candidates().get(0).preparation().get().profile().isPresent()), "target-inspection-future-states-remain-descriptive.candidates.0.preparation.profile.presence");
            check(!(value.candidates().get(0).preparation().get().engineVersion().isPresent()), "target-inspection-future-states-remain-descriptive.candidates.0.preparation.engine_version.presence");
            check(!(value.candidates().get(0).preparation().get().engineConfigurationDigest().isPresent()), "target-inspection-future-states-remain-descriptive.candidates.0.preparation.engine_configuration_digest.presence");
            check(!(value.candidates().get(0).preparation().get().targetTriple().isPresent()), "target-inspection-future-states-remain-descriptive.candidates.0.preparation.target_triple.presence");
            check(!(value.candidates().get(0).preparation().get().cpuFeatureSet().isPresent()), "target-inspection-future-states-remain-descriptive.candidates.0.preparation.cpu_feature_set.presence");
            check(!(value.candidates().get(0).preparation().get().sealedMetadataFingerprint().isPresent()), "target-inspection-future-states-remain-descriptive.candidates.0.preparation.sealed_metadata_fingerprint.presence");
            check(!(value.candidates().get(0).preparation().get().importCount().isPresent()), "target-inspection-future-states-remain-descriptive.candidates.0.preparation.import_count.presence");
            check(!(value.candidates().get(0).preparation().get().functionCount().isPresent()), "target-inspection-future-states-remain-descriptive.candidates.0.preparation.function_count.presence");
            check(!(value.candidates().get(0).preparation().get().hostcallFuel().isPresent()), "target-inspection-future-states-remain-descriptive.candidates.0.preparation.hostcall_fuel.presence");
            check(!(value.candidates().get(0).preparation().get().maximumLiftedBytes().isPresent()), "target-inspection-future-states-remain-descriptive.candidates.0.preparation.maximum_lifted_bytes.presence");
            check(!(value.candidates().get(0).preparation().get().maximumTypeNodes().isPresent()), "target-inspection-future-states-remain-descriptive.candidates.0.preparation.maximum_type_nodes.presence");
            check(!(value.candidates().get(0).preparation().get().declaredBudget().isPresent()), "target-inspection-future-states-remain-descriptive.candidates.0.preparation.declared_budget.presence");
            check(value.candidates().get(0).preparation().get().imports().size() == 0, "target-inspection-future-states-remain-descriptive.candidates.0.preparation.imports.count");
            check(value.candidates().get(0).preparation().get().exports().size() == 0, "target-inspection-future-states-remain-descriptive.candidates.0.preparation.exports.count");
            check(value.candidates().get(0).preparation().get().typeImports().size() == 0, "target-inspection-future-states-remain-descriptive.candidates.0.preparation.type_imports.count");
            check(!(value.candidates().get(0).publicationKind().isPresent()), "target-inspection-future-states-remain-descriptive.candidates.0.publication_kind.presence");
            check(value.candidates().get(0).httpBindings().size() == 0, "target-inspection-future-states-remain-descriptive.candidates.0.http_bindings.count");
            check(!(value.selectedRevisionId().isPresent()), "target-inspection-future-states-remain-descriptive.selected_revision_id.presence");
            check(value.liveGrantsChecked() == false, "target-inspection-future-states-remain-descriptive.live_grants_checked");
        }
        {
            Management.InspectActivationTreeResponse value = new Management.InspectActivationTreeResponse(Integer.parseUnsignedInt("1"), List.of(new Management.ActivationTreeNode("original-command", Optional.empty(), "original-command", "running", Optional.empty(), Long.parseUnsignedLong("0"), Optional.empty(), "user", Optional.empty(), Optional.of(new Management.ResourceBudget(Long.parseUnsignedLong("0"), Long.parseUnsignedLong("0"), Integer.parseUnsignedInt("0"), Integer.parseUnsignedInt("0"), Long.parseUnsignedLong("0"), Long.parseUnsignedLong("18446744073709551615"), Long.parseUnsignedLong("0"), Long.parseUnsignedLong("0"), Long.parseUnsignedLong("0"), Integer.parseUnsignedInt("2"), Optional.empty())), Optional.empty(), false, "examples/aggregate", Long.parseUnsignedLong("1000"), Optional.of(new Management.TransactionStagingWitness(Integer.parseUnsignedInt("1"), Long.parseUnsignedLong("18446744073709551615"), "1111111111111111111111111111111111111111111111111111111111111111", "2222222222222222222222222222222222222222222222222222222222222222", "3333333333333333333333333333333333333333333333333333333333333333", "publication:sha256:4444444444444444444444444444444444444444444444444444444444444444", Integer.parseUnsignedInt("2"), Integer.parseUnsignedInt("2"), Long.parseUnsignedLong("18446744073709551615"), Long.parseUnsignedLong("18446744073709551615"))))), Optional.of(new Management.PageResponse(Optional.empty())), true, false, true);
            check(value.schemaVersion() == Integer.parseUnsignedInt("1"), "activation-tree-original-captured-intent-witness.schema_version");
            check(value.nodes().size() == 1, "activation-tree-original-captured-intent-witness.nodes.count");
            check(value.nodes().get(0).activationId().equals("original-command"), "activation-tree-original-captured-intent-witness.nodes.0.activation_id");
            check(!(value.nodes().get(0).parentActivationId().isPresent()), "activation-tree-original-captured-intent-witness.nodes.0.parent_activation_id.presence");
            check(value.nodes().get(0).rootActivationId().equals("original-command"), "activation-tree-original-captured-intent-witness.nodes.0.root_activation_id");
            check(value.nodes().get(0).phase().equals("running"), "activation-tree-original-captured-intent-witness.nodes.0.phase");
            check(!(value.nodes().get(0).terminalState().isPresent()), "activation-tree-original-captured-intent-witness.nodes.0.terminal_state.presence");
            check(value.nodes().get(0).lastUpdatedUnixMillis() == Long.parseUnsignedLong("0"), "activation-tree-original-captured-intent-witness.nodes.0.last_updated_unix_millis");
            check(!(value.nodes().get(0).diagnostic().isPresent()), "activation-tree-original-captured-intent-witness.nodes.0.diagnostic.presence");
            check(value.nodes().get(0).principalKind().equals("user"), "activation-tree-original-captured-intent-witness.nodes.0.principal_kind");
            check(!(value.nodes().get(0).callerService().isPresent()), "activation-tree-original-captured-intent-witness.nodes.0.caller_service.presence");
            check(value.nodes().get(0).grantedBudget().isPresent(), "activation-tree-original-captured-intent-witness.nodes.0.granted_budget.presence");
            check(value.nodes().get(0).grantedBudget().get().cpuFuel() == Long.parseUnsignedLong("0"), "activation-tree-original-captured-intent-witness.nodes.0.granted_budget.cpu_fuel");
            check(value.nodes().get(0).grantedBudget().get().memoryBytes() == Long.parseUnsignedLong("0"), "activation-tree-original-captured-intent-witness.nodes.0.granted_budget.memory_bytes");
            check(value.nodes().get(0).grantedBudget().get().childCalls() == Integer.parseUnsignedInt("0"), "activation-tree-original-captured-intent-witness.nodes.0.granted_budget.child_calls");
            check(value.nodes().get(0).grantedBudget().get().outboundRequests() == Integer.parseUnsignedInt("0"), "activation-tree-original-captured-intent-witness.nodes.0.granted_budget.outbound_requests");
            check(value.nodes().get(0).grantedBudget().get().stateReadBytes() == Long.parseUnsignedLong("0"), "activation-tree-original-captured-intent-witness.nodes.0.granted_budget.state_read_bytes");
            check(value.nodes().get(0).grantedBudget().get().stateWriteBytes() == Long.parseUnsignedLong("18446744073709551615"), "activation-tree-original-captured-intent-witness.nodes.0.granted_budget.state_write_bytes");
            check(value.nodes().get(0).grantedBudget().get().blobReadBytes() == Long.parseUnsignedLong("0"), "activation-tree-original-captured-intent-witness.nodes.0.granted_budget.blob_read_bytes");
            check(value.nodes().get(0).grantedBudget().get().blobWriteBytes() == Long.parseUnsignedLong("0"), "activation-tree-original-captured-intent-witness.nodes.0.granted_budget.blob_write_bytes");
            check(value.nodes().get(0).grantedBudget().get().logBytes() == Long.parseUnsignedLong("0"), "activation-tree-original-captured-intent-witness.nodes.0.granted_budget.log_bytes");
            check(value.nodes().get(0).grantedBudget().get().effectCount() == Integer.parseUnsignedInt("2"), "activation-tree-original-captured-intent-witness.nodes.0.granted_budget.effect_count");
            check(!(value.nodes().get(0).grantedBudget().get().wallTimeLimitMillis().isPresent()), "activation-tree-original-captured-intent-witness.nodes.0.granted_budget.wall_time_limit_millis.presence");
            check(!(value.nodes().get(0).effectiveDeadlineUnixMillis().isPresent()), "activation-tree-original-captured-intent-witness.nodes.0.effective_deadline_unix_millis.presence");
            check(value.nodes().get(0).diagnosticIsTerminal() == false, "activation-tree-original-captured-intent-witness.nodes.0.diagnostic_is_terminal");
            check(value.nodes().get(0).targetService().equals("examples/aggregate"), "activation-tree-original-captured-intent-witness.nodes.0.target_service");
            check(value.nodes().get(0).receivedAtUnixMillis() == Long.parseUnsignedLong("1000"), "activation-tree-original-captured-intent-witness.nodes.0.received_at_unix_millis");
            check(value.nodes().get(0).transactionStaging().isPresent(), "activation-tree-original-captured-intent-witness.nodes.0.transaction_staging.presence");
            check(value.nodes().get(0).transactionStaging().get().schemaVersion() == Integer.parseUnsignedInt("1"), "activation-tree-original-captured-intent-witness.nodes.0.transaction_staging.schema_version");
            check(value.nodes().get(0).transactionStaging().get().activationSerial() == Long.parseUnsignedLong("18446744073709551615"), "activation-tree-original-captured-intent-witness.nodes.0.transaction_staging.activation_serial");
            check(value.nodes().get(0).transactionStaging().get().commandId().equals("1111111111111111111111111111111111111111111111111111111111111111"), "activation-tree-original-captured-intent-witness.nodes.0.transaction_staging.command_id");
            check(value.nodes().get(0).transactionStaging().get().attemptId().equals("2222222222222222222222222222222222222222222222222222222222222222"), "activation-tree-original-captured-intent-witness.nodes.0.transaction_staging.attempt_id");
            check(value.nodes().get(0).transactionStaging().get().transactionId().equals("3333333333333333333333333333333333333333333333333333333333333333"), "activation-tree-original-captured-intent-witness.nodes.0.transaction_staging.transaction_id");
            check(value.nodes().get(0).transactionStaging().get().publicationId().equals("publication:sha256:4444444444444444444444444444444444444444444444444444444444444444"), "activation-tree-original-captured-intent-witness.nodes.0.transaction_staging.publication_id");
            check(value.nodes().get(0).transactionStaging().get().stagedMutations() == Integer.parseUnsignedInt("2"), "activation-tree-original-captured-intent-witness.nodes.0.transaction_staging.staged_mutations");
            check(value.nodes().get(0).transactionStaging().get().capturedIntents() == Integer.parseUnsignedInt("2"), "activation-tree-original-captured-intent-witness.nodes.0.transaction_staging.captured_intents");
            check(value.nodes().get(0).transactionStaging().get().stateWriteBytes() == Long.parseUnsignedLong("18446744073709551615"), "activation-tree-original-captured-intent-witness.nodes.0.transaction_staging.state_write_bytes");
            check(value.nodes().get(0).transactionStaging().get().observedAtUnixMillis() == Long.parseUnsignedLong("18446744073709551615"), "activation-tree-original-captured-intent-witness.nodes.0.transaction_staging.observed_at_unix_millis");
            check(value.page().isPresent(), "activation-tree-original-captured-intent-witness.page.presence");
            check(!(value.page().get().nextPageToken().isPresent()), "activation-tree-original-captured-intent-witness.page.next_page_token.presence");
            check(value.historyAvailable() == true, "activation-tree-original-captured-intent-witness.history_available");
            check(value.cursorExpired() == false, "activation-tree-original-captured-intent-witness.cursor_expired");
            check(value.retainedHistoryOnly() == true, "activation-tree-original-captured-intent-witness.retained_history_only");
        }
        check(Management.formatU64Decimal(Management.parseU64Decimal("0")).equals("0"), "uint64 roundtrip");
        check(Management.formatU64Decimal(Management.parseU64Decimal("9007199254740993")).equals("9007199254740993"), "uint64 roundtrip");
        check(Management.formatU64Decimal(Management.parseU64Decimal("9223372036854775808")).equals("9223372036854775808"), "uint64 roundtrip");
        check(Management.formatU64Decimal(Management.parseU64Decimal("18446744073709551615")).equals("18446744073709551615"), "uint64 roundtrip");
        try { Management.parseU64Decimal("18446744073709551616"); throw new AssertionError("uint64 rejected"); } catch (NumberFormatException expected) { }
        try { Management.parseU64Decimal("-1"); throw new AssertionError("uint64 rejected"); } catch (NumberFormatException expected) { }
        try { Management.parseU64Decimal("+1"); throw new AssertionError("uint64 rejected"); } catch (NumberFormatException expected) { }
        try { Management.parseU64Decimal("01"); throw new AssertionError("uint64 rejected"); } catch (NumberFormatException expected) { }
        try { Management.parseU64Decimal(" 1"); throw new AssertionError("uint64 rejected"); } catch (NumberFormatException expected) { }
        try { Management.parseU64Decimal("1 "); throw new AssertionError("uint64 rejected"); } catch (NumberFormatException expected) { }
        try { Management.parseU64Decimal("1.0"); throw new AssertionError("uint64 rejected"); } catch (NumberFormatException expected) { }
        try { Management.parseU64Decimal("1e3"); throw new AssertionError("uint64 rejected"); } catch (NumberFormatException expected) { }
        try { Management.parseU64Decimal(""); throw new AssertionError("uint64 rejected"); } catch (NumberFormatException expected) { }
        try { Management.parseU64Decimal("1\000"); throw new AssertionError("uint64 rejected"); } catch (NumberFormatException expected) { }
        try { Management.parseU64Decimal("1\n"); throw new AssertionError("uint64 rejected"); } catch (NumberFormatException expected) { }
        try { Management.parseU64Decimal("1\r\n"); throw new AssertionError("uint64 rejected"); } catch (NumberFormatException expected) { }
        System.out.println("shared profile vectors: 84");
    }
}
