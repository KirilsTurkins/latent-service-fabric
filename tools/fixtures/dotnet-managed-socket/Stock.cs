using System;
using OrdinaryMail;

int port = int.Parse(args[0]);
if (args[2] is "flush-queued" or "flush-delayed") {
    FlushExchange.Queue(args[2], port).GetAwaiter().GetResult();
    Console.WriteLine(FlushExchange.Result);
    return;
}
string value = args[2] switch {
    "smtp" => Delivery.ConnectStream(port, args[1]),
    "smtp-host" => Delivery.Connect(port, args[1]),
    "host-message" => MessageDelivery.Send(port, args[1], hostAndPort: true),
    "apm" => ApmExchange.Connect(port),
    "context" => ContextExchange.Run(port),
    "periodic-cancel" or "periodic-coalesce" => PeriodicExchange.Run(args[2], port),
    "wait-timeout" or "wait-cancel" => WaitExchange.Run(args[2], port),
    "event-timeout" or "event-cancel" or "event-nested" => EventWaitExchange.Run(args[2], port),
    "semaphore-handoff" or "semaphore-timeout" or "semaphore-cancel" => SemaphoreExchange.Run(args[2], port),
    "spin-worker" or "spin-nested" or "spin-conditions" or "acquire-worker" or "acquire-nested" or "threadlocal-nested" or "threadlocal-factory" => SpinExchange.Run(args[2], port),
    "heap-empty" or "heap-held" => HeapExchange.Run(args[2], port),
    "cancel-async-reentrant" or "cancel-async-errors" or "cancel-async-linked" => AsyncCancellationExchange.Run(args[2], port),
    _ => TimedExchange.Run(args[2], port)
};
Console.WriteLine(value);
