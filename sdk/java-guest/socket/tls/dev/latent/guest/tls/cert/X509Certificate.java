package dev.latent.guest.tls.cert;

public abstract class X509Certificate extends Certificate {
    public abstract java.util.Collection<java.util.List<?>> getSubjectAlternativeNames();
    public abstract javax.security.auth.x500.X500Principal getSubjectX500Principal();
}
