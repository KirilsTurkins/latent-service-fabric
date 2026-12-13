package dev.latent.guest.tls.ssl;

public interface X509TrustManager extends TrustManager {
    void checkClientTrusted(java.security.cert.X509Certificate[] chain, String authType)
            throws java.security.cert.CertificateException;
    void checkServerTrusted(java.security.cert.X509Certificate[] chain, String authType)
            throws java.security.cert.CertificateException;
    java.security.cert.X509Certificate[] getAcceptedIssuers();
}
