package dev.latent.guest.tls.ssl;

public class SSLParameters {
    private String[] suites, protocols;
    private String identity;
    private boolean need, want;
    public SSLParameters() { }
    public SSLParameters(String[] suites) { setCipherSuites(suites); }
    public SSLParameters(String[] suites, String[] protocols) {
        setCipherSuites(suites);
        setProtocols(protocols);
    }
    public String[] getCipherSuites() { return suites == null ? null : suites.clone(); }
    public String[] getProtocols() { return protocols == null ? null : protocols.clone(); }
    public void setCipherSuites(String[] value) { suites = value == null ? null : value.clone(); }
    public void setProtocols(String[] value) { protocols = value == null ? null : value.clone(); }
    public void setEndpointIdentificationAlgorithm(String value) { identity = value; }
    public String getEndpointIdentificationAlgorithm() { return identity; }
    public void setNeedClientAuth(boolean value) { need = value; want = false; }
    public boolean getNeedClientAuth() { return need; }
    public void setWantClientAuth(boolean value) { want = value; need = false; }
    public boolean getWantClientAuth() { return want; }
    // No explicit SNI override. The guest TLS implementation uses the approved peer name.
    public java.util.List<javax.net.ssl.SNIServerName> getServerNames() { return null; }
}
