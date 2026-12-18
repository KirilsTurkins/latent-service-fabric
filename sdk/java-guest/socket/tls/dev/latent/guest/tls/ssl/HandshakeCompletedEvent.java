package dev.latent.guest.tls.ssl;

import java.security.Principal;
import java.security.cert.Certificate;
import javax.net.ssl.SSLPeerUnverifiedException;
import javax.net.ssl.SSLSession;
import javax.net.ssl.SSLSocket;

public class HandshakeCompletedEvent extends java.util.EventObject {
    private final SSLSession session;
    public HandshakeCompletedEvent(SSLSocket socket, SSLSession session) { super(socket); this.session = session; }
    public SSLSession getSession() { return session; }
    public SSLSocket getSocket() { return (SSLSocket)getSource(); }
    public String getCipherSuite() { return session.getCipherSuite(); }
    public Certificate[] getLocalCertificates() { return session.getLocalCertificates(); }
    public Certificate[] getPeerCertificates() throws SSLPeerUnverifiedException { return session.getPeerCertificates(); }
    public Principal getPeerPrincipal() throws SSLPeerUnverifiedException { return session.getPeerPrincipal(); }
    public Principal getLocalPrincipal() { return session.getLocalPrincipal(); }
}
