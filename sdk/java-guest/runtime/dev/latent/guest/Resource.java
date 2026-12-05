package dev.latent.guest;

/** Canonical owned resource. No finalizer, background work or automatic retry. */
public abstract class Resource implements AutoCloseable {
    private final int handle;
    private final int destructor;
    private final int borrowLimit;
    private boolean closed;
    private int borrows;
    protected Resource(int handle, int destructor) { this(handle, destructor, 1); }
    protected Resource(int handle, int destructor, int borrowLimit) {
        if (borrowLimit < 1 || borrowLimit > 2) throw new IllegalArgumentException("invalid resource borrow limit");
        this.handle = handle;
        this.destructor = destructor;
        this.borrowLimit = borrowLimit;
    }
    final synchronized int borrow() {
        if (closed || borrows == borrowLimit) throw new IllegalStateException("resource is closed or already borrowed");
        ++borrows;
        return handle;
    }
    final synchronized void releaseBorrow() {
        if (borrows == 0 || closed) throw new IllegalStateException("invalid resource borrow release");
        --borrows;
    }
    final synchronized int consume() {
        if (closed || borrows != 0) throw new IllegalStateException("resource is closed or borrowed");
        closed = true;
        return handle;
    }
    @Override public final void close() {
        int owned;
        synchronized (this) {
            if (closed) return;
            owned = consume();
        }
        try (Wire.Writer arguments = new Wire.Writer()) {
            arguments.integer(owned, 4);
            try (Wire.Reader result = arguments.call(destructor)) { result.finish(); }
        }
    }
}
