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
            return Result<string, string>.Ok(StandardNetworking.Client.Exchange(int.Parse(name)));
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
