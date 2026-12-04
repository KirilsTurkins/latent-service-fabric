package dev.latent.guest.socket.compiler;

import org.teavm.extension.spi.substitution.SubstitutionPolicy;
import org.teavm.extension.spi.substitution.SubstitutionSink;

/** Address substitutions for a standalone socket project without an HTTP address provider. */
public final class SocketAddressSubstitution implements SubstitutionPolicy {
    @Override public void contribute(SubstitutionSink sink) {
        sink.selectClasses(name -> name.equals("java.net.SocketAddress") || name.equals("java.net.InetSocketAddress"))
            .replacePackage("java.net", "dev.latent.guest.client.net")
            .dontFallbackWhenNoSubstitution();
    }
}
