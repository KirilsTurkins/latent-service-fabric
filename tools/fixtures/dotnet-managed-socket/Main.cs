using System;
using Lsf.Guest;
using OrdinaryMail;

namespace ServiceWorld.wit.Exports.examples.greeting;

public class ApiExportsImpl : IApiExports
{
    public static Result<string, string> Greet(string argument)
    {
        try {
            string[] parts = argument.Split(':');
            if (parts.Length != 2) throw new ArgumentException("Expected operation and port");
            int port = int.Parse(parts[1]);
            string result = parts[0] switch {
                "smtp" => Delivery.ConnectStream(port),
                "smtp-host" => Delivery.Connect(port),
                "host-message" => MessageDelivery.Send(port, hostAndPort: true),
                "apm" => ApmExchange.Connect(port),
                "context" => ContextExchange.Run(port),
                "flush-queued" or "flush-delayed" => FlushExchange.Submit(parts[0], port),
                "periodic-cancel" or "periodic-coalesce" => PeriodicExchange.Run(parts[0], port),
                "wait-timeout" or "wait-cancel" => WaitExchange.Run(parts[0], port),
                "event-timeout" or "event-cancel" or "event-nested" => EventWaitExchange.Run(parts[0], port),
                "semaphore-handoff" or "semaphore-timeout" or "semaphore-cancel" => SemaphoreExchange.Run(parts[0], port),
                "spin-worker" or "spin-nested" or "spin-conditions" or "acquire-worker" or "acquire-nested" or "threadlocal-nested" or "threadlocal-factory" => SpinExchange.Run(parts[0], port),
                "heap-empty" or "heap-held" => HeapExchange.Run(parts[0], port),
                "cancel-async-reentrant" or "cancel-async-errors" or "cancel-async-linked" => AsyncCancellationExchange.Run(parts[0], port),
                "constructor" or "rearm" => TimedExchange.Run(parts[0], port),
                _ => throw new ArgumentException("Unknown operation")
            };
            return Result<string, string>.Ok(result);
        } catch (Exception failure) {
            return Result<string, string>.Err(argument.StartsWith("cancel-async-", StringComparison.Ordinal)
                ? AsyncCancellationExchange.Describe(failure) : failure.GetType().Name);
        }
    }
}
