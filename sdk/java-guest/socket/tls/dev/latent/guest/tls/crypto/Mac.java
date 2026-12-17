package dev.latent.guest.tls.crypto;

public abstract class Mac {
    private Mac() {}

    public static javax.crypto.Mac getInstance(String algorithm) throws java.security.NoSuchAlgorithmException {
        throw new java.security.NoSuchAlgorithmException(algorithm);
    }

    public abstract void init(java.security.Key key);
    public abstract byte[] doFinal(byte[] input);
}
