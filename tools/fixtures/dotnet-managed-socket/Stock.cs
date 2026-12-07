using System;
using OrdinaryMail;

int port = int.Parse(args[0]);
string value = args[2] switch {
    "smtp" => Delivery.ConnectStream(port, args[1]),
    "context" => ContextExchange.Run(port),
    "periodic-cancel" or "periodic-coalesce" => PeriodicExchange.Run(args[2], port),
    "wait-timeout" or "wait-cancel" => WaitExchange.Run(args[2], port),
    _ => TimedExchange.Run(args[2], port)
};
Console.WriteLine(value);
