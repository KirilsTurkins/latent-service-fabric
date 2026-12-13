package dev.latent.guest.runtime.lang;

public class ExceptionInInitializerError extends LinkageError {
    public ExceptionInInitializerError() { initCause(null); }
    public ExceptionInInitializerError(String message) { super(message); initCause(null); }
    public ExceptionInInitializerError(Throwable error) { initCause(error); }
    public Throwable getException() { return getCause(); }
}
