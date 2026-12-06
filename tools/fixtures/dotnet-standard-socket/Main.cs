using Lsf.Guest;
using System;
using System.Net.Sockets;

namespace ServiceWorld.wit.Exports.examples.greeting;

public class ApiExportsImpl : IApiExports
{
    public static Result<string, string> Greet(string name)
    {
        try
        {
            string[] parts = name.Split(':', 2);
            int port = int.Parse(parts[^1]);
            string result = parts.Length == 1 ? StandardNetworking.Client.Exchange(port)
                : parts[0] switch
                {
                    "numeric-connect" => StandardNetworking.Client.ExchangeNamed("127.0.0.1", port),
                    "address-list" => StandardNetworking.Client.ExchangeAddresses(port),
                    "name-connect" => StandardNetworking.Client.ExchangeNamed("localhost", port),
                    "lookup-literal" => StandardNetworking.Client.Lookup("127.0.0.1"),
                    "lookup-localhost" => StandardNetworking.Client.Lookup("localhost"),
                    "bulk" => StandardNetworking.Client.Transfer(port, false),
                    "short" => StandardNetworking.Client.Transfer(port, true),
                    "limit" => StandardNetworking.Client.SendPastLimit(port),
                    _ => throw new ArgumentException("unexpected transfer"),
                };
            return Result<string, string>.Ok(result);
        }
        catch (SocketException error)
        {
            return Result<string, string>.Err(error.SocketErrorCode.ToString());
        }
        catch (System.IO.IOException error) when (error.InnerException is SocketException cause)
        {
            return Result<string, string>.Err("stream " + cause.SocketErrorCode);
        }
        catch (System.IO.IOException error)
        {
            return Result<string, string>.Err(error.Message);
        }
        catch (Exception error)
        {
            return Result<string, string>.Err(error.GetType().Name);
        }
    }
}
