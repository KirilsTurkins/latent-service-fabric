package dev.latent.guest.tls.ssl;

import java.security.Principal;
import java.security.cert.Certificate;
import javax.net.ssl.SSLPeerUnverifiedException;

public interface SSLSession {
    String getCipherSuite();
    String getProtocol();
    String getPeerHost();
    int getPeerPort();
    int getApplicationBufferSize();
    int getPacketBufferSize();
    Certificate[] getPeerCertificates() throws SSLPeerUnverifiedException;
    Certificate[] getLocalCertificates();
    Principal getPeerPrincipal() throws SSLPeerUnverifiedException;
    Principal getLocalPrincipal();
    long getCreationTime();
    long getLastAccessedTime();
    boolean isValid();
    void invalidate();
}
