package dev.latent.guest.tls.crypto;

public abstract class SecretKeyFactory {
    private SecretKeyFactory() {}

    public static javax.crypto.SecretKeyFactory getInstance(String algorithm)
            throws java.security.NoSuchAlgorithmException {
        throw new java.security.NoSuchAlgorithmException(algorithm);
    }

    public abstract javax.crypto.SecretKey generateSecret(java.security.spec.KeySpec spec);
}
