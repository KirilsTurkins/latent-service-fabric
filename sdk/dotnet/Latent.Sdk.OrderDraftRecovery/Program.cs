using System.Text;
using System.Text.Json;
using Latent.Sdk.Transport;
using Profile = Latent.Sdk.Profile;
using Tx = Latent.Sdk.Transactions;

const string Tenant = "examples", Entity = "alice";

static async Task<string> Credential(Stream input)
{
    byte[] line = new byte[8193];
    try
    {
        for (int length = 0; length < line.Length; ++length)
        {
            if (await input.ReadAsync(line.AsMemory(length, 1)) == 0) break;
            if (line[length] == '\n' && length > 0) return Encoding.ASCII.GetString(line, 0, length);
            if (line[length] is < 33 or > 126) break;
        }
        throw new InvalidDataException("Invalid credential line");
    }
    finally { Array.Clear(line); }
}

static void Require(bool valid, string stage)
{
    if (!valid) throw new InvalidOperationException(stage);
}

if (args.Length != 8 && !(args.Length == 9 && args[8] is "--verify-restored" or "--verify-expired"))
{
    Console.Error.WriteLine("Usage: OrderDraftRecovery ENDPOINT INCARNATION PUBLICATION COMMITTED_KEY REJECTED_KEY COMMAND ATTEMPT ROUTE [--verify-restored | --verify-expired]");
    return 2;
}

bool expired = args.Length == 9 && args[8] == "--verify-expired";
bool restored = args.Length == 9 && args[8] == "--verify-restored";
static bool ExpiredBody(Tx.CommandInspection row) =>
    row.Success is null && row.BusinessRejection is null &&
    row.Retention is { PayloadAvailable: false, PayloadExpiresAtUnixMillis: ulong body,
        IdentityExpiresAtUnixMillis: ulong identity } window &&
    body < identity && window.RequiredRecordIds.Contains(row.CommandId);

var ns = new Tx.NamespaceSelector(Tenant, "order-drafts-alice", args[1]);
var publication = new Profile.PublicationRef(args[2], Tenant);
var profile = Tx.CurrentTransactionProfile.Create();
var options = new Profile.CallOptions(15_000);

// lsf-example-begin: recover-order-draft
async Task<ReadOnlyMemory<byte>> Recover(BoundedClient client, BoundedClient other, CancellationToken token)
{
    Tx.LookupCommandRequest Lookup(string key) =>
        new(profile, new Tx.CommandSelector(ns, "edit", Entity, key, null), null, publication);
    var lookup = Lookup(args[3]);
    var original = (await client.LookupCommandAsync(lookup, options, token)).Value.Command
        ?? throw new InvalidOperationException("Missing command");
    Require(original.Outcome == Tx.CommandOutcome.Committed && original.MetadataDurable &&
            original.ApplicationStateCommitted && original.CommandId == args[5] && original.AttemptId == args[6],
            "Committed attempt");
    if (expired) Require(ExpiredBody(original), "Expired response with retained identity");
    var receipt = original.Commit ?? throw new InvalidOperationException("Missing receipt");
    var exact = new Tx.LookupCommitRequest(profile, lookup.Command, receipt.ReceiptId, publication);
    var copy = (await client.LookupCommitAsync(exact, options, token)).Value.Command?.Commit
        ?? throw new InvalidOperationException("Missing exact receipt");
    Require(copy.CommandId == receipt.CommandId && copy.AttemptId == receipt.AttemptId &&
            copy.TransactionId == receipt.TransactionId && copy.ReceiptId == receipt.ReceiptId &&
            copy.CommittedAtUnixMillis == receipt.CommittedAtUnixMillis && copy.Source == receipt.Source &&
            copy.CommittedVersion.Span.SequenceEqual(receipt.CommittedVersion.Span) &&
            copy.EffectIds.SequenceEqual(receipt.EffectIds), "Exact commit receipt");

    Require(receipt.EffectIds.Count == 2 && receipt.EffectIds[0] != receipt.EffectIds[1], "Paired effects");
    foreach (string id in receipt.EffectIds)
    {
        var request = new Tx.GetEffectRequest(profile, lookup.Command, id, publication);
        var effect = (await client.GetEffectAsync(request, options, token)).Value.Effect;
        Require(effect != null && effect.EffectId == id && effect.CommandId == original.CommandId &&
                effect.CommandAttemptId == original.AttemptId && (!expired || effect.Disposition == Tx.EffectDisposition.Pending),
                "Effect ownership");
    }

    var rejected = (await client.LookupCommandAsync(Lookup(args[4]), options, token)).Value.Command;
    Require(rejected is { MetadataDurable: true, ApplicationStateCommitted: false, Commit: null } &&
            rejected.Outcome == Tx.CommandOutcome.Rejected &&
            (expired ? ExpiredBody(rejected) : rejected.BusinessRejection is not null), "Durable business rejection");
    try
    {
        await other.LookupCommandAsync(lookup, options, token);
        throw new InvalidOperationException("Another subject received a command result");
    }
    catch (Tx.TransactionException denied) when (denied.Failure.Transport.GrpcStatus == 7 &&
                                                denied.Failure.Observed is null)
    {
        return receipt.CommittedVersion;
    }
}
// lsf-example-end: recover-order-draft

// lsf-example-begin: query-order-draft
async Task Query(BoundedClient client, ReadOnlyMemory<byte> minimum, CancellationToken token)
{
    var route = args[7];
    var target = new Profile.InvocationTarget(Tenant, Tenant + "/" + route, "examples:order-draft/api@1.0.0", "query", route);
    var budget = new Profile.ResourceBudget(1_000_000_000, 67_108_864, 0, 0, 1_048_576, 0, 0, 0, 0, 0, 10_000);
    var invocation = new Profile.InvokeRequest("dotnet-order-draft-" + Guid.NewGuid(), null, null, target,
        Encoding.UTF8.GetBytes("[\"alice\"]"), "application/vnd.latent.wit-values.v1+json", null, 0, null,
        budget, new Dictionary<string, string>());
    var request = new Tx.QueryRequest(profile, invocation, ns, Entity, minimum);
    if (restored)
    {
        try
        {
            await client.QueryAsync(request, options, token);
            throw new InvalidOperationException("Accepted pre-restore minimum");
        }
        catch (Tx.TransactionException refused) when (refused.Failure.Transport.GrpcStatus == 10 &&
                                                       refused.Failure.Observed is null)
        {
            request = request with
            {
                Invocation = invocation with { ActivationId = "dotnet-order-draft-" + Guid.NewGuid() },
                MinimumViewVersion = null
            };
        }
    }
    var value = (await client.QueryAsync(request, options, token)).Value;
    var view = value.View ?? throw new InvalidOperationException("Missing query view");
    var success = value.Invocation?.Success ?? throw new InvalidOperationException("Missing query result");
    Require(value.Source?.PublicationId == publication.Id && view.Namespace == ns && !view.Version.IsEmpty &&
            (!restored || !view.Version.Span.SequenceEqual(minimum.Span)) &&
            success.CommittedStateVersion is null && success.EffectIds.Count == 0, "Fresh read-only view");
    using var frame = JsonDocument.Parse(success.Payload);
    var draft = frame.RootElement[0].GetProperty("ok");
    var version = draft.GetProperty("namespace-view").EnumerateArray().Select(b => b.GetByte()).ToArray();
    Require(frame.RootElement.GetArrayLength() == 1 && draft.GetProperty("draft-id").GetString() == Entity &&
            view.Version.Span.SequenceEqual(version), "Draft version");
}
// lsf-example-end: query-order-draft

try
{
    using var input = Console.OpenStandardInput();
    string alice = await Credential(input), bob = await Credential(input);
    using var deadline = new CancellationTokenSource(TimeSpan.FromSeconds(45));
    await using var client = await BoundedClient.ConnectAsync(
        new ClientOptions { Endpoint = args[0], BearerToken = alice }, deadline.Token);
    await using var other = await BoundedClient.ConnectAsync(
        new ClientOptions { Endpoint = args[0], BearerToken = bob }, deadline.Token);
    var minimum = await Recover(client, other, deadline.Token);
    await Query(client, minimum, deadline.Token);
}
catch (Exception error)
{
    Console.Error.WriteLine($"Order Draft recovery failed ({error.GetType().Name}).");
    return 1;
}
Console.WriteLine("Recovered commit, effects and rejection, verified subject isolation and queried the draft.");
return 0;
