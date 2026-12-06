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
            string value = argument.StartsWith("stream:", StringComparison.Ordinal)
                ? Delivery.ConnectStream(int.Parse(argument.Substring(7))) : Delivery.Connect(int.Parse(argument));
            value = name + " " + value;
            return Result<string, string>.Ok(value);
        } catch (Exception failure) {
            return Result<string, string>.Err(failure.GetType().FullName + "/" + failure.Message);
        }
    }
}
