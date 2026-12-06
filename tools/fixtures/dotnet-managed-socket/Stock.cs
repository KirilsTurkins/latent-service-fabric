using System;
using OrdinaryMail;

int port = int.Parse(args[0]);
string value = args[2] == "smtp" ? Delivery.ConnectStream(port, args[1]) : TimedExchange.Run(args[2], port);
Console.WriteLine(value);
