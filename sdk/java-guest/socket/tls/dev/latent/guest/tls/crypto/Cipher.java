package dev.latent.guest.tls.crypto;

public abstract class Cipher {
    private Cipher() {}

    public static javax.crypto.Cipher getInstance(String transformation)
            throws java.security.NoSuchAlgorithmException {
        throw new java.security.NoSuchAlgorithmException(transformation);
    }

    public abstract void init(int operation, java.security.Key key);
    public abstract byte[] doFinal(byte[] input);
    public abstract byte[] doFinal(byte[] input, int start, int count);
}
