using System.Diagnostics;
using System.Text;
using Latent.Sdk.Transport;
using Profile = Latent.Sdk.Profile;
using Tx = Latent.Sdk.Transactions;

const string Tenant = "examples";
using var stop = new CancellationTokenSource(TimeSpan.FromSeconds(60));
var token = stop.Token;
var options = new Profile.CallOptions(15_000);
var profile = Tx.CurrentTransactionProfile.Create();
var ns = new Tx.NamespaceSelector(Tenant, "transactional-aggregate", "1");
var publication = new Profile.PublicationRef(args[1], Tenant);
using var stdin = Console.OpenStandardInput();
var line = new byte[258];
int n = await stdin.ReadAtLeastAsync(line.AsMemory(), line.Length, false, token);
if (n < 2 || n > 257 || line[n - 1] != '\n') return 1;
var config = new ClientOptions { Endpoint = "http://" + args[0], BearerToken = Encoding.ASCII.GetString(line, 0, n - 1) };
Array.Clear(line);
await using var client = await BoundedClient.ConnectAsync(config, token);

static Profile.InvokeRequest Request(string fn, int i)
{
    bool echo = fn == "echo", write = fn == "update";
    string name = echo ? "echo" : "native-counter";
    string version = echo ? "0.1.0" : "1.0.0";
    var target = new Profile.InvocationTarget(Tenant, Tenant + "/" + name,
        Tenant + ":" + name + "/api@" + version, fn, echo ? "client-echo" : name);
    var budget = new Profile.ResourceBudget(echo ? 1_000_000UL : 100_000_000UL, echo ? 4_194_304UL : 67_108_864UL,
        0, 0, echo ? 0UL : 4_194_304UL, write ? 2_097_152UL : 0UL, 0, 0, 0, 0, 10_000);
    string data = echo ? "[\"hello\"]" : write ? "[1,false]" : "[]";
    return new Profile.InvokeRequest($"external-{fn}-{i}", null, null, target, Encoding.UTF8.GetBytes(data),
        "application/vnd.latent.wit-values.v1+json", null, 0, null, budget, new Dictionary<string, string>());
}

async Task Echo(int i)
{
    var value = (await client.InvokeAsync(Request("echo", i), options, token)).Value;
    if (value.Success is not { } result || !result.Payload.Span.SequenceEqual("[{\"ok\":\"hello\"}]"u8))
        throw new InvalidDataException("echo result");
}

static long Nanos(long a, long b) => Stopwatch.GetElapsedTime(a, b).Ticks * 100;
for (int i = 1; i <= 8; ++i)
{
    long start = Stopwatch.GetTimestamp();
    await Echo(i);
    long invoked = Stopwatch.GetTimestamp();
    var key = new Tx.CommandSelector(ns, "update", null, $"external-{i}", null);
    var write = new Tx.InvokeCommandRequest(profile, Request("update", i), key, "lsf-wit-values-v1",
        Array.Empty<Tx.ExpectedVersion>(), null);
    var reply = (await client.InvokeCommandAsync(write, options, token)).Value;
    if (reply.Replayed || reply.Command is not { } row || row.Commit is null ||
        row.Outcome != Tx.CommandOutcome.Committed || row.CommandId.Length == 0 ||
        !row.MetadataDurable || !row.ApplicationStateCommitted) return 2;
    long written = Stopwatch.GetTimestamp();
    var lookup = new Tx.LookupCommandRequest(profile, key, null, publication);
    var original = (await client.LookupCommandAsync(lookup, options, token)).Value.Command;
    var expected = Encoding.UTF8.GetBytes("[{\"ok\":\"" + i + "\"}]");
    if (original is null || original.CommandId != row.CommandId || original.Commit?.ReceiptId != row.Commit.ReceiptId ||
        original.Success is null || !original.Success.Payload.Span.SequenceEqual(expected)) return 3;
    long recovered = Stopwatch.GetTimestamp();
    var query = new Tx.QueryRequest(profile, Request("query", i), ns, null, null);
    var fresh = (await client.QueryAsync(query, options, token)).Value;
    if (fresh.View is null || fresh.View.Version.IsEmpty || fresh.Invocation?.Success is not { } read ||
        !read.Payload.Span.SequenceEqual(expected)) return 4;
    long end = Stopwatch.GetTimestamp();
    Console.WriteLine($"{Nanos(start, invoked)} {Nanos(invoked, written)} {Nanos(written, recovered)} {Nanos(recovered, end)}");
}
long parallel = Stopwatch.GetTimestamp();
await Task.WhenAll(Echo(9), Echo(10));
Console.WriteLine(Nanos(parallel, Stopwatch.GetTimestamp()));
return 0;
