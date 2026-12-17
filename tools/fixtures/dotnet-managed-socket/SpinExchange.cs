using System;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Threading;
using System.Threading.Tasks;

namespace OrdinaryMail;

public static class SpinExchange
{
    private static readonly AsyncLocal<string?> Context = new();

    private static void WaitForWorker(bool nested)
    {
        using var firstProbe = new ManualResetEventSlim();
        int published = 0;
        var retained = new byte[32768];
        retained[retained.Length - 1] = 73;
        Context.Value = "producer";

        Task worker = Task.Run(() => {
            if (!firstProbe.Wait(2500) || Context.Value != "producer")
                throw new InvalidOperationException("The worker lost the caller's signal or context");
            if (nested) {
                int innerValue = 0;
                Task inner = Task.Run(() => Volatile.Write(ref innerValue, 19));
                if (!SpinWait.SpinUntil(() => Volatile.Read(ref innerValue) == 19, 2500))
                    throw new TimeoutException("The nested worker could not run");
                inner.GetAwaiter().GetResult();
            }
            GC.Collect();
            Context.Value = "worker";
            Volatile.Write(ref published, retained[retained.Length - 1]);
        });

        Context.Value = "caller";
        int calls = 0;
        bool success = SpinWait.SpinUntil(() => {
            if (++calls == 1) {
                firstProbe.Set();
                return false;
            }
            return Volatile.Read(ref published) == 73;
        }, TimeSpan.FromSeconds(3));
        if (!success || calls < 2 || Context.Value != "caller" || retained[retained.Length - 1] != 73)
            throw new InvalidOperationException("The incomplete spin did not preserve its worker, context and live array");
        worker.GetAwaiter().GetResult();
    }

    private static void JoinQueued(Task work)
    {
        if (!SpinWait.SpinUntil(() => work.IsCompleted, 3000))
            throw new TimeoutException("The queued worker did not finish");
        work.GetAwaiter().GetResult();
    }

    private static void ThreadLocalWorkers()
    {
        using var labels = new ThreadLocal<string>(() => "initial", true);
        using var numbers = new ThreadLocal<int>(() => 7, true);
        var ambient = new AsyncLocal<string?>();
        labels.Value = "root";
        numbers.Value = 11;
        ambient.Value = "captured";
        var rootContext = ExecutionContext.Capture()!;
        Task outer = Task.Run(() => {
            if (labels.IsValueCreated || numbers.IsValueCreated ||
                labels.Value != "initial" || numbers.Value != 7 || ambient.Value != "captured")
                throw new InvalidOperationException("The caller's thread-local values flowed to the worker");
            labels.Value = "outer";
            numbers.Value = 17;
            ambient.Value = "outer-context";
            ExecutionContext.Run(rootContext, _ => {
                if (ambient.Value != "captured" || labels.Value != "outer" || numbers.Value != 17)
                    throw new InvalidOperationException("ExecutionContext changed the worker's thread-local values");
            }, null);
            JoinQueued(Task.Run(() => {
                if (labels.IsValueCreated || numbers.IsValueCreated || ambient.Value != "outer-context")
                    throw new InvalidOperationException("Nested work inherited thread-local storage");
                labels.Value = "inner";
                numbers.Value = 23;
                GC.Collect();
            }));
            if (labels.Value != "outer" || numbers.Value != 17 || ambient.Value != "outer-context")
                throw new InvalidOperationException("Nested work changed the suspended worker");
        });
        JoinQueued(outer);
        var observed = new System.Collections.Generic.HashSet<string>(labels.Values);
        if (!observed.SetEquals(new[] { "root", "outer", "inner" }) || numbers.Values.Count != 3 ||
            labels.Value != "root" || numbers.Value != 11 || ambient.Value != "captured")
            throw new InvalidOperationException("Tracked values or the caller's slots were lost");
    }

    private static void ThreadLocalFailure()
    {
        var original = new FormatException("factory");
        int attempts = 0;
        using var state = new ThreadLocal<int>(() =>
            Interlocked.Increment(ref attempts) == 1 ? throw original : 42);
        state.Value = 19;
        JoinQueued(Task.Run(() => {
            if (state.IsValueCreated) throw new InvalidOperationException("Worker already has a value");
            try {
                _ = state.Value;
                throw new InvalidOperationException("The factory failure was lost");
            } catch (FormatException error) when (ReferenceEquals(error, original)) { }
            if (state.IsValueCreated || state.Value != 42 || !state.IsValueCreated)
                throw new InvalidOperationException("A failed factory published a slot or failed to retry");
        }));
        if (state.Value != 19 || attempts != 2)
            throw new InvalidOperationException("Worker initialization changed the caller");
        state.Dispose();
        try {
            _ = state.Value;
            throw new InvalidOperationException("A disposed ThreadLocal still returned a value");
        } catch (ObjectDisposedException) { }
    }

    private static void Conditions()
    {
        int calls = 0, finallyCount = 0;
        if (SpinWait.SpinUntil(() => { calls++; return false; }, 0) || calls != 1 ||
            !SpinWait.SpinUntil(() => true, TimeSpan.Zero))
            throw new InvalidOperationException("The immediate condition changed");
        try {
            SpinWait.SpinUntil(() => { calls++; return true; }, -2);
            throw new InvalidOperationException("Invalid timeout was accepted");
        } catch (ArgumentOutOfRangeException error) when (error.ParamName == "millisecondsTimeout") { }
        var original = new FormatException("predicate");
        try {
            SpinWait.SpinUntil(() => { try { throw original; } finally { finallyCount++; } });
            throw new InvalidOperationException("Predicate failure was swallowed");
        } catch (FormatException error) when (ReferenceEquals(error, original)) { }
        if (calls != 1 || finallyCount != 1 || SpinWait.SpinUntil(() => false, 225))
            throw new InvalidOperationException("The deadline or original exception changed");
    }

    public static string Run(string operation, int port)
    {
        using var client = new TcpClient();
        client.Connect(IPAddress.Loopback, port);
        using var stream = client.GetStream();
        stream.WriteByte((byte)'O');
        if (stream.ReadByte() != 'G') throw new IOException("Missing peer greeting");

        string result;
        if (operation is "acquire-worker" or "acquire-nested") {
            if (!Example.WorkSignals.WorkSignals.Run(operation == "acquire-nested"))
                throw new InvalidOperationException("Dependency CPU loop lost its context, checksum or permit");
            result = operation == "acquire-nested" ? "nested producer completed during CPU polling" : "producer completed during CPU polling";
        } else if (operation == "threadlocal-nested") {
            ThreadLocalWorkers();
            result = "independent root and nested thread-local values";
        } else if (operation == "threadlocal-factory") {
            ThreadLocalFailure();
            result = "thread-local factory retried and disposal preserved";
        } else if (operation == "spin-conditions") {
            Conditions();
            result = "zero timeout, deadline and original predicate exception";
        } else {
            bool nested = operation == "spin-nested";
            WaitForWorker(nested);
            result = nested ? "nested queued workers published" : "queued worker published";
        }
        stream.WriteByte((byte)'T');
        if (stream.ReadByte() != 'P') throw new IOException("Missing peer release");
        stream.WriteByte((byte)'F');
        if (stream.ReadByte() != 'A') throw new IOException("Missing acknowledgement");
        return result;
    }
}
