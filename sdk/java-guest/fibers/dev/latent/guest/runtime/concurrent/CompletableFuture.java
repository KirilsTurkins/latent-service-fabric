package dev.latent.guest.runtime.concurrent;

import dev.latent.generated.Bindings;
import dev.latent.guest.runtime.Activation;
import java.util.ArrayList;
import java.util.Objects;
import java.util.concurrent.CancellationException;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.Executor;
import java.util.concurrent.ScheduledExecutorService;
import java.util.concurrent.ScheduledFuture;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.TimeoutException;
import java.util.function.BiConsumer;
import java.util.function.BiFunction;
import java.util.function.Consumer;
import java.util.function.Function;
import java.util.function.Supplier;

/** Pending standard stages on activation-owned fibers, with physical callback retirement. */
public class CompletableFuture<T> implements java.util.concurrent.Future<T>, CompletionStage<T> {
    // Application code may independently synchronize on the public future.
    private final Object stateLock = new Object();
    private T value;
    private Throwable failure;
    private boolean completed;
    private final boolean restricted;
    private final ArrayList<Action> dependents = new ArrayList<>();
    private final ArrayList<Action> accepted = new ArrayList<>();
    private Activation.Lease resultOwner;
    private boolean resultSettlementAttempted;

    public CompletableFuture() { this(false); }
    private CompletableFuture(boolean restricted) { this.restricted = restricted; }
    private void requireFullFuture() { if (restricted) throw new UnsupportedOperationException(); }

    private static final class DefaultExecutor implements Executor {
        // The executor is returned to application code, which may use its
        // public monitor independently of pool initialization.
        private final Object lock = new Object();
        private Executor pool;
        private ScheduledExecutorService deadlines;

        ScheduledFuture<?> schedule(Runnable command, long nanos) {
            ScheduledExecutorService scheduler;
            synchronized (lock) {
                if (deadlines == null) deadlines = Executors.newTimeoutScheduler();
                scheduler = deadlines;
            }
            return scheduler.schedule(command, nanos, TimeUnit.NANOSECONDS);
        }

        @Override public void execute(Runnable command) {
            Objects.requireNonNull(command);
            Executor selected;
            try {
                synchronized (lock) {
                    if (pool == null) pool = Executors.newDefaultAsyncPool();
                    selected = pool;
                }
            } catch (Throwable error) { rejectedBeforeAcceptance(command, this); throw error; }
            selected.execute(command);
        }
    }
    private static Executor asyncPool() {
        return Activation.defaultAsyncExecutor(DefaultExecutor::new);
    }
    public Executor defaultExecutor() { return asyncPool(); }

    private static final class DelayedExecutor implements Executor {
        private final long delayNanos;
        private final Executor delegate;

        DelayedExecutor(long delayNanos, Executor delegate) {
            this.delayNanos = delayNanos;
            this.delegate = delegate;
        }

        @Override public void execute(Runnable command) {
            // The interval begins at each submission. The timer worker hands
            // the command to the selected executor after the deadline.
            ((DefaultExecutor) asyncPool()).schedule(new TaskSubmitter(delegate, command), delayNanos);
        }
    }

    private static final class TaskSubmitter implements Runnable {
        private final Executor delegate;
        private final Runnable command;

        TaskSubmitter(Executor delegate, Runnable command) {
            this.delegate = delegate;
            this.command = command;
        }

        @Override public void run() { delegate.execute(command); }
    }

    public static Executor delayedExecutor(long delay, TimeUnit unit, Executor executor) {
        return new DelayedExecutor(Objects.requireNonNull(unit).toNanos(delay), Objects.requireNonNull(executor));
    }

    public static Executor delayedExecutor(long delay, TimeUnit unit) {
        return new DelayedExecutor(Objects.requireNonNull(unit).toNanos(delay), asyncPool());
    }

    // Completion may win before schedule returns its handle or while the timer is running.
    // The scheduled pool keeps the work and timer owners until physical removal or return.
    private static final class DeadlineCompletion<V> implements BiConsumer<V, Throwable>, Runnable {
        private final CompletableFuture<V> target;
        private final V value;
        private final boolean exceptional;
        private ScheduledFuture<?> handle;
        private boolean cancelled;

        DeadlineCompletion(CompletableFuture<V> target, V value, boolean exceptional) {
            this.target = target;
            this.value = value;
            this.exceptional = exceptional;
        }

        void install(long nanos) {
            synchronized (this) { if (cancelled) return; }
            var scheduled = ((DefaultExecutor) asyncPool()).schedule(this, nanos);
            synchronized (this) {
                if (!cancelled) {
                    handle = scheduled;
                    return;
                }
            }
            scheduled.cancel(false);
        }

        @Override public void accept(V ignored, Throwable failure) {
            ScheduledFuture<?> scheduled;
            synchronized (this) {
                cancelled = true;
                scheduled = handle;
                handle = null;
            }
            if (scheduled != null) scheduled.cancel(false);
        }

        @Override public void run() {
            synchronized (this) { if (cancelled) return; }
            if (!target.isDone()) {
                if (exceptional) target.completeExceptionally(new TimeoutException());
                else target.complete(value);
            }
        }
    }

    private CompletableFuture<T> arrangeDeadline(T value, boolean exceptional, long duration, TimeUnit unit) {
        requireFullFuture();
        long nanos = Objects.requireNonNull(unit).toNanos(duration);
        if (completionRecorded()) return this;
        var deadline = new DeadlineCompletion<>(this, value, exceptional);
        var cleanup = whenComplete(deadline);
        try {
            deadline.install(nanos);
        } catch (RuntimeException | Error failure) {
            // A refused registration must not strand its cancellation continuation.
            deadline.accept(null, null);
            if (cleanup != null && cleanup != this) cleanup.finish(null, new CancellationException());
            throw failure;
        }
        return this;
    }

    public CompletableFuture<T> orTimeout(long timeout, TimeUnit unit) {
        return arrangeDeadline(null, true, timeout, unit);
    }

    public CompletableFuture<T> completeOnTimeout(T result, long timeout, TimeUnit unit) {
        return arrangeDeadline(result, false, timeout, unit);
    }

    public <U> CompletableFuture<U> newIncompleteFuture() { return new CompletableFuture<>(restricted); }

    private boolean accept(Action action, boolean evenIfCompleted) {
        synchronized (stateLock) {
            if (resultSettlementAttempted)
                throw new IllegalStateException("activation-completable-result-settlement-uncertain");
            if (completed && !evenIfCompleted) return false;
            if (resultOwner == null) resultOwner = Activation.owner(Bindings.LatentRuntimeActivationOwnerKind.Result);
            try { accepted.add(action); }
            catch (Throwable error) {
                if (accepted.isEmpty()) {
                    // Keep the original acceptance error if rollback itself is
                    // refused or its acknowledgement is unknown.
                    try { settleResultOnce(); } catch (Throwable uncertain) { throw error; }
                }
                throw error;
            }
            return true;
        }
    }
    private void retired(Action action) {
        synchronized (stateLock) {
            if (!accepted.remove(action)) throw new IllegalStateException("activation-future-callback-owner");
            if (accepted.isEmpty() && resultOwner != null) settleResultOnce();
        }
    }
    private void settleResultOnce() {
        if (resultOwner == null || resultSettlementAttempted) return;
        // The host may have settled even if its acknowledgement was lost.
        // Fence the call first and keep the original owner on any failure.
        resultSettlementAttempted = true;
        try {
            resultOwner.close(); resultOwner = null; resultSettlementAttempted = false;
        } catch (Throwable error) {
            Activation.fenceUncertainResultSettlement();
            throw error;
        }
    }
    private void subscribe(Action action) {
        synchronized (stateLock) {
            if (action.finished || action.dispatched) return;
            if (!completed) { dependents.add(action); return; }
        }
        action.fire(false);
    }
    private void unsubscribe(Action action) { synchronized (stateLock) { dependents.remove(action); } }

    /** An SDK rejection describes this submission, never another accepted copy. */
    static void rejectedBeforeAcceptance(Runnable command, Executor rejecting) {
        if (command instanceof Action) ((Action)command).rejectBeforeRun(rejecting);
    }
    static boolean acceptedByQueue(Runnable command) {
        return command instanceof Action && ((Action)command).acceptQueueCopy();
    }
    static void removedFromQueue(Runnable command, boolean accepted, boolean withdrawn) {
        if (accepted) ((Action)command).removeQueueCopy(withdrawn);
    }

    private static class Action implements Runnable {
        final CompletableFuture<?> destination;
        final CompletableFuture<?> left;
        final CompletableFuture<?> right;
        final boolean both;
        final Executor executor;
        final Runnable body;
        // 1 propagates a failed input; 2 relays a successful recovery input.
        // Both paths complete without dispatching an application callback.
        final int inputShortcut;
        private Activation.Lease queued;
        volatile boolean dispatched;
        volatile boolean finished;
        private boolean started;
        private boolean withdrawn;
        private int sdkCopies;

        Action(CompletableFuture<?> destination, CompletableFuture<?> left, CompletableFuture<?> right,
               boolean both, Executor executor, Runnable body) {
            this(destination, left, right, both, executor, body, false);
        }
        Action(CompletableFuture<?> destination, CompletableFuture<?> left, CompletableFuture<?> right,
               boolean both, Executor executor, Runnable body, boolean evenIfCompleted) {
            this(destination, left, right, both, executor, body, evenIfCompleted, 0);
        }
        Action(CompletableFuture<?> destination, CompletableFuture<?> left, CompletableFuture<?> right,
               boolean both, Executor executor, Runnable body, boolean evenIfCompleted, int inputShortcut) {
            this.destination = destination;
            this.left = left;
            this.right = right;
            this.both = both;
            this.executor = executor;
            this.body = body;
            this.inputShortcut = inputShortcut;
            queued = Activation.owner(Bindings.LatentRuntimeActivationOwnerKind.QueuedWork);
            boolean accepted;
            try { accepted = destination.accept(this, evenIfCompleted); }
            catch (Throwable error) {
                // Preserve the acceptance error, but keep an uncertain queue
                // owner rooted and poison the activation if rollback fails.
                try { queued.close(); queued = null; }
                catch (Throwable uncertain) { Activation.fenceUncertainQueuedWorkSettlement(queued); }
                throw error;
            }
            if (!accepted) {
                try { queued.close(); }
                catch (Throwable uncertain) { Activation.fenceUncertainQueuedWorkSettlement(queued); throw uncertain; }
                queued = null;
                finished = true;
            }
        }
        void install() {
            try {
                if (left != null) left.subscribe(this);
                if (right != null && right != left) right.subscribe(this);
                fire(false);
            } catch (Throwable error) { destination.asyncFailure(error); cancelWaiting(); throw error; }
        }
        void detach() {
            if (left != null) left.unsubscribe(this);
            if (right != null && right != left) right.unsubscribe(this);
        }
        private void finish() {
            synchronized (this) { if (finished) return; finished = true; }
            detach();
            // An unsuccessful acknowledgement is not proof of retirement.
            // Keep both original owners and fence the activation without retry.
            closeQueued(queued);
            queued = null;
            destination.retired(this);
        }
        private static void closeQueued(Activation.Lease lease) {
            try { lease.close(); }
            catch (Throwable uncertain) {
                Activation.fenceUncertainQueuedWorkSettlement(lease);
                throw uncertain;
            }
        }
        private synchronized void rejectBeforeRun(Executor rejecting) {
            // Only the original direct SDK route can prove nonacceptance of
            // the initial dispatch. Opaque forwarding executors may retain it.
            if (started || sdkCopies != 0 || !(executor == rejecting
                    || executor instanceof DefaultExecutor && ((DefaultExecutor)executor).pool == rejecting)) return;
            finish();
        }
        private boolean readmit() {
            if (destination.completionRecorded()) { withdrawn = false; return false; }
            Activation.Lease readmitted = Activation.owner(Bindings.LatentRuntimeActivationOwnerKind.QueuedWork);
            boolean accepted;
            try { accepted = destination.accept(this, false); }
            catch (Throwable error) {
                try { closeQueued(readmitted); } catch (Throwable uncertain) { throw error; }
                throw error;
            }
            if (!accepted) { closeQueued(readmitted); withdrawn = false; return false; }
            queued = readmitted;
            finished = false;
            withdrawn = false;
            return true;
        }
        private synchronized boolean acceptQueueCopy() {
            if (started || finished && !withdrawn) return false;
            if (sdkCopies == Integer.MAX_VALUE) throw new java.util.concurrent.RejectedExecutionException("activation-future-queue-copies");
            if (withdrawn && !readmit()) return false;
            sdkCopies++;
            return true;
        }
        private synchronized void removeQueueCopy(boolean removed) {
            if (sdkCopies <= 0) throw new IllegalStateException("activation-future-queue-copy");
            sdkCopies--;
            // A running/dequeued Item keeps its claim until command.run's
            // finally. Removing one queue never refunds another queue's copy.
            if (!removed || sdkCopies != 0 || started || finished) return;
            if (!(Executors.isManaged(executor) || executor instanceof DefaultExecutor)) return;
            finish();
            withdrawn = true;
        }
        private synchronized boolean startRun() {
            if (started || finished && !withdrawn) return false;
            if (withdrawn && !readmit()) return false;
            started = true;
            return true;
        }
        void cancelWaiting() {
            synchronized (this) {
                if (finished || dispatched) return;
                dispatched = true; // Claim removal before a concurrent input completion.
            }
            finish();
        }
        boolean ready() {
            return left == null || (right == null ? left.completionRecorded()
                : both ? left.completionRecorded() && right.completionRecorded()
                    : left.completionRecorded() || right.completionRecorded());
        }
        void perform() { body.run(); }
        void fire(boolean propagateRejection) {
            if (!ready()) return;
            synchronized (this) { if (finished || dispatched) return; dispatched = true; }
            detach();
            boolean executorEntered = false;
            try {
                Throwable inputFailure = null;
                if (inputShortcut == 1) {
                    CompletableFuture<?> selected = right != null && !both && !left.completionRecorded() ? right : left;
                    inputFailure = selected.error();
                    if (inputFailure == null && right != null && both) inputFailure = right.error();
                }
                if (inputFailure != null) {
                    try { destination.asyncFailure(inputFailure); }
                    finally { finish(); }
                } else if (executor == null || inputShortcut == 2 && left.error() == null) run();
                else {
                    executorEntered = true;
                    executor.execute(this);
                }
            } catch (Throwable error) {
                // The JDK propagates supplyAsync/completeAsync submission
                // errors without failing an already queued producer. A stage
                // submission records its error while its runnable stays owned.
                try { if (!propagateRejection || !executorEntered) destination.asyncFailure(error); }
                finally {
                    // An arbitrary executor may queue and then throw, including
                    // RejectedExecutionException. Only physical run or the SDK
                    // rejection witness can refund these accepted leases.
                    if (!executorEntered) finish();
                }
                if (propagateRejection) throw error;
            }
        }
        @Override public void run() {
            if (!startRun()) return;
            try {
                if (!destination.completionRecorded()) perform();
            } catch (Throwable error) { destination.asyncFailure(error); }
            finally { finish(); }
        }
    }

    private static final class Aggregate extends Action {
        private CompletableFuture<?>[] inputs;
        Aggregate(CompletableFuture<?> destination, CompletableFuture<?>[] inputs, boolean all) {
            super(destination, null, null, all, null, null);
            try { this.inputs = inputs.clone(); }
            catch (Throwable error) { destination.asyncFailure(error); throw error; }
        }
        @Override void install() {
            try {
                for (CompletableFuture<?> input : inputs) input.subscribe(this);
                fire(false);
            } catch (Throwable error) { destination.asyncFailure(error); cancelWaiting(); throw error; }
        }
        @Override void detach() {
            if (inputs != null) for (CompletableFuture<?> input : inputs) input.unsubscribe(this);
        }
        @Override boolean ready() {
            if (inputs == null) return false;
            for (CompletableFuture<?> input : inputs) {
                if (both && !input.completionRecorded()) return false;
                if (!both && input.completionRecorded()) return true;
            }
            return both;
        }
        @SuppressWarnings("unchecked")
        @Override void perform() {
            if (both) {
                for (CompletableFuture<?> input : inputs) {
                    Throwable error = input.error();
                    if (error != null) { destination.asyncFailure(error); return; }
                }
                ((CompletableFuture<Object>)destination).complete(null);
            } else {
                for (CompletableFuture<?> input : inputs) if (input.completionRecorded()) {
                    ((CompletableFuture<Object>)destination).complete(input.successful());
                    return;
                }
                throw new IllegalStateException("activation-future-aggregate-not-ready");
            }
        }
    }

    private boolean finish(T result, Throwable error) { return finish(result, error, false); }
    private boolean finish(T result, Throwable error, boolean force) {
        Action[] ready;
        Action[] pending;
        synchronized (stateLock) {
            if (completed) {
                if (!force) return false;
                value = result; failure = error;
                stateLock.notifyAll();
                return true;
            }
            ready = dependents.toArray(new Action[0]);
            pending = accepted.toArray(new Action[0]);
            value = result;
            failure = error;
            completed = true;
            dependents.clear();
            stateLock.notifyAll();
        }
        // Waiting continuations can be removed; queued/running callbacks retain
        // both owners until their physical run/finally scope has completed.
        for (Action action : pending) action.cancelWaiting();
        for (Action action : ready) action.fire(false);
        return true;
    }
    private static Throwable wrapped(Throwable error) {
        return error instanceof CompletionException ? error : new CompletionException(error);
    }
    // Internal continuation completion must not dispatch into an application
    // override of completeExceptionally on a destination subclass.
    private void asyncFailure(Throwable error) { finish(null, wrapped(error)); }
    public boolean complete(T result) { requireFullFuture(); return finish(result, null); }
    public boolean completeExceptionally(Throwable error) { requireFullFuture(); return finish(null, Objects.requireNonNull(error)); }
    public void obtrudeValue(T result) { requireFullFuture(); finish(result, null, true); }
    public void obtrudeException(Throwable error) { requireFullFuture(); finish(null, Objects.requireNonNull(error), true); }
    @Override public boolean cancel(boolean interrupt) {
        requireFullFuture();
        return finish(null, new CancellationException()) || isCancelled();
    }
    @Override public boolean isCancelled() { requireFullFuture(); synchronized (stateLock) { return completed && failure instanceof CancellationException; } }
    @Override public boolean isDone() { requireFullFuture(); synchronized (stateLock) { return completed; } }
    // Stage dispatch uses the recorded state, not an application override of
    // the public observation method. The same lock protects the result.
    private final boolean completionRecorded() { synchronized (stateLock) { return completed; } }
    public boolean isCompletedExceptionally() { requireFullFuture(); synchronized (stateLock) { return completed && failure != null; } }
    @Override public T resultNow() {
        requireFullFuture();
        synchronized (stateLock) {
            if (!completed || failure != null) throw new IllegalStateException();
            return value;
        }
    }
    @Override public Throwable exceptionNow() {
        requireFullFuture();
        Throwable error;
        synchronized (stateLock) {
            if (!completed || failure == null || failure instanceof CancellationException) throw new IllegalStateException();
            error = failure;
        }
        if (error instanceof CompletionException) {
            Throwable cause = error.getCause();
            if (cause != null) error = cause;
        }
        return error;
    }
    @Override public java.util.concurrent.Future.State state() {
        requireFullFuture();
        synchronized (stateLock) {
            if (!completed) return java.util.concurrent.Future.State.RUNNING;
            if (failure == null) return java.util.concurrent.Future.State.SUCCESS;
            return failure instanceof CancellationException ? java.util.concurrent.Future.State.CANCELLED
                : java.util.concurrent.Future.State.FAILED;
        }
    }
    private T getResult(T result, Throwable error) throws ExecutionException {
        if (error instanceof CancellationException) throw observedCancellation(error, "get");
        if (error != null) {
            if (error instanceof CompletionException) {
                Throwable cause = error.getCause();
                if (cause != null) error = cause;
            }
            throw new ExecutionException(error);
        }
        return result;
    }
    private static CancellationException observedCancellation(Throwable error, String operation) {
        var observed = new CancellationException(operation);
        observed.initCause(error);
        return observed;
    }
    private T joinResult(T result, Throwable error, String operation) {
        if (error instanceof CancellationException)
            throw operation == null ? (CancellationException)error : observedCancellation(error, operation);
        if (error != null) throw (CompletionException)wrapped(error);
        return result;
    }
    @Override public T get() throws InterruptedException, ExecutionException {
        requireFullFuture();
        T result;
        Throwable error;
        synchronized (stateLock) {
            if (!completed) {
                if (Thread.interrupted()) throw new InterruptedException();
                while (!completed) stateLock.wait();
            }
            result = value; error = failure;
        }
        // CompletionException.getCause() and Throwable.toString() can dispatch
        // to application code. Report the captured outcome after unlocking.
        return getResult(result, error);
    }
    @Override public T get(long timeout, TimeUnit unit) throws InterruptedException, ExecutionException, TimeoutException {
        requireFullFuture();
        long nanos = Objects.requireNonNull(unit).toNanos(timeout);
        long started = System.nanoTime();
        T result;
        Throwable error;
        synchronized (stateLock) {
            if (!completed) {
                if (Thread.interrupted()) throw new InterruptedException();
                if (nanos <= 0) throw new TimeoutException();
                while (!completed) {
                    long remaining = nanos - (System.nanoTime() - started);
                    if (remaining <= 0) throw new TimeoutException();
                    stateLock.wait(remaining / 1_000_000, (int)(remaining % 1_000_000));
                }
            }
            result = value; error = failure;
        }
        return getResult(result, error);
    }
    public T join() {
        requireFullFuture();
        boolean interrupted = false;
        try {
            T result;
            Throwable error;
            synchronized (stateLock) {
                while (!completed) {
                    try { stateLock.wait(); }
                    catch (InterruptedException wake) { interrupted = true; }
                }
                result = value; error = failure;
            }
            return joinResult(result, error, "join");
        } finally { if (interrupted) Thread.currentThread().interrupt(); }
    }
    public T getNow(T otherwise) {
        requireFullFuture();
        T result;
        Throwable error;
        synchronized (stateLock) {
            if (!completed) return otherwise;
            result = value; error = failure;
        }
        return joinResult(result, error, "getNow");
    }
    public int getNumberOfDependents() { requireFullFuture(); synchronized (stateLock) { return dependents.size(); } }
    @Override public CompletableFuture<T> toCompletableFuture() {
        if (!restricted) return this;
        CompletableFuture<T> result = new CompletableFuture<>();
        relay(result);
        return result;
    }
    public CompletionStage<T> minimalCompletionStage() {
        CompletableFuture<T> result = new CompletableFuture<>(true);
        relay(result);
        return result;
    }
    // Do not dispatch through an overridable thenApply. The private stage
    // path still honors the source's newIncompleteFuture factory.
    public CompletableFuture<T> copy() { return unary(Function.identity(), null); }

    private static <U> void submit(CompletableFuture<U> destination, Executor executor,
            Supplier<? extends U> supplier, boolean evenIfCompleted) {
        new Action(destination, null, null, true, executor,
            () -> destination.finish(supplier.get(), null), evenIfCompleted).fire(true);
    }
    public static <U> CompletableFuture<U> supplyAsync(Supplier<U> supplier) {
        Objects.requireNonNull(supplier);
        return supplyAsync(supplier, asyncPool());
    }
    public static <U> CompletableFuture<U> supplyAsync(Supplier<U> supplier, Executor executor) {
        Objects.requireNonNull(supplier); Objects.requireNonNull(executor);
        CompletableFuture<U> destination = new CompletableFuture<>();
        submit(destination, executor, supplier, false);
        return destination;
    }
    public static CompletableFuture<Void> runAsync(Runnable action) {
        Objects.requireNonNull(action);
        return runAsync(action, asyncPool());
    }
    public static CompletableFuture<Void> runAsync(Runnable action, Executor executor) {
        Objects.requireNonNull(action);
        return supplyAsync(() -> { action.run(); return null; }, executor);
    }
    public static <U> CompletableFuture<U> completedFuture(U result) {
        CompletableFuture<U> future = new CompletableFuture<>(); future.complete(result); return future;
    }
    public static <U> CompletableFuture<U> failedFuture(Throwable error) {
        CompletableFuture<U> future = new CompletableFuture<>(); future.completeExceptionally(error); return future;
    }
    public static <U> CompletionStage<U> completedStage(U result) {
        CompletableFuture<U> future = new CompletableFuture<>(true); future.finish(result, null); return future;
    }
    public static <U> CompletionStage<U> failedStage(Throwable error) {
        CompletableFuture<U> future = new CompletableFuture<>(true); future.finish(null, Objects.requireNonNull(error)); return future;
    }
    public CompletableFuture<T> completeAsync(Supplier<? extends T> supplier) {
        requireFullFuture();
        Objects.requireNonNull(supplier); return completeAsync(supplier, defaultExecutor());
    }
    public CompletableFuture<T> completeAsync(Supplier<? extends T> supplier, Executor executor) {
        requireFullFuture();
        Objects.requireNonNull(supplier); Objects.requireNonNull(executor); submit(this, executor, supplier, true); return this;
    }

    private Throwable error() { synchronized (stateLock) { return failure; } }
    private T successful() {
        T result;
        Throwable error;
        synchronized (stateLock) {
            if (!completed) throw new IllegalStateException("activation-future-input-not-ready");
            result = value; error = failure;
        }
        return joinResult(result, error, null);
    }
    private <U> CompletableFuture<U> unary(Function<? super T, ? extends U> fn, Executor executor) {
        Objects.requireNonNull(fn);
        CompletableFuture<U> destination = newIncompleteFuture();
        new Action(destination, this, null, true, executor,
            () -> destination.finish(fn.apply(successful()), null), false, 1).install();
        return destination;
    }
    private <U, V> CompletableFuture<V> binary(CompletionStage<? extends U> other,
            BiFunction<? super T, ? super U, ? extends V> fn, Executor executor) {
        Objects.requireNonNull(fn);
        CompletableFuture<? extends U> right = Objects.requireNonNull(other).toCompletableFuture();
        CompletableFuture<V> destination = newIncompleteFuture();
        // The reference JDK dispatches an already-ready binary stage even on
        // failure, but an installed listener propagates failure before dispatch.
        int shortcut = completionRecorded() && right.completionRecorded() ? 0 : 1;
        new Action(destination, this, right, true, executor,
            () -> destination.finish(fn.apply(successful(), right.successful()), null), false, shortcut).install();
        return destination;
    }
    private <U> CompletableFuture<U> either(CompletionStage<? extends T> other,
            Function<? super T, ? extends U> fn, Executor executor) {
        Objects.requireNonNull(fn);
        CompletableFuture<? extends T> right = Objects.requireNonNull(other).toCompletableFuture();
        CompletableFuture<U> destination = newIncompleteFuture();
        new Action(destination, this, right, false, executor,
            () -> destination.finish(fn.apply(completionRecorded() ? successful() : right.successful()), null), false, 1).install();
        return destination;
    }
    private <U> CompletableFuture<U> handled(BiFunction<? super T, Throwable, ? extends U> fn, Executor executor) {
        Objects.requireNonNull(fn);
        CompletableFuture<U> destination = newIncompleteFuture();
        new Action(destination, this, null, true, executor, () -> {
            T result;
            Throwable error;
            synchronized (stateLock) { result = value; error = failure; }
            destination.finish(fn.apply(result, error), null);
        }).install();
        return destination;
    }
    private CompletableFuture<T> observed(BiConsumer<? super T, ? super Throwable> fn, Executor executor) {
        Objects.requireNonNull(fn);
        CompletableFuture<T> destination = newIncompleteFuture();
        new Action(destination, this, null, true, executor, () -> {
            T result;
            Throwable error;
            synchronized (stateLock) { result = value; error = failure; }
            try { fn.accept(result, error); }
            catch (Throwable callback) {
                if (error == null) throw callback;
                if (callback != error) error.addSuppressed(callback);
            }
            if (error == null) destination.finish(result, null); else destination.asyncFailure(error);
        }).install();
        return destination;
    }
    private void relay(CompletableFuture<T> destination) {
        new Action(destination, this, null, true, null, () -> {
            Throwable error = error();
            if (error == null) destination.finish(successful(), null); else destination.asyncFailure(error);
        }).install();
    }
    private <U> CompletableFuture<U> composed(Function<? super T, ? extends CompletionStage<U>> fn, Executor executor) {
        Objects.requireNonNull(fn);
        CompletableFuture<U> destination = newIncompleteFuture();
        new Action(destination, this, null, true, executor,
            () -> Objects.requireNonNull(fn.apply(successful())).toCompletableFuture().relay(destination), false, 1).install();
        return destination;
    }
    private CompletableFuture<T> recovered(Function<Throwable, ? extends T> fn, Executor executor) {
        Objects.requireNonNull(fn);
        return handled((result, error) -> error == null ? result : fn.apply(error), executor);
    }
    private CompletableFuture<T> recoveredStage(Function<Throwable, ? extends CompletionStage<T>> fn, Executor executor) {
        Objects.requireNonNull(fn);
        CompletableFuture<T> destination = newIncompleteFuture();
        new Action(destination, this, null, true, executor, () -> {
            Throwable error = error();
            if (error == null) destination.finish(successful(), null);
            else Objects.requireNonNull(fn.apply(error)).toCompletableFuture().relay(destination);
        }, false, 2).install();
        return destination;
    }

    @Override public <U> CompletableFuture<U> thenApply(Function<? super T, ? extends U> fn) { return unary(fn, null); }
    @Override public <U> CompletableFuture<U> thenApplyAsync(Function<? super T, ? extends U> fn) { Objects.requireNonNull(fn); return unary(fn, defaultExecutor()); }
    @Override public <U> CompletableFuture<U> thenApplyAsync(Function<? super T, ? extends U> fn, Executor executor) { return unary(fn, Objects.requireNonNull(executor)); }
    @Override public CompletableFuture<Void> thenAccept(Consumer<? super T> fn) { Objects.requireNonNull(fn); return unary(value -> { fn.accept(value); return null; }, null); }
    @Override public CompletableFuture<Void> thenAcceptAsync(Consumer<? super T> fn) {
        Executor executor = defaultExecutor(); Objects.requireNonNull(fn);
        return unary(value -> { fn.accept(value); return null; }, executor);
    }
    @Override public CompletableFuture<Void> thenAcceptAsync(Consumer<? super T> fn, Executor executor) { Objects.requireNonNull(fn); return unary(value -> { fn.accept(value); return null; }, Objects.requireNonNull(executor)); }
    @Override public CompletableFuture<Void> thenRun(Runnable fn) { Objects.requireNonNull(fn); return unary(value -> { fn.run(); return null; }, null); }
    @Override public CompletableFuture<Void> thenRunAsync(Runnable fn) {
        Executor executor = defaultExecutor(); Objects.requireNonNull(fn);
        return unary(value -> { fn.run(); return null; }, executor);
    }
    @Override public CompletableFuture<Void> thenRunAsync(Runnable fn, Executor executor) { Objects.requireNonNull(fn); return unary(value -> { fn.run(); return null; }, Objects.requireNonNull(executor)); }
    @Override public <U, V> CompletableFuture<V> thenCombine(CompletionStage<? extends U> other, BiFunction<? super T, ? super U, ? extends V> fn) { return binary(other, fn, null); }
    @Override public <U, V> CompletableFuture<V> thenCombineAsync(CompletionStage<? extends U> other, BiFunction<? super T, ? super U, ? extends V> fn) { Objects.requireNonNull(other); Objects.requireNonNull(fn); return binary(other, fn, defaultExecutor()); }
    @Override public <U, V> CompletableFuture<V> thenCombineAsync(CompletionStage<? extends U> other, BiFunction<? super T, ? super U, ? extends V> fn, Executor executor) { return binary(other, fn, Objects.requireNonNull(executor)); }
    @Override public <U> CompletableFuture<Void> thenAcceptBoth(CompletionStage<? extends U> other, BiConsumer<? super T, ? super U> fn) { Objects.requireNonNull(fn); return binary(other, (left, right) -> { fn.accept(left, right); return null; }, null); }
    @Override public <U> CompletableFuture<Void> thenAcceptBothAsync(CompletionStage<? extends U> other, BiConsumer<? super T, ? super U> fn) {
        Executor executor = defaultExecutor(); Objects.requireNonNull(fn); Objects.requireNonNull(other);
        return binary(other, (left, right) -> { fn.accept(left, right); return null; }, executor);
    }
    @Override public <U> CompletableFuture<Void> thenAcceptBothAsync(CompletionStage<? extends U> other, BiConsumer<? super T, ? super U> fn, Executor executor) { Objects.requireNonNull(fn); return binary(other, (left, right) -> { fn.accept(left, right); return null; }, Objects.requireNonNull(executor)); }
    @Override public CompletableFuture<Void> runAfterBoth(CompletionStage<?> other, Runnable fn) { Objects.requireNonNull(fn); return binary(other, (left, right) -> { fn.run(); return null; }, null); }
    @Override public CompletableFuture<Void> runAfterBothAsync(CompletionStage<?> other, Runnable fn) {
        Executor executor = defaultExecutor(); Objects.requireNonNull(fn); Objects.requireNonNull(other);
        return binary(other, (left, right) -> { fn.run(); return null; }, executor);
    }
    @Override public CompletableFuture<Void> runAfterBothAsync(CompletionStage<?> other, Runnable fn, Executor executor) { Objects.requireNonNull(fn); return binary(other, (left, right) -> { fn.run(); return null; }, Objects.requireNonNull(executor)); }
    @Override public <U> CompletableFuture<U> applyToEither(CompletionStage<? extends T> other, Function<? super T, U> fn) { return either(other, fn, null); }
    @Override public <U> CompletableFuture<U> applyToEitherAsync(CompletionStage<? extends T> other, Function<? super T, U> fn) { Objects.requireNonNull(other); Objects.requireNonNull(fn); return either(other, fn, defaultExecutor()); }
    @Override public <U> CompletableFuture<U> applyToEitherAsync(CompletionStage<? extends T> other, Function<? super T, U> fn, Executor executor) { return either(other, fn, Objects.requireNonNull(executor)); }
    @Override public CompletableFuture<Void> acceptEither(CompletionStage<? extends T> other, Consumer<? super T> fn) { Objects.requireNonNull(fn); return either(other, value -> { fn.accept(value); return null; }, null); }
    @Override public CompletableFuture<Void> acceptEitherAsync(CompletionStage<? extends T> other, Consumer<? super T> fn) {
        Executor executor = defaultExecutor(); Objects.requireNonNull(fn); Objects.requireNonNull(other);
        return either(other, value -> { fn.accept(value); return null; }, executor);
    }
    @Override public CompletableFuture<Void> acceptEitherAsync(CompletionStage<? extends T> other, Consumer<? super T> fn, Executor executor) { Objects.requireNonNull(fn); return either(other, value -> { fn.accept(value); return null; }, Objects.requireNonNull(executor)); }
    @Override public CompletableFuture<Void> runAfterEither(CompletionStage<?> other, Runnable fn) { Objects.requireNonNull(fn); return eitherAny(other, fn, null); }
    @Override public CompletableFuture<Void> runAfterEitherAsync(CompletionStage<?> other, Runnable fn) { Objects.requireNonNull(other); Objects.requireNonNull(fn); return eitherAny(other, fn, defaultExecutor()); }
    @Override public CompletableFuture<Void> runAfterEitherAsync(CompletionStage<?> other, Runnable fn, Executor executor) { return eitherAny(other, Objects.requireNonNull(fn), Objects.requireNonNull(executor)); }
    private CompletableFuture<Void> eitherAny(CompletionStage<?> other, Runnable fn, Executor executor) {
        CompletableFuture<?> right = Objects.requireNonNull(other).toCompletableFuture();
        CompletableFuture<Void> destination = newIncompleteFuture();
        new Action(destination, this, right, false, executor, () -> {
            if (completionRecorded()) successful(); else right.successful(); fn.run(); destination.finish(null, null);
        }, false, 1).install();
        return destination;
    }
    @Override public <U> CompletableFuture<U> thenCompose(Function<? super T, ? extends CompletionStage<U>> fn) { return composed(fn, null); }
    @Override public <U> CompletableFuture<U> thenComposeAsync(Function<? super T, ? extends CompletionStage<U>> fn) { Objects.requireNonNull(fn); return composed(fn, defaultExecutor()); }
    @Override public <U> CompletableFuture<U> thenComposeAsync(Function<? super T, ? extends CompletionStage<U>> fn, Executor executor) { return composed(fn, Objects.requireNonNull(executor)); }
    @Override public <U> CompletableFuture<U> handle(BiFunction<? super T, Throwable, ? extends U> fn) { return handled(fn, null); }
    @Override public <U> CompletableFuture<U> handleAsync(BiFunction<? super T, Throwable, ? extends U> fn) { Objects.requireNonNull(fn); return handled(fn, defaultExecutor()); }
    @Override public <U> CompletableFuture<U> handleAsync(BiFunction<? super T, Throwable, ? extends U> fn, Executor executor) { return handled(fn, Objects.requireNonNull(executor)); }
    @Override public CompletableFuture<T> whenComplete(BiConsumer<? super T, ? super Throwable> fn) { return observed(fn, null); }
    @Override public CompletableFuture<T> whenCompleteAsync(BiConsumer<? super T, ? super Throwable> fn) { Objects.requireNonNull(fn); return observed(fn, defaultExecutor()); }
    @Override public CompletableFuture<T> whenCompleteAsync(BiConsumer<? super T, ? super Throwable> fn, Executor executor) { return observed(fn, Objects.requireNonNull(executor)); }
    @Override public CompletableFuture<T> exceptionally(Function<Throwable, ? extends T> fn) { return recovered(fn, null); }
    @Override public CompletableFuture<T> exceptionallyAsync(Function<Throwable, ? extends T> fn) { Objects.requireNonNull(fn); return recovered(fn, defaultExecutor()); }
    @Override public CompletableFuture<T> exceptionallyAsync(Function<Throwable, ? extends T> fn, Executor executor) { return recovered(fn, Objects.requireNonNull(executor)); }
    @Override public CompletableFuture<T> exceptionallyCompose(Function<Throwable, ? extends CompletionStage<T>> fn) { return recoveredStage(fn, null); }
    @Override public CompletableFuture<T> exceptionallyComposeAsync(Function<Throwable, ? extends CompletionStage<T>> fn) { Objects.requireNonNull(fn); return recoveredStage(fn, defaultExecutor()); }
    @Override public CompletableFuture<T> exceptionallyComposeAsync(Function<Throwable, ? extends CompletionStage<T>> fn, Executor executor) { return recoveredStage(fn, Objects.requireNonNull(executor)); }

    public static CompletableFuture<Void> allOf(CompletableFuture<?>... futures) {
        Objects.requireNonNull(futures);
        for (CompletableFuture<?> future : futures) Objects.requireNonNull(future);
        if (futures.length == 0) return completedFuture(null);
        CompletableFuture<Void> result = new CompletableFuture<>();
        new Aggregate(result, futures, true).install();
        return result;
    }
    public static CompletableFuture<Object> anyOf(CompletableFuture<?>... futures) {
        Objects.requireNonNull(futures);
        for (CompletableFuture<?> future : futures) Objects.requireNonNull(future);
        if (futures.length == 0) return new CompletableFuture<>();
        CompletableFuture<Object> result = new CompletableFuture<>();
        new Aggregate(result, futures, false).install();
        return result;
    }
}
