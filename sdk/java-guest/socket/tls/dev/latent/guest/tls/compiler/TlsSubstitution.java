package dev.latent.guest.tls.compiler;

import org.teavm.extension.spi.substitution.SubstitutionPolicy;
import org.teavm.extension.spi.substitution.SubstitutionSink;

public final class TlsSubstitution implements SubstitutionPolicy {
    @Override public void contribute(SubstitutionSink sink) {
        sink.selectClasses(name -> name.equals("javax.net.ssl.SSLSocketFactory")
                || name.equals("javax.net.ssl.SSLSocket") || name.equals("javax.net.ssl.SSLSession")
                || name.equals("javax.net.ssl.SSLParameters")
                || name.equals("javax.net.ssl.SSLException") || name.equals("javax.net.ssl.SSLHandshakeException")
                || name.equals("javax.net.ssl.SSLPeerUnverifiedException")
                || name.equals("javax.net.ssl.HandshakeCompletedEvent")
                || name.equals("javax.net.ssl.HandshakeCompletedListener"))
            .replacePackage("javax.net.ssl", "dev.latent.guest.tls.ssl").dontFallbackWhenNoSubstitution();
    }
}
