package dev.latent.guest.tls.cert;

public abstract class CertificateFactory {
    private CertificateFactory() {}

    public static java.security.cert.CertificateFactory getInstance(String type)
            throws java.security.cert.CertificateException {
        throw new java.security.cert.CertificateException(type);
    }

    public abstract java.security.cert.Certificate generateCertificate(java.io.InputStream input);
}
