using System.Text;
using System.Text.Json;
using System.Text.RegularExpressions;
using Latent.Sdk.Transport;
using Profile = Latent.Sdk.Profile;
using Tx = Latent.Sdk.Transactions;

const string Tenant = "examples";

static async Task<string> Credential(Stream input, CancellationToken token)
{
    byte[] line = new byte[8193];
    try
    {
        for (int length = 0; length < line.Length; ++length)
        {
            if (await input.ReadAsync(line.AsMemory(length, 1), token) == 0) break;
            if (line[length] == '\n' && length > 0) return Encoding.ASCII.GetString(line, 0, length);
            if (line[length] is < 33 or > 126) break;
        }
        throw new InvalidDataException("Invalid credential line");
    }
    finally { Array.Clear(line); }
}

if (args.Length != 6 || !Regex.IsMatch(args[0], @"\Ahttp://127\.0\.0\.1:[1-9][0-9]{0,4}\z") ||
    !Regex.IsMatch(args[3], @"\A[a-z][a-z0-9-]{0,62}\z") ||
    (args[4] == "--lookup" ? args[5].Length == 0 :
        args[4] is not ("--create" or "--reject") || !Regex.IsMatch(args[5], @"\A(0|[1-9][0-9]{0,3}|10000)\z")))
{
    Console.Error.WriteLine("Usage: OrderDraftEdit ENDPOINT INCARNATION ROUTE CLIENT_KEY (--create UNITS | --reject UNITS | --lookup PUBLICATION)");
    return 2;
}

// lsf-example-begin: edit-order-draft
async Task<Tx.CommandInspection?> SubmitOrLookup(BoundedClient client, CancellationToken token)
{
    var profile = Tx.CurrentTransactionProfile.Create();
    var ns = new Tx.NamespaceSelector(Tenant, "order-drafts-alice", args[1]);
    string route = args[2], key = args[3];
    var command = new Tx.CommandSelector(ns, "edit", "alice", key, null);
    var options = new Profile.CallOptions(15_000);
    if (args[4] == "--lookup")
    {
        var publication = new Profile.PublicationRef(args[5], Tenant);
        var lookup = new Tx.LookupCommandRequest(profile, command, null, publication);
        return (await client.LookupCommandAsync(lookup, options, token)).Value.Command;
    }

    var input = new Dictionary<string, object> {
        ["draft-id"] = "alice", ["expected-revision"] = "0",
        ["units"] = uint.Parse(args[5], System.Globalization.CultureInfo.InvariantCulture),
        ["reject"] = args[4] == "--reject"
    };
    var target = new Profile.InvocationTarget(Tenant, Tenant + "/" + route,
        "examples:order-draft/api@1.0.0", "edit", route);
    var budget = new Profile.ResourceBudget(1_000_000_000, 67_108_864, 0, 0, 4_194_304, 2_097_152,
        0, 0, 0, 2, 10_000);
    var invocation = new Profile.InvokeRequest(key, null, null, target,
        JsonSerializer.SerializeToUtf8Bytes(new[] { input }), "application/vnd.latent.wit-values.v1+json",
        null, 0, null, budget, new Dictionary<string, string>());
    var expected = new[] {
        new Tx.ExpectedVersion(Encoding.UTF8.GetBytes("drafts/alice/draft"), true, null),
        new Tx.ExpectedVersion(Encoding.UTF8.GetBytes("drafts/alice/summary"), true, null)
    };
    var request = new Tx.InvokeCommandRequest(profile, invocation, command, "lsf-wit-values-v1", expected, null);
    return (await client.InvokeCommandAsync(request, options, token)).Value.Command;
}
// lsf-example-end: edit-order-draft

try
{
    using var deadline = new CancellationTokenSource(TimeSpan.FromSeconds(20));
    using var input = Console.OpenStandardInput();
    var options = new ClientOptions { Endpoint = args[0], BearerToken = await Credential(input, deadline.Token) };
    Tx.CommandInspection? row;
    await using (var client = await BoundedClient.ConnectAsync(options, deadline.Token))
        row = await SubmitOrLookup(client, deadline.Token);
    if (row is null || !row.MetadataDurable || row.CommandId.Length == 0 || row.AttemptId.Length == 0)
        throw new InvalidOperationException("No durable result");
    string outcome = row.Outcome == Tx.CommandOutcome.Committed && row.ApplicationStateCommitted &&
        row.Commit?.EffectIds.Count == 2 ? "committed" :
        row.Outcome == Tx.CommandOutcome.Rejected && !row.ApplicationStateCommitted && row.Commit is null ?
        "rejected" : throw new InvalidOperationException("Unresolved");
    Console.WriteLine($"{outcome} {row.CommandId} {row.AttemptId}");
    return 0;
}
catch (Exception)
{
    Console.Error.WriteLine("No confirmed result. Keep the original key and input. Use --lookup before any further edit.");
    return 1;
}
