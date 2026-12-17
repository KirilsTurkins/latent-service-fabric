using System.Globalization;
using Latent.Sdk.Transport;
using Profile = Latent.Sdk.Profile;
using Tx = Latent.Sdk.Transactions;

internal static class Management
{
    static string Field(string key) => Environment.GetEnvironmentVariable("LSF_401_" + key) is { Length: > 0 } value
        ? value : throw new InvalidOperationException("missing management field " + key);

    static void Check(bool value, string label)
    {
        if (!value) throw new InvalidOperationException(label);
    }

    static readonly Profile.CallOptions Options = new(5000);
    static readonly Tx.TransactionProfile Current = Tx.CurrentTransactionProfile.Create();
    static readonly Tx.InspectDispatcherRequest Dispatcher = new(Current, Tx.DispatcherScope.Node);

    static void Link(Tx.EffectReceipt row) =>
        Check(row.CommandId == Field("ORIGINAL_ID") && row.CommandAttemptId == Field("ORIGINAL_ATTEMPT")
            && row.EffectId == Field("ORIGINAL_EFFECT"), "original effect identity");

    static async Task Original(BoundedClient client, Tx.CommandSelector command, Profile.PublicationRef publication)
    {
        var request = new Tx.LookupCommitRequest(Current, command, Field("ORIGINAL_RECEIPT"), publication);
        var original = (await client.LookupCommitAsync(request, Options)).Value.Command
            ?? throw new InvalidOperationException("original commit not found");
        Check(original.CommandId == Field("ORIGINAL_ID") && original.AttemptId == Field("ORIGINAL_ATTEMPT")
            && original.Outcome == Tx.CommandOutcome.Committed && original.Commit?.ReceiptId == request.ReceiptId,
            "original receipt");
        var lookup = new Tx.LookupCommandRequest(Current, command, original.AttemptId, publication);
        var cancel = new Tx.CancelCommandRequest(lookup, "external-observed-commit");
        var result = (await client.CancelCommandAsync(cancel, Options)).Value;
        Check(result.Disposition == Tx.CommandCancelDisposition.AlreadyCommitted
            && result.Command?.CommandId == original.CommandId, "postcommit cancellation");
        try { await client.InspectDispatcherAsync(Dispatcher, Options); }
        catch (Tx.TransactionException e) when (e.Failure.Transport.GrpcStatus == 7) { return; }
        throw new InvalidOperationException("application inspected node dispatcher");
    }

    static async Task Effect(BoundedClient client, Tx.NamespaceSelector ns, Profile.PublicationRef publication, bool settled)
    {
        var command = new Tx.CommandSelector(ns, "update", null, Field("COMMAND_KEY"), null);
        if (!settled) await Original(client, command, publication);
        var target = new Tx.GetEffectRequest(Current, command, Field("ORIGINAL_EFFECT"), publication);
        var effect = (await client.GetEffectAsync(target, Options)).Value.Effect
            ?? throw new InvalidOperationException("original effect not found");
        Link(effect);
        var expected = settled ? Tx.EffectDisposition.ProviderAcknowledged : Tx.EffectDisposition.Pending;
        Check(effect.Disposition == expected && (effect.ProviderReceipt is not null) == settled, "effect disposition");
        ReadOnlyMemory<byte>? cursor = null;
        Tx.EffectDisposition? last = null;
        for (int i = 0; i < 8; i++)
        {
            var request = new Tx.ListEffectHistoryRequest(target, new Tx.PageRequest(1, cursor));
            var history = (await client.ListEffectHistoryAsync(request, Options)).Value;
            var page = history.Page ?? throw new InvalidOperationException("missing history page");
            Check(page.ReturnedCount <= 1 && page.ReturnedCount == history.Receipts.Count && page.EncodedBytes > 0,
                "bounded history");
            foreach (var row in history.Receipts)
            {
                Link(row);
                last = row.Disposition;
            }
            cursor = page.NextCursor;
            if (cursor is null)
            {
                Check(settled ? last == expected : last is null, "inconsistent history");
                return;
            }
        }
        throw new InvalidOperationException("history did not terminate");
    }

    static async Task Manage(BoundedClient client, Tx.NamespaceSelector ns, Profile.PublicationRef publication)
    {
        var selected = new Tx.InspectNamespaceRequest(Current, ns, publication);
        var snapshot = (await client.InspectNamespaceAsync(selected, Options)).Value.Namespace;
        Check(snapshot is { CommandCount: 19, PendingEffectCount: 7 }, "expected namespace");
        var before = new Tx.DispatcherGeneration(ulong.Parse(Field("OWNER_EPOCH"), CultureInfo.InvariantCulture),
            ulong.Parse(Field("REVISION"), CultureInfo.InvariantCulture));
        var state = (await client.InspectDispatcherAsync(Dispatcher, Options)).Value;
        Check(state.AuditAck is not null && state.Dispatcher is { Paused: true, PendingEffects: 7 }
            && state.Dispatcher.Generation == before, "expected dispatcher");
        var request = new Tx.ControlDispatcherRequest(Current, Tx.DispatcherScope.Node, Field("CONTROL_ID"),
            Tx.DispatcherAction.Pause, before);
        var stale = request with { Profile = Current with { Profile = "lsf-transaction-invalid" } };
        bool refused = false;
        try { await client.ControlDispatcherAsync(stale, Options); }
        catch (Tx.TransactionException) { refused = true; }
        catch (ArgumentException) { refused = true; }
        Check(refused, "invalid profile accepted");
        var published = (await client.ControlDispatcherAsync(request, Options)).Value;
        var receipt = published.Receipt ?? throw new InvalidOperationException("missing pause receipt");
        Check(published.Paused && published.Published && !published.Replayed && published.AuditAck is not null
            && receipt.OperationId == request.OperationId && receipt.BeforeGeneration == before
            && receipt.AfterGeneration == (before with { Revision = checked(before.Revision + 1) }), "guarded pause");
        var get = new Tx.GetDispatcherOperationRequest(request);
        var recovered = (await client.GetDispatcherOperationAsync(get, Options)).Value;
        Check(recovered.AuditAck is not null && recovered.Receipt == receipt, "pause receipt changed");
    }

    internal static async Task Run(string mode)
    {
        var ns = new Tx.NamespaceSelector(Field("TENANT"), Field("NAMESPACE"), Field("INCARNATION"));
        var publication = new Profile.PublicationRef(Field("PUBLICATION"), ns.Tenant);
        var client = await BoundedClient.ConnectAsync(new ClientOptions
            { Endpoint = "http://" + Field("ENDPOINT"), BearerToken = Field("TOKEN") });
        try
        {
            if (mode == "management") await Manage(client, ns, publication);
            else await Effect(client, ns, publication, mode == "settled");
        }
        finally
        {
            await client.DisposeAsync();
            var state = client.Snapshot();
            Check(state.Closed && state.Reaped && state.InFlight == 0 && state.Queued == 0 && state.WireStreams == 0,
                "client owner retirement");
        }
        Console.WriteLine(mode switch
        {
            "management" => "GUARDED_PAUSE_RECOVERED",
            "pending" => "ORIGINAL_EFFECT_PENDING",
            "settled" => "EFFECT_HISTORY_ACKNOWLEDGED",
            _ => throw new InvalidOperationException("expected explicit mode")
        });
    }
}
