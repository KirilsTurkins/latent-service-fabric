package dev.latent.app;

import java.io.EOFException;
import java.io.IOException;
import java.net.Socket;
import java.util.concurrent.CancellationException;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.TimeoutException;

/** The original socket stays open while a standard future waits or withdraws its deadlines. */
public final class FutureDeadlines {
    private static final long DELAY_MILLIS = 160;

    private FutureDeadlines() { }

    private static void require(boolean valid) throws IOException {
        if (!valid) throw new IOException("unexpected future deadline outcome");
    }

    private static String outcome(String mode) throws IOException, InterruptedException, ExecutionException {
        if (mode.equals("future-workers")) return CoordinatedWorkers.run();
        if (mode.equals("future-delayed-default") || mode.equals("future-delayed-explicit")) {
            var owner = Thread.currentThread();
            var result = new CompletableFuture<String>();
            long before = System.nanoTime();
            if (mode.equals("future-delayed-default")) {
                var delayed = CompletableFuture.delayedExecutor(DELAY_MILLIS, TimeUnit.MILLISECONDS);
                delayed.execute(() -> result.complete(Thread.currentThread() == owner ? "inline" : "default worker"));
            } else {
                var delayed = CompletableFuture.delayedExecutor(DELAY_MILLIS, TimeUnit.MILLISECONDS, command -> {
                    if (Thread.currentThread() == owner) throw new IllegalStateException("inline delayed executor");
                    command.run();
                });
                delayed.execute(() -> result.complete("selected executor"));
                require(result.get().equals("selected executor"));
                // Reusing the executor starts a new delay measured from this submission.
                var second = new CompletableFuture<String>();
                before = System.nanoTime();
                delayed.execute(() -> second.complete("second submission"));
                require(second.get().equals("second submission"));
            }
            String value = result.get();
            require(System.nanoTime() - before >= TimeUnit.MILLISECONDS.toNanos(DELAY_MILLIS));
            return value;
        }
        var pending = new CompletableFuture<String>();
        if (mode.equals("future-early")) {
            require(pending.orTimeout(1, TimeUnit.DAYS) == pending);
            require(pending.completeOnTimeout("late", 1, TimeUnit.DAYS) == pending);
            require(pending.complete("early") && pending.get().equals("early"));
            var cancelled = new CompletableFuture<String>();
            cancelled.completeOnTimeout("late", 1, TimeUnit.DAYS);
            require(cancelled.cancel(false));
            try {
                cancelled.get();
                throw new IOException("cancelled future returned a value");
            } catch (CancellationException expected) { }
            var completed = CompletableFuture.completedFuture("original");
            require(completed.orTimeout(0, TimeUnit.NANOSECONDS) == completed);
            require(completed.completeOnTimeout("late", -1, TimeUnit.SECONDS).get().equals("original"));
            return "early result and cancellation kept their outcomes";
        }
        long started = System.nanoTime();
        String result;
        if (mode.equals("future-expires")) {
            require(pending.orTimeout(DELAY_MILLIS, TimeUnit.MILLISECONDS) == pending);
            try {
                pending.get();
                throw new IOException("expired future returned a value");
            } catch (ExecutionException expected) {
                require(expected.getCause() instanceof TimeoutException);
            }
            require(pending.isCompletedExceptionally() && !pending.isCancelled());
            result = "expired pending future";
        } else if (mode.equals("future-fallback")) {
            require(pending.orTimeout(1, TimeUnit.DAYS) == pending);
            require(pending.completeOnTimeout("fallback", DELAY_MILLIS, TimeUnit.MILLISECONDS) == pending);
            require(pending.get().equals("fallback") && !pending.complete("late"));
            result = "fallback won the earlier deadline";
        } else {
            throw new IllegalArgumentException("unknown future workload");
        }
        require(System.nanoTime() - started >= TimeUnit.MILLISECONDS.toNanos(DELAY_MILLIS));
        return result;
    }

    public static String run(String mode, int port) throws IOException {
        try (Socket socket = new Socket("127.0.0.1", port)) {
            String result;
            try {
                result = outcome(mode);
            } catch (InterruptedException stopped) {
                Thread.currentThread().interrupt();
                throw new IOException(stopped);
            } catch (ExecutionException failed) {
                throw new IOException(failed.getCause());
            }
            socket.getOutputStream().write(42);
            socket.shutdownOutput();
            var input = socket.getInputStream();
            if (input.read() != 43 || input.read() != -1) throw new EOFException("incomplete deadline exchange");
            return result;
        }
    }

    public static void main(String[] args) throws IOException {
        System.out.println(run(args[0], Integer.parseInt(args[1])));
    }
}
