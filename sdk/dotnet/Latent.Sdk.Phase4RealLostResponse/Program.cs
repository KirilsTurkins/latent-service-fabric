using System.Globalization;
using System.Text;
using System.Text.Json;
using Latent.Sdk.Transport;
using Profile = Latent.Sdk.Profile;
using Tx = Latent.Sdk.Transactions;

// Explicit lost response and fresh-client recovery on a provisioned node.
static string Required(string key) => Environment.GetEnvironmentVariable(key) is { Length: > 0 } value
    ? value : throw new InvalidOperationException("missing live fixture field: " + key);
static void Check(bool value, string label) { if (!value) throw new InvalidOperationException(label); }
static string Hex(ReadOnlyMemory<byte> value) => Convert.ToHexString(value.Span).ToLowerInvariant();
static ulong FixtureWallLimitMillis()
{
    var value = Environment.GetEnvironmentVariable("LSF_401_WALL_TIME_MILLIS");
    if (value is null) return 120000;
    Check(ulong.TryParse(value, NumberStyles.None, CultureInfo.InvariantCulture, out var millis)
          && millis is > 0 and <= 120000 && millis.ToString(CultureInfo.InvariantCulture) == value,
          "invalid fixture wall-time limit");
    return millis;
}
ulong wallTimeLimit = FixtureWallLimitMillis();
string tenant = Required("LSF_401_TENANT");
string? drain = Environment.GetEnvironmentVariable("LSF_401_DRAIN_SIGNAL");
string key = drain is not null ? "dotnet-sdk-shutdown" : Environment.GetEnvironmentVariable("LSF_401_BEFORE_COMMIT") == "1"
    ? "dotnet-sdk-before-commit" : "dotnet-sdk-lost-response";
string service = Environment.GetEnvironmentVariable("LSF_401_AGGREGATE_SERVICE") ?? "examples/transaction-java-aggregate";
string route = Environment.GetEnvironmentVariable("LSF_401_AGGREGATE_ROUTE") ?? "transaction-java-aggregate";
string queryRoute = Environment.GetEnvironmentVariable("LSF_401_AGGREGATE_QUERY_ROUTE") ?? route;
var ns = new Tx.NamespaceSelector(tenant, Required("LSF_401_NAMESPACE"), Required("LSF_401_INCARNATION"));
var selector = new Tx.CommandSelector(ns, "update", null, key, null);
bool cancellation = Environment.GetEnvironmentVariable("LSF_401_CANCEL_AFTER_DISPATCH") == "1";
var options = new Profile.CallOptions(cancellation || drain is not null ? 15000UL : 5000UL);
var config = new ClientOptions { Endpoint = "http://" + Required("LSF_401_ENDPOINT"), BearerToken = Required("LSF_401_TOKEN"), DefaultTimeout = TimeSpan.FromSeconds(cancellation || drain is not null ? 15 : 5) };
var client = await BoundedClient.ConnectAsync(config);
try
{
    if (Required("LSF_401_MODE") == "query")
    {
        byte[] minimum = Convert.FromHexString(Required("LSF_401_QUERY_MINIMUM_HEX"));
        string? expectedHex = Environment.GetEnvironmentVariable("LSF_401_QUERY_EXPECTED_HEX");
        byte[] expectedView = string.IsNullOrEmpty(expectedHex) ? minimum : Convert.FromHexString(expectedHex);
        Check(minimum.Length > 0 && expectedView.Length > 0, "minimum and expected views");
        var count = Environment.GetEnvironmentVariable("LSF_401_QUERY_EXPECTED_COUNT") ?? "2";
        Check(ulong.TryParse(count, NumberStyles.None, CultureInfo.InvariantCulture, out var parsed)
              && parsed.ToString(CultureInfo.InvariantCulture) == count, "expected query count");
        var memoryProfile = Environment.GetEnvironmentVariable("LSF_401_QUERY_MEMORY_MIB") ?? "64";
        ulong memoryBytes = memoryProfile switch
        {
            "64" => 64UL * 1024 * 1024,
            "128" => 128UL * 1024 * 1024,
            _ => throw new InvalidOperationException("query memory must select 64 or 128 MiB")
        };
        for (int i = 0; i < 3; ++i)
        {
            var target = new Profile.InvocationTarget(tenant, service, "examples:transactional-aggregate/api@1.0.0", "query", queryRoute);
            var budget = new Profile.ResourceBudget(1000000000, memoryBytes, 0, 0, 4194304, 0, 0, 0, 0, 0, wallTimeLimit);
            var invoke = new Profile.InvokeRequest("dotnet-sdk-fresh-query-" + i, null, null, target, Encoding.UTF8.GetBytes("[]"), "application/vnd.latent.wit-values.v1+json", null, 0, null, budget, new Dictionary<string,string>());
            var response = await client.QueryAsync(new Tx.QueryRequest(Tx.CurrentTransactionProfile.Create(), invoke, ns, null, minimum), options);
            var value = response.Value; var view = value.View ?? throw new InvalidOperationException("query view");
            var success = value.Invocation?.Success ?? throw new InvalidOperationException("query success");
            Check(response.Metadata.Observed is null && view.Namespace == ns && view.Version.Span.SequenceEqual(expectedView) && value.Source is not null, "query scope and view");
            Check(success.CommittedStateVersion is null && success.EffectIds.Count == 0, "query-only outcome");
            using var frame = JsonDocument.Parse(success.Payload);
            var aggregate = frame.RootElement[0].GetProperty("ok");
            Check(frame.RootElement.GetArrayLength() == 1 && aggregate.GetProperty("count").GetString() == count, "committed value");
            var token = aggregate.GetProperty("view-version"); Check(token.GetArrayLength() == expectedView.Length, "result view size");
            for (int j = 0; j < expectedView.Length; ++j) Check(token[j].GetByte() == expectedView[j], "result view identity");
        }
        Console.WriteLine("FRESH_QUERY_AFTER_COMMIT");
    }
    else if (Required("LSF_401_MODE") == "stale")
    {
        const string staleKey = "dotnet-sdk-stale-edit";
        byte[] version = Convert.FromHexString(Required("LSF_401_EXPECTED_VERSION_HEX")); Check(version.Length > 0, "original version");
        var staleSelector = new Tx.CommandSelector(ns, "update", null, staleKey, null);
        var target = new Profile.InvocationTarget(tenant, service, "examples:transactional-aggregate/api@1.0.0", "update", route);
        var budget = new Profile.ResourceBudget(1000000000, 67108864, 0, 0, 4194304, 2097152, 0, 0, 0, 1, wallTimeLimit);
        var invocation = new Profile.InvokeRequest(staleKey, null, null, target, Encoding.UTF8.GetBytes("[{\"delta\":1,\"reject\":false}]"), "application/vnd.latent.wit-values.v1+json", null, 0, null, budget, new Dictionary<string,string>());
        var request = new Tx.InvokeCommandRequest(Tx.CurrentTransactionProfile.Create(), invocation, staleSelector, "lsf-wit-values-v1", new[] { new Tx.ExpectedVersion(Encoding.UTF8.GetBytes("aggregate/count"), null, version) }, null);
        var response = await client.InvokeCommandAsync(request, options);
        Check(response.Metadata.Identity.ExpectedVersions is { Count: 1 } retained && retained[0].Version is { } original && original.Span.SequenceEqual(version), "original version retained");
        var command = response.Value.Command ?? throw new InvalidOperationException("missing stale outcome");
        Check(command.Outcome == Tx.CommandOutcome.Aborted && command.MetadataDurable && !command.ApplicationStateCommitted && command.Commit is null && command.ProvenAbort is not null, "durable abort");
        Console.WriteLine("DOTNET_STALE_EDIT_ABORTED");
        if (Environment.GetEnvironmentVariable("LSF_401_RETRY_ID") is { } retryId)
        {
            var retry = request with
            {
                Invocation = invocation with { ActivationId = retryId },
                RetryAttempt = new(retryId, command.ProvenAbort)
            };
            var retried = await client.InvokeCommandAsync(retry, options);
            Check(retried.Metadata.Identity.ExpectedVersions is { Count: 1 } versions &&
                  versions[0].Version is { } previous && previous.Span.SequenceEqual(version), "retry precondition");
            var next = retried.Value.Command ?? throw new InvalidOperationException("missing retry outcome");
            Check(next.CommandId == command.CommandId && next.AttemptId != command.AttemptId &&
                  next.FingerprintSha256.Span.SequenceEqual(command.FingerprintSha256.Span), "retry identity");
            Check(next.Outcome == Tx.CommandOutcome.Aborted && next.MetadataDurable &&
                  !next.ApplicationStateCommitted && next.Commit is null, "retry disposition");
            Check(next.ProvenAbort is { } fence && fence.AttemptId == next.AttemptId &&
                  !fence.OwnerFence.Span.SequenceEqual(command.ProvenAbort!.OwnerFence.Span), "new fence");
            Console.WriteLine("DOTNET_FENCED_RETRY_ABORTED");
        }
    }
    else if (Required("LSF_401_MODE") == "recover")
    {
        var lookup = new Tx.LookupCommandRequest(Tx.CurrentTransactionProfile.Create(), selector, null, new Profile.PublicationRef(Required("LSF_401_PUBLICATION"), tenant));
        var c = (await client.LookupCommandAsync(lookup, options)).Value.Command ?? throw new InvalidOperationException("missing command");
        var receipt = c.Commit ?? throw new InvalidOperationException("missing receipt");
        Check(c.Outcome == Tx.CommandOutcome.Committed && c.MetadataDurable && c.ApplicationStateCommitted, "durable commit");
        Check(c.CommandId == Required("LSF_401_ORIGINAL_ID") && c.AttemptId == Required("LSF_401_ORIGINAL_ATTEMPT") && Hex(c.FingerprintSha256) == Required("LSF_401_ORIGINAL_FINGERPRINT"), "original identity");
        Check(receipt.ReceiptId == Required("LSF_401_ORIGINAL_RECEIPT") && receipt.EffectIds.SequenceEqual(new[] { Required("LSF_401_ORIGINAL_EFFECT") }), "original receipt");
        Console.WriteLine("LOST_COMMIT_RECOVERED");
    }
    else
    {
        Check(Required("LSF_401_MODE") == "invoke", "mode");
        byte[] version = Convert.FromHexString(Required("LSF_401_EXPECTED_VERSION_HEX")); Check(version.Length > 0, "current key version");
        var target = new Profile.InvocationTarget(tenant, service, "examples:transactional-aggregate/api@1.0.0", "update", route);
        var budget = new Profile.ResourceBudget(1000000000, 67108864, 0, 0, 4194304, 2097152, 0, 0, 0, 1, wallTimeLimit);
        var invocation = new Profile.InvokeRequest(key, null, null, target, Encoding.UTF8.GetBytes("[{\"delta\":1,\"reject\":false}]"),
            "application/vnd.latent.wit-values.v1+json", null, 0, null, budget, new Dictionary<string,string>());
        var request = new Tx.InvokeCommandRequest(Tx.CurrentTransactionProfile.Create(), invocation, selector, "lsf-wit-values-v1", new[] { new Tx.ExpectedVersion(Encoding.UTF8.GetBytes("aggregate/count"), null, version) }, null);
        bool failed = false;
        using var active = new CancellationTokenSource();
        if (cancellation) active.CancelAfter(TimeSpan.FromSeconds(5));
        try
        {
            var pending = client.InvokeCommandAsync(request, options, active.Token);
            if (drain is not null)
            {
                var started = Environment.TickCount64;
                while (!File.Exists(drain))
                {
                    Check(Environment.TickCount64 - started < 10000, "missing held command");
                    await Task.Delay(10);
                }
                Check(!pending.IsCompleted && client.Snapshot().InFlight == 1, "command active at shutdown");
                await client.DisposeAsync();
            }
            await pending;
        }
        catch (Tx.TransactionCancellationException error)
        {
            var failure = error.Failure;
            Check((drain is not null || cancellation) && failure.Transport.Category == Profile.FailureCategory.LocalCancelled, "local cancellation");
            Check(failure.Transport.Dispatched && failure.Transport.Outcome == Profile.OutcomeKnowledge.Unknown, "dispatched unknown");
            Check(failure.Identity.Command?.ClientKey == key && failure.Observed is null, "original identity without fabricated outcome");
            if (cancellation) Console.WriteLine("CANCELLED_COMMIT_UNKNOWN");
            failed = true;
        }
        catch (Tx.TransactionException error)
        {
            var failure = error.Failure;
            Check(!cancellation, "unexpected transaction failure during cancellation");
            Check(failure.Transport.Dispatched && failure.Transport.Outcome == Profile.OutcomeKnowledge.Unknown, "dispatched unknown");
            Check(failure.Identity.Command?.ClientKey == key && failure.Observed is null, "original identity without fabricated outcome");
            failed = true;
        }
        Check(failed, "response must be withheld");
        if (drain is not null) Console.WriteLine("SHUTDOWN_COMMIT_UNKNOWN");
        Console.WriteLine("LOST_RESPONSE_UNKNOWN");
    }
}
finally { await client.DisposeAsync(); Check(client.Snapshot().Reaped, "client retirement"); }
