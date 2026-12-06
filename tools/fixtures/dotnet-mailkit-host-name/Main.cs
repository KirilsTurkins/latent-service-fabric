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
            string value = argument == "identity" ? name : name + " " + Delivery.Connect(int.Parse(argument));
            return Result<string, string>.Ok(value);
        } catch (Exception failure) {
            return Result<string, string>.Err(failure.GetType().FullName + "/" + failure.Message);
        }
    }
}
