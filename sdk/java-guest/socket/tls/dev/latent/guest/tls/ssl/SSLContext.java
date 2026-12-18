package dev.latent.guest.tls.ssl;

/** Custom trust stores cannot replace the guest's pinned TLS configuration. */
public abstract class SSLContext {
    private SSLContext() {}

    public static javax.net.ssl.SSLContext getInstance(String protocol) throws java.security.NoSuchAlgorithmException {
        throw new java.security.NoSuchAlgorithmException(protocol);
    }

    public abstract javax.net.ssl.SSLSocketFactory getSocketFactory();
    public abstract void init(javax.net.ssl.KeyManager[] keys, javax.net.ssl.TrustManager[] trust,
            java.security.SecureRandom random);
}
