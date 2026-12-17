package dev.latent.guest.socket.compiler;

import org.teavm.extension.spi.substitution.SubstitutionPolicy;
import org.teavm.extension.spi.substitution.SubstitutionSink;

/** The selected WIT surface provides only the finite ordinary TCP API. */
public final class SocketSubstitution implements SubstitutionPolicy {
    @Override public void contribute(SubstitutionSink sink) {
        sink.selectClasses(name -> name.equals("java.net.Socket") || name.equals("java.net.SocketException")
                || name.equals("java.net.InetAddress") || name.equals("java.net.UnknownHostException")
                || name.equals("java.net.ConnectException"))
            .replacePackage("java.net", "dev.latent.guest.socket.net")
            .dontFallbackWhenNoSubstitution();
        sink.selectClasses(name -> name.equals("javax.net.SocketFactory") || name.equals("javax.net.ServerSocketFactory"))
            .replacePackage("javax.net", "dev.latent.guest.socket.factory")
            .dontFallbackWhenNoSubstitution();
    }
}
