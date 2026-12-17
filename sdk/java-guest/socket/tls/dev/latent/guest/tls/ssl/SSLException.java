package dev.latent.guest.tls.ssl;

public class SSLException extends java.io.IOException {
    public SSLException(String reason) { super(reason); }
    public SSLException(String reason, Throwable cause) { super(reason, cause); }
    public SSLException(Throwable cause) { super(cause); }
}
