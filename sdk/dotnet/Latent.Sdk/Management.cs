using System.Globalization;

namespace Latent.Sdk.Profile;

/// <summary>Open numeric AuditAckStatus value; unknown integers are retained.</summary>
/// <param name="Value">The exact signed protobuf enum value.</param>
public readonly record struct AuditAckStatus(int Value)
{
    /// <summary>The unspecified value.</summary>
    public static readonly AuditAckStatus Unspecified = new(0);
    /// <summary>The durable value.</summary>
    public static readonly AuditAckStatus Durable = new(1);
    /// <summary>The outcome unknown value.</summary>
    public static readonly AuditAckStatus OutcomeUnknown = new(2);
    /// <summary>The audit unavailable value.</summary>
    public static readonly AuditAckStatus AuditUnavailable = new(3);
    /// <summary>The disabled value.</summary>
    public static readonly AuditAckStatus Disabled = new(4);
}

/// <summary>Open numeric CancelDisposition value; unknown integers are retained.</summary>
/// <param name="Value">The exact signed protobuf enum value.</param>
public readonly record struct CancelDisposition(int Value)
{
    /// <summary>The unspecified value.</summary>
    public static readonly CancelDisposition Unspecified = new(0);
    /// <summary>The accepted value.</summary>
    public static readonly CancelDisposition Accepted = new(1);
    /// <summary>The already terminal value.</summary>
    public static readonly CancelDisposition AlreadyTerminal = new(2);
    /// <summary>The not found value.</summary>
    public static readonly CancelDisposition NotFound = new(3);
}

/// <summary>Open numeric CapabilityPolicyRecordKind value; unknown integers are retained.</summary>
/// <param name="Value">The exact signed protobuf enum value.</param>
public readonly record struct CapabilityPolicyRecordKind(int Value)
{
    /// <summary>The unspecified value.</summary>
    public static readonly CapabilityPolicyRecordKind Unspecified = new(0);
    /// <summary>The policy value.</summary>
    public static readonly CapabilityPolicyRecordKind Policy = new(1);
    /// <summary>The provider binding value.</summary>
    public static readonly CapabilityPolicyRecordKind ProviderBinding = new(2);
}

/// <summary>Open numeric DiagnosticStage value; unknown integers are retained.</summary>
/// <param name="Value">The exact signed protobuf enum value.</param>
public readonly record struct DiagnosticStage(int Value)
{
    /// <summary>The unspecified value.</summary>
    public static readonly DiagnosticStage Unspecified = new(0);
    /// <summary>The admission value.</summary>
    public static readonly DiagnosticStage Admission = new(1);
    /// <summary>The queue value.</summary>
    public static readonly DiagnosticStage Queue = new(2);
    /// <summary>The preparation value.</summary>
    public static readonly DiagnosticStage Preparation = new(3);
    /// <summary>The binding value.</summary>
    public static readonly DiagnosticStage Binding = new(4);
    /// <summary>The execution value.</summary>
    public static readonly DiagnosticStage Execution = new(5);
    /// <summary>The provider value.</summary>
    public static readonly DiagnosticStage Provider = new(6);
    /// <summary>The cleanup value.</summary>
    public static readonly DiagnosticStage Cleanup = new(7);
    /// <summary>The output validation value.</summary>
    public static readonly DiagnosticStage OutputValidation = new(8);
}

/// <summary>Open numeric DiagnosticReason value; unknown integers are retained.</summary>
/// <param name="Value">The exact signed protobuf enum value.</param>
public readonly record struct DiagnosticReason(int Value)
{
    /// <summary>The unspecified value.</summary>
    public static readonly DiagnosticReason Unspecified = new(0);
    /// <summary>The signature allocation limit value.</summary>
    public static readonly DiagnosticReason SignatureAllocationLimit = new(1);
    /// <summary>The value allocation limit value.</summary>
    public static readonly DiagnosticReason ValueAllocationLimit = new(2);
    /// <summary>The unsupported component surface value.</summary>
    public static readonly DiagnosticReason UnsupportedComponentSurface = new(3);
    /// <summary>The unsupported engine profile value.</summary>
    public static readonly DiagnosticReason UnsupportedEngineProfile = new(4);
    /// <summary>The provider absent value.</summary>
    public static readonly DiagnosticReason ProviderAbsent = new(5);
    /// <summary>The binding absent value.</summary>
    public static readonly DiagnosticReason BindingAbsent = new(6);
    /// <summary>The admission denied value.</summary>
    public static readonly DiagnosticReason AdmissionDenied = new(7);
    /// <summary>The grant denied value.</summary>
    public static readonly DiagnosticReason GrantDenied = new(8);
    /// <summary>The queue pressure value.</summary>
    public static readonly DiagnosticReason QueuePressure = new(9);
    /// <summary>The guest memory exhausted value.</summary>
    public static readonly DiagnosticReason GuestMemoryExhausted = new(10);
    /// <summary>The guest fuel exhausted value.</summary>
    public static readonly DiagnosticReason GuestFuelExhausted = new(11);
    /// <summary>The guest resource exhausted value.</summary>
    public static readonly DiagnosticReason GuestResourceExhausted = new(12);
    /// <summary>The provider timeout value.</summary>
    public static readonly DiagnosticReason ProviderTimeout = new(13);
    /// <summary>The deadline exceeded value.</summary>
    public static readonly DiagnosticReason DeadlineExceeded = new(14);
    /// <summary>The cancelled value.</summary>
    public static readonly DiagnosticReason Cancelled = new(15);
    /// <summary>The http response rejected value.</summary>
    public static readonly DiagnosticReason HttpResponseRejected = new(16);
    /// <summary>The runtime task limit value.</summary>
    public static readonly DiagnosticReason RuntimeTaskLimit = new(17);
    /// <summary>The runtime queue limit value.</summary>
    public static readonly DiagnosticReason RuntimeQueueLimit = new(18);
    /// <summary>The runtime timer limit value.</summary>
    public static readonly DiagnosticReason RuntimeTimerLimit = new(19);
    /// <summary>The runtime executor limit value.</summary>
    public static readonly DiagnosticReason RuntimeExecutorLimit = new(20);
    /// <summary>The runtime wait limit value.</summary>
    public static readonly DiagnosticReason RuntimeWaitLimit = new(21);
    /// <summary>The runtime result limit value.</summary>
    public static readonly DiagnosticReason RuntimeResultLimit = new(22);
    /// <summary>The runtime native owner limit value.</summary>
    public static readonly DiagnosticReason RuntimeNativeOwnerLimit = new(23);
    /// <summary>The native thread start limit value.</summary>
    public static readonly DiagnosticReason NativeThreadStartLimit = new(24);
    /// <summary>The native memory exhausted value.</summary>
    public static readonly DiagnosticReason NativeMemoryExhausted = new(25);
    /// <summary>The guest stack exhausted value.</summary>
    public static readonly DiagnosticReason GuestStackExhausted = new(26);
    /// <summary>The runtime owners outstanding value.</summary>
    public static readonly DiagnosticReason RuntimeOwnersOutstanding = new(27);
}

/// <summary>Open numeric DiagnosticProfile value; unknown integers are retained.</summary>
/// <param name="Value">The exact signed protobuf enum value.</param>
public readonly record struct DiagnosticProfile(int Value)
{
    /// <summary>The unspecified value.</summary>
    public static readonly DiagnosticProfile Unspecified = new(0);
    /// <summary>The wasmtime service values v1 value.</summary>
    public static readonly DiagnosticProfile WasmtimeServiceValuesV1 = new(1);
    /// <summary>The wasmtime buffered web values v1 value.</summary>
    public static readonly DiagnosticProfile WasmtimeBufferedWebValuesV1 = new(2);
}

/// <summary>Open numeric TargetObservationState value; unknown integers are retained.</summary>
/// <param name="Value">The exact signed protobuf enum value.</param>
public readonly record struct TargetObservationState(int Value)
{
    /// <summary>The unspecified value.</summary>
    public static readonly TargetObservationState Unspecified = new(0);
    /// <summary>The coherent value.</summary>
    public static readonly TargetObservationState Coherent = new(1);
    /// <summary>The stale value.</summary>
    public static readonly TargetObservationState Stale = new(2);
    /// <summary>The unavailable value.</summary>
    public static readonly TargetObservationState Unavailable = new(3);
}

/// <summary>Open numeric TargetReason value; unknown integers are retained.</summary>
/// <param name="Value">The exact signed protobuf enum value.</param>
public readonly record struct TargetReason(int Value)
{
    /// <summary>The unspecified value.</summary>
    public static readonly TargetReason Unspecified = new(0);
    /// <summary>The current value.</summary>
    public static readonly TargetReason Current = new(1);
    /// <summary>The export absent value.</summary>
    public static readonly TargetReason ExportAbsent = new(2);
    /// <summary>The zero routing weight value.</summary>
    public static readonly TargetReason ZeroRoutingWeight = new(3);
    /// <summary>The publication unavailable value.</summary>
    public static readonly TargetReason PublicationUnavailable = new(4);
    /// <summary>The binding plan unavailable value.</summary>
    public static readonly TargetReason BindingPlanUnavailable = new(5);
    /// <summary>The policy changed value.</summary>
    public static readonly TargetReason PolicyChanged = new(6);
    /// <summary>The provider unavailable value.</summary>
    public static readonly TargetReason ProviderUnavailable = new(7);
    /// <summary>The inspection unavailable value.</summary>
    public static readonly TargetReason InspectionUnavailable = new(8);
    /// <summary>The unmanaged publication value.</summary>
    public static readonly TargetReason UnmanagedPublication = new(9);
    /// <summary>The http incompatible value.</summary>
    public static readonly TargetReason HttpIncompatible = new(10);
}

/// <summary>Open numeric TargetPreparationState value; unknown integers are retained.</summary>
/// <param name="Value">The exact signed protobuf enum value.</param>
public readonly record struct TargetPreparationState(int Value)
{
    /// <summary>The unspecified value.</summary>
    public static readonly TargetPreparationState Unspecified = new(0);
    /// <summary>The ready value.</summary>
    public static readonly TargetPreparationState Ready = new(1);
    /// <summary>The rejected value.</summary>
    public static readonly TargetPreparationState Rejected = new(2);
    /// <summary>The unavailable value.</summary>
    public static readonly TargetPreparationState Unavailable = new(3);
    /// <summary>The not requested value.</summary>
    public static readonly TargetPreparationState NotRequested = new(4);
}

/// <summary>Open numeric FailureCategory value; unknown integers are retained.</summary>
/// <param name="Value">The exact signed protobuf enum value.</param>
public readonly record struct FailureCategory(int Value)
{
    /// <summary>The unspecified value.</summary>
    public static readonly FailureCategory Unspecified = new(0);
    /// <summary>The local cancelled value.</summary>
    public static readonly FailureCategory LocalCancelled = new(1);
    /// <summary>The deadline value.</summary>
    public static readonly FailureCategory Deadline = new(2);
    /// <summary>The transport value.</summary>
    public static readonly FailureCategory Transport = new(3);
    /// <summary>The rpc value.</summary>
    public static readonly FailureCategory Rpc = new(4);
    /// <summary>The decode value.</summary>
    public static readonly FailureCategory Decode = new(5);
    /// <summary>The limit value.</summary>
    public static readonly FailureCategory Limit = new(6);
    /// <summary>The invalid request value.</summary>
    public static readonly FailureCategory InvalidRequest = new(7);
}

/// <summary>Open numeric OutcomeKnowledge value; unknown integers are retained.</summary>
/// <param name="Value">The exact signed protobuf enum value.</param>
public readonly record struct OutcomeKnowledge(int Value)
{
    /// <summary>The unspecified value.</summary>
    public static readonly OutcomeKnowledge Unspecified = new(0);
    /// <summary>The not dispatched value.</summary>
    public static readonly OutcomeKnowledge NotDispatched = new(1);
    /// <summary>The unknown value.</summary>
    public static readonly OutcomeKnowledge Unknown = new(2);
    /// <summary>The observed value.</summary>
    public static readonly OutcomeKnowledge Observed = new(3);
}

/// <summary>Transport-neutral ResourceBudget; see the shared client profile for authority and lifetime rules.</summary>
/// <param name="CpuFuel">The exact cpu_fuel value with preserved presence.</param>
/// <param name="MemoryBytes">The exact memory_bytes value with preserved presence.</param>
/// <param name="ChildCalls">The exact child_calls value with preserved presence.</param>
/// <param name="OutboundRequests">The exact outbound_requests value with preserved presence.</param>
/// <param name="StateReadBytes">The exact state_read_bytes value with preserved presence.</param>
/// <param name="StateWriteBytes">The exact state_write_bytes value with preserved presence.</param>
/// <param name="BlobReadBytes">The exact blob_read_bytes value with preserved presence.</param>
/// <param name="BlobWriteBytes">The exact blob_write_bytes value with preserved presence.</param>
/// <param name="LogBytes">The exact log_bytes value with preserved presence.</param>
/// <param name="EffectCount">The exact effect_count value with preserved presence.</param>
/// <param name="WallTimeLimitMillis">The exact wall_time_limit_millis value with preserved presence.</param>
public sealed record ResourceBudget(
    ulong CpuFuel,
    ulong MemoryBytes,
    uint ChildCalls,
    uint OutboundRequests,
    ulong StateReadBytes,
    ulong StateWriteBytes,
    ulong BlobReadBytes,
    ulong BlobWriteBytes,
    ulong LogBytes,
    uint EffectCount,
    ulong? WallTimeLimitMillis);

/// <summary>Transport-neutral ErrorDetail; see the shared client profile for authority and lifetime rules.</summary>
/// <param name="Kind">The exact kind value with preserved presence.</param>
/// <param name="Fields">The exact fields value with preserved presence.</param>
public sealed record ErrorDetail(
    string Kind,
    IReadOnlyDictionary<string, string> Fields);

/// <summary>Transport-neutral PlatformError; see the shared client profile for authority and lifetime rules.</summary>
/// <param name="Code">The exact code value with preserved presence.</param>
/// <param name="Message">The exact message value with preserved presence.</param>
/// <param name="Retryable">The exact retryable value with preserved presence.</param>
/// <param name="DetailItems">The exact detail_items value with preserved presence.</param>
public sealed record PlatformError(
    string Code,
    string Message,
    bool Retryable,
    IReadOnlyList<ErrorDetail> DetailItems);

/// <summary>Transport-neutral ObjectMetadata; see the shared client profile for authority and lifetime rules.</summary>
/// <param name="Name">The exact name value with preserved presence.</param>
/// <param name="Tenant">The exact tenant value with preserved presence.</param>
/// <param name="Namespace">The exact namespace value with preserved presence.</param>
/// <param name="Labels">The exact labels value with preserved presence.</param>
/// <param name="Annotations">The exact annotations value with preserved presence.</param>
public sealed record ObjectMetadata(
    string Name,
    string? Tenant,
    string? Namespace,
    IReadOnlyDictionary<string, string> Labels,
    IReadOnlyDictionary<string, string> Annotations);

/// <summary>Transport-neutral PageRequest; see the shared client profile for authority and lifetime rules.</summary>
/// <param name="PageSize">The exact page_size value with preserved presence.</param>
/// <param name="PageToken">The exact page_token value with preserved presence.</param>
public sealed record PageRequest(
    uint PageSize,
    string? PageToken);

/// <summary>Transport-neutral PageResponse; see the shared client profile for authority and lifetime rules.</summary>
/// <param name="NextPageToken">The exact next_page_token value with preserved presence.</param>
public sealed record PageResponse(
    string? NextPageToken);

/// <summary>Transport-neutral AuditAck; see the shared client profile for authority and lifetime rules.</summary>
/// <param name="Status">The exact status value with preserved presence.</param>
/// <param name="AttemptSequence">The exact attempt_sequence value with preserved presence.</param>
public sealed record AuditAck(
    AuditAckStatus Status,
    ulong? AttemptSequence);

/// <summary>Transport-neutral InvocationTarget; see the shared client profile for authority and lifetime rules.</summary>
/// <param name="Tenant">The exact tenant value with preserved presence.</param>
/// <param name="Service">The exact service value with preserved presence.</param>
/// <param name="Contract">The exact contract value with preserved presence.</param>
/// <param name="Function">The exact function value with preserved presence.</param>
/// <param name="Route">The exact route value with preserved presence.</param>
public sealed record InvocationTarget(
    string Tenant,
    string Service,
    string Contract,
    string Function,
    string? Route);

/// <summary>Transport-neutral InvokeRequest; see the shared client profile for authority and lifetime rules.</summary>
/// <param name="ActivationId">The exact activation_id value with preserved presence.</param>
/// <param name="ParentActivationId">The exact parent_activation_id value with preserved presence.</param>
/// <param name="RootActivationId">The exact root_activation_id value with preserved presence.</param>
/// <param name="Target">The exact target value with preserved presence.</param>
/// <param name="Payload">The exact payload value with preserved presence.</param>
/// <param name="MediaType">The exact media_type value with preserved presence.</param>
/// <param name="DeadlineUnixMillis">The exact deadline_unix_millis value with preserved presence.</param>
/// <param name="Priority">The exact priority value with preserved presence.</param>
/// <param name="IdempotencyKey">The exact idempotency_key value with preserved presence.</param>
/// <param name="Budget">The exact budget value with preserved presence.</param>
/// <param name="Metadata">The exact metadata value with preserved presence.</param>
public sealed record InvokeRequest(
    string? ActivationId,
    string? ParentActivationId,
    string? RootActivationId,
    InvocationTarget? Target,
    ReadOnlyMemory<byte> Payload,
    string MediaType,
    ulong? DeadlineUnixMillis,
    uint Priority,
    string? IdempotencyKey,
    ResourceBudget? Budget,
    IReadOnlyDictionary<string, string> Metadata);

/// <summary>Transport-neutral BudgetConsumption; see the shared client profile for authority and lifetime rules.</summary>
/// <param name="CpuFuel">The exact cpu_fuel value with preserved presence.</param>
/// <param name="PeakMemoryBytes">The exact peak_memory_bytes value with preserved presence.</param>
/// <param name="WallTimeMicros">The exact wall_time_micros value with preserved presence.</param>
/// <param name="ChildCalls">The exact child_calls value with preserved presence.</param>
/// <param name="OutboundRequests">The exact outbound_requests value with preserved presence.</param>
/// <param name="StateReadBytes">The exact state_read_bytes value with preserved presence.</param>
/// <param name="StateWriteBytes">The exact state_write_bytes value with preserved presence.</param>
/// <param name="BlobReadBytes">The exact blob_read_bytes value with preserved presence.</param>
/// <param name="BlobWriteBytes">The exact blob_write_bytes value with preserved presence.</param>
/// <param name="LogBytes">The exact log_bytes value with preserved presence.</param>
/// <param name="EffectCount">The exact effect_count value with preserved presence.</param>
public sealed record BudgetConsumption(
    ulong CpuFuel,
    ulong PeakMemoryBytes,
    ulong WallTimeMicros,
    uint ChildCalls,
    uint OutboundRequests,
    ulong StateReadBytes,
    ulong StateWriteBytes,
    ulong BlobReadBytes,
    ulong BlobWriteBytes,
    ulong LogBytes,
    uint EffectCount);

/// <summary>Transport-neutral Success; see the shared client profile for authority and lifetime rules.</summary>
/// <param name="Payload">The exact payload value with preserved presence.</param>
/// <param name="MediaType">The exact media_type value with preserved presence.</param>
/// <param name="CommittedStateVersion">The exact committed_state_version value with preserved presence.</param>
/// <param name="EffectIds">The exact effect_ids value with preserved presence.</param>
/// <param name="Metadata">The exact metadata value with preserved presence.</param>
public sealed record Success(
    ReadOnlyMemory<byte> Payload,
    string MediaType,
    string? CommittedStateVersion,
    IReadOnlyList<string> EffectIds,
    IReadOnlyDictionary<string, string> Metadata);

/// <summary>Transport-neutral DeclaredError; see the shared client profile for authority and lifetime rules.</summary>
/// <param name="Code">The exact code value with preserved presence.</param>
/// <param name="Message">The exact message value with preserved presence.</param>
/// <param name="Payload">The exact payload value with preserved presence.</param>
/// <param name="MediaType">The exact media_type value with preserved presence.</param>
/// <param name="Metadata">The exact metadata value with preserved presence.</param>
public sealed record DeclaredError(
    string Code,
    string Message,
    ReadOnlyMemory<byte> Payload,
    string MediaType,
    IReadOnlyDictionary<string, string> Metadata);

/// <summary>Transport-neutral InvokeResponse; see the shared client profile for authority and lifetime rules.</summary>
/// <param name="ActivationId">The exact activation_id value with preserved presence.</param>
/// <param name="RevisionId">The exact revision_id value with preserved presence.</param>
/// <param name="ReleaseDigest">The exact release_digest value with preserved presence.</param>
/// <param name="RouteGeneration">The exact route_generation value with preserved presence.</param>
/// <param name="Success">The exact success value with preserved presence.</param>
/// <param name="DeclaredError">The exact declared_error value with preserved presence.</param>
/// <param name="PlatformFailure">The exact platform_failure value with preserved presence.</param>
/// <param name="Consumption">The exact consumption value with preserved presence.</param>
/// <param name="PublicationId">The exact publication_id value with preserved presence.</param>
public sealed record InvokeResponse(
    string ActivationId,
    string RevisionId,
    string ReleaseDigest,
    ulong RouteGeneration,
    Success? Success,
    DeclaredError? DeclaredError,
    PlatformError? PlatformFailure,
    BudgetConsumption? Consumption,
    string? PublicationId);

/// <summary>Transport-neutral CancelRequest; see the shared client profile for authority and lifetime rules.</summary>
/// <param name="ActivationId">The exact activation_id value with preserved presence.</param>
/// <param name="Reason">The exact reason value with preserved presence.</param>
public sealed record CancelRequest(
    string ActivationId,
    string Reason);

/// <summary>Transport-neutral CancelResponse; see the shared client profile for authority and lifetime rules.</summary>
/// <param name="Disposition">The exact disposition value with preserved presence.</param>
/// <param name="TerminalState">The exact terminal_state value with preserved presence.</param>
public sealed record CancelResponse(
    CancelDisposition Disposition,
    string? TerminalState);

/// <summary>Transport-neutral GetActivationRequest; see the shared client profile for authority and lifetime rules.</summary>
/// <param name="ActivationId">The exact activation_id value with preserved presence.</param>
public sealed record GetActivationRequest(
    string ActivationId);

/// <summary>Transport-neutral ActivationSuccessSummary; see the shared client profile for authority and lifetime rules.</summary>
/// <param name="CommittedStateVersion">The exact committed_state_version value with preserved presence.</param>
/// <param name="EffectIds">The exact effect_ids value with preserved presence.</param>
/// <param name="Metadata">The exact metadata value with preserved presence.</param>
public sealed record ActivationSuccessSummary(
    string? CommittedStateVersion,
    IReadOnlyList<string> EffectIds,
    IReadOnlyDictionary<string, string> Metadata);

/// <summary>Transport-neutral ActivationStatus; see the shared client profile for authority and lifetime rules.</summary>
/// <param name="ActivationId">The exact activation_id value with preserved presence.</param>
/// <param name="Phase">The exact phase value with preserved presence.</param>
/// <param name="TerminalState">The exact terminal_state value with preserved presence.</param>
/// <param name="LastUpdatedUnixMillis">The exact last_updated_unix_millis value with preserved presence.</param>
/// <param name="Metadata">The exact metadata value with preserved presence.</param>
/// <param name="Succeeded">The exact succeeded value with preserved presence.</param>
/// <param name="DeclaredError">The exact declared_error value with preserved presence.</param>
/// <param name="PlatformFailure">The exact platform_failure value with preserved presence.</param>
/// <param name="FinalConsumption">The exact final_consumption value with preserved presence.</param>
/// <param name="TerminalAtUnixMillis">The exact terminal_at_unix_millis value with preserved presence.</param>
public sealed record ActivationStatus(
    string ActivationId,
    string Phase,
    string? TerminalState,
    ulong LastUpdatedUnixMillis,
    IReadOnlyDictionary<string, string> Metadata,
    ActivationSuccessSummary? Succeeded,
    DeclaredError? DeclaredError,
    PlatformError? PlatformFailure,
    BudgetConsumption? FinalConsumption,
    ulong? TerminalAtUnixMillis);

/// <summary>Transport-neutral Policy; see the shared client profile for authority and lifetime rules.</summary>
/// <param name="Id">The exact id value with preserved presence.</param>
/// <param name="Metadata">The exact metadata value with preserved presence.</param>
/// <param name="Document">The exact document value with preserved presence.</param>
/// <param name="Generation">The exact generation value with preserved presence.</param>
/// <param name="Language">The exact language value with preserved presence.</param>
/// <param name="RecordKind">The exact record_kind value with preserved presence.</param>
/// <param name="ContentDigest">The exact content_digest value with preserved presence.</param>
/// <param name="Revoked">The exact revoked value with preserved presence.</param>
public sealed record Policy(
    string Id,
    ObjectMetadata? Metadata,
    string Document,
    ulong Generation,
    string Language,
    CapabilityPolicyRecordKind RecordKind,
    string ContentDigest,
    bool Revoked);

/// <summary>Transport-neutral ApplyPolicyRequest; see the shared client profile for authority and lifetime rules.</summary>
/// <param name="Policy">The exact policy value with preserved presence.</param>
/// <param name="ExpectedGeneration">The exact expected_generation value with preserved presence.</param>
/// <param name="OperationId">The exact operation_id value with preserved presence.</param>
public sealed record ApplyPolicyRequest(
    Policy? Policy,
    ulong? ExpectedGeneration,
    string OperationId);

/// <summary>Transport-neutral CapabilityPolicyOperation; see the shared client profile for authority and lifetime rules.</summary>
/// <param name="OperationId">The exact operation_id value with preserved presence.</param>
/// <param name="Tenant">The exact tenant value with preserved presence.</param>
/// <param name="Id">The exact id value with preserved presence.</param>
/// <param name="RecordKind">The exact record_kind value with preserved presence.</param>
/// <param name="Generation">The exact generation value with preserved presence.</param>
/// <param name="ContentDigest">The exact content_digest value with preserved presence.</param>
/// <param name="Revoked">The exact revoked value with preserved presence.</param>
public sealed record CapabilityPolicyOperation(
    string OperationId,
    string Tenant,
    string Id,
    CapabilityPolicyRecordKind RecordKind,
    ulong Generation,
    string ContentDigest,
    bool Revoked);

/// <summary>Transport-neutral ApplyPolicyResponse; see the shared client profile for authority and lifetime rules.</summary>
/// <param name="Policy">The exact policy value with preserved presence.</param>
/// <param name="Receipt">The exact receipt value with preserved presence.</param>
public sealed record ApplyPolicyResponse(
    Policy? Policy,
    CapabilityPolicyOperation? Receipt);

/// <summary>Transport-neutral GetPolicyRequest; see the shared client profile for authority and lifetime rules.</summary>
/// <param name="Id">The exact id value with preserved presence.</param>
/// <param name="RecordKind">The exact record_kind value with preserved presence.</param>
public sealed record GetPolicyRequest(
    string Id,
    CapabilityPolicyRecordKind RecordKind);

/// <summary>Transport-neutral GetPolicyResponse; see the shared client profile for authority and lifetime rules.</summary>
/// <param name="Policy">The exact policy value with preserved presence.</param>
public sealed record GetPolicyResponse(
    Policy? Policy);

/// <summary>Transport-neutral GetPolicyOperationRequest; see the shared client profile for authority and lifetime rules.</summary>
/// <param name="OperationId">The exact operation_id value with preserved presence.</param>
public sealed record GetPolicyOperationRequest(
    string OperationId);

/// <summary>Transport-neutral GetPolicyOperationResponse; see the shared client profile for authority and lifetime rules.</summary>
/// <param name="Receipt">The exact receipt value with preserved presence.</param>
public sealed record GetPolicyOperationResponse(
    CapabilityPolicyOperation? Receipt);

/// <summary>Transport-neutral ListPoliciesRequest; see the shared client profile for authority and lifetime rules.</summary>
/// <param name="RecordKind">The exact record_kind value with preserved presence.</param>
/// <param name="Page">The exact page value with preserved presence.</param>
public sealed record ListPoliciesRequest(
    CapabilityPolicyRecordKind RecordKind,
    PageRequest? Page);

/// <summary>Transport-neutral ListPoliciesResponse; see the shared client profile for authority and lifetime rules.</summary>
/// <param name="Policies">The exact policies value with preserved presence.</param>
/// <param name="CatalogGeneration">The exact catalog_generation value with preserved presence.</param>
/// <param name="Page">The exact page value with preserved presence.</param>
public sealed record ListPoliciesResponse(
    IReadOnlyList<Policy> Policies,
    ulong CatalogGeneration,
    PageResponse? Page);

/// <summary>Transport-neutral CapabilityInspectionPolicy; see the shared client profile for authority and lifetime rules.</summary>
/// <param name="Id">The exact id value with preserved presence.</param>
/// <param name="Revision">The exact revision value with preserved presence.</param>
/// <param name="Digest">The exact digest value with preserved presence.</param>
public sealed record CapabilityInspectionPolicy(
    string Id,
    ulong Revision,
    string Digest);

/// <summary>Transport-neutral CapabilityBindingInspection; see the shared client profile for authority and lifetime rules.</summary>
/// <param name="DefinitionDigest">The exact definition_digest value with preserved presence.</param>
/// <param name="ProviderBinding">The exact provider_binding value with preserved presence.</param>
/// <param name="Policies">The exact policies value with preserved presence.</param>
/// <param name="ProviderProfile">The exact provider_profile value with preserved presence.</param>
/// <param name="ProviderConfigurationDigest">The exact provider_configuration_digest value with preserved presence.</param>
/// <param name="ProviderConfigurationEpoch">The exact provider_configuration_epoch value with preserved presence.</param>
/// <param name="State">The exact state value with preserved presence.</param>
public sealed record CapabilityBindingInspection(
    string? DefinitionDigest,
    CapabilityInspectionPolicy? ProviderBinding,
    IReadOnlyList<CapabilityInspectionPolicy> Policies,
    string ProviderProfile,
    string ProviderConfigurationDigest,
    ulong ProviderConfigurationEpoch,
    string State);

/// <summary>Transport-neutral CapabilityDescriptor; see the shared client profile for authority and lifetime rules.</summary>
/// <param name="Id">The exact id value with preserved presence.</param>
/// <param name="Contract">The exact contract value with preserved presence.</param>
/// <param name="Provider">The exact provider value with preserved presence.</param>
/// <param name="Operations">The exact operations value with preserved presence.</param>
/// <param name="Attributes">The exact attributes value with preserved presence.</param>
/// <param name="Inspection">The exact inspection value with preserved presence.</param>
public sealed record CapabilityDescriptor(
    string Id,
    string Contract,
    string Provider,
    IReadOnlyList<string> Operations,
    IReadOnlyDictionary<string, string> Attributes,
    CapabilityBindingInspection? Inspection);

/// <summary>Transport-neutral ListCapabilitiesRequest; see the shared client profile for authority and lifetime rules.</summary>
/// <param name="ContractPrefix">The exact contract_prefix value with preserved presence.</param>
/// <param name="Provider">The exact provider value with preserved presence.</param>
/// <param name="Page">The exact page value with preserved presence.</param>
/// <param name="DeploymentId">The exact deployment_id value with preserved presence.</param>
/// <param name="IncludeNodeUsage">The exact include_node_usage value with preserved presence.</param>
public sealed record ListCapabilitiesRequest(
    string? ContractPrefix,
    string? Provider,
    PageRequest? Page,
    string DeploymentId,
    bool IncludeNodeUsage);

/// <summary>Transport-neutral CapabilityInspectionRevision; see the shared client profile for authority and lifetime rules.</summary>
/// <param name="DeploymentId">The exact deployment_id value with preserved presence.</param>
/// <param name="RevisionId">The exact revision_id value with preserved presence.</param>
/// <param name="ComponentDigest">The exact component_digest value with preserved presence.</param>
/// <param name="PublicationId">The exact publication_id value with preserved presence.</param>
/// <param name="RouteGeneration">The exact route_generation value with preserved presence.</param>
/// <param name="CatalogTransaction">The exact catalog_transaction value with preserved presence.</param>
public sealed record CapabilityInspectionRevision(
    string DeploymentId,
    string RevisionId,
    string ComponentDigest,
    string? PublicationId,
    ulong RouteGeneration,
    ulong CatalogTransaction);

/// <summary>Transport-neutral CapabilityResourceUsage; see the shared client profile for authority and lifetime rules.</summary>
/// <param name="Scope">The exact scope value with preserved presence.</param>
/// <param name="Counters">The exact counters value with preserved presence.</param>
/// <param name="Unavailable">The exact unavailable value with preserved presence.</param>
/// <param name="StreamQuarantinedConnections">The exact stream_quarantined_connections value with preserved presence.</param>
/// <param name="StreamWaitingReads">The exact stream_waiting_reads value with preserved presence.</param>
/// <param name="StreamAvailableConnectionSlots">The exact stream_available_connection_slots value with preserved presence.</param>
public sealed record CapabilityResourceUsage(
    string Scope,
    IReadOnlyDictionary<string, ulong> Counters,
    IReadOnlyList<string> Unavailable,
    ulong? StreamQuarantinedConnections,
    ulong? StreamWaitingReads,
    ulong? StreamAvailableConnectionSlots)
{
    /// <summary>Constructs the previous shape with the new observations absent.</summary>
    /// <param name="Scope">The original scope value.</param>
    /// <param name="Counters">The original counters value.</param>
    /// <param name="Unavailable">The original unavailable value.</param>
    public CapabilityResourceUsage(string Scope, IReadOnlyDictionary<string, ulong> Counters, IReadOnlyList<string> Unavailable) : this(Scope, Counters, Unavailable, null, null, null) { }

    /// <summary>Deconstructs the original fields.</summary>
    /// <param name="Scope">The original scope value.</param>
    /// <param name="Counters">The original counters value.</param>
    /// <param name="Unavailable">The original unavailable value.</param>
    public void Deconstruct(out string Scope, out IReadOnlyDictionary<string, ulong> Counters, out IReadOnlyList<string> Unavailable)
    {
        Scope = this.Scope;
        Counters = this.Counters;
        Unavailable = this.Unavailable;
    }
    /// <summary>Constructs the previous shape with the new observations absent.</summary>
    /// <param name="Scope">The original scope value.</param>
    /// <param name="Counters">The original counters value.</param>
    /// <param name="Unavailable">The original unavailable value.</param>
    /// <param name="StreamQuarantinedConnections">The original stream_quarantined_connections value.</param>
    public CapabilityResourceUsage(string Scope, IReadOnlyDictionary<string, ulong> Counters, IReadOnlyList<string> Unavailable, ulong? StreamQuarantinedConnections) : this(Scope, Counters, Unavailable, StreamQuarantinedConnections, null, null) { }

    /// <summary>Deconstructs the original fields.</summary>
    /// <param name="Scope">The original scope value.</param>
    /// <param name="Counters">The original counters value.</param>
    /// <param name="Unavailable">The original unavailable value.</param>
    /// <param name="StreamQuarantinedConnections">The original stream_quarantined_connections value.</param>
    public void Deconstruct(out string Scope, out IReadOnlyDictionary<string, ulong> Counters, out IReadOnlyList<string> Unavailable, out ulong? StreamQuarantinedConnections)
    {
        Scope = this.Scope;
        Counters = this.Counters;
        Unavailable = this.Unavailable;
        StreamQuarantinedConnections = this.StreamQuarantinedConnections;
    }
    /// <summary>Constructs the previous shape with the new observations absent.</summary>
    /// <param name="Scope">The original scope value.</param>
    /// <param name="Counters">The original counters value.</param>
    /// <param name="Unavailable">The original unavailable value.</param>
    /// <param name="StreamQuarantinedConnections">The original stream_quarantined_connections value.</param>
    /// <param name="StreamWaitingReads">The original stream_waiting_reads value.</param>
    public CapabilityResourceUsage(string Scope, IReadOnlyDictionary<string, ulong> Counters, IReadOnlyList<string> Unavailable, ulong? StreamQuarantinedConnections, ulong? StreamWaitingReads) : this(Scope, Counters, Unavailable, StreamQuarantinedConnections, StreamWaitingReads, null) { }

    /// <summary>Deconstructs the original fields.</summary>
    /// <param name="Scope">The original scope value.</param>
    /// <param name="Counters">The original counters value.</param>
    /// <param name="Unavailable">The original unavailable value.</param>
    /// <param name="StreamQuarantinedConnections">The original stream_quarantined_connections value.</param>
    /// <param name="StreamWaitingReads">The original stream_waiting_reads value.</param>
    public void Deconstruct(out string Scope, out IReadOnlyDictionary<string, ulong> Counters, out IReadOnlyList<string> Unavailable, out ulong? StreamQuarantinedConnections, out ulong? StreamWaitingReads)
    {
        Scope = this.Scope;
        Counters = this.Counters;
        Unavailable = this.Unavailable;
        StreamQuarantinedConnections = this.StreamQuarantinedConnections;
        StreamWaitingReads = this.StreamWaitingReads;
    }
}

/// <summary>Transport-neutral ListCapabilitiesResponse; see the shared client profile for authority and lifetime rules.</summary>
/// <param name="Capabilities">The exact capabilities value with preserved presence.</param>
/// <param name="Page">The exact page value with preserved presence.</param>
/// <param name="Revision">The exact revision value with preserved presence.</param>
/// <param name="TenantUsage">The exact tenant_usage value with preserved presence.</param>
/// <param name="NodeUsage">The exact node_usage value with preserved presence.</param>
/// <param name="State">The exact state value with preserved presence.</param>
public sealed record ListCapabilitiesResponse(
    IReadOnlyList<CapabilityDescriptor> Capabilities,
    PageResponse? Page,
    CapabilityInspectionRevision? Revision,
    CapabilityResourceUsage? TenantUsage,
    CapabilityResourceUsage? NodeUsage,
    string State);

/// <summary>Transport-neutral CapabilityInspectionCeiling; see the shared client profile for authority and lifetime rules.</summary>
/// <param name="Operations">The exact operations value with preserved presence.</param>
/// <param name="InputBytes">The exact input_bytes value with preserved presence.</param>
/// <param name="OutputBytes">The exact output_bytes value with preserved presence.</param>
/// <param name="WallTimeMillis">The exact wall_time_millis value with preserved presence.</param>
public sealed record CapabilityInspectionCeiling(
    uint Operations,
    ulong InputBytes,
    ulong OutputBytes,
    ulong WallTimeMillis);

/// <summary>Transport-neutral PublicationRef; see the shared client profile for authority and lifetime rules.</summary>
/// <param name="Id">The exact id value with preserved presence.</param>
/// <param name="Tenant">The exact tenant value with preserved presence.</param>
public sealed record PublicationRef(
    string Id,
    string Tenant);

/// <summary>Transport-neutral RuntimeOwnerCounts; see the shared client profile for authority and lifetime rules.</summary>
/// <param name="Tasks">The exact tasks value with preserved presence.</param>
/// <param name="Executors">The exact executors value with preserved presence.</param>
/// <param name="QueuedWork">The exact queued_work value with preserved presence.</param>
/// <param name="Waits">The exact waits value with preserved presence.</param>
/// <param name="Timers">The exact timers value with preserved presence.</param>
/// <param name="Results">The exact results value with preserved presence.</param>
/// <param name="Native">The exact native value with preserved presence.</param>
public sealed record RuntimeOwnerCounts(
    uint Tasks,
    uint Executors,
    uint QueuedWork,
    uint Waits,
    uint Timers,
    uint Results,
    uint Native);

/// <summary>Transport-neutral ActivationDiagnostic; see the shared client profile for authority and lifetime rules.</summary>
/// <param name="SchemaVersion">The exact schema_version value with preserved presence.</param>
/// <param name="Stage">The exact stage value with preserved presence.</param>
/// <param name="Reason">The exact reason value with preserved presence.</param>
/// <param name="Profile">The exact profile value with preserved presence.</param>
/// <param name="ProfileDigest">The exact profile_digest value with preserved presence.</param>
/// <param name="ConfiguredBound">The exact configured_bound value with preserved presence.</param>
/// <param name="CalculatedRequirement">The exact calculated_requirement value with preserved presence.</param>
/// <param name="FixedBytes">The exact fixed_bytes value with preserved presence.</param>
/// <param name="LiftingFuel">The exact lifting_fuel value with preserved presence.</param>
/// <param name="LiftMultiplier">The exact lift_multiplier value with preserved presence.</param>
/// <param name="OutstandingOwners">The exact outstanding_owners value with preserved presence.</param>
public sealed record ActivationDiagnostic(
    uint SchemaVersion,
    DiagnosticStage Stage,
    DiagnosticReason Reason,
    DiagnosticProfile? Profile,
    string? ProfileDigest,
    ulong? ConfiguredBound,
    ulong? CalculatedRequirement,
    ulong? FixedBytes,
    ulong? LiftingFuel,
    ulong? LiftMultiplier,
    RuntimeOwnerCounts? OutstandingOwners)
{
    /// <summary>Constructs the previous shape with the new observations absent.</summary>
    /// <param name="SchemaVersion">The original schema_version value.</param>
    /// <param name="Stage">The original stage value.</param>
    /// <param name="Reason">The original reason value.</param>
    /// <param name="Profile">The original profile value.</param>
    /// <param name="ProfileDigest">The original profile_digest value.</param>
    /// <param name="ConfiguredBound">The original configured_bound value.</param>
    /// <param name="CalculatedRequirement">The original calculated_requirement value.</param>
    /// <param name="FixedBytes">The original fixed_bytes value.</param>
    /// <param name="LiftingFuel">The original lifting_fuel value.</param>
    /// <param name="LiftMultiplier">The original lift_multiplier value.</param>
    public ActivationDiagnostic(uint SchemaVersion, DiagnosticStage Stage, DiagnosticReason Reason, DiagnosticProfile? Profile, string? ProfileDigest, ulong? ConfiguredBound, ulong? CalculatedRequirement, ulong? FixedBytes, ulong? LiftingFuel, ulong? LiftMultiplier) : this(SchemaVersion, Stage, Reason, Profile, ProfileDigest, ConfiguredBound, CalculatedRequirement, FixedBytes, LiftingFuel, LiftMultiplier, null) { }

    /// <summary>Deconstructs the original fields.</summary>
    /// <param name="SchemaVersion">The original schema_version value.</param>
    /// <param name="Stage">The original stage value.</param>
    /// <param name="Reason">The original reason value.</param>
    /// <param name="Profile">The original profile value.</param>
    /// <param name="ProfileDigest">The original profile_digest value.</param>
    /// <param name="ConfiguredBound">The original configured_bound value.</param>
    /// <param name="CalculatedRequirement">The original calculated_requirement value.</param>
    /// <param name="FixedBytes">The original fixed_bytes value.</param>
    /// <param name="LiftingFuel">The original lifting_fuel value.</param>
    /// <param name="LiftMultiplier">The original lift_multiplier value.</param>
    public void Deconstruct(out uint SchemaVersion, out DiagnosticStage Stage, out DiagnosticReason Reason, out DiagnosticProfile? Profile, out string? ProfileDigest, out ulong? ConfiguredBound, out ulong? CalculatedRequirement, out ulong? FixedBytes, out ulong? LiftingFuel, out ulong? LiftMultiplier)
    {
        SchemaVersion = this.SchemaVersion;
        Stage = this.Stage;
        Reason = this.Reason;
        Profile = this.Profile;
        ProfileDigest = this.ProfileDigest;
        ConfiguredBound = this.ConfiguredBound;
        CalculatedRequirement = this.CalculatedRequirement;
        FixedBytes = this.FixedBytes;
        LiftingFuel = this.LiftingFuel;
        LiftMultiplier = this.LiftMultiplier;
    }
}

/// <summary>Transport-neutral TransactionStagingWitness; see the shared client profile for authority and lifetime rules.</summary>
/// <param name="SchemaVersion">The exact schema_version value with preserved presence.</param>
/// <param name="ActivationSerial">The exact activation_serial value with preserved presence.</param>
/// <param name="CommandId">The exact command_id value with preserved presence.</param>
/// <param name="AttemptId">The exact attempt_id value with preserved presence.</param>
/// <param name="TransactionId">The exact transaction_id value with preserved presence.</param>
/// <param name="PublicationId">The exact publication_id value with preserved presence.</param>
/// <param name="StagedMutations">The exact staged_mutations value with preserved presence.</param>
/// <param name="CapturedIntents">The exact captured_intents value with preserved presence.</param>
/// <param name="StateWriteBytes">The exact state_write_bytes value with preserved presence.</param>
/// <param name="ObservedAtUnixMillis">The exact observed_at_unix_millis value with preserved presence.</param>
public sealed record TransactionStagingWitness(
    uint SchemaVersion,
    ulong ActivationSerial,
    string CommandId,
    string AttemptId,
    string TransactionId,
    string PublicationId,
    uint StagedMutations,
    uint CapturedIntents,
    ulong StateWriteBytes,
    ulong ObservedAtUnixMillis);

/// <summary>Transport-neutral ActivationTreeNode; see the shared client profile for authority and lifetime rules.</summary>
/// <param name="ActivationId">The exact activation_id value with preserved presence.</param>
/// <param name="ParentActivationId">The exact parent_activation_id value with preserved presence.</param>
/// <param name="RootActivationId">The exact root_activation_id value with preserved presence.</param>
/// <param name="Phase">The exact phase value with preserved presence.</param>
/// <param name="TerminalState">The exact terminal_state value with preserved presence.</param>
/// <param name="LastUpdatedUnixMillis">The exact last_updated_unix_millis value with preserved presence.</param>
/// <param name="Diagnostic">The exact diagnostic value with preserved presence.</param>
/// <param name="PrincipalKind">The exact principal_kind value with preserved presence.</param>
/// <param name="CallerService">The exact caller_service value with preserved presence.</param>
/// <param name="GrantedBudget">The exact granted_budget value with preserved presence.</param>
/// <param name="EffectiveDeadlineUnixMillis">The exact effective_deadline_unix_millis value with preserved presence.</param>
/// <param name="DiagnosticIsTerminal">The exact diagnostic_is_terminal value with preserved presence.</param>
/// <param name="TargetService">The exact target_service value with preserved presence.</param>
/// <param name="ReceivedAtUnixMillis">The exact received_at_unix_millis value with preserved presence.</param>
/// <param name="TransactionStaging">The exact transaction_staging value with preserved presence.</param>
public sealed record ActivationTreeNode(
    string ActivationId,
    string? ParentActivationId,
    string RootActivationId,
    string Phase,
    string? TerminalState,
    ulong LastUpdatedUnixMillis,
    ActivationDiagnostic? Diagnostic,
    string PrincipalKind,
    string? CallerService,
    ResourceBudget? GrantedBudget,
    ulong? EffectiveDeadlineUnixMillis,
    bool DiagnosticIsTerminal,
    string TargetService,
    ulong ReceivedAtUnixMillis,
    TransactionStagingWitness? TransactionStaging);

/// <summary>Transport-neutral InspectActivationTreeRequest; see the shared client profile for authority and lifetime rules.</summary>
/// <param name="ActivationId">The exact activation_id value with preserved presence.</param>
/// <param name="Page">The exact page value with preserved presence.</param>
/// <param name="Service">The exact service value with preserved presence.</param>
/// <param name="FromUnixMillis">The exact from_unix_millis value with preserved presence.</param>
public sealed record InspectActivationTreeRequest(
    string ActivationId,
    PageRequest? Page,
    string? Service,
    ulong? FromUnixMillis);

/// <summary>Transport-neutral InspectActivationTreeResponse; see the shared client profile for authority and lifetime rules.</summary>
/// <param name="SchemaVersion">The exact schema_version value with preserved presence.</param>
/// <param name="Nodes">The exact nodes value with preserved presence.</param>
/// <param name="Page">The exact page value with preserved presence.</param>
/// <param name="HistoryAvailable">The exact history_available value with preserved presence.</param>
/// <param name="CursorExpired">The exact cursor_expired value with preserved presence.</param>
/// <param name="RetainedHistoryOnly">The exact retained_history_only value with preserved presence.</param>
public sealed record InspectActivationTreeResponse(
    uint SchemaVersion,
    IReadOnlyList<ActivationTreeNode> Nodes,
    PageResponse? Page,
    bool HistoryAvailable,
    bool CursorExpired,
    bool RetainedHistoryOnly);

/// <summary>Transport-neutral InspectHttpTargetRequest; see the shared client profile for authority and lifetime rules.</summary>
/// <param name="Service">The exact service value with preserved presence.</param>
/// <param name="Contract">The exact contract value with preserved presence.</param>
/// <param name="Function">The exact function value with preserved presence.</param>
/// <param name="Route">The exact route value with preserved presence.</param>
/// <param name="RevisionId">The exact revision_id value with preserved presence.</param>
/// <param name="Publication">The exact publication value with preserved presence.</param>
/// <param name="RoutingKey">The exact routing_key value with preserved presence.</param>
/// <param name="IncludePreparation">The exact include_preparation value with preserved presence.</param>
/// <param name="MaximumWaitMillis">The exact maximum_wait_millis value with preserved presence.</param>
public sealed record InspectHttpTargetRequest(
    string Service,
    string Contract,
    string Function,
    string? Route,
    string? RevisionId,
    PublicationRef? Publication,
    string? RoutingKey,
    bool IncludePreparation,
    ulong MaximumWaitMillis);

/// <summary>Transport-neutral TargetDependencyRevision; see the shared client profile for authority and lifetime rules.</summary>
/// <param name="Id">The exact id value with preserved presence.</param>
/// <param name="Digest">The exact digest value with preserved presence.</param>
/// <param name="Revision">The exact revision value with preserved presence.</param>
public sealed record TargetDependencyRevision(
    string Id,
    string Digest,
    ulong Revision);

/// <summary>Transport-neutral TargetDependency; see the shared client profile for authority and lifetime rules.</summary>
/// <param name="Capability">The exact capability value with preserved presence.</param>
/// <param name="State">The exact state value with preserved presence.</param>
/// <param name="PolicyIdentityDigest">The exact policy_identity_digest value with preserved presence.</param>
/// <param name="ProviderConfigurationEpoch">The exact provider_configuration_epoch value with preserved presence.</param>
/// <param name="Binding">The exact binding value with preserved presence.</param>
/// <param name="Policies">The exact policies value with preserved presence.</param>
/// <param name="ProviderProfile">The exact provider_profile value with preserved presence.</param>
/// <param name="ConfigurationDigest">The exact configuration_digest value with preserved presence.</param>
public sealed record TargetDependency(
    string Capability,
    string State,
    string PolicyIdentityDigest,
    ulong ProviderConfigurationEpoch,
    TargetDependencyRevision? Binding,
    IReadOnlyList<TargetDependencyRevision> Policies,
    string ProviderProfile,
    string ConfigurationDigest);

/// <summary>Transport-neutral PreparedTargetExport; see the shared client profile for authority and lifetime rules.</summary>
/// <param name="Contract">The exact contract value with preserved presence.</param>
/// <param name="Function">The exact function value with preserved presence.</param>
public sealed record PreparedTargetExport(
    string Contract,
    string Function);

/// <summary>Transport-neutral TargetPreparation; see the shared client profile for authority and lifetime rules.</summary>
/// <param name="State">The exact state value with preserved presence.</param>
/// <param name="Diagnostic">The exact diagnostic value with preserved presence.</param>
/// <param name="Profile">The exact profile value with preserved presence.</param>
/// <param name="EngineVersion">The exact engine_version value with preserved presence.</param>
/// <param name="EngineConfigurationDigest">The exact engine_configuration_digest value with preserved presence.</param>
/// <param name="TargetTriple">The exact target_triple value with preserved presence.</param>
/// <param name="CpuFeatureSet">The exact cpu_feature_set value with preserved presence.</param>
/// <param name="SealedMetadataFingerprint">The exact sealed_metadata_fingerprint value with preserved presence.</param>
/// <param name="ImportCount">The exact import_count value with preserved presence.</param>
/// <param name="FunctionCount">The exact function_count value with preserved presence.</param>
/// <param name="HostcallFuel">The exact hostcall_fuel value with preserved presence.</param>
/// <param name="MaximumLiftedBytes">The exact maximum_lifted_bytes value with preserved presence.</param>
/// <param name="MaximumTypeNodes">The exact maximum_type_nodes value with preserved presence.</param>
/// <param name="DeclaredBudget">The exact declared_budget value with preserved presence.</param>
/// <param name="Imports">The exact imports value with preserved presence.</param>
/// <param name="Exports">The exact exports value with preserved presence.</param>
/// <param name="TypeImports">The exact type_imports value with preserved presence.</param>
public sealed record TargetPreparation(
    TargetPreparationState State,
    ActivationDiagnostic? Diagnostic,
    DiagnosticProfile? Profile,
    string? EngineVersion,
    string? EngineConfigurationDigest,
    string? TargetTriple,
    string? CpuFeatureSet,
    string? SealedMetadataFingerprint,
    ulong? ImportCount,
    ulong? FunctionCount,
    ulong? HostcallFuel,
    ulong? MaximumLiftedBytes,
    ulong? MaximumTypeNodes,
    ResourceBudget? DeclaredBudget,
    IReadOnlyList<string> Imports,
    IReadOnlyList<PreparedTargetExport> Exports,
    IReadOnlyList<string> TypeImports);

/// <summary>Transport-neutral InspectedHttpBinding; see the shared client profile for authority and lifetime rules.</summary>
/// <param name="Id">The exact id value with preserved presence.</param>
/// <param name="Generation">The exact generation value with preserved presence.</param>
/// <param name="SelectedDeploymentGeneration">The exact selected_deployment_generation value with preserved presence.</param>
/// <param name="State">The exact state value with preserved presence.</param>
public sealed record InspectedHttpBinding(
    string Id,
    ulong Generation,
    ulong SelectedDeploymentGeneration,
    string State);

/// <summary>Transport-neutral TargetCandidate; see the shared client profile for authority and lifetime rules.</summary>
/// <param name="DeploymentId">The exact deployment_id value with preserved presence.</param>
/// <param name="DeploymentGeneration">The exact deployment_generation value with preserved presence.</param>
/// <param name="RevisionId">The exact revision_id value with preserved presence.</param>
/// <param name="ComponentDigest">The exact component_digest value with preserved presence.</param>
/// <param name="Publication">The exact publication value with preserved presence.</param>
/// <param name="RequestedPublication">The exact requested_publication value with preserved presence.</param>
/// <param name="PackageDigest">The exact package_digest value with preserved presence.</param>
/// <param name="PublicationGeneration">The exact publication_generation value with preserved presence.</param>
/// <param name="RoutingWeight">The exact routing_weight value with preserved presence.</param>
/// <param name="ExportCompatible">The exact export_compatible value with preserved presence.</param>
/// <param name="HttpCompatible">The exact http_compatible value with preserved presence.</param>
/// <param name="Eligible">The exact eligible value with preserved presence.</param>
/// <param name="Reasons">The exact reasons value with preserved presence.</param>
/// <param name="Dependencies">The exact dependencies value with preserved presence.</param>
/// <param name="Preparation">The exact preparation value with preserved presence.</param>
/// <param name="PublicationKind">The exact publication_kind value with preserved presence.</param>
/// <param name="HttpBindings">The exact http_bindings value with preserved presence.</param>
public sealed record TargetCandidate(
    string DeploymentId,
    ulong DeploymentGeneration,
    string RevisionId,
    string ComponentDigest,
    PublicationRef? Publication,
    PublicationRef? RequestedPublication,
    string? PackageDigest,
    ulong? PublicationGeneration,
    uint RoutingWeight,
    bool ExportCompatible,
    bool HttpCompatible,
    bool Eligible,
    IReadOnlyList<TargetReason> Reasons,
    IReadOnlyList<TargetDependency> Dependencies,
    TargetPreparation? Preparation,
    string? PublicationKind,
    IReadOnlyList<InspectedHttpBinding> HttpBindings);

/// <summary>Transport-neutral InspectHttpTargetResponse; see the shared client profile for authority and lifetime rules.</summary>
/// <param name="SchemaVersion">The exact schema_version value with preserved presence.</param>
/// <param name="Tenant">The exact tenant value with preserved presence.</param>
/// <param name="Service">The exact service value with preserved presence.</param>
/// <param name="Contract">The exact contract value with preserved presence.</param>
/// <param name="Function">The exact function value with preserved presence.</param>
/// <param name="Route">The exact route value with preserved presence.</param>
/// <param name="State">The exact state value with preserved presence.</param>
/// <param name="CatalogTransaction">The exact catalog_transaction value with preserved presence.</param>
/// <param name="RouteGeneration">The exact route_generation value with preserved presence.</param>
/// <param name="BindingGeneration">The exact binding_generation value with preserved presence.</param>
/// <param name="PolicyStoreGeneration">The exact policy_store_generation value with preserved presence.</param>
/// <param name="Candidates">The exact candidates value with preserved presence.</param>
/// <param name="SelectedRevisionId">The exact selected_revision_id value with preserved presence.</param>
/// <param name="LiveGrantsChecked">The exact live_grants_checked value with preserved presence.</param>
public sealed record InspectHttpTargetResponse(
    uint SchemaVersion,
    string Tenant,
    string Service,
    string Contract,
    string Function,
    string Route,
    TargetObservationState State,
    ulong CatalogTransaction,
    ulong RouteGeneration,
    ulong BindingGeneration,
    ulong? PolicyStoreGeneration,
    IReadOnlyList<TargetCandidate> Candidates,
    string? SelectedRevisionId,
    bool LiveGrantsChecked);

/// <summary>Transport-neutral PublicationIdentity; see the shared client profile for authority and lifetime rules.</summary>
/// <param name="Publication">The exact publication value with preserved presence.</param>
/// <param name="ComponentDigest">The exact component_digest value with preserved presence.</param>
/// <param name="PackageDigest">The exact package_digest value with preserved presence.</param>
public sealed record PublicationIdentity(
    PublicationRef Publication,
    string ComponentDigest,
    string PackageDigest);

/// <summary>Transport-neutral CallOptions; see the shared client profile for authority and lifetime rules.</summary>
/// <param name="TimeoutMillis">The exact timeout_millis value with preserved presence.</param>
public sealed record CallOptions(
    ulong? TimeoutMillis);

/// <summary>Transport-neutral RequestIdentity; see the shared client profile for authority and lifetime rules.</summary>
/// <param name="ActivationId">The exact activation_id value with preserved presence.</param>
/// <param name="OperationId">The exact operation_id value with preserved presence.</param>
public sealed record RequestIdentity(
    string? ActivationId,
    string? OperationId);

/// <summary>Transport-neutral UnsupportedWireValue; see the shared client profile for authority and lifetime rules.</summary>
/// <param name="Field">The exact field value with preserved presence.</param>
/// <param name="Value">The exact value value with preserved presence.</param>
public sealed record UnsupportedWireValue(
    string Field,
    string Value);

/// <summary>Transport-neutral ResponseMetadata; see the shared client profile for authority and lifetime rules.</summary>
/// <param name="Identity">The exact identity value with preserved presence.</param>
/// <param name="Outcome">The exact outcome value with preserved presence.</param>
/// <param name="AuditAck">The exact audit_ack value with preserved presence.</param>
/// <param name="AuditStatus">The exact audit_status value with preserved presence.</param>
/// <param name="AuditAttemptSequence">The exact audit_attempt_sequence value with preserved presence.</param>
public sealed record ResponseMetadata(
    RequestIdentity Identity,
    OutcomeKnowledge Outcome,
    AuditAck? AuditAck,
    string? AuditStatus,
    ulong? AuditAttemptSequence);

/// <summary>Transport-neutral ClientFailure; see the shared client profile for authority and lifetime rules.</summary>
/// <param name="Category">The exact category value with preserved presence.</param>
/// <param name="Message">The exact message value with preserved presence.</param>
/// <param name="GrpcStatus">The exact grpc_status value with preserved presence.</param>
/// <param name="PlatformError">The exact platform_error value with preserved presence.</param>
/// <param name="Dispatched">The exact dispatched value with preserved presence.</param>
/// <param name="Outcome">The exact outcome value with preserved presence.</param>
/// <param name="Identity">The exact identity value with preserved presence.</param>
/// <param name="AuditAck">The exact audit_ack value with preserved presence.</param>
/// <param name="AuditStatus">The exact audit_status value with preserved presence.</param>
/// <param name="UnsupportedWireValue">The exact unsupported_wire_value value with preserved presence.</param>
/// <param name="AuditAttemptSequence">The exact audit_attempt_sequence value with preserved presence.</param>
public sealed record ClientFailure(
    FailureCategory Category,
    string Message,
    int? GrpcStatus,
    PlatformError? PlatformError,
    bool Dispatched,
    OutcomeKnowledge Outcome,
    RequestIdentity Identity,
    AuditAck? AuditAck,
    string? AuditStatus,
    UnsupportedWireValue? UnsupportedWireValue,
    ulong? AuditAttemptSequence);

/// <summary>A fully owned unary response and independent recovery metadata.</summary>
/// <typeparam name="Response">The response model.</typeparam>
/// <param name="Value">The decoded response.</param>
/// <param name="Metadata">The independent outcome and audit observations.</param>
public sealed record ClientResponse<Response>(Response Value, ResponseMetadata Metadata);

/// <summary>The common eight-operation client profile; cancellation is local, not server cleanup.</summary>
public interface IClientProfile
{
    /// <summary>Calls Invoke once within a bounded local deadline.</summary>
    ValueTask<ClientResponse<InvokeResponse>> InvokeAsync(
        InvokeRequest request,
        CallOptions options,
        CancellationToken cancellationToken = default);

    /// <summary>Calls Cancel once within a bounded local deadline.</summary>
    ValueTask<ClientResponse<CancelResponse>> CancelAsync(
        CancelRequest request,
        CallOptions options,
        CancellationToken cancellationToken = default);

    /// <summary>Calls GetActivation once within a bounded local deadline.</summary>
    ValueTask<ClientResponse<ActivationStatus>> GetActivationAsync(
        GetActivationRequest request,
        CallOptions options,
        CancellationToken cancellationToken = default);

    /// <summary>Calls InspectActivationTree once within a bounded local deadline.</summary>
    ValueTask<ClientResponse<InspectActivationTreeResponse>> InspectActivationTreeAsync(
        InspectActivationTreeRequest request,
        CallOptions options,
        CancellationToken cancellationToken = default);

    /// <summary>Calls GetPolicy once within a bounded local deadline.</summary>
    ValueTask<ClientResponse<GetPolicyResponse>> GetPolicyAsync(
        GetPolicyRequest request,
        CallOptions options,
        CancellationToken cancellationToken = default);

    /// <summary>Calls ListPolicies once within a bounded local deadline.</summary>
    ValueTask<ClientResponse<ListPoliciesResponse>> ListPoliciesAsync(
        ListPoliciesRequest request,
        CallOptions options,
        CancellationToken cancellationToken = default);

    /// <summary>Calls ListCapabilities once within a bounded local deadline.</summary>
    ValueTask<ClientResponse<ListCapabilitiesResponse>> ListCapabilitiesAsync(
        ListCapabilitiesRequest request,
        CallOptions options,
        CancellationToken cancellationToken = default);

    /// <summary>Calls ApplyPolicy once within a bounded local deadline.</summary>
    ValueTask<ClientResponse<ApplyPolicyResponse>> ApplyPolicyAsync(
        ApplyPolicyRequest request,
        CallOptions options,
        CancellationToken cancellationToken = default);

    /// <summary>Calls GetPolicyOperation once within a bounded local deadline.</summary>
    ValueTask<ClientResponse<GetPolicyOperationResponse>> GetPolicyOperationAsync(
        GetPolicyOperationRequest request,
        CallOptions options,
        CancellationToken cancellationToken = default);

    /// <summary>Calls InspectHttpTarget once within a bounded local deadline.</summary>
    ValueTask<ClientResponse<InspectHttpTargetResponse>> InspectHttpTargetAsync(
        InspectHttpTargetRequest request,
        CallOptions options,
        CancellationToken cancellationToken = default);

}

/// <summary>A typed local or RPC failure, separate from an invocation outcome.</summary>
public sealed class ClientException : Exception
{
    /// <summary>Retained, redacted failure and recovery facts.</summary>
    public ClientFailure Failure { get; }

    /// <summary>Retains failure facts without changing operation knowledge.</summary>
    public ClientException(ClientFailure failure) : base(failure.Message) { Failure = failure; }
}

/// <summary>Local cancellation with retained dispatch and recovery facts.</summary>
public sealed class ClientCancellationException : OperationCanceledException
{
    /// <summary>The independent failure and recovery facts.</summary>
    public ClientFailure Failure { get; }

    /// <summary>Retains local cancellation without implying server cleanup.</summary>
    public ClientCancellationException(ClientFailure failure, CancellationToken cancellationToken)
        : base(failure.Message, cancellationToken) { Failure = failure; }
}

/// <summary>Lossless canonical unsigned decimal conversion for shared fixtures.</summary>
public static class UnsignedDecimal
{
    /// <summary>Parses zero through UInt64.MaxValue without signs, whitespace or leading zeroes.</summary>
    public static ulong Parse(string value)
    {
        if (value.Length == 0 || value.Length > 20 || (value.Length > 1 && value[0] == '0'))
            throw new FormatException("invalid uint64 decimal");
        foreach (char digit in value)
            if (digit < '0' || digit > '9') throw new FormatException("invalid uint64 digit");
        return ulong.Parse(value, NumberStyles.None, CultureInfo.InvariantCulture);
    }

    /// <summary>Formats all unsigned bits as canonical decimal.</summary>
    public static string Format(ulong value) => value.ToString(CultureInfo.InvariantCulture);
}
