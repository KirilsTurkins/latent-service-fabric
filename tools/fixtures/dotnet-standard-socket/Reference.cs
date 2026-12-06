using System;
using StandardNetworking;

string[] parts = args[0].Split(':', 2);
int port = int.Parse(parts[^1]);
Console.WriteLine(parts.Length == 1 ? Client.Exchange(port) : parts[0] switch
{
    "bulk" => Client.Transfer(port, false),
    "short" => Client.Transfer(port, true),
    "limit" => Client.SendPastLimit(port),
    _ => throw new ArgumentException("unexpected transfer"),
});
