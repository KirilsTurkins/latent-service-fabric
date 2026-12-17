package dev.latent.guest.tls.ssl;

import java.io.IOException;
import javax.net.ssl.HandshakeCompletedListener;
import javax.net.ssl.SSLSession;

public abstract class SSLSocket extends java.net.Socket {
    protected SSLSocket() { }
    public abstract String[] getSupportedCipherSuites();
    public abstract String[] getEnabledCipherSuites();
    public abstract void setEnabledCipherSuites(String[] names);
    public abstract String[] getSupportedProtocols();
    public abstract String[] getEnabledProtocols();
    public abstract void setEnabledProtocols(String[] names);
    public javax.net.ssl.SSLParameters getSSLParameters() {
        javax.net.ssl.SSLParameters params = new javax.net.ssl.SSLParameters(getEnabledCipherSuites(), getEnabledProtocols());
        params.setEndpointIdentificationAlgorithm("HTTPS");
        return params;
    }
    public void setSSLParameters(javax.net.ssl.SSLParameters params) {
        String identity = params.getEndpointIdentificationAlgorithm();
        if (identity != null && !identity.equalsIgnoreCase("HTTPS"))
            throw new IllegalArgumentException("The selected profile verifies the TLS server hostname");
        if (params.getCipherSuites() != null) setEnabledCipherSuites(params.getCipherSuites());
        if (params.getProtocols() != null) setEnabledProtocols(params.getProtocols());
        setNeedClientAuth(params.getNeedClientAuth());
        setWantClientAuth(params.getWantClientAuth());
    }
    public abstract SSLSession getSession();
    public abstract void startHandshake() throws IOException;
    public abstract void addHandshakeCompletedListener(HandshakeCompletedListener listener);
    public abstract void removeHandshakeCompletedListener(HandshakeCompletedListener listener);
    public abstract boolean getUseClientMode();
    public abstract void setUseClientMode(boolean enabled);
    public abstract boolean getNeedClientAuth();
    public abstract void setNeedClientAuth(boolean enabled);
    public abstract boolean getWantClientAuth();
    public abstract void setWantClientAuth(boolean enabled);
    public abstract boolean getEnableSessionCreation();
    public abstract void setEnableSessionCreation(boolean enabled);
}
