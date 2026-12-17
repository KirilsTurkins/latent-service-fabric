package dev.latent.guest.tls.compiler;

import org.teavm.extension.spi.substitution.SubstitutionPolicy;
import org.teavm.extension.spi.substitution.SubstitutionSink;

public final class TlsSubstitution implements SubstitutionPolicy {
    @Override public void contribute(SubstitutionSink sink) {
        sink.selectClasses(name -> name.equals("javax.net.ssl.SSLSocketFactory")
                || name.equals("javax.net.ssl.SSLSocket") || name.equals("javax.net.ssl.SSLSession")
                || name.equals("javax.net.ssl.SSLParameters")
                || name.equals("javax.net.ssl.HostnameVerifier") || name.equals("javax.net.ssl.SSLContext")
                || name.equals("javax.net.ssl.TrustManager") || name.equals("javax.net.ssl.X509TrustManager")
                || name.equals("javax.net.ssl.TrustManagerFactory")
                || name.equals("javax.net.ssl.SSLException") || name.equals("javax.net.ssl.SSLHandshakeException")
                || name.equals("javax.net.ssl.SSLPeerUnverifiedException")
                || name.equals("javax.net.ssl.HandshakeCompletedEvent")
                || name.equals("javax.net.ssl.HandshakeCompletedListener"))
            .replacePackage("javax.net.ssl", "dev.latent.guest.tls.ssl").dontFallbackWhenNoSubstitution();
        // Optional discovery paths must fail before any key material or external provider is used.
        sink.selectClasses(name -> name.equals("java.nio.channels.SocketChannel"))
            .replacePackage("java.nio.channels", "dev.latent.guest.tls.channels").dontFallbackWhenNoSubstitution();
        sink.selectClasses(name -> name.equals("java.security.MessageDigest")
                || name.equals("java.security.KeyException") || name.equals("java.security.InvalidKeyException"))
            .replacePackage("java.security", "dev.latent.guest.tls.security").dontFallbackWhenNoSubstitution();
        sink.selectClasses(name -> name.equals("javax.crypto.Mac") || name.equals("javax.crypto.Cipher")
                || name.equals("javax.crypto.SecretKeyFactory") || name.equals("javax.crypto.NoSuchPaddingException"))
            .replacePackage("javax.crypto", "dev.latent.guest.tls.crypto").dontFallbackWhenNoSubstitution();
        sink.selectClasses(name -> name.equals("javax.crypto.spec.SecretKeySpec") || name.equals("javax.crypto.spec.DESKeySpec"))
            .replacePackage("javax.crypto.spec", "dev.latent.guest.tls.spec").dontFallbackWhenNoSubstitution();
        sink.selectClasses(name -> name.equals("java.security.cert.Certificate") || name.equals("java.security.cert.CertificateFactory")
                || name.equals("java.security.cert.CertificateException") || name.equals("java.security.cert.X509Certificate")
                || name.equals("java.security.cert.CertificateParsingException"))
            .replacePackage("java.security.cert", "dev.latent.guest.tls.cert").dontFallbackWhenNoSubstitution();
        sink.selectClasses(name -> name.equals("javax.security.auth.x500.X500Principal"))
            .replacePackage("javax.security.auth.x500", "dev.latent.guest.tls.principal").dontFallbackWhenNoSubstitution();
    }
}
