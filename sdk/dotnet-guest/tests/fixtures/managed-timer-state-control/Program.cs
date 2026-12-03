using Lsf.CompilerOwned;
using System.Text.Json;

internal static class TimerControl
{
    internal sealed class State { internal bool Scheduled; internal int Callbacks; }
    internal static readonly Queue<Action> Work = new();
    internal static Action? TimerAllocationCallback;
    private static Action? TimerReserveCallback, RequiredResultReserveCallback;
    private static readonly Dictionary<ulong, int> Owners = new();
    private static readonly int[] Limits = [8, 1, 1, 8, 8, 2, 8, 1];
    private static ulong sequence = uint.MaxValue;
    private static bool closing;
    private static (ulong, ulong) context;
    private static int admissions;
    private static bool unknownQueueReservation;
    private static bool unknownTimerReservation, malformedTimerReservation, malformedTimerGeneration;
    private static bool unknownRequiredResult;
    private static ulong unknownQueueToken;
    private static ulong unknownTimerToken;
    private static ulong unknownRequiredResultToken;
    private static readonly InvalidOperationException UnknownQueueError = new("control-timer-queue-reservation-unknown");
    private static readonly InvalidOperationException UnknownTimerError = new("control-timer-reservation-unknown");
    private static readonly InvalidOperationException UnknownRequiredResultError = new("control-required-result-unknown");
    private static ulong failingSettlement;
    private static bool failAfterSettlement;
    private static int timerSettlementAttempts;
    private static int Count(int kind) => Owners.Values.Count(value => value == kind);
    private static void Need(bool value)
    { if (!value) throw new InvalidOperationException("timer-control-assertion"); }
    private static void Refuses(Action action, string code)
    {
        try { action(); }
        catch (InvalidOperationException error) when (error.Message == code) { return; }
        throw new InvalidOperationException("timer-control-missing-refusal");
    }
    private static (ulong, ulong) Reserve(int kind, ulong generation, ulong id)
    {
        Need(0 <= kind && kind < Limits.Length);
        if ((generation, id) != (0UL, 0UL)) Need(generation == 19 && Owners.ContainsKey(id));
        if (closing) Need(generation == 19 && Owners.ContainsKey(id));
        if (Count(kind) >= Limits[kind])
        {
            if (kind == 5 && TimerReserveCallback is { } callback)
            { TimerReserveCallback = null; callback(); }
            if (kind is 0 or 3 or 5 or 6 or 7) return default;
            throw new InvalidOperationException("control-ledger-capacity");
        }
        admissions++; ulong key = checked(++sequence); Owners.Add(key, kind);
        if (kind == 5 && TimerReserveCallback is { } accepted)
        { TimerReserveCallback = null; accepted(); }
        if (kind == 5 && unknownTimerReservation) { unknownTimerToken = key; throw UnknownTimerError; }
        if (kind == 5 && malformedTimerReservation)
        { unknownTimerToken = key; return malformedTimerGeneration ? (0UL, key) : (19UL, 0UL); }
        if (kind == 6 && RequiredResultReserveCallback is { } result)
        { RequiredResultReserveCallback = null; result(); }
        if (kind == 6 && unknownRequiredResult)
        { unknownRequiredResultToken = key; throw UnknownRequiredResultError; }
        if (kind == 3 && unknownQueueReservation) { unknownQueueToken = key; throw UnknownQueueError; }
        return (19, key);
    }
    private static void Settle(ulong generation, ulong id)
    {
        Need(generation == 19 && id > uint.MaxValue);
        if (id == failingSettlement)
        {
            timerSettlementAttempts++;
            if (failAfterSettlement) Need(Owners.Remove(id));
            throw new InvalidOperationException("control-timer-settlement-failed");
        }
        Need(Owners.Remove(id));
    }
    internal static void Step() { Need(Work.Count != 0); Work.Dequeue()(); }
    private static void Begin() => ManagedWorkRuntime.Install(Reserve, Settle,
        () => closing = true, (generation, id) => context = (generation, id));
    private static void Finish()
    {
        ManagedWorkRuntime.JoinAcceptedWork(); ManagedWorkRuntime.FinishedPhysicalDrain();
        Need(Owners.Count == 0 && context == (0UL, 0UL) && Work.Count == 0);
    }
    private static object? Enqueue(object item)
    {
        var ticket = ManagedWorkRuntime.Enqueue(item);
        ManagedWorkRuntime.EnqueueFinalized(ticket, 2);
        return ticket;
    }
    private static State Arm()
    {
        var item = new State(); ManagedWorkRuntime.TimerChanging(item);
        item.Scheduled = true; ManagedWorkRuntime.TimerChanged(item); return item;
    }
    private static void Disarm(State item)
    { item.Scheduled = false; ManagedWorkRuntime.TimerDeleted(item); }
    private static void Fire(State item, Action callback)
    {
        var previous = ManagedWorkRuntime.TimerEnter(item);
        try { item.Callbacks++; callback(); item.Callbacks--; }
        finally { ManagedWorkRuntime.TimerLeave(item, previous); }
    }
    private static void SettlementControl(int mode)
    {
        var item = Arm(); ManagedWorkRuntime.TimerAccepted(item); Disarm(item);
        var outer = context;
        var previous = ManagedWorkRuntime.TimerEnter(item);
        var captured = ExecutionContext.Capture() ?? throw new InvalidOperationException("timer-control-context");
        failingSettlement = context.Item2;
        Need(failingSettlement != 0 && context != outer && Count(5) == 1);
        failAfterSettlement = mode == 2 || mode == 4;
        Refuses(() => ManagedWorkRuntime.TimerLeave(item, previous), "control-timer-settlement-failed");
        if (mode == 0)
        {
            Need(context == outer && Count(5) == 1 && timerSettlementAttempts == 1);
            return;
        }
        if (mode >= 3)
        {
            int before = admissions;
            ExecutionContext.Run(captured, _ =>
            {
                Need(context == (0UL, 0UL));
                Refuses(() => ManagedWorkRuntime.Schedule(new Task(() => { })), "managed-work-parent-retired");
            }, null);
            Refuses(() => Enqueue(item), "managed-timer-settlement-uncertain");
            Need(context == outer && admissions == before);
        }
        Refuses(() => ManagedWorkRuntime.TimerDeleted(item), "managed-timer-settlement-uncertain");
        Refuses(() => ManagedWorkRuntime.TimerChanging(item), "managed-timer-settlement-uncertain");
        Refuses(() => ManagedWorkRuntime.TimerChanged(item), "managed-timer-settlement-uncertain");
        Refuses(() => ManagedWorkRuntime.TimerAccepted(item), "managed-timer-settlement-uncertain");
        Refuses(() => { ManagedWorkRuntime.TimerEnter(item); }, "managed-timer-settlement-uncertain");
        Refuses(ManagedWorkRuntime.JoinAcceptedWork, "managed-timer-settlement-uncertain");
        Refuses(ManagedWorkRuntime.FinishedPhysicalDrain, "managed-work-finalization-timers");
        Need(context == outer && timerSettlementAttempts == 1 && Count(5) == (failAfterSettlement ? 0 : 1));
    }
    private static void QueueSettlementControl(bool unknown)
    {
        var item = Arm();
        ManagedWorkRuntime.TimerAccepted(item); var ticket = Enqueue(item);
        ManagedWorkRuntime.TimerAccepted(item); Enqueue(item);
        var original = ManagedWorkRuntime.QueuedTokenForControl(item)
            ?? throw new InvalidOperationException("timer-control-missing-queue-token");
        failingSettlement = original.Id; failAfterSettlement = unknown;
        Refuses(() => ManagedWorkRuntime.Dequeue(item), "control-timer-settlement-failed");
        Refuses(() => Enqueue(item), "managed-work-queue-uncertain");
        ManagedWorkRuntime.EnqueueFinalized(ticket, 0);
        Refuses(() => ManagedWorkRuntime.Dequeue(item), "managed-work-queue-uncertain");
        Refuses(ManagedWorkRuntime.JoinAcceptedWork, "managed-work-unproven-quiescence");
        Refuses(ManagedWorkRuntime.FinishedPhysicalDrain, "managed-work-finalization-queue");
        Need(timerSettlementAttempts == 1 && Count(3) == (unknown ? 1 : 2)
            && Count(5) == 1 && ManagedWorkRuntime.QueuedTokenForControl(item) == original);
    }
    private static void QueueFaultControl(int mode)
    {
        var item = Arm(); var physical = new List<object>();
        ManagedWorkRuntime.TimerAccepted(item); Enqueue(item); physical.Add(item);
        var first = ManagedWorkRuntime.QueuedTokenForControl(item)
            ?? throw new InvalidOperationException("timer-control-missing-queue-token");
        ManagedWorkRuntime.TimerAccepted(item); var secondTicket = ManagedWorkRuntime.Enqueue(item);
        var second = Owners.Single(entry => entry.Value == 3 && entry.Key != first.Id).Key;
        bool originalFailure = false;
        try
        {
            try
            {
                if (mode == 2) physical.Add(item);
                throw new InvalidOperationException("control-original-enqueue-failure");
            }
            catch { ManagedWorkRuntime.EnqueueFinalized(secondTicket, mode != 0 ? 1 : 0); throw; }
        }
        catch (InvalidOperationException error) when (error.Message == "control-original-enqueue-failure")
        { originalFailure = true; }
        Need(originalFailure && physical.Count == (mode == 2 ? 2 : 1) && Owners.ContainsKey(first.Id));
        if (mode == 0)
        {
            Need(Count(3) == 1 && !Owners.ContainsKey(second));
            Disarm(item); var dispatch = ManagedWorkRuntime.BeginDispatch(item);
            var previous = ManagedWorkRuntime.EnterDispatch(item, dispatch);
            try { Fire(item, () => Need(Count(5) == 1)); }
            finally { ManagedWorkRuntime.Exit(previous); ManagedWorkRuntime.DispatchReturned(dispatch); }
            Need(Count(5) == 0); Finish(); return;
        }
        Need(Count(3) == 2 && Owners.ContainsKey(second));
        Refuses(() => ManagedWorkRuntime.Dequeue(item), "managed-work-queue-uncertain");
        Refuses(() => Enqueue(item), "managed-work-queue-uncertain");
        Refuses(ManagedWorkRuntime.JoinAcceptedWork, "managed-work-unproven-quiescence");
        Refuses(ManagedWorkRuntime.FinishedPhysicalDrain, "managed-work-finalization-queue");
        Need(Count(3) == 2 && Owners.ContainsKey(first.Id) && Owners.ContainsKey(second));
    }
    private static void PendingDuplicateControl()
    {
        var filler = Arm(); ManagedWorkRuntime.TimerAccepted(filler); Enqueue(filler);
        var item = Arm(); ManagedWorkRuntime.TimerAccepted(item); Enqueue(item);
        var first = ManagedWorkRuntime.QueuedTokenForControl(item)
            ?? throw new InvalidOperationException("timer-control-missing-queue-token");
        Disarm(filler); ManagedWorkRuntime.Dequeue(filler); Fire(filler, () => { });
        ManagedWorkRuntime.TimerAccepted(item); var pending = ManagedWorkRuntime.Enqueue(item);
        var second = Owners.Single(entry => entry.Value == 3 && entry.Key != first.Id).Key;
        // The pending admission occupies the earlier free slot, but the
        // physical dequeue belongs to the older committed occurrence.
        ManagedWorkRuntime.Dequeue(item);
        Need(!Owners.ContainsKey(first.Id) && Owners.ContainsKey(second));
        ManagedWorkRuntime.EnqueueFinalized(pending, 0);
        Need(!Owners.ContainsKey(second) && ManagedWorkRuntime.TimerAcceptedForControl(item) == 1);
        Disarm(item); Fire(item, () => Need(Count(5) == 1)); Finish();
    }
    private static void PendingAdmissionControl()
    {
        var item = Arm(); ManagedWorkRuntime.TimerAccepted(item);
        var pending = ManagedWorkRuntime.Enqueue(item);
        Refuses(() => ManagedWorkRuntime.Dequeue(item), "managed-work-queue-admission-pending");
        ManagedWorkRuntime.EnqueueFinalized(pending, 2);
        Disarm(item); ManagedWorkRuntime.Dequeue(item); Fire(item, () => { }); Finish();
    }
    private static void TimerRollbackFailureControl(bool unknown)
    {
        var item = Arm(); ManagedWorkRuntime.TimerAccepted(item);
        var pending = ManagedWorkRuntime.Enqueue(item);
        var original = ManagedWorkRuntime.QueuedTokenForControl(item)
            ?? throw new InvalidOperationException("timer-control-missing-queue-token");
        failingSettlement = original.Id; failAfterSettlement = unknown;
        bool originalFailure = false;
        try
        {
            try { throw new InvalidOperationException("control-original-enqueue-failure"); }
            catch { ManagedWorkRuntime.EnqueueFinalized(pending, 0); throw; }
        }
        catch (InvalidOperationException error) when (error.Message == "control-original-enqueue-failure")
        { originalFailure = true; }
        Need(originalFailure && timerSettlementAttempts == 1 && ManagedWorkRuntime.TimerAcceptedForControl(item) == 1
            && Count(3) == (unknown ? 0 : 1) && ManagedWorkRuntime.QueuedTokenForControl(item) == original);
        Refuses(() => ManagedWorkRuntime.Dequeue(item), "managed-work-queue-uncertain");
        Refuses(ManagedWorkRuntime.JoinAcceptedWork, "managed-work-unproven-quiescence");
        Refuses(ManagedWorkRuntime.FinishedPhysicalDrain, "managed-work-finalization-queue");
    }
    private static void PendingPeerFailureControl()
    {
        var item = Arm(); ManagedWorkRuntime.TimerAccepted(item); Enqueue(item);
        var first = ManagedWorkRuntime.QueuedTokenForControl(item)
            ?? throw new InvalidOperationException("timer-control-missing-queue-token");
        ManagedWorkRuntime.TimerAccepted(item); var pending = ManagedWorkRuntime.Enqueue(item);
        failingSettlement = first.Id;
        Refuses(() => ManagedWorkRuntime.Dequeue(item), "control-timer-settlement-failed");
        Refuses(() => ManagedWorkRuntime.EnqueueFinalized(pending, 2), "managed-work-queue-uncertain");
        Refuses(() => ManagedWorkRuntime.Dequeue(item), "managed-work-queue-uncertain");
        Refuses(ManagedWorkRuntime.JoinAcceptedWork, "managed-work-unproven-quiescence");
        Refuses(ManagedWorkRuntime.FinishedPhysicalDrain, "managed-work-finalization-queue");
        Need(timerSettlementAttempts == 1 && Count(3) == 2);
    }
    private static void PreTicketTimerRefusalControl()
    {
        Limits[3] = 1;
        var item = Arm(); ManagedWorkRuntime.TimerAccepted(item); Enqueue(item);
        var original = ManagedWorkRuntime.QueuedTokenForControl(item)
            ?? throw new InvalidOperationException("timer-control-missing-queue-token");
        ManagedWorkRuntime.TimerAccepted(item);
        Refuses(() => Enqueue(item), "managed-work-admission-refused");
        Need(ManagedWorkRuntime.TimerAcceptedForControl(item) == 1
            && ManagedWorkRuntime.QueuedTokenForControl(item) == original && Count(3) == 1);
        Disarm(item); ManagedWorkRuntime.Dequeue(item); Fire(item, () => { }); Finish();
    }
    private static void PreTicketTimerUnknownControl()
    {
        var item = Arm(); ManagedWorkRuntime.TimerAccepted(item); unknownQueueReservation = true;
        bool observedOriginal = false;
        try { ManagedWorkRuntime.Enqueue(item); }
        catch (InvalidOperationException error) when (ReferenceEquals(error, UnknownQueueError)) { observedOriginal = true; }
        Need(observedOriginal && unknownQueueToken != 0 && Owners.ContainsKey(unknownQueueToken)
            && ManagedWorkRuntime.TimerAcceptedForControl(item) == 1 && Count(5) == 1);
        Refuses(() => ManagedWorkRuntime.Dequeue(item), "managed-work-queue-uncertain");
        Refuses(ManagedWorkRuntime.JoinAcceptedWork, "managed-work-unproven-quiescence");
        Refuses(ManagedWorkRuntime.FinishedPhysicalDrain, "managed-work-finalization-queue");
        Need(Owners.ContainsKey(unknownQueueToken) && ManagedWorkRuntime.TimerAcceptedForControl(item) == 1);
    }
    private static void TimerReservationFailureControl(string mode)
    {
        var item = new State();
        if (mode == "unknown") unknownTimerReservation = true;
        else { malformedTimerReservation = true; malformedTimerGeneration = mode == "generation"; }
        Exception? received = null;
        try { ManagedWorkRuntime.TimerChanging(item); } catch (Exception error) { received = error; }
        Need(mode == "unknown" ? ReferenceEquals(received, UnknownTimerError)
            : received is InvalidOperationException && received.Message == "managed-work-reservation-token");
        Need(unknownTimerToken != 0 && Owners.ContainsKey(unknownTimerToken) && Count(5) == 1
            && ManagedWorkRuntime.TimerMutationForControl(item) == -2);
        var retained = ManagedWorkRuntime.TimerTokenForControl(item);
        Need(retained == (mode == "unknown" ? (0UL, 0UL)
            : mode == "generation" ? (0UL, unknownTimerToken) : (19UL, 0UL)));
        Refuses(() => ManagedWorkRuntime.TimerChanging(item), "managed-timer-settlement-uncertain");
        Refuses(() => ManagedWorkRuntime.TimerChanged(item), "managed-timer-settlement-uncertain");
        Refuses(() => ManagedWorkRuntime.TimerDeleted(item), "managed-timer-settlement-uncertain");
        Refuses(() => ManagedWorkRuntime.TimerAccepted(item), "managed-timer-settlement-uncertain");
        Refuses(() => ManagedWorkRuntime.TimerEnter(item), "managed-timer-settlement-uncertain");
        Refuses(() => ManagedWorkRuntime.CallbackCompleted(item), "managed-timer-settlement-uncertain");
        Refuses(() => Enqueue(item), "managed-timer-settlement-uncertain");
        Refuses(ManagedWorkRuntime.JoinAcceptedWork, "managed-timer-settlement-uncertain");
        Refuses(ManagedWorkRuntime.FinishedPhysicalDrain, "managed-work-finalization-timers");
        Need(Count(5) == 1 && Owners.ContainsKey(unknownTimerToken)
            && ManagedWorkRuntime.TimerTokenForControl(item) == retained);
    }
    private static void TimerReservationReentryControl()
    {
        var first = new State(); var second = new State();
        TimerReserveCallback = () =>
        {
            Need(ManagedWorkRuntime.TimerMutationForControl(first) == -2);
            Refuses(() => ManagedWorkRuntime.TimerChanging(first), "managed-timer-settlement-uncertain");
            Refuses(() => ManagedWorkRuntime.TimerAccepted(first), "managed-timer-settlement-uncertain");
            Refuses(() => ManagedWorkRuntime.TimerEnter(first), "managed-timer-settlement-uncertain");
            Refuses(() => Enqueue(first), "managed-timer-settlement-uncertain");
            Refuses(ManagedWorkRuntime.JoinAcceptedWork, "managed-work-admission-in-progress");
            Refuses(ManagedWorkRuntime.FinishedPhysicalDrain, "managed-work-admission-in-progress");
            ManagedWorkRuntime.TimerChanging(second); second.Scheduled = true; ManagedWorkRuntime.TimerChanged(second);
        };
        ManagedWorkRuntime.TimerChanging(first); first.Scheduled = true; ManagedWorkRuntime.TimerChanged(first);
        Need(Count(5) == 2 && ManagedWorkRuntime.TimerMutationForControl(first) == 0
            && ManagedWorkRuntime.TimerMutationForControl(second) == 0
            && ManagedWorkRuntime.TimerTokenForControl(first) != ManagedWorkRuntime.TimerTokenForControl(second));
        Disarm(first); Disarm(second); Finish();
    }
    private static void TimerAllocationReentryControl(bool same)
    {
        var first = new State(); var second = same ? first : new State();
        TimerAllocationCallback = () =>
        {
            Refuses(ManagedWorkRuntime.JoinAcceptedWork, "managed-work-admission-in-progress");
            Refuses(ManagedWorkRuntime.FinishedPhysicalDrain, "managed-work-admission-in-progress");
            ManagedWorkRuntime.TimerChanging(second); second.Scheduled = true; ManagedWorkRuntime.TimerChanged(second);
        };
        ManagedWorkRuntime.TimerChanging(first); first.Scheduled = true; ManagedWorkRuntime.TimerChanged(first);
        Need(Count(5) == (same ? 1 : 2) && ManagedWorkRuntime.TimerMutationForControl(first) == 0
            && ManagedWorkRuntime.TimerMutationForControl(second) == 0);
        Disarm(first); if (!same) Disarm(second); Finish();
    }
    private static void TimerSecondAllocationReentryControl()
    {
        var first = new State(); var second = new State();
        TimerAllocationCallback = () => TimerAllocationCallback = () =>
        {
            Refuses(ManagedWorkRuntime.JoinAcceptedWork, "managed-work-admission-in-progress");
            Refuses(ManagedWorkRuntime.FinishedPhysicalDrain, "managed-work-admission-in-progress");
            ManagedWorkRuntime.TimerChanging(second); second.Scheduled = true; ManagedWorkRuntime.TimerChanged(second);
        };
        ManagedWorkRuntime.TimerChanging(first); first.Scheduled = true; ManagedWorkRuntime.TimerChanged(first);
        Need(Count(5) == 2 && ManagedWorkRuntime.TimerMutationForControl(first) == 0
            && ManagedWorkRuntime.TimerMutationForControl(second) == 0);
        Disarm(first); Disarm(second); Finish();
    }
    private static void TimerRefusalReentryControl()
    {
        Limits[5] = 1; var first = Arm(); var refused = new State();
        TimerReserveCallback = () =>
        {
            Need(ManagedWorkRuntime.TimerMutationForControl(refused) == -2);
            Refuses(() => ManagedWorkRuntime.TimerChanging(refused), "managed-timer-settlement-uncertain");
            Refuses(() => ManagedWorkRuntime.TimerChanged(refused), "managed-timer-settlement-uncertain");
            Refuses(ManagedWorkRuntime.JoinAcceptedWork, "managed-work-admission-in-progress");
            Refuses(ManagedWorkRuntime.FinishedPhysicalDrain, "managed-work-admission-in-progress");
            Disarm(first);
        };
        Refuses(() => ManagedWorkRuntime.TimerChanging(refused), "managed-work-admission-refused");
        Need(Count(5) == 0 && ManagedWorkRuntime.TimerMutationForControl(refused) == -3);
        ManagedWorkRuntime.TimerChanging(refused); refused.Scheduled = true; ManagedWorkRuntime.TimerChanged(refused);
        Disarm(refused); Finish();
    }
    private static void TimerAllocationRetiredParentControl()
    {
        var parent = Arm(); ManagedWorkRuntime.TimerAccepted(parent); Disarm(parent);
        var previous = ManagedWorkRuntime.TimerEnter(parent);
        var child = new State();
        TimerAllocationCallback = () => ManagedWorkRuntime.TimerLeave(parent, previous);
        Refuses(() => ManagedWorkRuntime.TimerChanging(child), "managed-timer-parent-changed");
        Need(Count(5) == 0 && !child.Scheduled && ManagedWorkRuntime.TimerMutationForControl(child) == -3);
        Finish();
    }
    private static void RequiredTimerResultFailureControl(int mode)
    {
        var timer = Arm(); ManagedWorkRuntime.TimerAccepted(timer); Disarm(timer);
        var pending = new TaskCompletionSource<int>();
        if (mode == 0) unknownRequiredResult = true;
        else RequiredResultReserveCallback = () =>
        {
            ManagedWorkRuntime.Observed(pending.Task, true);
            failingSettlement = Owners.Single(entry => entry.Value == 6).Key;
            failAfterSettlement = mode == 2;
        };
        Exception? received = null;
        try
        {
            Fire(timer, () =>
            {
                ManagedWorkRuntime.CreatedAsync(pending.Task);
                pending.SetException(new ArgumentException("control-required-timer-fault"));
            });
        }
        catch (Exception error) { received = error; }
        Need(mode == 0 ? ReferenceEquals(received, UnknownRequiredResultError)
            : received is InvalidOperationException && received.Message == "control-timer-settlement-failed");
        ManagedWorkRuntime.Observed(pending.Task, true);
        Refuses(() => ManagedWorkRuntime.TimerDeleted(timer), "managed-work-required-result-uncertain");
        Refuses(ManagedWorkRuntime.JoinAcceptedWork, "managed-work-required-result-uncertain");
        Refuses(ManagedWorkRuntime.FinishedPhysicalDrain, "managed-work-finalization-owners");
        Need(Count(5) == 1 && ManagedWorkRuntime.TimerMutationForControl(timer) == 0
            && Count(6) == (mode == 2 ? 0 : 1)
            && (mode != 0 || Owners.ContainsKey(unknownRequiredResultToken))
            && timerSettlementAttempts == (mode == 0 ? 0 : 1));
    }
    private static void RequiredTimerResultObservedControl()
    {
        var timer = Arm(); ManagedWorkRuntime.TimerAccepted(timer); Disarm(timer);
        var pending = new TaskCompletionSource<int>();
        RequiredResultReserveCallback = () =>
        {
            ManagedWorkRuntime.Observed(pending.Task, true);
            ManagedWorkRuntime.TimerDeleted(timer);
            Need(Count(5) == 1 && Count(6) == 1);
            Refuses(ManagedWorkRuntime.JoinAcceptedWork, "managed-work-admission-in-progress");
        };
        Fire(timer, () =>
        {
            ManagedWorkRuntime.CreatedAsync(pending.Task);
            pending.SetException(new ArgumentException("control-observed-required-timer-fault"));
        });
        Need(Count(5) == 0 && Count(6) == 0); Finish();
    }
    private static void Run(string name)
    {
        if (name == "native-storage-refusal-rolls-back-root")
        {
            Limits[7] = 0; Refuses(Begin, "managed-work-admission-refused");
            Need(Owners.Count == 0 && admissions == 1); return;
        }
        Begin();
        switch (name)
        {
            case "timer-admission-before-mutation-and-fresh": {
                Limits[5] = 1; var first = Arm(); var refused = new State(); int before = admissions;
                Refuses(() => ManagedWorkRuntime.TimerChanging(refused), "managed-work-admission-refused");
                Need(!refused.Scheduled && Count(5) == 1 && admissions == before
                    && ManagedWorkRuntime.TimerMutationForControl(refused) == -3);
                Disarm(first); Need(Count(5) == 0);
                ManagedWorkRuntime.TimerChanging(refused); refused.Scheduled = true; ManagedWorkRuntime.TimerChanged(refused);
                Need(Count(5) == 1); Disarm(refused); Finish(); break;
            }
            case "change-reuses-original-owner": {
                Limits[5] = 1; var item = Arm(); int before = admissions;
                ManagedWorkRuntime.TimerChanging(item); ManagedWorkRuntime.TimerChanging(item);
                ManagedWorkRuntime.TimerChanged(item); Need(Count(5) == 1);
                ManagedWorkRuntime.TimerChanged(item); Need(admissions == before);
                Disarm(item); Finish(); break;
            }
            case "failed-change-rolls-back-unused-owner": {
                var item = new State(); ManagedWorkRuntime.TimerChanging(item);
                Need(Count(5) == 1); ManagedWorkRuntime.TimerChanged(item);
                Need(Count(5) == 0); Finish(); break;
            }
            case "one-shot-delete-is-not-callback-return": {
                var item = Arm(); ManagedWorkRuntime.TimerAccepted(item); Disarm(item);
                Need(Count(5) == 1); Fire(item, () => Need(Count(5) == 1 && context.Item2 != 0));
                Need(Count(5) == 0); Finish(); break;
            }
            case "timer-pending-peer-failure-blocks-commit": PendingPeerFailureControl(); break;
            case "timer-pre-ticket-refusal-rolls-back-current": PreTicketTimerRefusalControl(); break;
            case "timer-pre-ticket-unknown-retains-current": PreTicketTimerUnknownControl(); break;
            case "timer-required-result-unknown-retains-parent": RequiredTimerResultFailureControl(0); break;
            case "timer-required-result-observed-before-parent-retirement": RequiredTimerResultObservedControl(); break;
            case "timer-required-result-settlement-refusal-retains-parent": RequiredTimerResultFailureControl(1); break;
            case "timer-required-result-settlement-unknown-retains-parent": RequiredTimerResultFailureControl(2); break;
            case "timer-reservation-unknown-retains-custody": TimerReservationFailureControl("unknown"); break;
            case "timer-reservation-malformed-generation-retains-custody": TimerReservationFailureControl("generation"); break;
            case "timer-reservation-malformed-id-retains-custody": TimerReservationFailureControl("id"); break;
            case "timer-reservation-reentry-preserves-distinct-owners": TimerReservationReentryControl(); break;
            case "timer-reservation-refusal-reentry-preserves-custody": TimerRefusalReentryControl(); break;
            case "timer-allocation-reentry-reuses-same-owner": TimerAllocationReentryControl(true); break;
            case "timer-allocation-reentry-preserves-other-owner": TimerAllocationReentryControl(false); break;
            case "timer-second-allocation-reentry-preserves-other-owner": TimerSecondAllocationReentryControl(); break;
            case "timer-allocation-fences-retired-parent": TimerAllocationRetiredParentControl(); break;
            case "timer-pending-duplicate-preserves-committed-owner": PendingDuplicateControl(); break;
            case "timer-pending-admission-blocks-dequeue": PendingAdmissionControl(); break;
            case "timer-rollback-refusal-retains-accepted-owner": TimerRollbackFailureControl(false); break;
            case "timer-rollback-unknown-retains-accepted-owner": TimerRollbackFailureControl(true); break;
            case "timer-queue-fault-before-insertion-rolls-back-current": QueueFaultControl(0); break;
            case "timer-queue-fault-during-insertion-retains-owners": QueueFaultControl(1); break;
            case "timer-queue-fault-after-insertion-retains-owners": QueueFaultControl(2); break;
            case "timer-queue-refusal-fences-readmission": QueueSettlementControl(false); break;
            case "timer-queue-unknown-fences-readmission": QueueSettlementControl(true); break;
            case "multiple-queued-callbacks-retain-one-timer": {
                var item = Arm();
                for (int i = 0; i < 2; i++) { ManagedWorkRuntime.TimerAccepted(item); Enqueue(item); }
                Disarm(item); Need(Count(5) == 1 && Count(3) == 2 && Count(0) == 1);
                for (int i = 0; i < 2; i++) {
                    var dispatch = ManagedWorkRuntime.BeginDispatch(item); var previous = ManagedWorkRuntime.EnterDispatch(item, dispatch);
                    try { Fire(item, () => Need(Count(5) == 1)); }
                    finally { ManagedWorkRuntime.Exit(previous); ManagedWorkRuntime.DispatchReturned(dispatch); }
                    Need(Count(5) == (i == 0 ? 1 : 0));
                }
                Finish(); break;
            }
            case "running-dispatches-consume-original-queue-slots": {
                var item = Arm();
                var frames = new List<(object? Ticket, object? DispatchPrevious, object? TimerPrevious)>();
                for (int i = 0; i < 64; i++)
                {
                    ManagedWorkRuntime.TimerAccepted(item); Enqueue(item);
                    var ticket = ManagedWorkRuntime.BeginDispatch(item);
                    var previous = ManagedWorkRuntime.EnterDispatch(item, ticket);
                    var timerPrevious = ManagedWorkRuntime.TimerEnter(item);
                    frames.Add((ticket, previous, timerPrevious));
                }
                Need(Count(3) == 0 && Count(5) == 1);
                // This probe has not been accepted by the timer producer.
                Refuses(() => Enqueue(item), "managed-work-queue-record-limit");
                for (int i = frames.Count - 1; i >= 0; i--)
                {
                    var frame = frames[i];
                    ManagedWorkRuntime.TimerLeave(item, frame.TimerPrevious);
                    ManagedWorkRuntime.Exit(frame.DispatchPrevious);
                    ManagedWorkRuntime.DispatchReturned(frame.Ticket);
                }
                Disarm(item); Finish(); break;
            }
            case "disposed-queued-callback-retires-after-cancelled-fire": {
                var item = Arm(); ManagedWorkRuntime.TimerAccepted(item); Disarm(item);
                Need(Count(5) == 1); var previous = ManagedWorkRuntime.TimerEnter(item);
                ManagedWorkRuntime.TimerLeave(item, previous); Need(Count(5) == 0); Finish(); break;
            }
            case "callback-required-task-survives-return": {
                var item = Arm(); var actual = new TaskCompletionSource<int>();
                ManagedWorkRuntime.TimerAccepted(item); Disarm(item);
                Fire(item, () => ManagedWorkRuntime.CreatedAsync(actual.Task));
                Need(Count(5) == 1 && !actual.Task.IsCompleted);
                Work.Enqueue(() => actual.SetResult(7)); Finish(); break;
            }
            case "live-timer-descendant-during-closing": {
                var item = Arm();
                Work.Enqueue(() => {
                    Need(closing); ManagedWorkRuntime.TimerAccepted(item); Disarm(item);
                    Fire(item, () => {
                        var actual = new TaskCompletionSource<int>(); ManagedWorkRuntime.CreatedAsync(actual.Task);
                        var child = new TaskCompletionSource<int>(); ManagedWorkRuntime.Schedule(child.Task);
                        Need(Count(0) == 2 && Count(5) == 1);
                        Work.Enqueue(() => { child.SetResult(4); ManagedWorkRuntime.Completed(child.Task); actual.SetResult(9); });
                    });
                    Need(Count(5) == 1);
                }); Finish(); break;
            }
            case "callback-throw-never-refunds-original-running-owner": {
                var item = Arm(); ManagedWorkRuntime.TimerAccepted(item); Disarm(item);
                var original = new ArgumentException("synthetic-public-timer-control");
                try { Fire(item, () => throw original); }
                catch (ArgumentException error) { Need(ReferenceEquals(error, original)); }
                Need(item.Callbacks == 1 && Count(5) == 1);
                Refuses(ManagedWorkRuntime.JoinAcceptedWork, "managed-work-unproven-quiescence");
                Refuses(ManagedWorkRuntime.FinishedPhysicalDrain, "managed-work-finalization-timers"); break;
            }
            case "timer-settlement-refusal-restores-context": SettlementControl(0); break;
            case "timer-settlement-refusal-prevents-retry": SettlementControl(1); break;
            case "timer-settlement-unknown-outcome-prevents-retry": SettlementControl(2); break;
            case "timer-settlement-refusal-revokes-captured-context": SettlementControl(3); break;
            case "timer-settlement-unknown-outcome-revokes-captured-context": SettlementControl(4); break;
            case "timer-structural-bound-before-ledger": {
                Limits[5] = 32; var items = Enumerable.Range(0, 32).Select(_ => Arm()).ToArray();
                int before = admissions; Refuses(() => Arm(), "managed-timer-record-limit");
                Need(admissions == before && Count(5) == 32);
                foreach (var item in items) Disarm(item); Finish(); break;
            }
            default: throw new InvalidOperationException("unknown-timer-control");
        }
    }
    private static void Main(string[] args)
    {
        Need(args.Length == 1); Run(args[0]);
        Console.WriteLine(JsonSerializer.Serialize(new { control = args[0], passed = true,
            registryCore = "production-source", nativeLedger = "explicit-test-port",
            timerProducerState = "explicit-test-port", actualClrTasks = true, guestQualified = false }));
    }
}
