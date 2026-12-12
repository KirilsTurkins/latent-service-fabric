using Profile = Latent.Sdk.Profile;

namespace Latent.Sdk.SemanticTests;

internal static class ProfileVectors
{
    private static void Check(bool value, string message)
    {
        if (!value) throw new InvalidOperationException(message);
    }

    private static void Rejects(Action action)
    {
        try { action(); }
        catch (FormatException) { return; }
        catch (OverflowException) { return; }
        throw new InvalidOperationException("uint64 input must be rejected");
    }

    internal static void Run()
    {
        {
            var value = new Profile.ActivationDiagnostic(1U, new Profile.DiagnosticStage(7), new Profile.DiagnosticReason(27), null, null, 0UL, 9UL, null, null, null, new Profile.RuntimeOwnerCounts(2U, 1U, 1U, 2U, 1U, 1U, 1U));
            Check(value.SchemaVersion == 1U, "diagnostic-original-outstanding-runtime-owners.schema_version");
            Check(value.Stage.Value == 7, "diagnostic-original-outstanding-runtime-owners.stage");
            Check(value.Reason.Value == 27, "diagnostic-original-outstanding-runtime-owners.reason");
            Check(!(value.Profile is not null), "diagnostic-original-outstanding-runtime-owners.profile.presence");
            Check(!(value.ProfileDigest is not null), "diagnostic-original-outstanding-runtime-owners.profile_digest.presence");
            Check(value.ConfiguredBound is not null, "diagnostic-original-outstanding-runtime-owners.configured_bound.presence");
            Check(value.ConfiguredBound!.Value == 0UL, "diagnostic-original-outstanding-runtime-owners.configured_bound");
            Check(value.CalculatedRequirement is not null, "diagnostic-original-outstanding-runtime-owners.calculated_requirement.presence");
            Check(value.CalculatedRequirement!.Value == 9UL, "diagnostic-original-outstanding-runtime-owners.calculated_requirement");
            Check(!(value.FixedBytes is not null), "diagnostic-original-outstanding-runtime-owners.fixed_bytes.presence");
            Check(!(value.LiftingFuel is not null), "diagnostic-original-outstanding-runtime-owners.lifting_fuel.presence");
            Check(!(value.LiftMultiplier is not null), "diagnostic-original-outstanding-runtime-owners.lift_multiplier.presence");
            Check(value.OutstandingOwners is not null, "diagnostic-original-outstanding-runtime-owners.outstanding_owners.presence");
            Check(value.OutstandingOwners!.Tasks == 2U, "diagnostic-original-outstanding-runtime-owners.outstanding_owners.tasks");
            Check(value.OutstandingOwners!.Executors == 1U, "diagnostic-original-outstanding-runtime-owners.outstanding_owners.executors");
            Check(value.OutstandingOwners!.QueuedWork == 1U, "diagnostic-original-outstanding-runtime-owners.outstanding_owners.queued_work");
            Check(value.OutstandingOwners!.Waits == 2U, "diagnostic-original-outstanding-runtime-owners.outstanding_owners.waits");
            Check(value.OutstandingOwners!.Timers == 1U, "diagnostic-original-outstanding-runtime-owners.outstanding_owners.timers");
            Check(value.OutstandingOwners!.Results == 1U, "diagnostic-original-outstanding-runtime-owners.outstanding_owners.results");
            Check(value.OutstandingOwners!.Native == 1U, "diagnostic-original-outstanding-runtime-owners.outstanding_owners.native");
        }
        {
            var value = new Profile.ActivationDiagnostic(1U, new Profile.DiagnosticStage(3), new Profile.DiagnosticReason(1), null, null, null, null, null, null, null, null);
            Check(value.SchemaVersion == 1U, "diagnostic-absent-profile-and-bound.schema_version");
            Check(value.Stage.Value == 3, "diagnostic-absent-profile-and-bound.stage");
            Check(value.Reason.Value == 1, "diagnostic-absent-profile-and-bound.reason");
            Check(!(value.Profile is not null), "diagnostic-absent-profile-and-bound.profile.presence");
            Check(!(value.ProfileDigest is not null), "diagnostic-absent-profile-and-bound.profile_digest.presence");
            Check(!(value.ConfiguredBound is not null), "diagnostic-absent-profile-and-bound.configured_bound.presence");
            Check(!(value.CalculatedRequirement is not null), "diagnostic-absent-profile-and-bound.calculated_requirement.presence");
            Check(!(value.FixedBytes is not null), "diagnostic-absent-profile-and-bound.fixed_bytes.presence");
            Check(!(value.LiftingFuel is not null), "diagnostic-absent-profile-and-bound.lifting_fuel.presence");
            Check(!(value.LiftMultiplier is not null), "diagnostic-absent-profile-and-bound.lift_multiplier.presence");
            Check(!(value.OutstandingOwners is not null), "diagnostic-absent-profile-and-bound.outstanding_owners.presence");
        }
        {
            var value = new Profile.ActivationDiagnostic(1U, new Profile.DiagnosticStage(2147483647), new Profile.DiagnosticReason(-1), new Profile.DiagnosticProfile(999), "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", 0UL, 18446744073709551615UL, 9223372036854775808UL, 0UL, 18446744073709551615UL, null);
            Check(value.SchemaVersion == 1U, "diagnostic-unknown-enums-and-present-zero.schema_version");
            Check(value.Stage.Value == 2147483647, "diagnostic-unknown-enums-and-present-zero.stage");
            Check(value.Reason.Value == -1, "diagnostic-unknown-enums-and-present-zero.reason");
            Check(value.Profile is not null, "diagnostic-unknown-enums-and-present-zero.profile.presence");
            Check(value.Profile!.Value.Value == 999, "diagnostic-unknown-enums-and-present-zero.profile");
            Check(value.ProfileDigest is not null, "diagnostic-unknown-enums-and-present-zero.profile_digest.presence");
            Check(value.ProfileDigest! == "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", "diagnostic-unknown-enums-and-present-zero.profile_digest");
            Check(value.ConfiguredBound is not null, "diagnostic-unknown-enums-and-present-zero.configured_bound.presence");
            Check(value.ConfiguredBound!.Value == 0UL, "diagnostic-unknown-enums-and-present-zero.configured_bound");
            Check(value.CalculatedRequirement is not null, "diagnostic-unknown-enums-and-present-zero.calculated_requirement.presence");
            Check(value.CalculatedRequirement!.Value == 18446744073709551615UL, "diagnostic-unknown-enums-and-present-zero.calculated_requirement");
            Check(value.FixedBytes is not null, "diagnostic-unknown-enums-and-present-zero.fixed_bytes.presence");
            Check(value.FixedBytes!.Value == 9223372036854775808UL, "diagnostic-unknown-enums-and-present-zero.fixed_bytes");
            Check(value.LiftingFuel is not null, "diagnostic-unknown-enums-and-present-zero.lifting_fuel.presence");
            Check(value.LiftingFuel!.Value == 0UL, "diagnostic-unknown-enums-and-present-zero.lifting_fuel");
            Check(value.LiftMultiplier is not null, "diagnostic-unknown-enums-and-present-zero.lift_multiplier.presence");
            Check(value.LiftMultiplier!.Value == 18446744073709551615UL, "diagnostic-unknown-enums-and-present-zero.lift_multiplier");
            Check(!(value.OutstandingOwners is not null), "diagnostic-unknown-enums-and-present-zero.outstanding_owners.presence");
        }
        {
            var value = new Profile.InspectActivationTreeRequest("activation-a", null, null, null);
            Check(value.ActivationId == "activation-a", "activation-tree-default-page.activation_id");
            Check(!(value.Page is not null), "activation-tree-default-page.page.presence");
            Check(!(value.Service is not null), "activation-tree-default-page.service.presence");
            Check(!(value.FromUnixMillis is not null), "activation-tree-default-page.from_unix_millis.presence");
        }
        {
            var value = new Profile.InspectActivationTreeRequest("", new Profile.PageRequest(128U, null), "examples/java-http-adapter", 18446744073709551615UL);
            Check(value.ActivationId == "", "activation-roots-service-time-selector.activation_id");
            Check(value.Page is not null, "activation-roots-service-time-selector.page.presence");
            Check(value.Page!.PageSize == 128U, "activation-roots-service-time-selector.page.page_size");
            Check(!(value.Page!.PageToken is not null), "activation-roots-service-time-selector.page.page_token.presence");
            Check(value.Service is not null, "activation-roots-service-time-selector.service.presence");
            Check(value.Service! == "examples/java-http-adapter", "activation-roots-service-time-selector.service");
            Check(value.FromUnixMillis is not null, "activation-roots-service-time-selector.from_unix_millis.presence");
            Check(value.FromUnixMillis!.Value == 18446744073709551615UL, "activation-roots-service-time-selector.from_unix_millis");
        }
        {
            var value = new Profile.InspectActivationTreeResponse(1U, new Profile.ActivationTreeNode[] {new Profile.ActivationTreeNode("host-generated-root", null, "host-generated-root", "running", null, 0UL, null, "trigger", null, null, null, false, "examples/java-http-adapter", 18446744073709551615UL, null)}, new Profile.PageResponse(null), true, false, true);
            Check(value.SchemaVersion == 1U, "activation-root-real-ingress-identity.schema_version");
            Check(value.Nodes.Count == 1, "activation-root-real-ingress-identity.nodes.count");
            Check(value.Nodes[0].ActivationId == "host-generated-root", "activation-root-real-ingress-identity.nodes.0.activation_id");
            Check(!(value.Nodes[0].ParentActivationId is not null), "activation-root-real-ingress-identity.nodes.0.parent_activation_id.presence");
            Check(value.Nodes[0].RootActivationId == "host-generated-root", "activation-root-real-ingress-identity.nodes.0.root_activation_id");
            Check(value.Nodes[0].Phase == "running", "activation-root-real-ingress-identity.nodes.0.phase");
            Check(!(value.Nodes[0].TerminalState is not null), "activation-root-real-ingress-identity.nodes.0.terminal_state.presence");
            Check(value.Nodes[0].LastUpdatedUnixMillis == 0UL, "activation-root-real-ingress-identity.nodes.0.last_updated_unix_millis");
            Check(!(value.Nodes[0].Diagnostic is not null), "activation-root-real-ingress-identity.nodes.0.diagnostic.presence");
            Check(value.Nodes[0].PrincipalKind == "trigger", "activation-root-real-ingress-identity.nodes.0.principal_kind");
            Check(!(value.Nodes[0].CallerService is not null), "activation-root-real-ingress-identity.nodes.0.caller_service.presence");
            Check(!(value.Nodes[0].GrantedBudget is not null), "activation-root-real-ingress-identity.nodes.0.granted_budget.presence");
            Check(!(value.Nodes[0].EffectiveDeadlineUnixMillis is not null), "activation-root-real-ingress-identity.nodes.0.effective_deadline_unix_millis.presence");
            Check(value.Nodes[0].DiagnosticIsTerminal == false, "activation-root-real-ingress-identity.nodes.0.diagnostic_is_terminal");
            Check(value.Nodes[0].TargetService == "examples/java-http-adapter", "activation-root-real-ingress-identity.nodes.0.target_service");
            Check(value.Nodes[0].ReceivedAtUnixMillis == 18446744073709551615UL, "activation-root-real-ingress-identity.nodes.0.received_at_unix_millis");
            Check(!(value.Nodes[0].TransactionStaging is not null), "activation-root-real-ingress-identity.nodes.0.transaction_staging.presence");
            Check(value.Page is not null, "activation-root-real-ingress-identity.page.presence");
            Check(!(value.Page!.NextPageToken is not null), "activation-root-real-ingress-identity.page.next_page_token.presence");
            Check(value.HistoryAvailable == true, "activation-root-real-ingress-identity.history_available");
            Check(value.CursorExpired == false, "activation-root-real-ingress-identity.cursor_expired");
            Check(value.RetainedHistoryOnly == true, "activation-root-real-ingress-identity.retained_history_only");
        }
        {
            var value = new Profile.InspectActivationTreeResponse(1U, new Profile.ActivationTreeNode[] {}, new Profile.PageResponse(null), false, true, true);
            Check(value.SchemaVersion == 1U, "activation-tree-expired-is-not-absence-proof.schema_version");
            Check(value.Nodes.Count == 0, "activation-tree-expired-is-not-absence-proof.nodes.count");
            Check(value.Page is not null, "activation-tree-expired-is-not-absence-proof.page.presence");
            Check(!(value.Page!.NextPageToken is not null), "activation-tree-expired-is-not-absence-proof.page.next_page_token.presence");
            Check(value.HistoryAvailable == false, "activation-tree-expired-is-not-absence-proof.history_available");
            Check(value.CursorExpired == true, "activation-tree-expired-is-not-absence-proof.cursor_expired");
            Check(value.RetainedHistoryOnly == true, "activation-tree-expired-is-not-absence-proof.retained_history_only");
        }
        {
            var value = new Profile.InspectActivationTreeResponse(1U, new Profile.ActivationTreeNode[] {new Profile.ActivationTreeNode("child-a", "root-a", "root-a", "received", "resource_exhausted", 18446744073709551615UL, new Profile.ActivationDiagnostic(1U, new Profile.DiagnosticStage(3), new Profile.DiagnosticReason(1), new Profile.DiagnosticProfile(1), null, 16777216UL, 67108864UL, null, null, null, null), "service", "adapter", null, null, true, "", 0UL, null)}, new Profile.PageResponse("opaque-scoped-cursor"), true, false, true);
            Check(value.SchemaVersion == 1U, "activation-tree-failed-preparation-before-guest.schema_version");
            Check(value.Nodes.Count == 1, "activation-tree-failed-preparation-before-guest.nodes.count");
            Check(value.Nodes[0].ActivationId == "child-a", "activation-tree-failed-preparation-before-guest.nodes.0.activation_id");
            Check(value.Nodes[0].ParentActivationId is not null, "activation-tree-failed-preparation-before-guest.nodes.0.parent_activation_id.presence");
            Check(value.Nodes[0].ParentActivationId! == "root-a", "activation-tree-failed-preparation-before-guest.nodes.0.parent_activation_id");
            Check(value.Nodes[0].RootActivationId == "root-a", "activation-tree-failed-preparation-before-guest.nodes.0.root_activation_id");
            Check(value.Nodes[0].Phase == "received", "activation-tree-failed-preparation-before-guest.nodes.0.phase");
            Check(value.Nodes[0].TerminalState is not null, "activation-tree-failed-preparation-before-guest.nodes.0.terminal_state.presence");
            Check(value.Nodes[0].TerminalState! == "resource_exhausted", "activation-tree-failed-preparation-before-guest.nodes.0.terminal_state");
            Check(value.Nodes[0].LastUpdatedUnixMillis == 18446744073709551615UL, "activation-tree-failed-preparation-before-guest.nodes.0.last_updated_unix_millis");
            Check(value.Nodes[0].Diagnostic is not null, "activation-tree-failed-preparation-before-guest.nodes.0.diagnostic.presence");
            Check(value.Nodes[0].Diagnostic!.SchemaVersion == 1U, "activation-tree-failed-preparation-before-guest.nodes.0.diagnostic.schema_version");
            Check(value.Nodes[0].Diagnostic!.Stage.Value == 3, "activation-tree-failed-preparation-before-guest.nodes.0.diagnostic.stage");
            Check(value.Nodes[0].Diagnostic!.Reason.Value == 1, "activation-tree-failed-preparation-before-guest.nodes.0.diagnostic.reason");
            Check(value.Nodes[0].Diagnostic!.Profile is not null, "activation-tree-failed-preparation-before-guest.nodes.0.diagnostic.profile.presence");
            Check(value.Nodes[0].Diagnostic!.Profile!.Value.Value == 1, "activation-tree-failed-preparation-before-guest.nodes.0.diagnostic.profile");
            Check(!(value.Nodes[0].Diagnostic!.ProfileDigest is not null), "activation-tree-failed-preparation-before-guest.nodes.0.diagnostic.profile_digest.presence");
            Check(value.Nodes[0].Diagnostic!.ConfiguredBound is not null, "activation-tree-failed-preparation-before-guest.nodes.0.diagnostic.configured_bound.presence");
            Check(value.Nodes[0].Diagnostic!.ConfiguredBound!.Value == 16777216UL, "activation-tree-failed-preparation-before-guest.nodes.0.diagnostic.configured_bound");
            Check(value.Nodes[0].Diagnostic!.CalculatedRequirement is not null, "activation-tree-failed-preparation-before-guest.nodes.0.diagnostic.calculated_requirement.presence");
            Check(value.Nodes[0].Diagnostic!.CalculatedRequirement!.Value == 67108864UL, "activation-tree-failed-preparation-before-guest.nodes.0.diagnostic.calculated_requirement");
            Check(!(value.Nodes[0].Diagnostic!.FixedBytes is not null), "activation-tree-failed-preparation-before-guest.nodes.0.diagnostic.fixed_bytes.presence");
            Check(!(value.Nodes[0].Diagnostic!.LiftingFuel is not null), "activation-tree-failed-preparation-before-guest.nodes.0.diagnostic.lifting_fuel.presence");
            Check(!(value.Nodes[0].Diagnostic!.LiftMultiplier is not null), "activation-tree-failed-preparation-before-guest.nodes.0.diagnostic.lift_multiplier.presence");
            Check(!(value.Nodes[0].Diagnostic!.OutstandingOwners is not null), "activation-tree-failed-preparation-before-guest.nodes.0.diagnostic.outstanding_owners.presence");
            Check(value.Nodes[0].PrincipalKind == "service", "activation-tree-failed-preparation-before-guest.nodes.0.principal_kind");
            Check(value.Nodes[0].CallerService is not null, "activation-tree-failed-preparation-before-guest.nodes.0.caller_service.presence");
            Check(value.Nodes[0].CallerService! == "adapter", "activation-tree-failed-preparation-before-guest.nodes.0.caller_service");
            Check(!(value.Nodes[0].GrantedBudget is not null), "activation-tree-failed-preparation-before-guest.nodes.0.granted_budget.presence");
            Check(!(value.Nodes[0].EffectiveDeadlineUnixMillis is not null), "activation-tree-failed-preparation-before-guest.nodes.0.effective_deadline_unix_millis.presence");
            Check(value.Nodes[0].DiagnosticIsTerminal == true, "activation-tree-failed-preparation-before-guest.nodes.0.diagnostic_is_terminal");
            Check(value.Nodes[0].TargetService == "", "activation-tree-failed-preparation-before-guest.nodes.0.target_service");
            Check(value.Nodes[0].ReceivedAtUnixMillis == 0UL, "activation-tree-failed-preparation-before-guest.nodes.0.received_at_unix_millis");
            Check(!(value.Nodes[0].TransactionStaging is not null), "activation-tree-failed-preparation-before-guest.nodes.0.transaction_staging.presence");
            Check(value.Page is not null, "activation-tree-failed-preparation-before-guest.page.presence");
            Check(value.Page!.NextPageToken is not null, "activation-tree-failed-preparation-before-guest.page.next_page_token.presence");
            Check(value.Page!.NextPageToken! == "opaque-scoped-cursor", "activation-tree-failed-preparation-before-guest.page.next_page_token");
            Check(value.HistoryAvailable == true, "activation-tree-failed-preparation-before-guest.history_available");
            Check(value.CursorExpired == false, "activation-tree-failed-preparation-before-guest.cursor_expired");
            Check(value.RetainedHistoryOnly == true, "activation-tree-failed-preparation-before-guest.retained_history_only");
        }
        {
            var value = new Profile.InvokeRequest(null, null, null, new Profile.InvocationTarget("tenant-a", "echo", "example:echo/api@1.0.0", "echo", null), new byte[]{0, 1, 2, 255}, "application/octet-stream", null, 0U, null, new Profile.ResourceBudget(18446744073709551615UL, 9223372036854775808UL, 0U, 0U, 0UL, 0UL, 0UL, 0UL, 0UL, 0U, null), new Dictionary<string, string> {{"trace", "redacted"}});
            Check(!(value.ActivationId is not null), "invoke-absent-identity-and-deadlines.activation_id.presence");
            Check(!(value.ParentActivationId is not null), "invoke-absent-identity-and-deadlines.parent_activation_id.presence");
            Check(!(value.RootActivationId is not null), "invoke-absent-identity-and-deadlines.root_activation_id.presence");
            Check(value.Target is not null, "invoke-absent-identity-and-deadlines.target.presence");
            Check(value.Target!.Tenant == "tenant-a", "invoke-absent-identity-and-deadlines.target.tenant");
            Check(value.Target!.Service == "echo", "invoke-absent-identity-and-deadlines.target.service");
            Check(value.Target!.Contract == "example:echo/api@1.0.0", "invoke-absent-identity-and-deadlines.target.contract");
            Check(value.Target!.Function == "echo", "invoke-absent-identity-and-deadlines.target.function");
            Check(!(value.Target!.Route is not null), "invoke-absent-identity-and-deadlines.target.route.presence");
            Check(value.Payload.Length == 4, "invoke-absent-identity-and-deadlines.payload.length");
            Check(value.Payload.Span[0] == 0, "invoke-absent-identity-and-deadlines.payload.0");
            Check(value.Payload.Span[1] == 1, "invoke-absent-identity-and-deadlines.payload.1");
            Check(value.Payload.Span[2] == 2, "invoke-absent-identity-and-deadlines.payload.2");
            Check(value.Payload.Span[3] == 255, "invoke-absent-identity-and-deadlines.payload.3");
            Check(value.MediaType == "application/octet-stream", "invoke-absent-identity-and-deadlines.media_type");
            Check(!(value.DeadlineUnixMillis is not null), "invoke-absent-identity-and-deadlines.deadline_unix_millis.presence");
            Check(value.Priority == 0U, "invoke-absent-identity-and-deadlines.priority");
            Check(!(value.IdempotencyKey is not null), "invoke-absent-identity-and-deadlines.idempotency_key.presence");
            Check(value.Budget is not null, "invoke-absent-identity-and-deadlines.budget.presence");
            Check(value.Budget!.CpuFuel == 18446744073709551615UL, "invoke-absent-identity-and-deadlines.budget.cpu_fuel");
            Check(value.Budget!.MemoryBytes == 9223372036854775808UL, "invoke-absent-identity-and-deadlines.budget.memory_bytes");
            Check(value.Budget!.ChildCalls == 0U, "invoke-absent-identity-and-deadlines.budget.child_calls");
            Check(value.Budget!.OutboundRequests == 0U, "invoke-absent-identity-and-deadlines.budget.outbound_requests");
            Check(value.Budget!.StateReadBytes == 0UL, "invoke-absent-identity-and-deadlines.budget.state_read_bytes");
            Check(value.Budget!.StateWriteBytes == 0UL, "invoke-absent-identity-and-deadlines.budget.state_write_bytes");
            Check(value.Budget!.BlobReadBytes == 0UL, "invoke-absent-identity-and-deadlines.budget.blob_read_bytes");
            Check(value.Budget!.BlobWriteBytes == 0UL, "invoke-absent-identity-and-deadlines.budget.blob_write_bytes");
            Check(value.Budget!.LogBytes == 0UL, "invoke-absent-identity-and-deadlines.budget.log_bytes");
            Check(value.Budget!.EffectCount == 0U, "invoke-absent-identity-and-deadlines.budget.effect_count");
            Check(!(value.Budget!.WallTimeLimitMillis is not null), "invoke-absent-identity-and-deadlines.budget.wall_time_limit_millis.presence");
            Check(value.Metadata.Count == 1, "invoke-absent-identity-and-deadlines.metadata.count");
            Check(value.Metadata["trace"] == "redacted", "invoke-absent-identity-and-deadlines.metadata.0");
        }
        {
            var value = new Profile.InvokeRequest("", "parent-a", "", new Profile.InvocationTarget("", "", "", "", ""), new byte[]{}, "", 0UL, 0U, "", new Profile.ResourceBudget(0UL, 0UL, 0U, 0U, 0UL, 0UL, 0UL, 0UL, 0UL, 0U, 0UL), new Dictionary<string, string> {});
            Check(value.ActivationId is not null, "invoke-present-invalid-and-zero-not-absence.activation_id.presence");
            Check(value.ActivationId! == "", "invoke-present-invalid-and-zero-not-absence.activation_id");
            Check(value.ParentActivationId is not null, "invoke-present-invalid-and-zero-not-absence.parent_activation_id.presence");
            Check(value.ParentActivationId! == "parent-a", "invoke-present-invalid-and-zero-not-absence.parent_activation_id");
            Check(value.RootActivationId is not null, "invoke-present-invalid-and-zero-not-absence.root_activation_id.presence");
            Check(value.RootActivationId! == "", "invoke-present-invalid-and-zero-not-absence.root_activation_id");
            Check(value.Target is not null, "invoke-present-invalid-and-zero-not-absence.target.presence");
            Check(value.Target!.Tenant == "", "invoke-present-invalid-and-zero-not-absence.target.tenant");
            Check(value.Target!.Service == "", "invoke-present-invalid-and-zero-not-absence.target.service");
            Check(value.Target!.Contract == "", "invoke-present-invalid-and-zero-not-absence.target.contract");
            Check(value.Target!.Function == "", "invoke-present-invalid-and-zero-not-absence.target.function");
            Check(value.Target!.Route is not null, "invoke-present-invalid-and-zero-not-absence.target.route.presence");
            Check(value.Target!.Route! == "", "invoke-present-invalid-and-zero-not-absence.target.route");
            Check(value.Payload.Length == 0, "invoke-present-invalid-and-zero-not-absence.payload.length");
            Check(value.MediaType == "", "invoke-present-invalid-and-zero-not-absence.media_type");
            Check(value.DeadlineUnixMillis is not null, "invoke-present-invalid-and-zero-not-absence.deadline_unix_millis.presence");
            Check(value.DeadlineUnixMillis!.Value == 0UL, "invoke-present-invalid-and-zero-not-absence.deadline_unix_millis");
            Check(value.Priority == 0U, "invoke-present-invalid-and-zero-not-absence.priority");
            Check(value.IdempotencyKey is not null, "invoke-present-invalid-and-zero-not-absence.idempotency_key.presence");
            Check(value.IdempotencyKey! == "", "invoke-present-invalid-and-zero-not-absence.idempotency_key");
            Check(value.Budget is not null, "invoke-present-invalid-and-zero-not-absence.budget.presence");
            Check(value.Budget!.CpuFuel == 0UL, "invoke-present-invalid-and-zero-not-absence.budget.cpu_fuel");
            Check(value.Budget!.MemoryBytes == 0UL, "invoke-present-invalid-and-zero-not-absence.budget.memory_bytes");
            Check(value.Budget!.ChildCalls == 0U, "invoke-present-invalid-and-zero-not-absence.budget.child_calls");
            Check(value.Budget!.OutboundRequests == 0U, "invoke-present-invalid-and-zero-not-absence.budget.outbound_requests");
            Check(value.Budget!.StateReadBytes == 0UL, "invoke-present-invalid-and-zero-not-absence.budget.state_read_bytes");
            Check(value.Budget!.StateWriteBytes == 0UL, "invoke-present-invalid-and-zero-not-absence.budget.state_write_bytes");
            Check(value.Budget!.BlobReadBytes == 0UL, "invoke-present-invalid-and-zero-not-absence.budget.blob_read_bytes");
            Check(value.Budget!.BlobWriteBytes == 0UL, "invoke-present-invalid-and-zero-not-absence.budget.blob_write_bytes");
            Check(value.Budget!.LogBytes == 0UL, "invoke-present-invalid-and-zero-not-absence.budget.log_bytes");
            Check(value.Budget!.EffectCount == 0U, "invoke-present-invalid-and-zero-not-absence.budget.effect_count");
            Check(value.Budget!.WallTimeLimitMillis is not null, "invoke-present-invalid-and-zero-not-absence.budget.wall_time_limit_millis.presence");
            Check(value.Budget!.WallTimeLimitMillis!.Value == 0UL, "invoke-present-invalid-and-zero-not-absence.budget.wall_time_limit_millis");
            Check(value.Metadata.Count == 0, "invoke-present-invalid-and-zero-not-absence.metadata.count");
        }
        {
            var value = new Profile.InvokeRequest("activation-a", "parent-a", "root-a", null, new byte[]{}, "", 18446744073709551615UL, 4294967295U, "not-an-authority-or-retry-key", null, new Dictionary<string, string> {});
            Check(value.ActivationId is not null, "invoke-known-identity-full-width-deadline-and-priority.activation_id.presence");
            Check(value.ActivationId! == "activation-a", "invoke-known-identity-full-width-deadline-and-priority.activation_id");
            Check(value.ParentActivationId is not null, "invoke-known-identity-full-width-deadline-and-priority.parent_activation_id.presence");
            Check(value.ParentActivationId! == "parent-a", "invoke-known-identity-full-width-deadline-and-priority.parent_activation_id");
            Check(value.RootActivationId is not null, "invoke-known-identity-full-width-deadline-and-priority.root_activation_id.presence");
            Check(value.RootActivationId! == "root-a", "invoke-known-identity-full-width-deadline-and-priority.root_activation_id");
            Check(!(value.Target is not null), "invoke-known-identity-full-width-deadline-and-priority.target.presence");
            Check(value.Payload.Length == 0, "invoke-known-identity-full-width-deadline-and-priority.payload.length");
            Check(value.MediaType == "", "invoke-known-identity-full-width-deadline-and-priority.media_type");
            Check(value.DeadlineUnixMillis is not null, "invoke-known-identity-full-width-deadline-and-priority.deadline_unix_millis.presence");
            Check(value.DeadlineUnixMillis!.Value == 18446744073709551615UL, "invoke-known-identity-full-width-deadline-and-priority.deadline_unix_millis");
            Check(value.Priority == 4294967295U, "invoke-known-identity-full-width-deadline-and-priority.priority");
            Check(value.IdempotencyKey is not null, "invoke-known-identity-full-width-deadline-and-priority.idempotency_key.presence");
            Check(value.IdempotencyKey! == "not-an-authority-or-retry-key", "invoke-known-identity-full-width-deadline-and-priority.idempotency_key");
            Check(!(value.Budget is not null), "invoke-known-identity-full-width-deadline-and-priority.budget.presence");
            Check(value.Metadata.Count == 0, "invoke-known-identity-full-width-deadline-and-priority.metadata.count");
        }
        {
            var value = new Profile.ResourceBudget(18446744073709551615UL, 18446744073709551615UL, 4294967295U, 4294967295U, 18446744073709551615UL, 18446744073709551615UL, 18446744073709551615UL, 18446744073709551615UL, 18446744073709551615UL, 4294967295U, 18446744073709551615UL);
            Check(value.CpuFuel == 18446744073709551615UL, "full-resource-budget.cpu_fuel");
            Check(value.MemoryBytes == 18446744073709551615UL, "full-resource-budget.memory_bytes");
            Check(value.ChildCalls == 4294967295U, "full-resource-budget.child_calls");
            Check(value.OutboundRequests == 4294967295U, "full-resource-budget.outbound_requests");
            Check(value.StateReadBytes == 18446744073709551615UL, "full-resource-budget.state_read_bytes");
            Check(value.StateWriteBytes == 18446744073709551615UL, "full-resource-budget.state_write_bytes");
            Check(value.BlobReadBytes == 18446744073709551615UL, "full-resource-budget.blob_read_bytes");
            Check(value.BlobWriteBytes == 18446744073709551615UL, "full-resource-budget.blob_write_bytes");
            Check(value.LogBytes == 18446744073709551615UL, "full-resource-budget.log_bytes");
            Check(value.EffectCount == 4294967295U, "full-resource-budget.effect_count");
            Check(value.WallTimeLimitMillis is not null, "full-resource-budget.wall_time_limit_millis.presence");
            Check(value.WallTimeLimitMillis!.Value == 18446744073709551615UL, "full-resource-budget.wall_time_limit_millis");
        }
        {
            var value = new Profile.InvokeResponse("activation-a", "revision-a", "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", 18446744073709551615UL, new Profile.Success(new byte[]{0, 1, 2, 255}, "application/octet-stream", "", new string[] {"effect-a", "effect-b"}, new Dictionary<string, string> {{"result", "redacted"}}), null, null, new Profile.BudgetConsumption(18446744073709551615UL, 0UL, 9007199254740993UL, 0U, 0U, 0UL, 0UL, 0UL, 0UL, 0UL, 0U), "publication:sha256:1111111111111111111111111111111111111111111111111111111111111111");
            Check(value.ActivationId == "activation-a", "invoke-success-retains-publication-and-component.activation_id");
            Check(value.RevisionId == "revision-a", "invoke-success-retains-publication-and-component.revision_id");
            Check(value.ReleaseDigest == "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", "invoke-success-retains-publication-and-component.release_digest");
            Check(value.RouteGeneration == 18446744073709551615UL, "invoke-success-retains-publication-and-component.route_generation");
            Check(value.Success is not null, "invoke-success-retains-publication-and-component.success.presence");
            Check(value.Success!.Payload.Length == 4, "invoke-success-retains-publication-and-component.success.payload.length");
            Check(value.Success!.Payload.Span[0] == 0, "invoke-success-retains-publication-and-component.success.payload.0");
            Check(value.Success!.Payload.Span[1] == 1, "invoke-success-retains-publication-and-component.success.payload.1");
            Check(value.Success!.Payload.Span[2] == 2, "invoke-success-retains-publication-and-component.success.payload.2");
            Check(value.Success!.Payload.Span[3] == 255, "invoke-success-retains-publication-and-component.success.payload.3");
            Check(value.Success!.MediaType == "application/octet-stream", "invoke-success-retains-publication-and-component.success.media_type");
            Check(value.Success!.CommittedStateVersion is not null, "invoke-success-retains-publication-and-component.success.committed_state_version.presence");
            Check(value.Success!.CommittedStateVersion! == "", "invoke-success-retains-publication-and-component.success.committed_state_version");
            Check(value.Success!.EffectIds.Count == 2, "invoke-success-retains-publication-and-component.success.effect_ids.count");
            Check(value.Success!.EffectIds[0] == "effect-a", "invoke-success-retains-publication-and-component.success.effect_ids.0");
            Check(value.Success!.EffectIds[1] == "effect-b", "invoke-success-retains-publication-and-component.success.effect_ids.1");
            Check(value.Success!.Metadata.Count == 1, "invoke-success-retains-publication-and-component.success.metadata.count");
            Check(value.Success!.Metadata["result"] == "redacted", "invoke-success-retains-publication-and-component.success.metadata.0");
            Check(!(value.DeclaredError is not null), "invoke-success-retains-publication-and-component.declared_error.presence");
            Check(!(value.PlatformFailure is not null), "invoke-success-retains-publication-and-component.platform_failure.presence");
            Check(value.Consumption is not null, "invoke-success-retains-publication-and-component.consumption.presence");
            Check(value.Consumption!.CpuFuel == 18446744073709551615UL, "invoke-success-retains-publication-and-component.consumption.cpu_fuel");
            Check(value.Consumption!.PeakMemoryBytes == 0UL, "invoke-success-retains-publication-and-component.consumption.peak_memory_bytes");
            Check(value.Consumption!.WallTimeMicros == 9007199254740993UL, "invoke-success-retains-publication-and-component.consumption.wall_time_micros");
            Check(value.Consumption!.ChildCalls == 0U, "invoke-success-retains-publication-and-component.consumption.child_calls");
            Check(value.Consumption!.OutboundRequests == 0U, "invoke-success-retains-publication-and-component.consumption.outbound_requests");
            Check(value.Consumption!.StateReadBytes == 0UL, "invoke-success-retains-publication-and-component.consumption.state_read_bytes");
            Check(value.Consumption!.StateWriteBytes == 0UL, "invoke-success-retains-publication-and-component.consumption.state_write_bytes");
            Check(value.Consumption!.BlobReadBytes == 0UL, "invoke-success-retains-publication-and-component.consumption.blob_read_bytes");
            Check(value.Consumption!.BlobWriteBytes == 0UL, "invoke-success-retains-publication-and-component.consumption.blob_write_bytes");
            Check(value.Consumption!.LogBytes == 0UL, "invoke-success-retains-publication-and-component.consumption.log_bytes");
            Check(value.Consumption!.EffectCount == 0U, "invoke-success-retains-publication-and-component.consumption.effect_count");
            Check(value.PublicationId is not null, "invoke-success-retains-publication-and-component.publication_id.presence");
            Check(value.PublicationId! == "publication:sha256:1111111111111111111111111111111111111111111111111111111111111111", "invoke-success-retains-publication-and-component.publication_id");
        }
        {
            var value = new Profile.InvokeResponse("activation-a", "revision-a", "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", 9223372036854775808UL, null, new Profile.DeclaredError("uncertain", "provider outcome unknown", new byte[]{0, 1, 2, 255}, "application/octet-stream", new Dictionary<string, string> {{"contract", "latent:http/streaming@0.3.0"}}), null, new Profile.BudgetConsumption(0UL, 0UL, 0UL, 0U, 0U, 0UL, 0UL, 0UL, 18446744073709551615UL, 0UL, 0U), "publication:sha256:1111111111111111111111111111111111111111111111111111111111111111");
            Check(value.ActivationId == "activation-a", "typed-declared-provider-uncertainty-retains-receipt.activation_id");
            Check(value.RevisionId == "revision-a", "typed-declared-provider-uncertainty-retains-receipt.revision_id");
            Check(value.ReleaseDigest == "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", "typed-declared-provider-uncertainty-retains-receipt.release_digest");
            Check(value.RouteGeneration == 9223372036854775808UL, "typed-declared-provider-uncertainty-retains-receipt.route_generation");
            Check(!(value.Success is not null), "typed-declared-provider-uncertainty-retains-receipt.success.presence");
            Check(value.DeclaredError is not null, "typed-declared-provider-uncertainty-retains-receipt.declared_error.presence");
            Check(value.DeclaredError!.Code == "uncertain", "typed-declared-provider-uncertainty-retains-receipt.declared_error.code");
            Check(value.DeclaredError!.Message == "provider outcome unknown", "typed-declared-provider-uncertainty-retains-receipt.declared_error.message");
            Check(value.DeclaredError!.Payload.Length == 4, "typed-declared-provider-uncertainty-retains-receipt.declared_error.payload.length");
            Check(value.DeclaredError!.Payload.Span[0] == 0, "typed-declared-provider-uncertainty-retains-receipt.declared_error.payload.0");
            Check(value.DeclaredError!.Payload.Span[1] == 1, "typed-declared-provider-uncertainty-retains-receipt.declared_error.payload.1");
            Check(value.DeclaredError!.Payload.Span[2] == 2, "typed-declared-provider-uncertainty-retains-receipt.declared_error.payload.2");
            Check(value.DeclaredError!.Payload.Span[3] == 255, "typed-declared-provider-uncertainty-retains-receipt.declared_error.payload.3");
            Check(value.DeclaredError!.MediaType == "application/octet-stream", "typed-declared-provider-uncertainty-retains-receipt.declared_error.media_type");
            Check(value.DeclaredError!.Metadata.Count == 1, "typed-declared-provider-uncertainty-retains-receipt.declared_error.metadata.count");
            Check(value.DeclaredError!.Metadata["contract"] == "latent:http/streaming@0.3.0", "typed-declared-provider-uncertainty-retains-receipt.declared_error.metadata.0");
            Check(!(value.PlatformFailure is not null), "typed-declared-provider-uncertainty-retains-receipt.platform_failure.presence");
            Check(value.Consumption is not null, "typed-declared-provider-uncertainty-retains-receipt.consumption.presence");
            Check(value.Consumption!.CpuFuel == 0UL, "typed-declared-provider-uncertainty-retains-receipt.consumption.cpu_fuel");
            Check(value.Consumption!.PeakMemoryBytes == 0UL, "typed-declared-provider-uncertainty-retains-receipt.consumption.peak_memory_bytes");
            Check(value.Consumption!.WallTimeMicros == 0UL, "typed-declared-provider-uncertainty-retains-receipt.consumption.wall_time_micros");
            Check(value.Consumption!.ChildCalls == 0U, "typed-declared-provider-uncertainty-retains-receipt.consumption.child_calls");
            Check(value.Consumption!.OutboundRequests == 0U, "typed-declared-provider-uncertainty-retains-receipt.consumption.outbound_requests");
            Check(value.Consumption!.StateReadBytes == 0UL, "typed-declared-provider-uncertainty-retains-receipt.consumption.state_read_bytes");
            Check(value.Consumption!.StateWriteBytes == 0UL, "typed-declared-provider-uncertainty-retains-receipt.consumption.state_write_bytes");
            Check(value.Consumption!.BlobReadBytes == 0UL, "typed-declared-provider-uncertainty-retains-receipt.consumption.blob_read_bytes");
            Check(value.Consumption!.BlobWriteBytes == 18446744073709551615UL, "typed-declared-provider-uncertainty-retains-receipt.consumption.blob_write_bytes");
            Check(value.Consumption!.LogBytes == 0UL, "typed-declared-provider-uncertainty-retains-receipt.consumption.log_bytes");
            Check(value.Consumption!.EffectCount == 0U, "typed-declared-provider-uncertainty-retains-receipt.consumption.effect_count");
            Check(value.PublicationId is not null, "typed-declared-provider-uncertainty-retains-receipt.publication_id.presence");
            Check(value.PublicationId! == "publication:sha256:1111111111111111111111111111111111111111111111111111111111111111", "typed-declared-provider-uncertainty-retains-receipt.publication_id");
        }
        {
            var value = new Profile.InvokeResponse("activation-a", "", "", 0UL, null, null, new Profile.PlatformError("permission-denied", "capability-provider-failed", false, new Profile.ErrorDetail[] {new Profile.ErrorDetail("capability-observation", new Dictionary<string, string> {{"capability", "latent:http/streaming@0.3.0"}, {"state", "policy-revoked"}}), new Profile.ErrorDetail("future-detail", new Dictionary<string, string> {{"bounded", "preserved"}})}), new Profile.BudgetConsumption(0UL, 0UL, 0UL, 0U, 0U, 0UL, 0UL, 0UL, 0UL, 18446744073709551615UL, 0U), null);
            Check(value.ActivationId == "activation-a", "typed-platform-capability-failure-retains-detail-items.activation_id");
            Check(value.RevisionId == "", "typed-platform-capability-failure-retains-detail-items.revision_id");
            Check(value.ReleaseDigest == "", "typed-platform-capability-failure-retains-detail-items.release_digest");
            Check(value.RouteGeneration == 0UL, "typed-platform-capability-failure-retains-detail-items.route_generation");
            Check(!(value.Success is not null), "typed-platform-capability-failure-retains-detail-items.success.presence");
            Check(!(value.DeclaredError is not null), "typed-platform-capability-failure-retains-detail-items.declared_error.presence");
            Check(value.PlatformFailure is not null, "typed-platform-capability-failure-retains-detail-items.platform_failure.presence");
            Check(value.PlatformFailure!.Code == "permission-denied", "typed-platform-capability-failure-retains-detail-items.platform_failure.code");
            Check(value.PlatformFailure!.Message == "capability-provider-failed", "typed-platform-capability-failure-retains-detail-items.platform_failure.message");
            Check(value.PlatformFailure!.Retryable == false, "typed-platform-capability-failure-retains-detail-items.platform_failure.retryable");
            Check(value.PlatformFailure!.DetailItems.Count == 2, "typed-platform-capability-failure-retains-detail-items.platform_failure.detail_items.count");
            Check(value.PlatformFailure!.DetailItems[0].Kind == "capability-observation", "typed-platform-capability-failure-retains-detail-items.platform_failure.detail_items.0.kind");
            Check(value.PlatformFailure!.DetailItems[0].Fields.Count == 2, "typed-platform-capability-failure-retains-detail-items.platform_failure.detail_items.0.fields.count");
            Check(value.PlatformFailure!.DetailItems[0].Fields["capability"] == "latent:http/streaming@0.3.0", "typed-platform-capability-failure-retains-detail-items.platform_failure.detail_items.0.fields.0");
            Check(value.PlatformFailure!.DetailItems[0].Fields["state"] == "policy-revoked", "typed-platform-capability-failure-retains-detail-items.platform_failure.detail_items.0.fields.1");
            Check(value.PlatformFailure!.DetailItems[1].Kind == "future-detail", "typed-platform-capability-failure-retains-detail-items.platform_failure.detail_items.1.kind");
            Check(value.PlatformFailure!.DetailItems[1].Fields.Count == 1, "typed-platform-capability-failure-retains-detail-items.platform_failure.detail_items.1.fields.count");
            Check(value.PlatformFailure!.DetailItems[1].Fields["bounded"] == "preserved", "typed-platform-capability-failure-retains-detail-items.platform_failure.detail_items.1.fields.0");
            Check(value.Consumption is not null, "typed-platform-capability-failure-retains-detail-items.consumption.presence");
            Check(value.Consumption!.CpuFuel == 0UL, "typed-platform-capability-failure-retains-detail-items.consumption.cpu_fuel");
            Check(value.Consumption!.PeakMemoryBytes == 0UL, "typed-platform-capability-failure-retains-detail-items.consumption.peak_memory_bytes");
            Check(value.Consumption!.WallTimeMicros == 0UL, "typed-platform-capability-failure-retains-detail-items.consumption.wall_time_micros");
            Check(value.Consumption!.ChildCalls == 0U, "typed-platform-capability-failure-retains-detail-items.consumption.child_calls");
            Check(value.Consumption!.OutboundRequests == 0U, "typed-platform-capability-failure-retains-detail-items.consumption.outbound_requests");
            Check(value.Consumption!.StateReadBytes == 0UL, "typed-platform-capability-failure-retains-detail-items.consumption.state_read_bytes");
            Check(value.Consumption!.StateWriteBytes == 0UL, "typed-platform-capability-failure-retains-detail-items.consumption.state_write_bytes");
            Check(value.Consumption!.BlobReadBytes == 0UL, "typed-platform-capability-failure-retains-detail-items.consumption.blob_read_bytes");
            Check(value.Consumption!.BlobWriteBytes == 0UL, "typed-platform-capability-failure-retains-detail-items.consumption.blob_write_bytes");
            Check(value.Consumption!.LogBytes == 18446744073709551615UL, "typed-platform-capability-failure-retains-detail-items.consumption.log_bytes");
            Check(value.Consumption!.EffectCount == 0U, "typed-platform-capability-failure-retains-detail-items.consumption.effect_count");
            Check(!(value.PublicationId is not null), "typed-platform-capability-failure-retains-detail-items.publication_id.presence");
        }
        {
            var value = new Profile.InvokeResponse("activation-a", "", "", 0UL, new Profile.Success(new byte[]{}, "", null, new string[] {}, new Dictionary<string, string> {}), null, null, null, "");
            Check(value.ActivationId == "activation-a", "present-invalid-publication-not-legacy.activation_id");
            Check(value.RevisionId == "", "present-invalid-publication-not-legacy.revision_id");
            Check(value.ReleaseDigest == "", "present-invalid-publication-not-legacy.release_digest");
            Check(value.RouteGeneration == 0UL, "present-invalid-publication-not-legacy.route_generation");
            Check(value.Success is not null, "present-invalid-publication-not-legacy.success.presence");
            Check(value.Success!.Payload.Length == 0, "present-invalid-publication-not-legacy.success.payload.length");
            Check(value.Success!.MediaType == "", "present-invalid-publication-not-legacy.success.media_type");
            Check(!(value.Success!.CommittedStateVersion is not null), "present-invalid-publication-not-legacy.success.committed_state_version.presence");
            Check(value.Success!.EffectIds.Count == 0, "present-invalid-publication-not-legacy.success.effect_ids.count");
            Check(value.Success!.Metadata.Count == 0, "present-invalid-publication-not-legacy.success.metadata.count");
            Check(!(value.DeclaredError is not null), "present-invalid-publication-not-legacy.declared_error.presence");
            Check(!(value.PlatformFailure is not null), "present-invalid-publication-not-legacy.platform_failure.presence");
            Check(!(value.Consumption is not null), "present-invalid-publication-not-legacy.consumption.presence");
            Check(value.PublicationId is not null, "present-invalid-publication-not-legacy.publication_id.presence");
            Check(value.PublicationId! == "", "present-invalid-publication-not-legacy.publication_id");
        }
        {
            var value = new Profile.InvokeResponse("activation-a", "", "", 0UL, new Profile.Success(new byte[]{}, "", null, new string[] {}, new Dictionary<string, string> {}), null, new Profile.PlatformError("internal", "", false, new Profile.ErrorDetail[] {}), null, null);
            Check(value.ActivationId == "activation-a", "contradictory-outcome-retained-for-rejection.activation_id");
            Check(value.RevisionId == "", "contradictory-outcome-retained-for-rejection.revision_id");
            Check(value.ReleaseDigest == "", "contradictory-outcome-retained-for-rejection.release_digest");
            Check(value.RouteGeneration == 0UL, "contradictory-outcome-retained-for-rejection.route_generation");
            Check(value.Success is not null, "contradictory-outcome-retained-for-rejection.success.presence");
            Check(value.Success!.Payload.Length == 0, "contradictory-outcome-retained-for-rejection.success.payload.length");
            Check(value.Success!.MediaType == "", "contradictory-outcome-retained-for-rejection.success.media_type");
            Check(!(value.Success!.CommittedStateVersion is not null), "contradictory-outcome-retained-for-rejection.success.committed_state_version.presence");
            Check(value.Success!.EffectIds.Count == 0, "contradictory-outcome-retained-for-rejection.success.effect_ids.count");
            Check(value.Success!.Metadata.Count == 0, "contradictory-outcome-retained-for-rejection.success.metadata.count");
            Check(!(value.DeclaredError is not null), "contradictory-outcome-retained-for-rejection.declared_error.presence");
            Check(value.PlatformFailure is not null, "contradictory-outcome-retained-for-rejection.platform_failure.presence");
            Check(value.PlatformFailure!.Code == "internal", "contradictory-outcome-retained-for-rejection.platform_failure.code");
            Check(value.PlatformFailure!.Message == "", "contradictory-outcome-retained-for-rejection.platform_failure.message");
            Check(value.PlatformFailure!.Retryable == false, "contradictory-outcome-retained-for-rejection.platform_failure.retryable");
            Check(value.PlatformFailure!.DetailItems.Count == 0, "contradictory-outcome-retained-for-rejection.platform_failure.detail_items.count");
            Check(!(value.Consumption is not null), "contradictory-outcome-retained-for-rejection.consumption.presence");
            Check(!(value.PublicationId is not null), "contradictory-outcome-retained-for-rejection.publication_id.presence");
        }
        {
            var value = new Profile.CancelRequest("activation-a", "caller-requested");
            Check(value.ActivationId == "activation-a", "cancel-request-known-id.activation_id");
            Check(value.Reason == "caller-requested", "cancel-request-known-id.reason");
        }
        {
            var value = new Profile.CancelResponse(new Profile.CancelDisposition(1), null);
            Check(value.Disposition.Value == 1, "cancel-accepted-not-cleanup.disposition");
            Check(!(value.TerminalState is not null), "cancel-accepted-not-cleanup.terminal_state.presence");
        }
        {
            var value = new Profile.CancelResponse(new Profile.CancelDisposition(2), "completed");
            Check(value.Disposition.Value == 2, "cancel-already-terminal.disposition");
            Check(value.TerminalState is not null, "cancel-already-terminal.terminal_state.presence");
            Check(value.TerminalState! == "completed", "cancel-already-terminal.terminal_state");
        }
        {
            var value = new Profile.CancelResponse(new Profile.CancelDisposition(3), null);
            Check(value.Disposition.Value == 3, "cancel-not-found-not-nonexecution.disposition");
            Check(!(value.TerminalState is not null), "cancel-not-found-not-nonexecution.terminal_state.presence");
        }
        {
            var value = new Profile.CancelResponse(new Profile.CancelDisposition(0), "");
            Check(value.Disposition.Value == 0, "cancel-unspecified-not-accepted.disposition");
            Check(value.TerminalState is not null, "cancel-unspecified-not-accepted.terminal_state.presence");
            Check(value.TerminalState! == "", "cancel-unspecified-not-accepted.terminal_state");
        }
        {
            var value = new Profile.CancelResponse(new Profile.CancelDisposition(91), "future-terminal-state");
            Check(value.Disposition.Value == 91, "cancel-unknown-enum.disposition");
            Check(value.TerminalState is not null, "cancel-unknown-enum.terminal_state.presence");
            Check(value.TerminalState! == "future-terminal-state", "cancel-unknown-enum.terminal_state");
        }
        {
            var value = new Profile.CancelResponse(new Profile.CancelDisposition(-2147483648), null);
            Check(value.Disposition.Value == -2147483648, "cancel-negative-enum.disposition");
            Check(!(value.TerminalState is not null), "cancel-negative-enum.terminal_state.presence");
        }
        {
            var value = new Profile.GetActivationRequest("activation-a");
            Check(value.ActivationId == "activation-a", "get-activation-recovery.activation_id");
        }
        {
            var value = new Profile.ActivationStatus("activation-a", "running", null, 18446744073709551615UL, new Dictionary<string, string> {}, null, null, null, null, null);
            Check(value.ActivationId == "activation-a", "activation-running-absent-terminal.activation_id");
            Check(value.Phase == "running", "activation-running-absent-terminal.phase");
            Check(!(value.TerminalState is not null), "activation-running-absent-terminal.terminal_state.presence");
            Check(value.LastUpdatedUnixMillis == 18446744073709551615UL, "activation-running-absent-terminal.last_updated_unix_millis");
            Check(value.Metadata.Count == 0, "activation-running-absent-terminal.metadata.count");
            Check(!(value.Succeeded is not null), "activation-running-absent-terminal.succeeded.presence");
            Check(!(value.DeclaredError is not null), "activation-running-absent-terminal.declared_error.presence");
            Check(!(value.PlatformFailure is not null), "activation-running-absent-terminal.platform_failure.presence");
            Check(!(value.FinalConsumption is not null), "activation-running-absent-terminal.final_consumption.presence");
            Check(!(value.TerminalAtUnixMillis is not null), "activation-running-absent-terminal.terminal_at_unix_millis.presence");
        }
        {
            var value = new Profile.ActivationStatus("activation-a", "terminal", "failed", 0UL, new Dictionary<string, string> {}, null, null, new Profile.PlatformError("resource-exhausted", "capability-capacity", false, new Profile.ErrorDetail[] {new Profile.ErrorDetail("budget", new Dictionary<string, string> {{"resource", "buffer-bytes"}})}), new Profile.BudgetConsumption(0UL, 18446744073709551615UL, 0UL, 0U, 0U, 0UL, 0UL, 0UL, 0UL, 0UL, 0U), 0UL);
            Check(value.ActivationId == "activation-a", "activation-terminal-typed-failure.activation_id");
            Check(value.Phase == "terminal", "activation-terminal-typed-failure.phase");
            Check(value.TerminalState is not null, "activation-terminal-typed-failure.terminal_state.presence");
            Check(value.TerminalState! == "failed", "activation-terminal-typed-failure.terminal_state");
            Check(value.LastUpdatedUnixMillis == 0UL, "activation-terminal-typed-failure.last_updated_unix_millis");
            Check(value.Metadata.Count == 0, "activation-terminal-typed-failure.metadata.count");
            Check(!(value.Succeeded is not null), "activation-terminal-typed-failure.succeeded.presence");
            Check(!(value.DeclaredError is not null), "activation-terminal-typed-failure.declared_error.presence");
            Check(value.PlatformFailure is not null, "activation-terminal-typed-failure.platform_failure.presence");
            Check(value.PlatformFailure!.Code == "resource-exhausted", "activation-terminal-typed-failure.platform_failure.code");
            Check(value.PlatformFailure!.Message == "capability-capacity", "activation-terminal-typed-failure.platform_failure.message");
            Check(value.PlatformFailure!.Retryable == false, "activation-terminal-typed-failure.platform_failure.retryable");
            Check(value.PlatformFailure!.DetailItems.Count == 1, "activation-terminal-typed-failure.platform_failure.detail_items.count");
            Check(value.PlatformFailure!.DetailItems[0].Kind == "budget", "activation-terminal-typed-failure.platform_failure.detail_items.0.kind");
            Check(value.PlatformFailure!.DetailItems[0].Fields.Count == 1, "activation-terminal-typed-failure.platform_failure.detail_items.0.fields.count");
            Check(value.PlatformFailure!.DetailItems[0].Fields["resource"] == "buffer-bytes", "activation-terminal-typed-failure.platform_failure.detail_items.0.fields.0");
            Check(value.FinalConsumption is not null, "activation-terminal-typed-failure.final_consumption.presence");
            Check(value.FinalConsumption!.CpuFuel == 0UL, "activation-terminal-typed-failure.final_consumption.cpu_fuel");
            Check(value.FinalConsumption!.PeakMemoryBytes == 18446744073709551615UL, "activation-terminal-typed-failure.final_consumption.peak_memory_bytes");
            Check(value.FinalConsumption!.WallTimeMicros == 0UL, "activation-terminal-typed-failure.final_consumption.wall_time_micros");
            Check(value.FinalConsumption!.ChildCalls == 0U, "activation-terminal-typed-failure.final_consumption.child_calls");
            Check(value.FinalConsumption!.OutboundRequests == 0U, "activation-terminal-typed-failure.final_consumption.outbound_requests");
            Check(value.FinalConsumption!.StateReadBytes == 0UL, "activation-terminal-typed-failure.final_consumption.state_read_bytes");
            Check(value.FinalConsumption!.StateWriteBytes == 0UL, "activation-terminal-typed-failure.final_consumption.state_write_bytes");
            Check(value.FinalConsumption!.BlobReadBytes == 0UL, "activation-terminal-typed-failure.final_consumption.blob_read_bytes");
            Check(value.FinalConsumption!.BlobWriteBytes == 0UL, "activation-terminal-typed-failure.final_consumption.blob_write_bytes");
            Check(value.FinalConsumption!.LogBytes == 0UL, "activation-terminal-typed-failure.final_consumption.log_bytes");
            Check(value.FinalConsumption!.EffectCount == 0U, "activation-terminal-typed-failure.final_consumption.effect_count");
            Check(value.TerminalAtUnixMillis is not null, "activation-terminal-typed-failure.terminal_at_unix_millis.presence");
            Check(value.TerminalAtUnixMillis!.Value == 0UL, "activation-terminal-typed-failure.terminal_at_unix_millis");
        }
        {
            var value = new Profile.ActivationStatus("activation-a", "terminal", "completed", 0UL, new Dictionary<string, string> {}, new Profile.ActivationSuccessSummary("state-a", new string[] {"effect-a"}, new Dictionary<string, string> {{"retained", "true"}}), null, null, new Profile.BudgetConsumption(0UL, 0UL, 0UL, 0U, 0U, 0UL, 0UL, 0UL, 0UL, 0UL, 4294967295U), 18446744073709551615UL);
            Check(value.ActivationId == "activation-a", "activation-terminal-success-summary.activation_id");
            Check(value.Phase == "terminal", "activation-terminal-success-summary.phase");
            Check(value.TerminalState is not null, "activation-terminal-success-summary.terminal_state.presence");
            Check(value.TerminalState! == "completed", "activation-terminal-success-summary.terminal_state");
            Check(value.LastUpdatedUnixMillis == 0UL, "activation-terminal-success-summary.last_updated_unix_millis");
            Check(value.Metadata.Count == 0, "activation-terminal-success-summary.metadata.count");
            Check(value.Succeeded is not null, "activation-terminal-success-summary.succeeded.presence");
            Check(value.Succeeded!.CommittedStateVersion is not null, "activation-terminal-success-summary.succeeded.committed_state_version.presence");
            Check(value.Succeeded!.CommittedStateVersion! == "state-a", "activation-terminal-success-summary.succeeded.committed_state_version");
            Check(value.Succeeded!.EffectIds.Count == 1, "activation-terminal-success-summary.succeeded.effect_ids.count");
            Check(value.Succeeded!.EffectIds[0] == "effect-a", "activation-terminal-success-summary.succeeded.effect_ids.0");
            Check(value.Succeeded!.Metadata.Count == 1, "activation-terminal-success-summary.succeeded.metadata.count");
            Check(value.Succeeded!.Metadata["retained"] == "true", "activation-terminal-success-summary.succeeded.metadata.0");
            Check(!(value.DeclaredError is not null), "activation-terminal-success-summary.declared_error.presence");
            Check(!(value.PlatformFailure is not null), "activation-terminal-success-summary.platform_failure.presence");
            Check(value.FinalConsumption is not null, "activation-terminal-success-summary.final_consumption.presence");
            Check(value.FinalConsumption!.CpuFuel == 0UL, "activation-terminal-success-summary.final_consumption.cpu_fuel");
            Check(value.FinalConsumption!.PeakMemoryBytes == 0UL, "activation-terminal-success-summary.final_consumption.peak_memory_bytes");
            Check(value.FinalConsumption!.WallTimeMicros == 0UL, "activation-terminal-success-summary.final_consumption.wall_time_micros");
            Check(value.FinalConsumption!.ChildCalls == 0U, "activation-terminal-success-summary.final_consumption.child_calls");
            Check(value.FinalConsumption!.OutboundRequests == 0U, "activation-terminal-success-summary.final_consumption.outbound_requests");
            Check(value.FinalConsumption!.StateReadBytes == 0UL, "activation-terminal-success-summary.final_consumption.state_read_bytes");
            Check(value.FinalConsumption!.StateWriteBytes == 0UL, "activation-terminal-success-summary.final_consumption.state_write_bytes");
            Check(value.FinalConsumption!.BlobReadBytes == 0UL, "activation-terminal-success-summary.final_consumption.blob_read_bytes");
            Check(value.FinalConsumption!.BlobWriteBytes == 0UL, "activation-terminal-success-summary.final_consumption.blob_write_bytes");
            Check(value.FinalConsumption!.LogBytes == 0UL, "activation-terminal-success-summary.final_consumption.log_bytes");
            Check(value.FinalConsumption!.EffectCount == 4294967295U, "activation-terminal-success-summary.final_consumption.effect_count");
            Check(value.TerminalAtUnixMillis is not null, "activation-terminal-success-summary.terminal_at_unix_millis.presence");
            Check(value.TerminalAtUnixMillis!.Value == 18446744073709551615UL, "activation-terminal-success-summary.terminal_at_unix_millis");
        }
        {
            var value = new Profile.GetPolicyResponse(null);
            Check(!(value.Policy is not null), "policy-absence.policy.presence");
        }
        {
            var value = new Profile.GetPolicyRequest("policy-a", new Profile.CapabilityPolicyRecordKind(1));
            Check(value.Id == "policy-a", "policy-record-kind.id");
            Check(value.RecordKind.Value == 1, "policy-record-kind.record_kind");
        }
        {
            var value = new Profile.GetPolicyRequest("binding-a", new Profile.CapabilityPolicyRecordKind(2));
            Check(value.Id == "binding-a", "provider-binding-record-kind.id");
            Check(value.RecordKind.Value == 2, "provider-binding-record-kind.record_kind");
        }
        {
            var value = new Profile.Policy("future-record", new Profile.ObjectMetadata("future-record", "", "", new Dictionary<string, string> {{"sampled", "true"}}, new Dictionary<string, string> {{"descriptive", "not-authority"}}), "", 18446744073709551615UL, "", new Profile.CapabilityPolicyRecordKind(2147483647), "", true);
            Check(value.Id == "future-record", "unknown-policy-kind.id");
            Check(value.Metadata is not null, "unknown-policy-kind.metadata.presence");
            Check(value.Metadata!.Name == "future-record", "unknown-policy-kind.metadata.name");
            Check(value.Metadata!.Tenant is not null, "unknown-policy-kind.metadata.tenant.presence");
            Check(value.Metadata!.Tenant! == "", "unknown-policy-kind.metadata.tenant");
            Check(value.Metadata!.Namespace is not null, "unknown-policy-kind.metadata.namespace.presence");
            Check(value.Metadata!.Namespace! == "", "unknown-policy-kind.metadata.namespace");
            Check(value.Metadata!.Labels.Count == 1, "unknown-policy-kind.metadata.labels.count");
            Check(value.Metadata!.Labels["sampled"] == "true", "unknown-policy-kind.metadata.labels.0");
            Check(value.Metadata!.Annotations.Count == 1, "unknown-policy-kind.metadata.annotations.count");
            Check(value.Metadata!.Annotations["descriptive"] == "not-authority", "unknown-policy-kind.metadata.annotations.0");
            Check(value.Document == "", "unknown-policy-kind.document");
            Check(value.Generation == 18446744073709551615UL, "unknown-policy-kind.generation");
            Check(value.Language == "", "unknown-policy-kind.language");
            Check(value.RecordKind.Value == 2147483647, "unknown-policy-kind.record_kind");
            Check(value.ContentDigest == "", "unknown-policy-kind.content_digest");
            Check(value.Revoked == true, "unknown-policy-kind.revoked");
        }
        {
            var value = new Profile.ApplyPolicyRequest(null, null, "operation-a");
            Check(!(value.Policy is not null), "apply-missing-generation.policy.presence");
            Check(!(value.ExpectedGeneration is not null), "apply-missing-generation.expected_generation.presence");
            Check(value.OperationId == "operation-a", "apply-missing-generation.operation_id");
        }
        {
            var value = new Profile.ApplyPolicyRequest(null, 0UL, "");
            Check(!(value.Policy is not null), "apply-present-empty-operation.policy.presence");
            Check(value.ExpectedGeneration is not null, "apply-present-empty-operation.expected_generation.presence");
            Check(value.ExpectedGeneration!.Value == 0UL, "apply-present-empty-operation.expected_generation");
            Check(value.OperationId == "", "apply-present-empty-operation.operation_id");
        }
        {
            var value = new Profile.ApplyPolicyRequest(new Profile.Policy("policy-a", new Profile.ObjectMetadata("policy-a", "tenant-a", null, new Dictionary<string, string> {}, new Dictionary<string, string> {}), "{\"formatVersion\":1,\"tenant\":\"tenant-a\",\"rules\":[{\"id\":\"deny\",\"effect\":\"deny\",\"principals\":[{\"kind\":\"user\",\"subject\":\"fixture-user\"}],\"services\":[\"echo\"],\"publications\":[\"publication:sha256:1111111111111111111111111111111111111111111111111111111111111111\"],\"capability\":\"latent:secrets/reader@0.1.0\",\"operations\":[\"read\"],\"resources\":{\"kind\":\"secrets\",\"references\":[\"fixture-selector\"]},\"ceiling\":{\"operations\":0,\"inputBytes\":0,\"outputBytes\":0,\"wallTimeMillis\":0}}]}", 0UL, "lsf-capability-policy-v1", new Profile.CapabilityPolicyRecordKind(1), "", false), 0UL, "operation-a");
            Check(value.Policy is not null, "apply-create-policy-zero-generation.policy.presence");
            Check(value.Policy!.Id == "policy-a", "apply-create-policy-zero-generation.policy.id");
            Check(value.Policy!.Metadata is not null, "apply-create-policy-zero-generation.policy.metadata.presence");
            Check(value.Policy!.Metadata!.Name == "policy-a", "apply-create-policy-zero-generation.policy.metadata.name");
            Check(value.Policy!.Metadata!.Tenant is not null, "apply-create-policy-zero-generation.policy.metadata.tenant.presence");
            Check(value.Policy!.Metadata!.Tenant! == "tenant-a", "apply-create-policy-zero-generation.policy.metadata.tenant");
            Check(!(value.Policy!.Metadata!.Namespace is not null), "apply-create-policy-zero-generation.policy.metadata.namespace.presence");
            Check(value.Policy!.Metadata!.Labels.Count == 0, "apply-create-policy-zero-generation.policy.metadata.labels.count");
            Check(value.Policy!.Metadata!.Annotations.Count == 0, "apply-create-policy-zero-generation.policy.metadata.annotations.count");
            Check(value.Policy!.Document == "{\"formatVersion\":1,\"tenant\":\"tenant-a\",\"rules\":[{\"id\":\"deny\",\"effect\":\"deny\",\"principals\":[{\"kind\":\"user\",\"subject\":\"fixture-user\"}],\"services\":[\"echo\"],\"publications\":[\"publication:sha256:1111111111111111111111111111111111111111111111111111111111111111\"],\"capability\":\"latent:secrets/reader@0.1.0\",\"operations\":[\"read\"],\"resources\":{\"kind\":\"secrets\",\"references\":[\"fixture-selector\"]},\"ceiling\":{\"operations\":0,\"inputBytes\":0,\"outputBytes\":0,\"wallTimeMillis\":0}}]}", "apply-create-policy-zero-generation.policy.document");
            Check(value.Policy!.Generation == 0UL, "apply-create-policy-zero-generation.policy.generation");
            Check(value.Policy!.Language == "lsf-capability-policy-v1", "apply-create-policy-zero-generation.policy.language");
            Check(value.Policy!.RecordKind.Value == 1, "apply-create-policy-zero-generation.policy.record_kind");
            Check(value.Policy!.ContentDigest == "", "apply-create-policy-zero-generation.policy.content_digest");
            Check(value.Policy!.Revoked == false, "apply-create-policy-zero-generation.policy.revoked");
            Check(value.ExpectedGeneration is not null, "apply-create-policy-zero-generation.expected_generation.presence");
            Check(value.ExpectedGeneration!.Value == 0UL, "apply-create-policy-zero-generation.expected_generation");
            Check(value.OperationId == "operation-a", "apply-create-policy-zero-generation.operation_id");
        }
        {
            var value = new Profile.ApplyPolicyRequest(new Profile.Policy("binding-a", new Profile.ObjectMetadata("binding-a", "tenant-a", null, new Dictionary<string, string> {}, new Dictionary<string, string> {}), "{\"formatVersion\":1,\"tenant\":\"tenant-a\",\"capability\":\"latent:secrets/reader@0.1.0\",\"providerProfile\":\"local-secrets-v1\",\"configurationDigest\":\"sha256:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb\",\"configurationEpoch\":18446744073709551615,\"restriction\":{\"operations\":[],\"ceiling\":{\"operations\":0,\"inputBytes\":18446744073709551615,\"outputBytes\":0,\"wallTimeMillis\":0}}}", 0UL, "lsf-provider-binding-v1", new Profile.CapabilityPolicyRecordKind(2), "", false), 18446744073709551615UL, "operation-binding");
            Check(value.Policy is not null, "apply-binding-max-precondition-and-opaque-limit-document.policy.presence");
            Check(value.Policy!.Id == "binding-a", "apply-binding-max-precondition-and-opaque-limit-document.policy.id");
            Check(value.Policy!.Metadata is not null, "apply-binding-max-precondition-and-opaque-limit-document.policy.metadata.presence");
            Check(value.Policy!.Metadata!.Name == "binding-a", "apply-binding-max-precondition-and-opaque-limit-document.policy.metadata.name");
            Check(value.Policy!.Metadata!.Tenant is not null, "apply-binding-max-precondition-and-opaque-limit-document.policy.metadata.tenant.presence");
            Check(value.Policy!.Metadata!.Tenant! == "tenant-a", "apply-binding-max-precondition-and-opaque-limit-document.policy.metadata.tenant");
            Check(!(value.Policy!.Metadata!.Namespace is not null), "apply-binding-max-precondition-and-opaque-limit-document.policy.metadata.namespace.presence");
            Check(value.Policy!.Metadata!.Labels.Count == 0, "apply-binding-max-precondition-and-opaque-limit-document.policy.metadata.labels.count");
            Check(value.Policy!.Metadata!.Annotations.Count == 0, "apply-binding-max-precondition-and-opaque-limit-document.policy.metadata.annotations.count");
            Check(value.Policy!.Document == "{\"formatVersion\":1,\"tenant\":\"tenant-a\",\"capability\":\"latent:secrets/reader@0.1.0\",\"providerProfile\":\"local-secrets-v1\",\"configurationDigest\":\"sha256:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb\",\"configurationEpoch\":18446744073709551615,\"restriction\":{\"operations\":[],\"ceiling\":{\"operations\":0,\"inputBytes\":18446744073709551615,\"outputBytes\":0,\"wallTimeMillis\":0}}}", "apply-binding-max-precondition-and-opaque-limit-document.policy.document");
            Check(value.Policy!.Generation == 0UL, "apply-binding-max-precondition-and-opaque-limit-document.policy.generation");
            Check(value.Policy!.Language == "lsf-provider-binding-v1", "apply-binding-max-precondition-and-opaque-limit-document.policy.language");
            Check(value.Policy!.RecordKind.Value == 2, "apply-binding-max-precondition-and-opaque-limit-document.policy.record_kind");
            Check(value.Policy!.ContentDigest == "", "apply-binding-max-precondition-and-opaque-limit-document.policy.content_digest");
            Check(value.Policy!.Revoked == false, "apply-binding-max-precondition-and-opaque-limit-document.policy.revoked");
            Check(value.ExpectedGeneration is not null, "apply-binding-max-precondition-and-opaque-limit-document.expected_generation.presence");
            Check(value.ExpectedGeneration!.Value == 18446744073709551615UL, "apply-binding-max-precondition-and-opaque-limit-document.expected_generation");
            Check(value.OperationId == "operation-binding", "apply-binding-max-precondition-and-opaque-limit-document.operation_id");
        }
        {
            var value = new Profile.ListPoliciesRequest(new Profile.CapabilityPolicyRecordKind(1), null);
            Check(value.RecordKind.Value == 1, "policy-page-absent.record_kind");
            Check(!(value.Page is not null), "policy-page-absent.page.presence");
        }
        {
            var value = new Profile.ListPoliciesRequest(new Profile.CapabilityPolicyRecordKind(2), new Profile.PageRequest(0U, null));
            Check(value.RecordKind.Value == 2, "policy-page-zero-invalid.record_kind");
            Check(value.Page is not null, "policy-page-zero-invalid.page.presence");
            Check(value.Page!.PageSize == 0U, "policy-page-zero-invalid.page.page_size");
            Check(!(value.Page!.PageToken is not null), "policy-page-zero-invalid.page.page_token.presence");
        }
        {
            var value = new Profile.ListPoliciesRequest(new Profile.CapabilityPolicyRecordKind(1), new Profile.PageRequest(1U, ""));
            Check(value.RecordKind.Value == 1, "policy-page-empty-token-invalid.record_kind");
            Check(value.Page is not null, "policy-page-empty-token-invalid.page.presence");
            Check(value.Page!.PageSize == 1U, "policy-page-empty-token-invalid.page.page_size");
            Check(value.Page!.PageToken is not null, "policy-page-empty-token-invalid.page.page_token.presence");
            Check(value.Page!.PageToken! == "", "policy-page-empty-token-invalid.page.page_token");
        }
        {
            var value = new Profile.ListPoliciesResponse(new Profile.Policy[] {new Profile.Policy("policy-a", null, "", 18446744073709551615UL, "", new Profile.CapabilityPolicyRecordKind(1), "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", true)}, 18446744073709551615UL, new Profile.PageResponse("opaque-policy-cursor"));
            Check(value.Policies.Count == 1, "policy-page-first.policies.count");
            Check(value.Policies[0].Id == "policy-a", "policy-page-first.policies.0.id");
            Check(!(value.Policies[0].Metadata is not null), "policy-page-first.policies.0.metadata.presence");
            Check(value.Policies[0].Document == "", "policy-page-first.policies.0.document");
            Check(value.Policies[0].Generation == 18446744073709551615UL, "policy-page-first.policies.0.generation");
            Check(value.Policies[0].Language == "", "policy-page-first.policies.0.language");
            Check(value.Policies[0].RecordKind.Value == 1, "policy-page-first.policies.0.record_kind");
            Check(value.Policies[0].ContentDigest == "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", "policy-page-first.policies.0.content_digest");
            Check(value.Policies[0].Revoked == true, "policy-page-first.policies.0.revoked");
            Check(value.CatalogGeneration == 18446744073709551615UL, "policy-page-first.catalog_generation");
            Check(value.Page is not null, "policy-page-first.page.presence");
            Check(value.Page!.NextPageToken is not null, "policy-page-first.page.next_page_token.presence");
            Check(value.Page!.NextPageToken! == "opaque-policy-cursor", "policy-page-first.page.next_page_token");
        }
        {
            var value = new Profile.ListPoliciesResponse(new Profile.Policy[] {}, 18446744073709551615UL, new Profile.PageResponse(null));
            Check(value.Policies.Count == 0, "policy-page-last.policies.count");
            Check(value.CatalogGeneration == 18446744073709551615UL, "policy-page-last.catalog_generation");
            Check(value.Page is not null, "policy-page-last.page.presence");
            Check(!(value.Page!.NextPageToken is not null), "policy-page-last.page.next_page_token.presence");
        }
        {
            var value = new Profile.ListPoliciesRequest(new Profile.CapabilityPolicyRecordKind(1), new Profile.PageRequest(1U, "opaque-policy-cursor"));
            Check(value.RecordKind.Value == 1, "policy-next-page-request.record_kind");
            Check(value.Page is not null, "policy-next-page-request.page.presence");
            Check(value.Page!.PageSize == 1U, "policy-next-page-request.page.page_size");
            Check(value.Page!.PageToken is not null, "policy-next-page-request.page.page_token.presence");
            Check(value.Page!.PageToken! == "opaque-policy-cursor", "policy-next-page-request.page.page_token");
        }
        {
            var value = new Profile.ApplyPolicyResponse(new Profile.Policy("policy-a", null, "", 18446744073709551615UL, "", new Profile.CapabilityPolicyRecordKind(1), "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", false), new Profile.CapabilityPolicyOperation("operation-a", "tenant-a", "policy-a", new Profile.CapabilityPolicyRecordKind(1), 18446744073709551615UL, "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", false));
            Check(value.Policy is not null, "apply-retains-original-receipt.policy.presence");
            Check(value.Policy!.Id == "policy-a", "apply-retains-original-receipt.policy.id");
            Check(!(value.Policy!.Metadata is not null), "apply-retains-original-receipt.policy.metadata.presence");
            Check(value.Policy!.Document == "", "apply-retains-original-receipt.policy.document");
            Check(value.Policy!.Generation == 18446744073709551615UL, "apply-retains-original-receipt.policy.generation");
            Check(value.Policy!.Language == "", "apply-retains-original-receipt.policy.language");
            Check(value.Policy!.RecordKind.Value == 1, "apply-retains-original-receipt.policy.record_kind");
            Check(value.Policy!.ContentDigest == "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", "apply-retains-original-receipt.policy.content_digest");
            Check(value.Policy!.Revoked == false, "apply-retains-original-receipt.policy.revoked");
            Check(value.Receipt is not null, "apply-retains-original-receipt.receipt.presence");
            Check(value.Receipt!.OperationId == "operation-a", "apply-retains-original-receipt.receipt.operation_id");
            Check(value.Receipt!.Tenant == "tenant-a", "apply-retains-original-receipt.receipt.tenant");
            Check(value.Receipt!.Id == "policy-a", "apply-retains-original-receipt.receipt.id");
            Check(value.Receipt!.RecordKind.Value == 1, "apply-retains-original-receipt.receipt.record_kind");
            Check(value.Receipt!.Generation == 18446744073709551615UL, "apply-retains-original-receipt.receipt.generation");
            Check(value.Receipt!.ContentDigest == "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", "apply-retains-original-receipt.receipt.content_digest");
            Check(value.Receipt!.Revoked == false, "apply-retains-original-receipt.receipt.revoked");
        }
        {
            var value = new Profile.GetPolicyOperationRequest("operation-a");
            Check(value.OperationId == "operation-a", "get-policy-operation-known-id.operation_id");
        }
        {
            var value = new Profile.GetPolicyOperationResponse(null);
            Check(!(value.Receipt is not null), "operation-recovery-not-retained-is-unknown.receipt.presence");
        }
        {
            var value = new Profile.GetPolicyOperationResponse(new Profile.CapabilityPolicyOperation("operation-a", "tenant-a", "policy-a", new Profile.CapabilityPolicyRecordKind(1), 18446744073709551615UL, "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", false));
            Check(value.Receipt is not null, "operation-recovery-original-receipt.receipt.presence");
            Check(value.Receipt!.OperationId == "operation-a", "operation-recovery-original-receipt.receipt.operation_id");
            Check(value.Receipt!.Tenant == "tenant-a", "operation-recovery-original-receipt.receipt.tenant");
            Check(value.Receipt!.Id == "policy-a", "operation-recovery-original-receipt.receipt.id");
            Check(value.Receipt!.RecordKind.Value == 1, "operation-recovery-original-receipt.receipt.record_kind");
            Check(value.Receipt!.Generation == 18446744073709551615UL, "operation-recovery-original-receipt.receipt.generation");
            Check(value.Receipt!.ContentDigest == "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", "operation-recovery-original-receipt.receipt.content_digest");
            Check(value.Receipt!.Revoked == false, "operation-recovery-original-receipt.receipt.revoked");
        }
        {
            var value = new Profile.ListCapabilitiesRequest(null, null, null, "deployment-a", false);
            Check(!(value.ContractPrefix is not null), "capabilities-absent-page-default.contract_prefix.presence");
            Check(!(value.Provider is not null), "capabilities-absent-page-default.provider.presence");
            Check(!(value.Page is not null), "capabilities-absent-page-default.page.presence");
            Check(value.DeploymentId == "deployment-a", "capabilities-absent-page-default.deployment_id");
            Check(value.IncludeNodeUsage == false, "capabilities-absent-page-default.include_node_usage");
        }
        {
            var value = new Profile.ListCapabilitiesRequest(null, null, new Profile.PageRequest(0U, null), "deployment-a", false);
            Check(!(value.ContractPrefix is not null), "capabilities-zero-page-default.contract_prefix.presence");
            Check(!(value.Provider is not null), "capabilities-zero-page-default.provider.presence");
            Check(value.Page is not null, "capabilities-zero-page-default.page.presence");
            Check(value.Page!.PageSize == 0U, "capabilities-zero-page-default.page.page_size");
            Check(!(value.Page!.PageToken is not null), "capabilities-zero-page-default.page.page_token.presence");
            Check(value.DeploymentId == "deployment-a", "capabilities-zero-page-default.deployment_id");
            Check(value.IncludeNodeUsage == false, "capabilities-zero-page-default.include_node_usage");
        }
        {
            var value = new Profile.ListCapabilitiesRequest("", "", new Profile.PageRequest(128U, null), "deployment-a", true);
            Check(value.ContractPrefix is not null, "capabilities-present-empty-filters.contract_prefix.presence");
            Check(value.ContractPrefix! == "", "capabilities-present-empty-filters.contract_prefix");
            Check(value.Provider is not null, "capabilities-present-empty-filters.provider.presence");
            Check(value.Provider! == "", "capabilities-present-empty-filters.provider");
            Check(value.Page is not null, "capabilities-present-empty-filters.page.presence");
            Check(value.Page!.PageSize == 128U, "capabilities-present-empty-filters.page.page_size");
            Check(!(value.Page!.PageToken is not null), "capabilities-present-empty-filters.page.page_token.presence");
            Check(value.DeploymentId == "deployment-a", "capabilities-present-empty-filters.deployment_id");
            Check(value.IncludeNodeUsage == true, "capabilities-present-empty-filters.include_node_usage");
        }
        {
            var value = new Profile.ListCapabilitiesRequest(null, null, new Profile.PageRequest(1U, null), "", false);
            Check(!(value.ContractPrefix is not null), "capabilities-explicit-deployment-required.contract_prefix.presence");
            Check(!(value.Provider is not null), "capabilities-explicit-deployment-required.provider.presence");
            Check(value.Page is not null, "capabilities-explicit-deployment-required.page.presence");
            Check(value.Page!.PageSize == 1U, "capabilities-explicit-deployment-required.page.page_size");
            Check(!(value.Page!.PageToken is not null), "capabilities-explicit-deployment-required.page.page_token.presence");
            Check(value.DeploymentId == "", "capabilities-explicit-deployment-required.deployment_id");
            Check(value.IncludeNodeUsage == false, "capabilities-explicit-deployment-required.include_node_usage");
        }
        {
            var value = new Profile.ListCapabilitiesRequest(null, null, new Profile.PageRequest(4294967295U, null), "deployment-a", false);
            Check(!(value.ContractPrefix is not null), "capabilities-page-too-large.contract_prefix.presence");
            Check(!(value.Provider is not null), "capabilities-page-too-large.provider.presence");
            Check(value.Page is not null, "capabilities-page-too-large.page.presence");
            Check(value.Page!.PageSize == 4294967295U, "capabilities-page-too-large.page.page_size");
            Check(!(value.Page!.PageToken is not null), "capabilities-page-too-large.page.page_token.presence");
            Check(value.DeploymentId == "deployment-a", "capabilities-page-too-large.deployment_id");
            Check(value.IncludeNodeUsage == false, "capabilities-page-too-large.include_node_usage");
        }
        {
            var value = new Profile.ListCapabilitiesResponse(new Profile.CapabilityDescriptor[] {new Profile.CapabilityDescriptor("latent:secrets/reader@0.1.0", "latent:secrets/reader@0.1.0", "local-secrets-v1", new string[] {"read"}, new Dictionary<string, string> {}, new Profile.CapabilityBindingInspection("", new Profile.CapabilityInspectionPolicy("binding-a", 18446744073709551615UL, "sha256:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"), new Profile.CapabilityInspectionPolicy[] {new Profile.CapabilityInspectionPolicy("policy-a", 9223372036854775808UL, "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa")}, "local-secrets-v1", "sha256:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb", 18446744073709551615UL, "provider-configuration-changed")), new Profile.CapabilityDescriptor("future-capability", "future-contract", "future-provider", new string[] {}, new Dictionary<string, string> {{"descriptive", "not-authority"}}, null)}, new Profile.PageResponse("opaque-capability-cursor"), new Profile.CapabilityInspectionRevision("deployment-a", "revision-a", "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", "publication:sha256:1111111111111111111111111111111111111111111111111111111111111111", 18446744073709551615UL, 9223372036854775808UL), new Profile.CapabilityResourceUsage("tenant", new Dictionary<string, ulong> {{"sessions", 18446744073709551615UL}, {"calls", 0UL}}, new string[] {"fixture-owner-unavailable"}, null, null, null), null, "sampled");
            Check(value.Capabilities.Count == 2, "redacted-capability-provider-inspection.capabilities.count");
            Check(value.Capabilities[0].Id == "latent:secrets/reader@0.1.0", "redacted-capability-provider-inspection.capabilities.0.id");
            Check(value.Capabilities[0].Contract == "latent:secrets/reader@0.1.0", "redacted-capability-provider-inspection.capabilities.0.contract");
            Check(value.Capabilities[0].Provider == "local-secrets-v1", "redacted-capability-provider-inspection.capabilities.0.provider");
            Check(value.Capabilities[0].Operations.Count == 1, "redacted-capability-provider-inspection.capabilities.0.operations.count");
            Check(value.Capabilities[0].Operations[0] == "read", "redacted-capability-provider-inspection.capabilities.0.operations.0");
            Check(value.Capabilities[0].Attributes.Count == 0, "redacted-capability-provider-inspection.capabilities.0.attributes.count");
            Check(value.Capabilities[0].Inspection is not null, "redacted-capability-provider-inspection.capabilities.0.inspection.presence");
            Check(value.Capabilities[0].Inspection!.DefinitionDigest is not null, "redacted-capability-provider-inspection.capabilities.0.inspection.definition_digest.presence");
            Check(value.Capabilities[0].Inspection!.DefinitionDigest! == "", "redacted-capability-provider-inspection.capabilities.0.inspection.definition_digest");
            Check(value.Capabilities[0].Inspection!.ProviderBinding is not null, "redacted-capability-provider-inspection.capabilities.0.inspection.provider_binding.presence");
            Check(value.Capabilities[0].Inspection!.ProviderBinding!.Id == "binding-a", "redacted-capability-provider-inspection.capabilities.0.inspection.provider_binding.id");
            Check(value.Capabilities[0].Inspection!.ProviderBinding!.Revision == 18446744073709551615UL, "redacted-capability-provider-inspection.capabilities.0.inspection.provider_binding.revision");
            Check(value.Capabilities[0].Inspection!.ProviderBinding!.Digest == "sha256:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb", "redacted-capability-provider-inspection.capabilities.0.inspection.provider_binding.digest");
            Check(value.Capabilities[0].Inspection!.Policies.Count == 1, "redacted-capability-provider-inspection.capabilities.0.inspection.policies.count");
            Check(value.Capabilities[0].Inspection!.Policies[0].Id == "policy-a", "redacted-capability-provider-inspection.capabilities.0.inspection.policies.0.id");
            Check(value.Capabilities[0].Inspection!.Policies[0].Revision == 9223372036854775808UL, "redacted-capability-provider-inspection.capabilities.0.inspection.policies.0.revision");
            Check(value.Capabilities[0].Inspection!.Policies[0].Digest == "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", "redacted-capability-provider-inspection.capabilities.0.inspection.policies.0.digest");
            Check(value.Capabilities[0].Inspection!.ProviderProfile == "local-secrets-v1", "redacted-capability-provider-inspection.capabilities.0.inspection.provider_profile");
            Check(value.Capabilities[0].Inspection!.ProviderConfigurationDigest == "sha256:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb", "redacted-capability-provider-inspection.capabilities.0.inspection.provider_configuration_digest");
            Check(value.Capabilities[0].Inspection!.ProviderConfigurationEpoch == 18446744073709551615UL, "redacted-capability-provider-inspection.capabilities.0.inspection.provider_configuration_epoch");
            Check(value.Capabilities[0].Inspection!.State == "provider-configuration-changed", "redacted-capability-provider-inspection.capabilities.0.inspection.state");
            Check(value.Capabilities[1].Id == "future-capability", "redacted-capability-provider-inspection.capabilities.1.id");
            Check(value.Capabilities[1].Contract == "future-contract", "redacted-capability-provider-inspection.capabilities.1.contract");
            Check(value.Capabilities[1].Provider == "future-provider", "redacted-capability-provider-inspection.capabilities.1.provider");
            Check(value.Capabilities[1].Operations.Count == 0, "redacted-capability-provider-inspection.capabilities.1.operations.count");
            Check(value.Capabilities[1].Attributes.Count == 1, "redacted-capability-provider-inspection.capabilities.1.attributes.count");
            Check(value.Capabilities[1].Attributes["descriptive"] == "not-authority", "redacted-capability-provider-inspection.capabilities.1.attributes.0");
            Check(!(value.Capabilities[1].Inspection is not null), "redacted-capability-provider-inspection.capabilities.1.inspection.presence");
            Check(value.Page is not null, "redacted-capability-provider-inspection.page.presence");
            Check(value.Page!.NextPageToken is not null, "redacted-capability-provider-inspection.page.next_page_token.presence");
            Check(value.Page!.NextPageToken! == "opaque-capability-cursor", "redacted-capability-provider-inspection.page.next_page_token");
            Check(value.Revision is not null, "redacted-capability-provider-inspection.revision.presence");
            Check(value.Revision!.DeploymentId == "deployment-a", "redacted-capability-provider-inspection.revision.deployment_id");
            Check(value.Revision!.RevisionId == "revision-a", "redacted-capability-provider-inspection.revision.revision_id");
            Check(value.Revision!.ComponentDigest == "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", "redacted-capability-provider-inspection.revision.component_digest");
            Check(value.Revision!.PublicationId is not null, "redacted-capability-provider-inspection.revision.publication_id.presence");
            Check(value.Revision!.PublicationId! == "publication:sha256:1111111111111111111111111111111111111111111111111111111111111111", "redacted-capability-provider-inspection.revision.publication_id");
            Check(value.Revision!.RouteGeneration == 18446744073709551615UL, "redacted-capability-provider-inspection.revision.route_generation");
            Check(value.Revision!.CatalogTransaction == 9223372036854775808UL, "redacted-capability-provider-inspection.revision.catalog_transaction");
            Check(value.TenantUsage is not null, "redacted-capability-provider-inspection.tenant_usage.presence");
            Check(value.TenantUsage!.Scope == "tenant", "redacted-capability-provider-inspection.tenant_usage.scope");
            Check(value.TenantUsage!.Counters.Count == 2, "redacted-capability-provider-inspection.tenant_usage.counters.count");
            Check(value.TenantUsage!.Counters["sessions"] == 18446744073709551615UL, "redacted-capability-provider-inspection.tenant_usage.counters.0");
            Check(value.TenantUsage!.Counters["calls"] == 0UL, "redacted-capability-provider-inspection.tenant_usage.counters.1");
            Check(value.TenantUsage!.Unavailable.Count == 1, "redacted-capability-provider-inspection.tenant_usage.unavailable.count");
            Check(value.TenantUsage!.Unavailable[0] == "fixture-owner-unavailable", "redacted-capability-provider-inspection.tenant_usage.unavailable.0");
            Check(!(value.TenantUsage!.StreamQuarantinedConnections is not null), "redacted-capability-provider-inspection.tenant_usage.stream_quarantined_connections.presence");
            Check(!(value.TenantUsage!.StreamWaitingReads is not null), "redacted-capability-provider-inspection.tenant_usage.stream_waiting_reads.presence");
            Check(!(value.TenantUsage!.StreamAvailableConnectionSlots is not null), "redacted-capability-provider-inspection.tenant_usage.stream_available_connection_slots.presence");
            Check(!(value.NodeUsage is not null), "redacted-capability-provider-inspection.node_usage.presence");
            Check(value.State == "sampled", "redacted-capability-provider-inspection.state");
        }
        {
            var value = new Profile.ListCapabilitiesResponse(new Profile.CapabilityDescriptor[] {}, null, null, null, new Profile.CapabilityResourceUsage("node", new Dictionary<string, ulong> {}, new string[] {"provider-pools-no-retained-owner", "audit-owner-not-configured"}, null, null, null), "binding-plan-unavailable");
            Check(value.Capabilities.Count == 0, "missing-provider-plan-not-zero-usage.capabilities.count");
            Check(!(value.Page is not null), "missing-provider-plan-not-zero-usage.page.presence");
            Check(!(value.Revision is not null), "missing-provider-plan-not-zero-usage.revision.presence");
            Check(!(value.TenantUsage is not null), "missing-provider-plan-not-zero-usage.tenant_usage.presence");
            Check(value.NodeUsage is not null, "missing-provider-plan-not-zero-usage.node_usage.presence");
            Check(value.NodeUsage!.Scope == "node", "missing-provider-plan-not-zero-usage.node_usage.scope");
            Check(value.NodeUsage!.Counters.Count == 0, "missing-provider-plan-not-zero-usage.node_usage.counters.count");
            Check(value.NodeUsage!.Unavailable.Count == 2, "missing-provider-plan-not-zero-usage.node_usage.unavailable.count");
            Check(value.NodeUsage!.Unavailable[0] == "provider-pools-no-retained-owner", "missing-provider-plan-not-zero-usage.node_usage.unavailable.0");
            Check(value.NodeUsage!.Unavailable[1] == "audit-owner-not-configured", "missing-provider-plan-not-zero-usage.node_usage.unavailable.1");
            Check(!(value.NodeUsage!.StreamQuarantinedConnections is not null), "missing-provider-plan-not-zero-usage.node_usage.stream_quarantined_connections.presence");
            Check(!(value.NodeUsage!.StreamWaitingReads is not null), "missing-provider-plan-not-zero-usage.node_usage.stream_waiting_reads.presence");
            Check(!(value.NodeUsage!.StreamAvailableConnectionSlots is not null), "missing-provider-plan-not-zero-usage.node_usage.stream_available_connection_slots.presence");
            Check(value.State == "binding-plan-unavailable", "missing-provider-plan-not-zero-usage.state");
        }
        {
            var value = new Profile.ListCapabilitiesResponse(new Profile.CapabilityDescriptor[] {}, null, null, null, new Profile.CapabilityResourceUsage("node", new Dictionary<string, ulong> {{"stream_owners", 0UL}, {"stream_connections", 0UL}}, new string[] {}, 0UL, null, null), "binding-plan-unavailable");
            Check(value.Capabilities.Count == 0, "observed-stream-quarantine-zero.capabilities.count");
            Check(!(value.Page is not null), "observed-stream-quarantine-zero.page.presence");
            Check(!(value.Revision is not null), "observed-stream-quarantine-zero.revision.presence");
            Check(!(value.TenantUsage is not null), "observed-stream-quarantine-zero.tenant_usage.presence");
            Check(value.NodeUsage is not null, "observed-stream-quarantine-zero.node_usage.presence");
            Check(value.NodeUsage!.Scope == "node", "observed-stream-quarantine-zero.node_usage.scope");
            Check(value.NodeUsage!.Counters.Count == 2, "observed-stream-quarantine-zero.node_usage.counters.count");
            Check(value.NodeUsage!.Counters["stream_owners"] == 0UL, "observed-stream-quarantine-zero.node_usage.counters.0");
            Check(value.NodeUsage!.Counters["stream_connections"] == 0UL, "observed-stream-quarantine-zero.node_usage.counters.1");
            Check(value.NodeUsage!.Unavailable.Count == 0, "observed-stream-quarantine-zero.node_usage.unavailable.count");
            Check(value.NodeUsage!.StreamQuarantinedConnections is not null, "observed-stream-quarantine-zero.node_usage.stream_quarantined_connections.presence");
            Check(value.NodeUsage!.StreamQuarantinedConnections!.Value == 0UL, "observed-stream-quarantine-zero.node_usage.stream_quarantined_connections");
            Check(!(value.NodeUsage!.StreamWaitingReads is not null), "observed-stream-quarantine-zero.node_usage.stream_waiting_reads.presence");
            Check(!(value.NodeUsage!.StreamAvailableConnectionSlots is not null), "observed-stream-quarantine-zero.node_usage.stream_available_connection_slots.presence");
            Check(value.State == "binding-plan-unavailable", "observed-stream-quarantine-zero.state");
        }
        {
            var value = new Profile.ListCapabilitiesResponse(new Profile.CapabilityDescriptor[] {}, null, null, null, new Profile.CapabilityResourceUsage("node", new Dictionary<string, ulong> {{"stream_owners", 3UL}, {"stream_connections", 2UL}}, new string[] {}, 1UL, null, null), "binding-plan-unavailable");
            Check(value.Capabilities.Count == 0, "observed-stream-quarantine-retained.capabilities.count");
            Check(!(value.Page is not null), "observed-stream-quarantine-retained.page.presence");
            Check(!(value.Revision is not null), "observed-stream-quarantine-retained.revision.presence");
            Check(!(value.TenantUsage is not null), "observed-stream-quarantine-retained.tenant_usage.presence");
            Check(value.NodeUsage is not null, "observed-stream-quarantine-retained.node_usage.presence");
            Check(value.NodeUsage!.Scope == "node", "observed-stream-quarantine-retained.node_usage.scope");
            Check(value.NodeUsage!.Counters.Count == 2, "observed-stream-quarantine-retained.node_usage.counters.count");
            Check(value.NodeUsage!.Counters["stream_owners"] == 3UL, "observed-stream-quarantine-retained.node_usage.counters.0");
            Check(value.NodeUsage!.Counters["stream_connections"] == 2UL, "observed-stream-quarantine-retained.node_usage.counters.1");
            Check(value.NodeUsage!.Unavailable.Count == 0, "observed-stream-quarantine-retained.node_usage.unavailable.count");
            Check(value.NodeUsage!.StreamQuarantinedConnections is not null, "observed-stream-quarantine-retained.node_usage.stream_quarantined_connections.presence");
            Check(value.NodeUsage!.StreamQuarantinedConnections!.Value == 1UL, "observed-stream-quarantine-retained.node_usage.stream_quarantined_connections");
            Check(!(value.NodeUsage!.StreamWaitingReads is not null), "observed-stream-quarantine-retained.node_usage.stream_waiting_reads.presence");
            Check(!(value.NodeUsage!.StreamAvailableConnectionSlots is not null), "observed-stream-quarantine-retained.node_usage.stream_available_connection_slots.presence");
            Check(value.State == "binding-plan-unavailable", "observed-stream-quarantine-retained.state");
        }
        {
            var value = new Profile.ListCapabilitiesResponse(new Profile.CapabilityDescriptor[] {}, null, null, null, new Profile.CapabilityResourceUsage("node", new Dictionary<string, ulong> {{"stream_connections", 1UL}, {"stream_pending_operations", 1UL}}, new string[] {}, null, 1UL, null), "binding-plan-unavailable");
            Check(value.Capabilities.Count == 0, "observed-stream-waiting-read.capabilities.count");
            Check(!(value.Page is not null), "observed-stream-waiting-read.page.presence");
            Check(!(value.Revision is not null), "observed-stream-waiting-read.revision.presence");
            Check(!(value.TenantUsage is not null), "observed-stream-waiting-read.tenant_usage.presence");
            Check(value.NodeUsage is not null, "observed-stream-waiting-read.node_usage.presence");
            Check(value.NodeUsage!.Scope == "node", "observed-stream-waiting-read.node_usage.scope");
            Check(value.NodeUsage!.Counters.Count == 2, "observed-stream-waiting-read.node_usage.counters.count");
            Check(value.NodeUsage!.Counters["stream_connections"] == 1UL, "observed-stream-waiting-read.node_usage.counters.0");
            Check(value.NodeUsage!.Counters["stream_pending_operations"] == 1UL, "observed-stream-waiting-read.node_usage.counters.1");
            Check(value.NodeUsage!.Unavailable.Count == 0, "observed-stream-waiting-read.node_usage.unavailable.count");
            Check(!(value.NodeUsage!.StreamQuarantinedConnections is not null), "observed-stream-waiting-read.node_usage.stream_quarantined_connections.presence");
            Check(value.NodeUsage!.StreamWaitingReads is not null, "observed-stream-waiting-read.node_usage.stream_waiting_reads.presence");
            Check(value.NodeUsage!.StreamWaitingReads!.Value == 1UL, "observed-stream-waiting-read.node_usage.stream_waiting_reads");
            Check(!(value.NodeUsage!.StreamAvailableConnectionSlots is not null), "observed-stream-waiting-read.node_usage.stream_available_connection_slots.presence");
            Check(value.State == "binding-plan-unavailable", "observed-stream-waiting-read.state");
        }
        {
            var value = new Profile.ListCapabilitiesResponse(new Profile.CapabilityDescriptor[] {}, null, null, null, new Profile.CapabilityResourceUsage("node", new Dictionary<string, ulong> {{"stream_configuration_epoch", 1UL}, {"stream_stopped", 0UL}}, new string[] {}, null, null, 0UL), "binding-plan-unavailable");
            Check(value.Capabilities.Count == 0, "observed-stream-full.capabilities.count");
            Check(!(value.Page is not null), "observed-stream-full.page.presence");
            Check(!(value.Revision is not null), "observed-stream-full.revision.presence");
            Check(!(value.TenantUsage is not null), "observed-stream-full.tenant_usage.presence");
            Check(value.NodeUsage is not null, "observed-stream-full.node_usage.presence");
            Check(value.NodeUsage!.Scope == "node", "observed-stream-full.node_usage.scope");
            Check(value.NodeUsage!.Counters.Count == 2, "observed-stream-full.node_usage.counters.count");
            Check(value.NodeUsage!.Counters["stream_configuration_epoch"] == 1UL, "observed-stream-full.node_usage.counters.0");
            Check(value.NodeUsage!.Counters["stream_stopped"] == 0UL, "observed-stream-full.node_usage.counters.1");
            Check(value.NodeUsage!.Unavailable.Count == 0, "observed-stream-full.node_usage.unavailable.count");
            Check(!(value.NodeUsage!.StreamQuarantinedConnections is not null), "observed-stream-full.node_usage.stream_quarantined_connections.presence");
            Check(!(value.NodeUsage!.StreamWaitingReads is not null), "observed-stream-full.node_usage.stream_waiting_reads.presence");
            Check(value.NodeUsage!.StreamAvailableConnectionSlots is not null, "observed-stream-full.node_usage.stream_available_connection_slots.presence");
            Check(value.NodeUsage!.StreamAvailableConnectionSlots!.Value == 0UL, "observed-stream-full.node_usage.stream_available_connection_slots");
            Check(value.State == "binding-plan-unavailable", "observed-stream-full.state");
        }
        {
            var value = new Profile.ListCapabilitiesResponse(new Profile.CapabilityDescriptor[] {}, null, null, null, new Profile.CapabilityResourceUsage("node", new Dictionary<string, ulong> {{"stream_configuration_epoch", 2UL}, {"stream_stopped", 0UL}, {"stream_retired_generations", 1UL}}, new string[] {}, null, null, 3UL), "binding-plan-unavailable");
            Check(value.Capabilities.Count == 0, "observed-stream-available.capabilities.count");
            Check(!(value.Page is not null), "observed-stream-available.page.presence");
            Check(!(value.Revision is not null), "observed-stream-available.revision.presence");
            Check(!(value.TenantUsage is not null), "observed-stream-available.tenant_usage.presence");
            Check(value.NodeUsage is not null, "observed-stream-available.node_usage.presence");
            Check(value.NodeUsage!.Scope == "node", "observed-stream-available.node_usage.scope");
            Check(value.NodeUsage!.Counters.Count == 3, "observed-stream-available.node_usage.counters.count");
            Check(value.NodeUsage!.Counters["stream_configuration_epoch"] == 2UL, "observed-stream-available.node_usage.counters.0");
            Check(value.NodeUsage!.Counters["stream_stopped"] == 0UL, "observed-stream-available.node_usage.counters.1");
            Check(value.NodeUsage!.Counters["stream_retired_generations"] == 1UL, "observed-stream-available.node_usage.counters.2");
            Check(value.NodeUsage!.Unavailable.Count == 0, "observed-stream-available.node_usage.unavailable.count");
            Check(!(value.NodeUsage!.StreamQuarantinedConnections is not null), "observed-stream-available.node_usage.stream_quarantined_connections.presence");
            Check(!(value.NodeUsage!.StreamWaitingReads is not null), "observed-stream-available.node_usage.stream_waiting_reads.presence");
            Check(value.NodeUsage!.StreamAvailableConnectionSlots is not null, "observed-stream-available.node_usage.stream_available_connection_slots.presence");
            Check(value.NodeUsage!.StreamAvailableConnectionSlots!.Value == 3UL, "observed-stream-available.node_usage.stream_available_connection_slots");
            Check(value.State == "binding-plan-unavailable", "observed-stream-available.state");
        }
        {
            var value = new Profile.CapabilityInspectionCeiling(0U, 18446744073709551615UL, 0UL, 18446744073709551615UL);
            Check(value.Operations == 0U, "typed-ceiling-zero-and-max-not-grant.operations");
            Check(value.InputBytes == 18446744073709551615UL, "typed-ceiling-zero-and-max-not-grant.input_bytes");
            Check(value.OutputBytes == 0UL, "typed-ceiling-zero-and-max-not-grant.output_bytes");
            Check(value.WallTimeMillis == 18446744073709551615UL, "typed-ceiling-zero-and-max-not-grant.wall_time_millis");
        }
        {
            var value = new Profile.CallOptions(null);
            Check(!(value.TimeoutMillis is not null), "local-timeout-absent.timeout_millis.presence");
        }
        {
            var value = new Profile.CallOptions(0UL);
            Check(value.TimeoutMillis is not null, "local-timeout-zero.timeout_millis.presence");
            Check(value.TimeoutMillis!.Value == 0UL, "local-timeout-zero.timeout_millis");
        }
        {
            var value = new Profile.CallOptions(18446744073709551615UL);
            Check(value.TimeoutMillis is not null, "local-timeout-max-not-wrapped.timeout_millis.presence");
            Check(value.TimeoutMillis!.Value == 18446744073709551615UL, "local-timeout-max-not-wrapped.timeout_millis");
        }
        {
            var value = new Profile.ClientFailure(new Profile.FailureCategory(1), "local-cancelled", null, null, false, new Profile.OutcomeKnowledge(1), new Profile.RequestIdentity("activation-a", null), null, null, null, null);
            Check(value.Category.Value == 1, "local-cancel-before-dispatch.category");
            Check(value.Message == "local-cancelled", "local-cancel-before-dispatch.message");
            Check(!(value.GrpcStatus is not null), "local-cancel-before-dispatch.grpc_status.presence");
            Check(!(value.PlatformError is not null), "local-cancel-before-dispatch.platform_error.presence");
            Check(value.Dispatched == false, "local-cancel-before-dispatch.dispatched");
            Check(value.Outcome.Value == 1, "local-cancel-before-dispatch.outcome");
            Check(value.Identity.ActivationId is not null, "local-cancel-before-dispatch.identity.activation_id.presence");
            Check(value.Identity.ActivationId! == "activation-a", "local-cancel-before-dispatch.identity.activation_id");
            Check(!(value.Identity.OperationId is not null), "local-cancel-before-dispatch.identity.operation_id.presence");
            Check(!(value.AuditAck is not null), "local-cancel-before-dispatch.audit_ack.presence");
            Check(!(value.AuditStatus is not null), "local-cancel-before-dispatch.audit_status.presence");
            Check(!(value.UnsupportedWireValue is not null), "local-cancel-before-dispatch.unsupported_wire_value.presence");
            Check(!(value.AuditAttemptSequence is not null), "local-cancel-before-dispatch.audit_attempt_sequence.presence");
        }
        {
            var value = new Profile.ClientFailure(new Profile.FailureCategory(2), "deadline", 4, null, true, new Profile.OutcomeKnowledge(2), new Profile.RequestIdentity(null, "operation-a"), new Profile.AuditAck(new Profile.AuditAckStatus(2), 18446744073709551615UL), "outcome-unknown", null, 18446744073709551615UL);
            Check(value.Category.Value == 2, "deadline-after-dispatch-is-uncertain.category");
            Check(value.Message == "deadline", "deadline-after-dispatch-is-uncertain.message");
            Check(value.GrpcStatus is not null, "deadline-after-dispatch-is-uncertain.grpc_status.presence");
            Check(value.GrpcStatus!.Value == 4, "deadline-after-dispatch-is-uncertain.grpc_status");
            Check(!(value.PlatformError is not null), "deadline-after-dispatch-is-uncertain.platform_error.presence");
            Check(value.Dispatched == true, "deadline-after-dispatch-is-uncertain.dispatched");
            Check(value.Outcome.Value == 2, "deadline-after-dispatch-is-uncertain.outcome");
            Check(!(value.Identity.ActivationId is not null), "deadline-after-dispatch-is-uncertain.identity.activation_id.presence");
            Check(value.Identity.OperationId is not null, "deadline-after-dispatch-is-uncertain.identity.operation_id.presence");
            Check(value.Identity.OperationId! == "operation-a", "deadline-after-dispatch-is-uncertain.identity.operation_id");
            Check(value.AuditAck is not null, "deadline-after-dispatch-is-uncertain.audit_ack.presence");
            Check(value.AuditAck!.Status.Value == 2, "deadline-after-dispatch-is-uncertain.audit_ack.status");
            Check(value.AuditAck!.AttemptSequence is not null, "deadline-after-dispatch-is-uncertain.audit_ack.attempt_sequence.presence");
            Check(value.AuditAck!.AttemptSequence!.Value == 18446744073709551615UL, "deadline-after-dispatch-is-uncertain.audit_ack.attempt_sequence");
            Check(value.AuditStatus is not null, "deadline-after-dispatch-is-uncertain.audit_status.presence");
            Check(value.AuditStatus! == "outcome-unknown", "deadline-after-dispatch-is-uncertain.audit_status");
            Check(!(value.UnsupportedWireValue is not null), "deadline-after-dispatch-is-uncertain.unsupported_wire_value.presence");
            Check(value.AuditAttemptSequence is not null, "deadline-after-dispatch-is-uncertain.audit_attempt_sequence.presence");
            Check(value.AuditAttemptSequence!.Value == 18446744073709551615UL, "deadline-after-dispatch-is-uncertain.audit_attempt_sequence");
        }
        {
            var value = new Profile.ClientFailure(new Profile.FailureCategory(4), "capability-policy-conflict", 9, new Profile.PlatformError("state-conflict", "capability-policy-conflict", false, new Profile.ErrorDetail[] {new Profile.ErrorDetail("future-detail", new Dictionary<string, string> {{"value", "retained"}})}), true, new Profile.OutcomeKnowledge(3), new Profile.RequestIdentity(null, "operation-a"), null, null, null, null);
            Check(value.Category.Value == 4, "rpc-conflict-retains-request-identity.category");
            Check(value.Message == "capability-policy-conflict", "rpc-conflict-retains-request-identity.message");
            Check(value.GrpcStatus is not null, "rpc-conflict-retains-request-identity.grpc_status.presence");
            Check(value.GrpcStatus!.Value == 9, "rpc-conflict-retains-request-identity.grpc_status");
            Check(value.PlatformError is not null, "rpc-conflict-retains-request-identity.platform_error.presence");
            Check(value.PlatformError!.Code == "state-conflict", "rpc-conflict-retains-request-identity.platform_error.code");
            Check(value.PlatformError!.Message == "capability-policy-conflict", "rpc-conflict-retains-request-identity.platform_error.message");
            Check(value.PlatformError!.Retryable == false, "rpc-conflict-retains-request-identity.platform_error.retryable");
            Check(value.PlatformError!.DetailItems.Count == 1, "rpc-conflict-retains-request-identity.platform_error.detail_items.count");
            Check(value.PlatformError!.DetailItems[0].Kind == "future-detail", "rpc-conflict-retains-request-identity.platform_error.detail_items.0.kind");
            Check(value.PlatformError!.DetailItems[0].Fields.Count == 1, "rpc-conflict-retains-request-identity.platform_error.detail_items.0.fields.count");
            Check(value.PlatformError!.DetailItems[0].Fields["value"] == "retained", "rpc-conflict-retains-request-identity.platform_error.detail_items.0.fields.0");
            Check(value.Dispatched == true, "rpc-conflict-retains-request-identity.dispatched");
            Check(value.Outcome.Value == 3, "rpc-conflict-retains-request-identity.outcome");
            Check(!(value.Identity.ActivationId is not null), "rpc-conflict-retains-request-identity.identity.activation_id.presence");
            Check(value.Identity.OperationId is not null, "rpc-conflict-retains-request-identity.identity.operation_id.presence");
            Check(value.Identity.OperationId! == "operation-a", "rpc-conflict-retains-request-identity.identity.operation_id");
            Check(!(value.AuditAck is not null), "rpc-conflict-retains-request-identity.audit_ack.presence");
            Check(!(value.AuditStatus is not null), "rpc-conflict-retains-request-identity.audit_status.presence");
            Check(!(value.UnsupportedWireValue is not null), "rpc-conflict-retains-request-identity.unsupported_wire_value.presence");
            Check(!(value.AuditAttemptSequence is not null), "rpc-conflict-retains-request-identity.audit_attempt_sequence.presence");
        }
        {
            var value = new Profile.ClientFailure(new Profile.FailureCategory(5), "invalid-response", null, null, true, new Profile.OutcomeKnowledge(2), new Profile.RequestIdentity("activation-a", "operation-a"), null, null, new Profile.UnsupportedWireValue("phase", "future-phase-not-authority"), null);
            Check(value.Category.Value == 5, "decode-failure-retains-known-identity.category");
            Check(value.Message == "invalid-response", "decode-failure-retains-known-identity.message");
            Check(!(value.GrpcStatus is not null), "decode-failure-retains-known-identity.grpc_status.presence");
            Check(!(value.PlatformError is not null), "decode-failure-retains-known-identity.platform_error.presence");
            Check(value.Dispatched == true, "decode-failure-retains-known-identity.dispatched");
            Check(value.Outcome.Value == 2, "decode-failure-retains-known-identity.outcome");
            Check(value.Identity.ActivationId is not null, "decode-failure-retains-known-identity.identity.activation_id.presence");
            Check(value.Identity.ActivationId! == "activation-a", "decode-failure-retains-known-identity.identity.activation_id");
            Check(value.Identity.OperationId is not null, "decode-failure-retains-known-identity.identity.operation_id.presence");
            Check(value.Identity.OperationId! == "operation-a", "decode-failure-retains-known-identity.identity.operation_id");
            Check(!(value.AuditAck is not null), "decode-failure-retains-known-identity.audit_ack.presence");
            Check(!(value.AuditStatus is not null), "decode-failure-retains-known-identity.audit_status.presence");
            Check(value.UnsupportedWireValue is not null, "decode-failure-retains-known-identity.unsupported_wire_value.presence");
            Check(value.UnsupportedWireValue!.Field == "phase", "decode-failure-retains-known-identity.unsupported_wire_value.field");
            Check(value.UnsupportedWireValue!.Value == "future-phase-not-authority", "decode-failure-retains-known-identity.unsupported_wire_value.value");
            Check(!(value.AuditAttemptSequence is not null), "decode-failure-retains-known-identity.audit_attempt_sequence.presence");
        }
        {
            var value = new Profile.ResponseMetadata(new Profile.RequestIdentity(null, "operation-a"), new Profile.OutcomeKnowledge(3), new Profile.AuditAck(new Profile.AuditAckStatus(2), 18446744073709551615UL), "outcome-unknown", 18446744073709551615UL);
            Check(!(value.Identity.ActivationId is not null), "observed-receipt-audit-outcome-independent.identity.activation_id.presence");
            Check(value.Identity.OperationId is not null, "observed-receipt-audit-outcome-independent.identity.operation_id.presence");
            Check(value.Identity.OperationId! == "operation-a", "observed-receipt-audit-outcome-independent.identity.operation_id");
            Check(value.Outcome.Value == 3, "observed-receipt-audit-outcome-independent.outcome");
            Check(value.AuditAck is not null, "observed-receipt-audit-outcome-independent.audit_ack.presence");
            Check(value.AuditAck!.Status.Value == 2, "observed-receipt-audit-outcome-independent.audit_ack.status");
            Check(value.AuditAck!.AttemptSequence is not null, "observed-receipt-audit-outcome-independent.audit_ack.attempt_sequence.presence");
            Check(value.AuditAck!.AttemptSequence!.Value == 18446744073709551615UL, "observed-receipt-audit-outcome-independent.audit_ack.attempt_sequence");
            Check(value.AuditStatus is not null, "observed-receipt-audit-outcome-independent.audit_status.presence");
            Check(value.AuditStatus! == "outcome-unknown", "observed-receipt-audit-outcome-independent.audit_status");
            Check(value.AuditAttemptSequence is not null, "observed-receipt-audit-outcome-independent.audit_attempt_sequence.presence");
            Check(value.AuditAttemptSequence!.Value == 18446744073709551615UL, "observed-receipt-audit-outcome-independent.audit_attempt_sequence");
        }
        {
            var value = new Profile.ResponseMetadata(new Profile.RequestIdentity(null, "operation-a"), new Profile.OutcomeKnowledge(3), null, null, null);
            Check(!(value.Identity.ActivationId is not null), "policy-response-has-no-fabricated-audit.identity.activation_id.presence");
            Check(value.Identity.OperationId is not null, "policy-response-has-no-fabricated-audit.identity.operation_id.presence");
            Check(value.Identity.OperationId! == "operation-a", "policy-response-has-no-fabricated-audit.identity.operation_id");
            Check(value.Outcome.Value == 3, "policy-response-has-no-fabricated-audit.outcome");
            Check(!(value.AuditAck is not null), "policy-response-has-no-fabricated-audit.audit_ack.presence");
            Check(!(value.AuditStatus is not null), "policy-response-has-no-fabricated-audit.audit_status.presence");
            Check(!(value.AuditAttemptSequence is not null), "policy-response-has-no-fabricated-audit.audit_attempt_sequence.presence");
        }
        {
            var value = new Profile.ResponseMetadata(new Profile.RequestIdentity(null, "operation-a"), new Profile.OutcomeKnowledge(2), null, null, null);
            Check(!(value.Identity.ActivationId is not null), "missing-recovery-keeps-outcome-unknown.identity.activation_id.presence");
            Check(value.Identity.OperationId is not null, "missing-recovery-keeps-outcome-unknown.identity.operation_id.presence");
            Check(value.Identity.OperationId! == "operation-a", "missing-recovery-keeps-outcome-unknown.identity.operation_id");
            Check(value.Outcome.Value == 2, "missing-recovery-keeps-outcome-unknown.outcome");
            Check(!(value.AuditAck is not null), "missing-recovery-keeps-outcome-unknown.audit_ack.presence");
            Check(!(value.AuditStatus is not null), "missing-recovery-keeps-outcome-unknown.audit_status.presence");
            Check(!(value.AuditAttemptSequence is not null), "missing-recovery-keeps-outcome-unknown.audit_attempt_sequence.presence");
        }
        {
            var value = new Profile.ResponseMetadata(new Profile.RequestIdentity(null, "operation-a"), new Profile.OutcomeKnowledge(91), new Profile.AuditAck(new Profile.AuditAckStatus(91), 0UL), "future-audit-status", 0UL);
            Check(!(value.Identity.ActivationId is not null), "unknown-audit-enum-and-status.identity.activation_id.presence");
            Check(value.Identity.OperationId is not null, "unknown-audit-enum-and-status.identity.operation_id.presence");
            Check(value.Identity.OperationId! == "operation-a", "unknown-audit-enum-and-status.identity.operation_id");
            Check(value.Outcome.Value == 91, "unknown-audit-enum-and-status.outcome");
            Check(value.AuditAck is not null, "unknown-audit-enum-and-status.audit_ack.presence");
            Check(value.AuditAck!.Status.Value == 91, "unknown-audit-enum-and-status.audit_ack.status");
            Check(value.AuditAck!.AttemptSequence is not null, "unknown-audit-enum-and-status.audit_ack.attempt_sequence.presence");
            Check(value.AuditAck!.AttemptSequence!.Value == 0UL, "unknown-audit-enum-and-status.audit_ack.attempt_sequence");
            Check(value.AuditStatus is not null, "unknown-audit-enum-and-status.audit_status.presence");
            Check(value.AuditStatus! == "future-audit-status", "unknown-audit-enum-and-status.audit_status");
            Check(value.AuditAttemptSequence is not null, "unknown-audit-enum-and-status.audit_attempt_sequence.presence");
            Check(value.AuditAttemptSequence!.Value == 0UL, "unknown-audit-enum-and-status.audit_attempt_sequence");
        }
        {
            var value = new Profile.ResponseMetadata(new Profile.RequestIdentity(null, "operation-a"), new Profile.OutcomeKnowledge(3), null, "future-state", 18446744073709551615UL);
            Check(!(value.Identity.ActivationId is not null), "unknown-audit-header-and-max-attempt.identity.activation_id.presence");
            Check(value.Identity.OperationId is not null, "unknown-audit-header-and-max-attempt.identity.operation_id.presence");
            Check(value.Identity.OperationId! == "operation-a", "unknown-audit-header-and-max-attempt.identity.operation_id");
            Check(value.Outcome.Value == 3, "unknown-audit-header-and-max-attempt.outcome");
            Check(!(value.AuditAck is not null), "unknown-audit-header-and-max-attempt.audit_ack.presence");
            Check(value.AuditStatus is not null, "unknown-audit-header-and-max-attempt.audit_status.presence");
            Check(value.AuditStatus! == "future-state", "unknown-audit-header-and-max-attempt.audit_status");
            Check(value.AuditAttemptSequence is not null, "unknown-audit-header-and-max-attempt.audit_attempt_sequence.presence");
            Check(value.AuditAttemptSequence!.Value == 18446744073709551615UL, "unknown-audit-header-and-max-attempt.audit_attempt_sequence");
        }
        {
            var value = new Profile.ClientFailure(new Profile.FailureCategory(4), "rpc-failure", 13, null, true, new Profile.OutcomeKnowledge(2), new Profile.RequestIdentity(null, "operation-a"), null, "future-state", null, 18446744073709551615UL);
            Check(value.Category.Value == 4, "failed-rpc-unknown-audit-header-and-max-attempt.category");
            Check(value.Message == "rpc-failure", "failed-rpc-unknown-audit-header-and-max-attempt.message");
            Check(value.GrpcStatus is not null, "failed-rpc-unknown-audit-header-and-max-attempt.grpc_status.presence");
            Check(value.GrpcStatus!.Value == 13, "failed-rpc-unknown-audit-header-and-max-attempt.grpc_status");
            Check(!(value.PlatformError is not null), "failed-rpc-unknown-audit-header-and-max-attempt.platform_error.presence");
            Check(value.Dispatched == true, "failed-rpc-unknown-audit-header-and-max-attempt.dispatched");
            Check(value.Outcome.Value == 2, "failed-rpc-unknown-audit-header-and-max-attempt.outcome");
            Check(!(value.Identity.ActivationId is not null), "failed-rpc-unknown-audit-header-and-max-attempt.identity.activation_id.presence");
            Check(value.Identity.OperationId is not null, "failed-rpc-unknown-audit-header-and-max-attempt.identity.operation_id.presence");
            Check(value.Identity.OperationId! == "operation-a", "failed-rpc-unknown-audit-header-and-max-attempt.identity.operation_id");
            Check(!(value.AuditAck is not null), "failed-rpc-unknown-audit-header-and-max-attempt.audit_ack.presence");
            Check(value.AuditStatus is not null, "failed-rpc-unknown-audit-header-and-max-attempt.audit_status.presence");
            Check(value.AuditStatus! == "future-state", "failed-rpc-unknown-audit-header-and-max-attempt.audit_status");
            Check(!(value.UnsupportedWireValue is not null), "failed-rpc-unknown-audit-header-and-max-attempt.unsupported_wire_value.presence");
            Check(value.AuditAttemptSequence is not null, "failed-rpc-unknown-audit-header-and-max-attempt.audit_attempt_sequence.presence");
            Check(value.AuditAttemptSequence!.Value == 18446744073709551615UL, "failed-rpc-unknown-audit-header-and-max-attempt.audit_attempt_sequence");
        }
        {
            var value = new Profile.AuditAck(new Profile.AuditAckStatus(1), null);
            Check(value.Status.Value == 1, "audit-durable-attempt-absent.status");
            Check(!(value.AttemptSequence is not null), "audit-durable-attempt-absent.attempt_sequence.presence");
        }
        {
            var value = new Profile.AuditAck(new Profile.AuditAckStatus(3), 0UL);
            Check(value.Status.Value == 3, "audit-unavailable-attempt-zero.status");
            Check(value.AttemptSequence is not null, "audit-unavailable-attempt-zero.attempt_sequence.presence");
            Check(value.AttemptSequence!.Value == 0UL, "audit-unavailable-attempt-zero.attempt_sequence");
        }
        {
            var value = new Profile.AuditAck(new Profile.AuditAckStatus(4), null);
            Check(value.Status.Value == 4, "audit-disabled-distinct-from-absence.status");
            Check(!(value.AttemptSequence is not null), "audit-disabled-distinct-from-absence.attempt_sequence.presence");
        }
        {
            var value = new Profile.PublicationRef("", "tenant-a");
            Check(value.Id == "", "publication-reference-invalid-id.id");
            Check(value.Tenant == "tenant-a", "publication-reference-invalid-id.tenant");
        }
        {
            var value = new Profile.PublicationRef("publication:sha256:1111111111111111111111111111111111111111111111111111111111111111", "tenant-b");
            Check(value.Id == "publication:sha256:1111111111111111111111111111111111111111111111111111111111111111", "publication-reference-tenant-scope.id");
            Check(value.Tenant == "tenant-b", "publication-reference-tenant-scope.tenant");
        }
        {
            var value = new Profile.PublicationIdentity(new Profile.PublicationRef("publication:sha256:1111111111111111111111111111111111111111111111111111111111111111", "tenant-a"), "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", "sha256:1111111111111111111111111111111111111111111111111111111111111111");
            Check(value.Publication.Id == "publication:sha256:1111111111111111111111111111111111111111111111111111111111111111", "publication-original-package.publication.id");
            Check(value.Publication.Tenant == "tenant-a", "publication-original-package.publication.tenant");
            Check(value.ComponentDigest == "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", "publication-original-package.component_digest");
            Check(value.PackageDigest == "sha256:1111111111111111111111111111111111111111111111111111111111111111", "publication-original-package.package_digest");
        }
        {
            var value = new Profile.PublicationIdentity(new Profile.PublicationRef("publication:sha256:2222222222222222222222222222222222222222222222222222222222222222", "tenant-a"), "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", "sha256:2222222222222222222222222222222222222222222222222222222222222222");
            Check(value.Publication.Id == "publication:sha256:2222222222222222222222222222222222222222222222222222222222222222", "publication-corrected-package-same-component.publication.id");
            Check(value.Publication.Tenant == "tenant-a", "publication-corrected-package-same-component.publication.tenant");
            Check(value.ComponentDigest == "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", "publication-corrected-package-same-component.component_digest");
            Check(value.PackageDigest == "sha256:2222222222222222222222222222222222222222222222222222222222222222", "publication-corrected-package-same-component.package_digest");
        }
        {
            var value = new Profile.PublicationIdentity(new Profile.PublicationRef("publication:sha256:3333333333333333333333333333333333333333333333333333333333333333", "tenant-b"), "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", "sha256:2222222222222222222222222222222222222222222222222222222222222222");
            Check(value.Publication.Id == "publication:sha256:3333333333333333333333333333333333333333333333333333333333333333", "publication-other-tenant-same-package.publication.id");
            Check(value.Publication.Tenant == "tenant-b", "publication-other-tenant-same-package.publication.tenant");
            Check(value.ComponentDigest == "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", "publication-other-tenant-same-package.component_digest");
            Check(value.PackageDigest == "sha256:2222222222222222222222222222222222222222222222222222222222222222", "publication-other-tenant-same-package.package_digest");
        }
        {
            var value = new Profile.InspectHttpTargetRequest("service-a", "latent:web/application@0.1.0", "handle", "web", "revision-a", new Profile.PublicationRef("publication:sha256:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb", "tenant-a"), "reviewed-key", true, 30000UL);
            Check(value.Service == "service-a", "target-inspection-exact-bounded-publication-selector.service");
            Check(value.Contract == "latent:web/application@0.1.0", "target-inspection-exact-bounded-publication-selector.contract");
            Check(value.Function == "handle", "target-inspection-exact-bounded-publication-selector.function");
            Check(value.Route is not null, "target-inspection-exact-bounded-publication-selector.route.presence");
            Check(value.Route! == "web", "target-inspection-exact-bounded-publication-selector.route");
            Check(value.RevisionId is not null, "target-inspection-exact-bounded-publication-selector.revision_id.presence");
            Check(value.RevisionId! == "revision-a", "target-inspection-exact-bounded-publication-selector.revision_id");
            Check(value.Publication is not null, "target-inspection-exact-bounded-publication-selector.publication.presence");
            Check(value.Publication!.Id == "publication:sha256:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb", "target-inspection-exact-bounded-publication-selector.publication.id");
            Check(value.Publication!.Tenant == "tenant-a", "target-inspection-exact-bounded-publication-selector.publication.tenant");
            Check(value.RoutingKey is not null, "target-inspection-exact-bounded-publication-selector.routing_key.presence");
            Check(value.RoutingKey! == "reviewed-key", "target-inspection-exact-bounded-publication-selector.routing_key");
            Check(value.IncludePreparation == true, "target-inspection-exact-bounded-publication-selector.include_preparation");
            Check(value.MaximumWaitMillis == 30000UL, "target-inspection-exact-bounded-publication-selector.maximum_wait_millis");
        }
        {
            var value = new Profile.InspectHttpTargetResponse(1U, "tenant-a", "service-a", "latent:web/application@0.1.0", "handle", "web", new Profile.TargetObservationState(1), 18446744073709551615UL, 18446744073709551615UL, 18446744073709551615UL, 0UL, new Profile.TargetCandidate[] {new Profile.TargetCandidate("deployment-a", 18446744073709551615UL, "revision-a", "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", new Profile.PublicationRef("publication:sha256:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb", "tenant-a"), new Profile.PublicationRef("publication:sha256:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb", "tenant-a"), "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", 18446744073709551615UL, 100U, true, true, true, new Profile.TargetReason[] {new Profile.TargetReason(1)}, new Profile.TargetDependency[] {new Profile.TargetDependency("latent:runtime/clocks@0.1.0", "configured-current", "eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee", 18446744073709551615UL, new Profile.TargetDependencyRevision("binding-a", "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", 18446744073709551615UL), new Profile.TargetDependencyRevision[] {new Profile.TargetDependencyRevision("policy-a", "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", 0UL)}, "host-runtime-v1", "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa")}, new Profile.TargetPreparation(new Profile.TargetPreparationState(1), null, new Profile.DiagnosticProfile(2), "wasmtime-42", "blake3:cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc", "x86_64-unknown-linux-gnu", "baseline", "dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd", 2UL, 1UL, 18446744073709551615UL, 67108864UL, 65536UL, new Profile.ResourceBudget(18446744073709551615UL, 18446744073709551615UL, 4294967295U, 0U, 18446744073709551615UL, 0UL, 0UL, 0UL, 0UL, 0U, 0UL), new string[] {"latent:runtime/clocks@0.1.0"}, new Profile.PreparedTargetExport[] {new Profile.PreparedTargetExport("latent:web/application@0.1.0", "handle")}, new string[] {"examples:java-http-domain/types@1.0.0"}), "capsule", new Profile.InspectedHttpBinding[] {new Profile.InspectedHttpBinding("trigger-a", 18446744073709551615UL, 18446744073709551615UL, "configured-current")})}, "revision-a", false);
            Check(value.SchemaVersion == 1U, "target-inspection-ready-keeps-full-width-owner-identities.schema_version");
            Check(value.Tenant == "tenant-a", "target-inspection-ready-keeps-full-width-owner-identities.tenant");
            Check(value.Service == "service-a", "target-inspection-ready-keeps-full-width-owner-identities.service");
            Check(value.Contract == "latent:web/application@0.1.0", "target-inspection-ready-keeps-full-width-owner-identities.contract");
            Check(value.Function == "handle", "target-inspection-ready-keeps-full-width-owner-identities.function");
            Check(value.Route == "web", "target-inspection-ready-keeps-full-width-owner-identities.route");
            Check(value.State.Value == 1, "target-inspection-ready-keeps-full-width-owner-identities.state");
            Check(value.CatalogTransaction == 18446744073709551615UL, "target-inspection-ready-keeps-full-width-owner-identities.catalog_transaction");
            Check(value.RouteGeneration == 18446744073709551615UL, "target-inspection-ready-keeps-full-width-owner-identities.route_generation");
            Check(value.BindingGeneration == 18446744073709551615UL, "target-inspection-ready-keeps-full-width-owner-identities.binding_generation");
            Check(value.PolicyStoreGeneration is not null, "target-inspection-ready-keeps-full-width-owner-identities.policy_store_generation.presence");
            Check(value.PolicyStoreGeneration!.Value == 0UL, "target-inspection-ready-keeps-full-width-owner-identities.policy_store_generation");
            Check(value.Candidates.Count == 1, "target-inspection-ready-keeps-full-width-owner-identities.candidates.count");
            Check(value.Candidates[0].DeploymentId == "deployment-a", "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.deployment_id");
            Check(value.Candidates[0].DeploymentGeneration == 18446744073709551615UL, "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.deployment_generation");
            Check(value.Candidates[0].RevisionId == "revision-a", "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.revision_id");
            Check(value.Candidates[0].ComponentDigest == "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.component_digest");
            Check(value.Candidates[0].Publication is not null, "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.publication.presence");
            Check(value.Candidates[0].Publication!.Id == "publication:sha256:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb", "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.publication.id");
            Check(value.Candidates[0].Publication!.Tenant == "tenant-a", "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.publication.tenant");
            Check(value.Candidates[0].RequestedPublication is not null, "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.requested_publication.presence");
            Check(value.Candidates[0].RequestedPublication!.Id == "publication:sha256:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb", "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.requested_publication.id");
            Check(value.Candidates[0].RequestedPublication!.Tenant == "tenant-a", "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.requested_publication.tenant");
            Check(value.Candidates[0].PackageDigest is not null, "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.package_digest.presence");
            Check(value.Candidates[0].PackageDigest! == "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.package_digest");
            Check(value.Candidates[0].PublicationGeneration is not null, "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.publication_generation.presence");
            Check(value.Candidates[0].PublicationGeneration!.Value == 18446744073709551615UL, "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.publication_generation");
            Check(value.Candidates[0].RoutingWeight == 100U, "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.routing_weight");
            Check(value.Candidates[0].ExportCompatible == true, "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.export_compatible");
            Check(value.Candidates[0].HttpCompatible == true, "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.http_compatible");
            Check(value.Candidates[0].Eligible == true, "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.eligible");
            Check(value.Candidates[0].Reasons.Count == 1, "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.reasons.count");
            Check(value.Candidates[0].Reasons[0].Value == 1, "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.reasons.0");
            Check(value.Candidates[0].Dependencies.Count == 1, "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.dependencies.count");
            Check(value.Candidates[0].Dependencies[0].Capability == "latent:runtime/clocks@0.1.0", "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.dependencies.0.capability");
            Check(value.Candidates[0].Dependencies[0].State == "configured-current", "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.dependencies.0.state");
            Check(value.Candidates[0].Dependencies[0].PolicyIdentityDigest == "eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee", "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.dependencies.0.policy_identity_digest");
            Check(value.Candidates[0].Dependencies[0].ProviderConfigurationEpoch == 18446744073709551615UL, "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.dependencies.0.provider_configuration_epoch");
            Check(value.Candidates[0].Dependencies[0].Binding is not null, "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.dependencies.0.binding.presence");
            Check(value.Candidates[0].Dependencies[0].Binding!.Id == "binding-a", "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.dependencies.0.binding.id");
            Check(value.Candidates[0].Dependencies[0].Binding!.Digest == "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.dependencies.0.binding.digest");
            Check(value.Candidates[0].Dependencies[0].Binding!.Revision == 18446744073709551615UL, "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.dependencies.0.binding.revision");
            Check(value.Candidates[0].Dependencies[0].Policies.Count == 1, "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.dependencies.0.policies.count");
            Check(value.Candidates[0].Dependencies[0].Policies[0].Id == "policy-a", "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.dependencies.0.policies.0.id");
            Check(value.Candidates[0].Dependencies[0].Policies[0].Digest == "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.dependencies.0.policies.0.digest");
            Check(value.Candidates[0].Dependencies[0].Policies[0].Revision == 0UL, "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.dependencies.0.policies.0.revision");
            Check(value.Candidates[0].Dependencies[0].ProviderProfile == "host-runtime-v1", "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.dependencies.0.provider_profile");
            Check(value.Candidates[0].Dependencies[0].ConfigurationDigest == "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.dependencies.0.configuration_digest");
            Check(value.Candidates[0].Preparation is not null, "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.preparation.presence");
            Check(value.Candidates[0].Preparation!.State.Value == 1, "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.preparation.state");
            Check(!(value.Candidates[0].Preparation!.Diagnostic is not null), "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.preparation.diagnostic.presence");
            Check(value.Candidates[0].Preparation!.Profile is not null, "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.preparation.profile.presence");
            Check(value.Candidates[0].Preparation!.Profile!.Value.Value == 2, "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.preparation.profile");
            Check(value.Candidates[0].Preparation!.EngineVersion is not null, "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.preparation.engine_version.presence");
            Check(value.Candidates[0].Preparation!.EngineVersion! == "wasmtime-42", "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.preparation.engine_version");
            Check(value.Candidates[0].Preparation!.EngineConfigurationDigest is not null, "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.preparation.engine_configuration_digest.presence");
            Check(value.Candidates[0].Preparation!.EngineConfigurationDigest! == "blake3:cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc", "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.preparation.engine_configuration_digest");
            Check(value.Candidates[0].Preparation!.TargetTriple is not null, "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.preparation.target_triple.presence");
            Check(value.Candidates[0].Preparation!.TargetTriple! == "x86_64-unknown-linux-gnu", "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.preparation.target_triple");
            Check(value.Candidates[0].Preparation!.CpuFeatureSet is not null, "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.preparation.cpu_feature_set.presence");
            Check(value.Candidates[0].Preparation!.CpuFeatureSet! == "baseline", "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.preparation.cpu_feature_set");
            Check(value.Candidates[0].Preparation!.SealedMetadataFingerprint is not null, "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.preparation.sealed_metadata_fingerprint.presence");
            Check(value.Candidates[0].Preparation!.SealedMetadataFingerprint! == "dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd", "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.preparation.sealed_metadata_fingerprint");
            Check(value.Candidates[0].Preparation!.ImportCount is not null, "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.preparation.import_count.presence");
            Check(value.Candidates[0].Preparation!.ImportCount!.Value == 2UL, "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.preparation.import_count");
            Check(value.Candidates[0].Preparation!.FunctionCount is not null, "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.preparation.function_count.presence");
            Check(value.Candidates[0].Preparation!.FunctionCount!.Value == 1UL, "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.preparation.function_count");
            Check(value.Candidates[0].Preparation!.HostcallFuel is not null, "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.preparation.hostcall_fuel.presence");
            Check(value.Candidates[0].Preparation!.HostcallFuel!.Value == 18446744073709551615UL, "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.preparation.hostcall_fuel");
            Check(value.Candidates[0].Preparation!.MaximumLiftedBytes is not null, "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.preparation.maximum_lifted_bytes.presence");
            Check(value.Candidates[0].Preparation!.MaximumLiftedBytes!.Value == 67108864UL, "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.preparation.maximum_lifted_bytes");
            Check(value.Candidates[0].Preparation!.MaximumTypeNodes is not null, "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.preparation.maximum_type_nodes.presence");
            Check(value.Candidates[0].Preparation!.MaximumTypeNodes!.Value == 65536UL, "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.preparation.maximum_type_nodes");
            Check(value.Candidates[0].Preparation!.DeclaredBudget is not null, "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.preparation.declared_budget.presence");
            Check(value.Candidates[0].Preparation!.DeclaredBudget!.CpuFuel == 18446744073709551615UL, "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.preparation.declared_budget.cpu_fuel");
            Check(value.Candidates[0].Preparation!.DeclaredBudget!.MemoryBytes == 18446744073709551615UL, "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.preparation.declared_budget.memory_bytes");
            Check(value.Candidates[0].Preparation!.DeclaredBudget!.ChildCalls == 4294967295U, "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.preparation.declared_budget.child_calls");
            Check(value.Candidates[0].Preparation!.DeclaredBudget!.OutboundRequests == 0U, "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.preparation.declared_budget.outbound_requests");
            Check(value.Candidates[0].Preparation!.DeclaredBudget!.StateReadBytes == 18446744073709551615UL, "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.preparation.declared_budget.state_read_bytes");
            Check(value.Candidates[0].Preparation!.DeclaredBudget!.StateWriteBytes == 0UL, "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.preparation.declared_budget.state_write_bytes");
            Check(value.Candidates[0].Preparation!.DeclaredBudget!.BlobReadBytes == 0UL, "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.preparation.declared_budget.blob_read_bytes");
            Check(value.Candidates[0].Preparation!.DeclaredBudget!.BlobWriteBytes == 0UL, "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.preparation.declared_budget.blob_write_bytes");
            Check(value.Candidates[0].Preparation!.DeclaredBudget!.LogBytes == 0UL, "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.preparation.declared_budget.log_bytes");
            Check(value.Candidates[0].Preparation!.DeclaredBudget!.EffectCount == 0U, "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.preparation.declared_budget.effect_count");
            Check(value.Candidates[0].Preparation!.DeclaredBudget!.WallTimeLimitMillis is not null, "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.preparation.declared_budget.wall_time_limit_millis.presence");
            Check(value.Candidates[0].Preparation!.DeclaredBudget!.WallTimeLimitMillis!.Value == 0UL, "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.preparation.declared_budget.wall_time_limit_millis");
            Check(value.Candidates[0].Preparation!.Imports.Count == 1, "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.preparation.imports.count");
            Check(value.Candidates[0].Preparation!.Imports[0] == "latent:runtime/clocks@0.1.0", "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.preparation.imports.0");
            Check(value.Candidates[0].Preparation!.Exports.Count == 1, "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.preparation.exports.count");
            Check(value.Candidates[0].Preparation!.Exports[0].Contract == "latent:web/application@0.1.0", "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.preparation.exports.0.contract");
            Check(value.Candidates[0].Preparation!.Exports[0].Function == "handle", "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.preparation.exports.0.function");
            Check(value.Candidates[0].Preparation!.TypeImports.Count == 1, "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.preparation.type_imports.count");
            Check(value.Candidates[0].Preparation!.TypeImports[0] == "examples:java-http-domain/types@1.0.0", "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.preparation.type_imports.0");
            Check(value.Candidates[0].PublicationKind is not null, "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.publication_kind.presence");
            Check(value.Candidates[0].PublicationKind! == "capsule", "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.publication_kind");
            Check(value.Candidates[0].HttpBindings.Count == 1, "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.http_bindings.count");
            Check(value.Candidates[0].HttpBindings[0].Id == "trigger-a", "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.http_bindings.0.id");
            Check(value.Candidates[0].HttpBindings[0].Generation == 18446744073709551615UL, "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.http_bindings.0.generation");
            Check(value.Candidates[0].HttpBindings[0].SelectedDeploymentGeneration == 18446744073709551615UL, "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.http_bindings.0.selected_deployment_generation");
            Check(value.Candidates[0].HttpBindings[0].State == "configured-current", "target-inspection-ready-keeps-full-width-owner-identities.candidates.0.http_bindings.0.state");
            Check(value.SelectedRevisionId is not null, "target-inspection-ready-keeps-full-width-owner-identities.selected_revision_id.presence");
            Check(value.SelectedRevisionId! == "revision-a", "target-inspection-ready-keeps-full-width-owner-identities.selected_revision_id");
            Check(value.LiveGrantsChecked == false, "target-inspection-ready-keeps-full-width-owner-identities.live_grants_checked");
        }
        {
            var value = new Profile.InspectHttpTargetResponse(1U, "tenant-a", "service-a", "domain:application/api@1.0.0", "get", "domain", new Profile.TargetObservationState(777), 0UL, 0UL, 0UL, null, new Profile.TargetCandidate[] {new Profile.TargetCandidate("deployment-a", 0UL, "revision-a", "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", null, null, null, null, 0U, false, false, false, new Profile.TargetReason[] {new Profile.TargetReason(-2147483648), new Profile.TargetReason(778)}, new Profile.TargetDependency[] {}, new Profile.TargetPreparation(new Profile.TargetPreparationState(779), new Profile.ActivationDiagnostic(1U, new Profile.DiagnosticStage(780), new Profile.DiagnosticReason(781), null, null, 0UL, 18446744073709551615UL, null, null, null, null), null, null, null, null, null, null, null, null, null, null, null, null, new string[] {}, new Profile.PreparedTargetExport[] {}, new string[] {}), null, new Profile.InspectedHttpBinding[] {})}, null, false);
            Check(value.SchemaVersion == 1U, "target-inspection-future-states-remain-descriptive.schema_version");
            Check(value.Tenant == "tenant-a", "target-inspection-future-states-remain-descriptive.tenant");
            Check(value.Service == "service-a", "target-inspection-future-states-remain-descriptive.service");
            Check(value.Contract == "domain:application/api@1.0.0", "target-inspection-future-states-remain-descriptive.contract");
            Check(value.Function == "get", "target-inspection-future-states-remain-descriptive.function");
            Check(value.Route == "domain", "target-inspection-future-states-remain-descriptive.route");
            Check(value.State.Value == 777, "target-inspection-future-states-remain-descriptive.state");
            Check(value.CatalogTransaction == 0UL, "target-inspection-future-states-remain-descriptive.catalog_transaction");
            Check(value.RouteGeneration == 0UL, "target-inspection-future-states-remain-descriptive.route_generation");
            Check(value.BindingGeneration == 0UL, "target-inspection-future-states-remain-descriptive.binding_generation");
            Check(!(value.PolicyStoreGeneration is not null), "target-inspection-future-states-remain-descriptive.policy_store_generation.presence");
            Check(value.Candidates.Count == 1, "target-inspection-future-states-remain-descriptive.candidates.count");
            Check(value.Candidates[0].DeploymentId == "deployment-a", "target-inspection-future-states-remain-descriptive.candidates.0.deployment_id");
            Check(value.Candidates[0].DeploymentGeneration == 0UL, "target-inspection-future-states-remain-descriptive.candidates.0.deployment_generation");
            Check(value.Candidates[0].RevisionId == "revision-a", "target-inspection-future-states-remain-descriptive.candidates.0.revision_id");
            Check(value.Candidates[0].ComponentDigest == "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", "target-inspection-future-states-remain-descriptive.candidates.0.component_digest");
            Check(!(value.Candidates[0].Publication is not null), "target-inspection-future-states-remain-descriptive.candidates.0.publication.presence");
            Check(!(value.Candidates[0].RequestedPublication is not null), "target-inspection-future-states-remain-descriptive.candidates.0.requested_publication.presence");
            Check(!(value.Candidates[0].PackageDigest is not null), "target-inspection-future-states-remain-descriptive.candidates.0.package_digest.presence");
            Check(!(value.Candidates[0].PublicationGeneration is not null), "target-inspection-future-states-remain-descriptive.candidates.0.publication_generation.presence");
            Check(value.Candidates[0].RoutingWeight == 0U, "target-inspection-future-states-remain-descriptive.candidates.0.routing_weight");
            Check(value.Candidates[0].ExportCompatible == false, "target-inspection-future-states-remain-descriptive.candidates.0.export_compatible");
            Check(value.Candidates[0].HttpCompatible == false, "target-inspection-future-states-remain-descriptive.candidates.0.http_compatible");
            Check(value.Candidates[0].Eligible == false, "target-inspection-future-states-remain-descriptive.candidates.0.eligible");
            Check(value.Candidates[0].Reasons.Count == 2, "target-inspection-future-states-remain-descriptive.candidates.0.reasons.count");
            Check(value.Candidates[0].Reasons[0].Value == -2147483648, "target-inspection-future-states-remain-descriptive.candidates.0.reasons.0");
            Check(value.Candidates[0].Reasons[1].Value == 778, "target-inspection-future-states-remain-descriptive.candidates.0.reasons.1");
            Check(value.Candidates[0].Dependencies.Count == 0, "target-inspection-future-states-remain-descriptive.candidates.0.dependencies.count");
            Check(value.Candidates[0].Preparation is not null, "target-inspection-future-states-remain-descriptive.candidates.0.preparation.presence");
            Check(value.Candidates[0].Preparation!.State.Value == 779, "target-inspection-future-states-remain-descriptive.candidates.0.preparation.state");
            Check(value.Candidates[0].Preparation!.Diagnostic is not null, "target-inspection-future-states-remain-descriptive.candidates.0.preparation.diagnostic.presence");
            Check(value.Candidates[0].Preparation!.Diagnostic!.SchemaVersion == 1U, "target-inspection-future-states-remain-descriptive.candidates.0.preparation.diagnostic.schema_version");
            Check(value.Candidates[0].Preparation!.Diagnostic!.Stage.Value == 780, "target-inspection-future-states-remain-descriptive.candidates.0.preparation.diagnostic.stage");
            Check(value.Candidates[0].Preparation!.Diagnostic!.Reason.Value == 781, "target-inspection-future-states-remain-descriptive.candidates.0.preparation.diagnostic.reason");
            Check(!(value.Candidates[0].Preparation!.Diagnostic!.Profile is not null), "target-inspection-future-states-remain-descriptive.candidates.0.preparation.diagnostic.profile.presence");
            Check(!(value.Candidates[0].Preparation!.Diagnostic!.ProfileDigest is not null), "target-inspection-future-states-remain-descriptive.candidates.0.preparation.diagnostic.profile_digest.presence");
            Check(value.Candidates[0].Preparation!.Diagnostic!.ConfiguredBound is not null, "target-inspection-future-states-remain-descriptive.candidates.0.preparation.diagnostic.configured_bound.presence");
            Check(value.Candidates[0].Preparation!.Diagnostic!.ConfiguredBound!.Value == 0UL, "target-inspection-future-states-remain-descriptive.candidates.0.preparation.diagnostic.configured_bound");
            Check(value.Candidates[0].Preparation!.Diagnostic!.CalculatedRequirement is not null, "target-inspection-future-states-remain-descriptive.candidates.0.preparation.diagnostic.calculated_requirement.presence");
            Check(value.Candidates[0].Preparation!.Diagnostic!.CalculatedRequirement!.Value == 18446744073709551615UL, "target-inspection-future-states-remain-descriptive.candidates.0.preparation.diagnostic.calculated_requirement");
            Check(!(value.Candidates[0].Preparation!.Diagnostic!.FixedBytes is not null), "target-inspection-future-states-remain-descriptive.candidates.0.preparation.diagnostic.fixed_bytes.presence");
            Check(!(value.Candidates[0].Preparation!.Diagnostic!.LiftingFuel is not null), "target-inspection-future-states-remain-descriptive.candidates.0.preparation.diagnostic.lifting_fuel.presence");
            Check(!(value.Candidates[0].Preparation!.Diagnostic!.LiftMultiplier is not null), "target-inspection-future-states-remain-descriptive.candidates.0.preparation.diagnostic.lift_multiplier.presence");
            Check(!(value.Candidates[0].Preparation!.Diagnostic!.OutstandingOwners is not null), "target-inspection-future-states-remain-descriptive.candidates.0.preparation.diagnostic.outstanding_owners.presence");
            Check(!(value.Candidates[0].Preparation!.Profile is not null), "target-inspection-future-states-remain-descriptive.candidates.0.preparation.profile.presence");
            Check(!(value.Candidates[0].Preparation!.EngineVersion is not null), "target-inspection-future-states-remain-descriptive.candidates.0.preparation.engine_version.presence");
            Check(!(value.Candidates[0].Preparation!.EngineConfigurationDigest is not null), "target-inspection-future-states-remain-descriptive.candidates.0.preparation.engine_configuration_digest.presence");
            Check(!(value.Candidates[0].Preparation!.TargetTriple is not null), "target-inspection-future-states-remain-descriptive.candidates.0.preparation.target_triple.presence");
            Check(!(value.Candidates[0].Preparation!.CpuFeatureSet is not null), "target-inspection-future-states-remain-descriptive.candidates.0.preparation.cpu_feature_set.presence");
            Check(!(value.Candidates[0].Preparation!.SealedMetadataFingerprint is not null), "target-inspection-future-states-remain-descriptive.candidates.0.preparation.sealed_metadata_fingerprint.presence");
            Check(!(value.Candidates[0].Preparation!.ImportCount is not null), "target-inspection-future-states-remain-descriptive.candidates.0.preparation.import_count.presence");
            Check(!(value.Candidates[0].Preparation!.FunctionCount is not null), "target-inspection-future-states-remain-descriptive.candidates.0.preparation.function_count.presence");
            Check(!(value.Candidates[0].Preparation!.HostcallFuel is not null), "target-inspection-future-states-remain-descriptive.candidates.0.preparation.hostcall_fuel.presence");
            Check(!(value.Candidates[0].Preparation!.MaximumLiftedBytes is not null), "target-inspection-future-states-remain-descriptive.candidates.0.preparation.maximum_lifted_bytes.presence");
            Check(!(value.Candidates[0].Preparation!.MaximumTypeNodes is not null), "target-inspection-future-states-remain-descriptive.candidates.0.preparation.maximum_type_nodes.presence");
            Check(!(value.Candidates[0].Preparation!.DeclaredBudget is not null), "target-inspection-future-states-remain-descriptive.candidates.0.preparation.declared_budget.presence");
            Check(value.Candidates[0].Preparation!.Imports.Count == 0, "target-inspection-future-states-remain-descriptive.candidates.0.preparation.imports.count");
            Check(value.Candidates[0].Preparation!.Exports.Count == 0, "target-inspection-future-states-remain-descriptive.candidates.0.preparation.exports.count");
            Check(value.Candidates[0].Preparation!.TypeImports.Count == 0, "target-inspection-future-states-remain-descriptive.candidates.0.preparation.type_imports.count");
            Check(!(value.Candidates[0].PublicationKind is not null), "target-inspection-future-states-remain-descriptive.candidates.0.publication_kind.presence");
            Check(value.Candidates[0].HttpBindings.Count == 0, "target-inspection-future-states-remain-descriptive.candidates.0.http_bindings.count");
            Check(!(value.SelectedRevisionId is not null), "target-inspection-future-states-remain-descriptive.selected_revision_id.presence");
            Check(value.LiveGrantsChecked == false, "target-inspection-future-states-remain-descriptive.live_grants_checked");
        }
        {
            var value = new Profile.InspectActivationTreeResponse(1U, new Profile.ActivationTreeNode[] {new Profile.ActivationTreeNode("original-command", null, "original-command", "running", null, 0UL, null, "user", null, new Profile.ResourceBudget(0UL, 0UL, 0U, 0U, 0UL, 18446744073709551615UL, 0UL, 0UL, 0UL, 2U, null), null, false, "examples/aggregate", 1000UL, new Profile.TransactionStagingWitness(1U, 18446744073709551615UL, "1111111111111111111111111111111111111111111111111111111111111111", "2222222222222222222222222222222222222222222222222222222222222222", "3333333333333333333333333333333333333333333333333333333333333333", "publication:sha256:4444444444444444444444444444444444444444444444444444444444444444", 2U, 2U, 18446744073709551615UL, 18446744073709551615UL))}, new Profile.PageResponse(null), true, false, true);
            Check(value.SchemaVersion == 1U, "activation-tree-original-captured-intent-witness.schema_version");
            Check(value.Nodes.Count == 1, "activation-tree-original-captured-intent-witness.nodes.count");
            Check(value.Nodes[0].ActivationId == "original-command", "activation-tree-original-captured-intent-witness.nodes.0.activation_id");
            Check(!(value.Nodes[0].ParentActivationId is not null), "activation-tree-original-captured-intent-witness.nodes.0.parent_activation_id.presence");
            Check(value.Nodes[0].RootActivationId == "original-command", "activation-tree-original-captured-intent-witness.nodes.0.root_activation_id");
            Check(value.Nodes[0].Phase == "running", "activation-tree-original-captured-intent-witness.nodes.0.phase");
            Check(!(value.Nodes[0].TerminalState is not null), "activation-tree-original-captured-intent-witness.nodes.0.terminal_state.presence");
            Check(value.Nodes[0].LastUpdatedUnixMillis == 0UL, "activation-tree-original-captured-intent-witness.nodes.0.last_updated_unix_millis");
            Check(!(value.Nodes[0].Diagnostic is not null), "activation-tree-original-captured-intent-witness.nodes.0.diagnostic.presence");
            Check(value.Nodes[0].PrincipalKind == "user", "activation-tree-original-captured-intent-witness.nodes.0.principal_kind");
            Check(!(value.Nodes[0].CallerService is not null), "activation-tree-original-captured-intent-witness.nodes.0.caller_service.presence");
            Check(value.Nodes[0].GrantedBudget is not null, "activation-tree-original-captured-intent-witness.nodes.0.granted_budget.presence");
            Check(value.Nodes[0].GrantedBudget!.CpuFuel == 0UL, "activation-tree-original-captured-intent-witness.nodes.0.granted_budget.cpu_fuel");
            Check(value.Nodes[0].GrantedBudget!.MemoryBytes == 0UL, "activation-tree-original-captured-intent-witness.nodes.0.granted_budget.memory_bytes");
            Check(value.Nodes[0].GrantedBudget!.ChildCalls == 0U, "activation-tree-original-captured-intent-witness.nodes.0.granted_budget.child_calls");
            Check(value.Nodes[0].GrantedBudget!.OutboundRequests == 0U, "activation-tree-original-captured-intent-witness.nodes.0.granted_budget.outbound_requests");
            Check(value.Nodes[0].GrantedBudget!.StateReadBytes == 0UL, "activation-tree-original-captured-intent-witness.nodes.0.granted_budget.state_read_bytes");
            Check(value.Nodes[0].GrantedBudget!.StateWriteBytes == 18446744073709551615UL, "activation-tree-original-captured-intent-witness.nodes.0.granted_budget.state_write_bytes");
            Check(value.Nodes[0].GrantedBudget!.BlobReadBytes == 0UL, "activation-tree-original-captured-intent-witness.nodes.0.granted_budget.blob_read_bytes");
            Check(value.Nodes[0].GrantedBudget!.BlobWriteBytes == 0UL, "activation-tree-original-captured-intent-witness.nodes.0.granted_budget.blob_write_bytes");
            Check(value.Nodes[0].GrantedBudget!.LogBytes == 0UL, "activation-tree-original-captured-intent-witness.nodes.0.granted_budget.log_bytes");
            Check(value.Nodes[0].GrantedBudget!.EffectCount == 2U, "activation-tree-original-captured-intent-witness.nodes.0.granted_budget.effect_count");
            Check(!(value.Nodes[0].GrantedBudget!.WallTimeLimitMillis is not null), "activation-tree-original-captured-intent-witness.nodes.0.granted_budget.wall_time_limit_millis.presence");
            Check(!(value.Nodes[0].EffectiveDeadlineUnixMillis is not null), "activation-tree-original-captured-intent-witness.nodes.0.effective_deadline_unix_millis.presence");
            Check(value.Nodes[0].DiagnosticIsTerminal == false, "activation-tree-original-captured-intent-witness.nodes.0.diagnostic_is_terminal");
            Check(value.Nodes[0].TargetService == "examples/aggregate", "activation-tree-original-captured-intent-witness.nodes.0.target_service");
            Check(value.Nodes[0].ReceivedAtUnixMillis == 1000UL, "activation-tree-original-captured-intent-witness.nodes.0.received_at_unix_millis");
            Check(value.Nodes[0].TransactionStaging is not null, "activation-tree-original-captured-intent-witness.nodes.0.transaction_staging.presence");
            Check(value.Nodes[0].TransactionStaging!.SchemaVersion == 1U, "activation-tree-original-captured-intent-witness.nodes.0.transaction_staging.schema_version");
            Check(value.Nodes[0].TransactionStaging!.ActivationSerial == 18446744073709551615UL, "activation-tree-original-captured-intent-witness.nodes.0.transaction_staging.activation_serial");
            Check(value.Nodes[0].TransactionStaging!.CommandId == "1111111111111111111111111111111111111111111111111111111111111111", "activation-tree-original-captured-intent-witness.nodes.0.transaction_staging.command_id");
            Check(value.Nodes[0].TransactionStaging!.AttemptId == "2222222222222222222222222222222222222222222222222222222222222222", "activation-tree-original-captured-intent-witness.nodes.0.transaction_staging.attempt_id");
            Check(value.Nodes[0].TransactionStaging!.TransactionId == "3333333333333333333333333333333333333333333333333333333333333333", "activation-tree-original-captured-intent-witness.nodes.0.transaction_staging.transaction_id");
            Check(value.Nodes[0].TransactionStaging!.PublicationId == "publication:sha256:4444444444444444444444444444444444444444444444444444444444444444", "activation-tree-original-captured-intent-witness.nodes.0.transaction_staging.publication_id");
            Check(value.Nodes[0].TransactionStaging!.StagedMutations == 2U, "activation-tree-original-captured-intent-witness.nodes.0.transaction_staging.staged_mutations");
            Check(value.Nodes[0].TransactionStaging!.CapturedIntents == 2U, "activation-tree-original-captured-intent-witness.nodes.0.transaction_staging.captured_intents");
            Check(value.Nodes[0].TransactionStaging!.StateWriteBytes == 18446744073709551615UL, "activation-tree-original-captured-intent-witness.nodes.0.transaction_staging.state_write_bytes");
            Check(value.Nodes[0].TransactionStaging!.ObservedAtUnixMillis == 18446744073709551615UL, "activation-tree-original-captured-intent-witness.nodes.0.transaction_staging.observed_at_unix_millis");
            Check(value.Page is not null, "activation-tree-original-captured-intent-witness.page.presence");
            Check(!(value.Page!.NextPageToken is not null), "activation-tree-original-captured-intent-witness.page.next_page_token.presence");
            Check(value.HistoryAvailable == true, "activation-tree-original-captured-intent-witness.history_available");
            Check(value.CursorExpired == false, "activation-tree-original-captured-intent-witness.cursor_expired");
            Check(value.RetainedHistoryOnly == true, "activation-tree-original-captured-intent-witness.retained_history_only");
        }
        Check(Profile.UnsignedDecimal.Format(Profile.UnsignedDecimal.Parse("0")) == "0", "uint64 roundtrip");
        Check(Profile.UnsignedDecimal.Format(Profile.UnsignedDecimal.Parse("9007199254740993")) == "9007199254740993", "uint64 roundtrip");
        Check(Profile.UnsignedDecimal.Format(Profile.UnsignedDecimal.Parse("9223372036854775808")) == "9223372036854775808", "uint64 roundtrip");
        Check(Profile.UnsignedDecimal.Format(Profile.UnsignedDecimal.Parse("18446744073709551615")) == "18446744073709551615", "uint64 roundtrip");
        Rejects(() => Profile.UnsignedDecimal.Parse("18446744073709551616"));
        Rejects(() => Profile.UnsignedDecimal.Parse("-1"));
        Rejects(() => Profile.UnsignedDecimal.Parse("+1"));
        Rejects(() => Profile.UnsignedDecimal.Parse("01"));
        Rejects(() => Profile.UnsignedDecimal.Parse(" 1"));
        Rejects(() => Profile.UnsignedDecimal.Parse("1 "));
        Rejects(() => Profile.UnsignedDecimal.Parse("1.0"));
        Rejects(() => Profile.UnsignedDecimal.Parse("1e3"));
        Rejects(() => Profile.UnsignedDecimal.Parse(""));
        Rejects(() => Profile.UnsignedDecimal.Parse("1\u0000"));
        Rejects(() => Profile.UnsignedDecimal.Parse("1\n"));
        Rejects(() => Profile.UnsignedDecimal.Parse("1\r\n"));
        Console.WriteLine("shared profile vectors: 84");
    }
}
