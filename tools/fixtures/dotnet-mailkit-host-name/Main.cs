using System;
using Lsf.Guest;
using OrdinaryMail;

namespace ServiceWorld.wit.Exports.examples.greeting;

public class ApiExportsImpl : IApiExports
{
    public static Result<string, string> Greet(string argument)
    {
        try {
            string name = Delivery.GuestName();
            if (argument == "identity") return Result<string, string>.Ok(name);
            if (argument == "construct") return Result<string, string>.Ok(Delivery.Construct());
            string value;
            if (argument.StartsWith("message:", StringComparison.Ordinal))
                value = MessageDelivery.Send(int.Parse(argument.Substring(8)));
            else if (argument.StartsWith("write:", StringComparison.Ordinal))
                value = Deadlines.Write(int.Parse(argument.Substring(6)));
            else if (argument.StartsWith("deadline:", StringComparison.Ordinal))
                value = Deadlines.Read(int.Parse(argument.Substring(9)));
            else if (argument.StartsWith("plain:", StringComparison.Ordinal))
                value = Delivery.ConnectStream(int.Parse(argument.Substring(6)), buffered: false);
            else if (argument.StartsWith("stream:", StringComparison.Ordinal))
                value = Delivery.ConnectStream(int.Parse(argument.Substring(7)));
            else
                value = Delivery.Connect(int.Parse(argument));
            value = name + " " + value;
            return Result<string, string>.Ok(value);
        } catch (Exception failure) {
            return Result<string, string>.Err(failure.GetType().FullName + "/" + failure.Message);
        }
    }
}
