using System;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Text;
using System.Threading;
using System.Threading.Tasks;

namespace OrdinaryMail;

public static class AsyncCancellationExchange
{
    private sealed class ObservationFailure : Exception
    {
        public ObservationFailure(string stage) : base(stage) { }
    }

    public static string Describe(Exception failure)
    {
        if (failure is AggregateException aggregate) {
            var causes = new StringBuilder("callbacks");
            foreach (var inner in aggregate.Flatten().InnerExceptions) {
                causes.Append('/').Append(inner is ObservationFailure ? inner.Message : inner.GetType().Name);
            }
            return causes.ToString();
        }
        return failure is ObservationFailure ? failure.Message : failure.GetType().Name;
    }

    private static void Require(bool condition, string message)
    {
        if (!condition) throw new ObservationFailure(message);
    }

    private static string RunCallbacks(string mode, NetworkStream stream)
    {
        bool faults = mode == "cancel-async-errors";
        bool linked = mode == "cancel-async-linked";
        using var driver = new CancellationTokenSource();
        using var other = new CancellationTokenSource();
        using var forwarded = linked ? CancellationTokenSource.CreateLinkedTokenSource(driver.Token, other.Token) : null;
        var token = forwarded?.Token ?? driver.Token;
        using var release = new ManualResetEventSlim(false);
        var context = new AsyncLocal<string?>();
        var order = new StringBuilder();
        string callbackStage = "before dispatch";
        var lastError = new InvalidOperationException("last callback");
        var middleError = new ApplicationException("middle callback");
        var marker = new object();

        context.Value = "first";
        using var first = token.Register(() => {
            callbackStage = "safe registration";
            Require(context.Value == "first", "First registration lost its context");
            order.Append('F');
        });
        context.Value = "unflowed registration";
        using var middle = token.UnsafeRegister((state, original) => {
            callbackStage = "unsafe registration";
            Require(ReferenceEquals(state, marker) && original == token && context.Value == null,
                    "Uncaptured registration received the wrong state, token or context");
            order.Append('U');
            if (faults) throw middleError;
        }, marker);
        context.Value = "last";
        using var last = token.Register(() => {
            try {
            callbackStage = "ManualResetEventSlim.Wait(TimeSpan)";
            Require(release.Wait(TimeSpan.FromSeconds(3)), "Callbacks ran before CancelAsync returned");
            Require(context.Value == "last" && token.IsCancellationRequested, "Last registration lost its context");
            order.Append('L');
            context.Value = "nested";
            callbackStage = "reentrant CancellationTokenSource.Cancel";
            driver.Cancel();
            callbackStage = "register on a cancelled token";
            using var nested = token.Register(() => {
                Require(context.Value == "nested", "Late registration lost its caller context");
                order.Append('N');
            });
            Require(order.ToString() == "LN", "Late registration did not finish synchronously");
            callbackStage = "NetworkStream.WriteByte in cancellation callback";
            stream.WriteByte((byte)'Q');
            callbackStage = "NetworkStream.ReadByte in cancellation callback";
            if (stream.ReadByte() != 'P') throw new IOException("Missing callback acknowledgement");
            if (faults) throw lastError;
            } catch (PlatformNotSupportedException) {
                throw new ObservationFailure(callbackStage + " is unavailable");
            }
        });
        var removed = token.Register(() => order.Append('X'));
        Require(removed.Unregister(), "Registration could not be withdrawn");
        removed.Dispose();

        context.Value = "caller";
        try {
            Task completion;
            using (ExecutionContext.SuppressFlow())
                completion = driver.CancelAsync();
            Require(driver.IsCancellationRequested && !completion.IsCompleted, "Cancellation did not return a pending callback task");
            release.Set();
            try {
                completion.GetAwaiter().GetResult();
                Require(!faults, "Callback exceptions were lost");
            } catch (AggregateException failure) when (faults) {
                var errors = failure.Flatten().InnerExceptions;
                Require(completion.IsFaulted && errors.Count == 2 &&
                        ReferenceEquals(errors[0], lastError) && ReferenceEquals(errors[1], middleError),
                        "Callback exception identity or order changed");
            }
            Require(order.ToString() == "LNUF" && context.Value == "caller" && token.IsCancellationRequested,
                    "Callback order, completion or caller context changed");
            Require(!other.IsCancellationRequested, "Linked cancellation flowed into its other parent");
            other.Cancel();
            driver.Cancel();
            Require(order.ToString() == "LNUF", "A later cancellation replayed a callback");
            return (linked ? "linked" : faults ? "two original errors" : "reentrant") + ", callbacks=LNUF, caller=caller";
        } finally {
            release.Set();
            context.Value = null;
        }
    }

    public static string Run(string mode, int port)
    {
        using var tcp = new TcpClient();
        tcp.Connect(IPAddress.Loopback, port);
        using var stream = tcp.GetStream();
        stream.WriteByte((byte)'O');
        if (stream.ReadByte() != 'G') throw new IOException("Missing peer greeting");
        string result = RunCallbacks(mode, stream);
        stream.WriteByte((byte)'F');
        if (stream.ReadByte() != 'A') throw new IOException("Missing completion acknowledgement");
        return result;
    }
}
