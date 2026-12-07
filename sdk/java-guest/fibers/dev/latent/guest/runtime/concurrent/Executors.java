package dev.latent.guest.runtime.concurrent;

import java.util.Objects;
import java.util.concurrent.Callable;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.ThreadFactory;
import java.util.concurrent.atomic.AtomicInteger;

/** Owned factories preserve independent FIFO pools and requested parallelism. */
public final class Executors {
    private static final AtomicInteger nextPool = new AtomicInteger();
    private Executors() { }
    static boolean isManaged(java.util.concurrent.Executor executor) {
        // A scheduled-executor subclass may override execute and retain or
        // forward the action independently of the queue we can observe.
        return executor instanceof ManagedExecutor
            || executor != null && executor.getClass() == ScheduledThreadPoolExecutor.class;
    }
    public static ExecutorService newFixedThreadPool(int threads) { return newFixedThreadPool(threads, defaultThreadFactory()); }
    public static ExecutorService newFixedThreadPool(int threads, ThreadFactory factory) { return new ManagedExecutor(threads, factory); }
    public static ExecutorService newSingleThreadExecutor() { return newFixedThreadPool(1); }
    public static ExecutorService newSingleThreadExecutor(ThreadFactory factory) { return newFixedThreadPool(1, factory); }
    public static java.util.concurrent.ScheduledExecutorService newScheduledThreadPool(int threads) {
        return newScheduledThreadPool(threads, defaultThreadFactory());
    }
    public static java.util.concurrent.ScheduledExecutorService newScheduledThreadPool(int threads, ThreadFactory factory) {
        return new ScheduledThreadPoolExecutor(threads, factory);
    }
    public static java.util.concurrent.ScheduledExecutorService newSingleThreadScheduledExecutor() {
        return newScheduledThreadPool(1);
    }
    public static java.util.concurrent.ScheduledExecutorService newSingleThreadScheduledExecutor(ThreadFactory factory) {
        return newScheduledThreadPool(1, factory);
    }
    public static ExecutorService newCachedThreadPool() { return newCachedThreadPool(defaultThreadFactory()); }
    public static ExecutorService newCachedThreadPool(ThreadFactory factory) {
        // Dynamic logical parallelism remains bounded by the original host task
        // and queue ceilings, without introducing a second product-wide cap.
        return new ManagedExecutor(Integer.MAX_VALUE, factory, true);
    }
    static java.util.concurrent.ScheduledExecutorService newTimeoutScheduler() {
        var pool = new ScheduledThreadPoolExecutor(1);
        pool.setRemoveOnCancelPolicy(true);
        return pool;
    }

    static ExecutorService newDefaultAsyncPool() {
        // The activation-owned default facility grows lazily under the host's
        // original task/queue ceilings and retires its workers at root drain.
        // Untimed idle waits leave finite timer slots for application waits.
        return new ManagedExecutor(Integer.MAX_VALUE, defaultThreadFactory(), true, false);
    }
    public static ThreadFactory defaultThreadFactory() {
        String prefix = "pool-" + nextPool.incrementAndGet() + "-thread-";
        return new ThreadFactory() {
            private final AtomicInteger nextThread = new AtomicInteger();
            @Override public Thread newThread(Runnable task) {
                Thread thread = new Thread(task, prefix + nextThread.incrementAndGet());
                thread.setDaemon(false);
                thread.setPriority(Thread.NORM_PRIORITY);
                return thread;
            }
        };
    }
    public static <T> Callable<T> callable(Runnable task, T result) {
        Objects.requireNonNull(task);
        return () -> { task.run(); return result; };
    }
    public static Callable<Object> callable(Runnable task) { return callable(task, null); }
}
