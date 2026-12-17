using System;
using Lsf.Guest;
using StandardNetworking;

namespace ServiceWorld.wit.Exports.examples.greeting;

public class ApiExportsImpl : IApiExports
{
    public static Result<string, string> Greet(string argument)
    {
        try {
            string[] fields = argument.Split('|');
            return Result<string, string>.Ok(SecureExchange.Run(fields[0], fields[1], fields[2], int.Parse(fields[3])));
        } catch (Exception error) {
            return Result<string, string>.Err(error.GetType().Name + ": " + error.Message);
        }
    }
}
