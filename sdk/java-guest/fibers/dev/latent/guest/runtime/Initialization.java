package dev.latent.guest.runtime;

import java.util.IdentityHashMap;

/** One coordination record per used dependency class in this Store. */
public final class Initialization {
    private static final IdentityHashMap<Class<?>, Initialization> states = new IdentityHashMap<>();
    private Thread owner;
    private Throwable failure;
    private boolean complete;

    private Initialization() {}

    private static Initialization state(Class<?> type) {
        synchronized (states) {
            Initialization entry = states.get(type);
            if (entry == null) {
                entry = new Initialization();
                states.put(type, entry);
            }
            return entry;
        }
    }

    private boolean enter() {
        boolean interrupted = false;
        Thread thread = Thread.currentThread();
        synchronized (this) {
            while (owner != null && owner != thread) {
                try {
                    wait();
                } catch (InterruptedException retry) {
                    interrupted = true;
                }
            }
            if (interrupted) thread.interrupt();
            if (failure != null) {
                NoClassDefFoundError error = new NoClassDefFoundError("class initialization failed");
                error.initCause(failure);
                throw error;
            }
            if (complete || owner == thread) return false;
            owner = thread;
            return true;
        }
    }

    private void finish(Throwable error) {
        synchronized (this) {
            failure = error;
            complete = true;
            owner = null;
            notifyAll();
        }
    }

    /** The compiler copies this body and binds both the class literal and the direct call. */
    public static void initialize() {
        Initialization gate = state(Initialization.class);
        if (!gate.enter()) return;
        try {
            body();
        } catch (Throwable failure) {
            gate.finish(failure);
            if (failure instanceof Error error) throw error;
            throw new ExceptionInInitializerError(failure);
        }
        gate.finish(null);
    }

    private static void body() { throw new IllegalStateException("unbound initialization template"); }
}
