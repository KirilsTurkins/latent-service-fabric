package dev.latent.guest.tls.ssl;

public interface HandshakeCompletedListener extends java.util.EventListener {
    void handshakeCompleted(javax.net.ssl.HandshakeCompletedEvent event);
}
