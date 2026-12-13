package dev.latent.guest.tls.security;

public abstract class MessageDigest {
    private MessageDigest() {}

    public static java.security.MessageDigest getInstance(String algorithm)
            throws java.security.NoSuchAlgorithmException {
        throw new java.security.NoSuchAlgorithmException(algorithm);
    }

    public abstract byte[] digest();
    public abstract byte[] digest(byte[] input);
    public abstract void update(byte[] input);
}
