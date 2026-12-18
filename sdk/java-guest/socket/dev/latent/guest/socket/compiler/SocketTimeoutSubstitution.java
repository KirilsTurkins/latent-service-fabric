package dev.latent.guest.socket.compiler;

import org.teavm.extension.spi.substitution.SubstitutionPolicy;
import org.teavm.extension.spi.substitution.SubstitutionSink;

/** Share the original standard timeout identity with the HTTP adapter. */
public final class SocketTimeoutSubstitution implements SubstitutionPolicy {
    @Override public void contribute(SubstitutionSink sink) {
        sink.selectClasses(name -> name.equals("java.net.SocketTimeoutException")
                || name.equals("java.net.Proxy") || name.equals("java.net.Proxy$Type"))
            .replacePackage("java.net", "dev.latent.guest.client.net")
            .dontFallbackWhenNoSubstitution();
    }
}
