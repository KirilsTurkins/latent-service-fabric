package dev.latent.app;

import dev.latent.guest.Result;
import java.lang.ref.WeakReference;

public final class Capsule {
    private static int runs;
    private static int invocations;

    private static final class Worker extends Thread {
        final byte[] payload = new byte[65536];

        public void run() {
            payload[0] = 42;
            runs++;
        }
    }

    private static WeakReference<?>[] joined() throws InterruptedException {
        Worker worker = new Worker();
        WeakReference<?>[] observed = {new WeakReference<>(worker), new WeakReference<>(worker.payload)};
        if (worker.isAlive()) throw new IllegalStateException("new worker reported alive");
        worker.start();
        worker.join();
        worker.join();
        if (worker.isAlive() || runs != 1 || worker.payload[0] != 42)
            throw new IllegalStateException("joined worker state");
        try {
            worker.start();
            throw new IllegalStateException("completed worker was restarted");
        } catch (IllegalThreadStateException expected) { }
        return observed;
    }

    private static WeakReference<Object> discarded() {
        Object object = new Object();
        WeakReference<Object> reference = new WeakReference<>(object);
        if (reference.get() != object) throw new IllegalStateException("missing control referent");
        return reference;
    }

    public Result<String, String> greet(String mode) {
        if (++invocations != 1 || runs != 0) return Result.err("stale worker state");
        if (mode.equals("fresh")) return Result.ok("threads|fresh=1");
        if (!mode.equals("gc")) return Result.err("unknown mode");
        try {
            WeakReference<?>[] observed = joined();
            // The join notification may still be calling its resumed Fiber.
            // Collect on a later timer turn, after that callback has returned.
            Thread.sleep(1);
            WeakReference<Object> control = discarded();
            System.gc();
            if (control.get() != null) return Result.err("reference collection did not occur");
            String worker = observed[0].get() == null ? "released" : "retained";
            String payload = observed[1].get() == null ? "released" : "retained";
            return Result.ok("threads|runs=" + runs + "|restart=rejected|worker=" + worker + "|payload=" + payload);
        } catch (InterruptedException stopped) {
            Thread.currentThread().interrupt();
            return Result.err("join interrupted");
        }
    }
}
