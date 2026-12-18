package dev.latent.guest.tls.security;

public class InvalidKeyException extends KeyException {
    public InvalidKeyException() {}
    public InvalidKeyException(String message) { super(message); }
}
