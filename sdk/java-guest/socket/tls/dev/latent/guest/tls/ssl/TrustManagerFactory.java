package dev.latent.guest.tls.ssl;

public abstract class TrustManagerFactory {
    private TrustManagerFactory() {}

    public static javax.net.ssl.TrustManagerFactory getInstance(String algorithm)
            throws java.security.NoSuchAlgorithmException {
        throw new java.security.NoSuchAlgorithmException(algorithm);
    }

    public abstract void init(java.security.KeyStore store);
    public abstract javax.net.ssl.TrustManager[] getTrustManagers();
}
