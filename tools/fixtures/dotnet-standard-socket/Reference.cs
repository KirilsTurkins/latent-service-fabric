using System;
using StandardNetworking;

string[] parts = args[0].Split(':', 2);
int port = int.Parse(parts[^1]);
Console.WriteLine(parts.Length == 1 ? Client.Exchange(port) : parts[0] switch
{
    "numeric-connect" => Client.ExchangeNamed("127.0.0.1", port),
    "address-list" => Client.ExchangeAddresses(port),
    "name-connect" => Client.ExchangeNamed("localhost", port),
    "lookup-literal" => Client.Lookup("127.0.0.1"),
    "lookup-localhost" => Client.Lookup("localhost"),
    "bulk" => Client.Transfer(port, false),
    "short" => Client.Transfer(port, true),
    "limit" => Client.SendPastLimit(port),
    _ => throw new ArgumentException("unexpected transfer"),
});
