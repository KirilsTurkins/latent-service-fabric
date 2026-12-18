package dev.latent.guest.tls;

import java.io.ByteArrayInputStream;
import java.security.Principal;
import java.security.cert.Certificate;
import java.security.cert.CertificateException;
import java.security.cert.CertificateFactory;
import java.security.cert.X509Certificate;
import java.util.ArrayList;
import java.util.HashMap;
import javax.net.ssl.SSLException;
import javax.net.ssl.SSLPeerUnverifiedException;
import javax.net.ssl.SSLSession;
import javax.net.ssl.SSLSessionContext;
import org.teavm.interop.Address;

final class ClientSession implements SSLSession {
    private final String peer, protocol, cipher;
    private final int port;
    private final long created;
    private final byte[][] chain;
    private final HashMap<String, Object> values = new HashMap<>();
    private boolean valid;

    ClientSession(String peer, int port) {
        this.peer = peer;
        this.port = port;
        created = 0;
        protocol = "NONE";
        cipher = "SSL_NULL_WITH_NULL_NULL";
        chain = new byte[0][];
    }

    ClientSession(Address client, String peer, int port) throws SSLException {
        this.peer = peer;
        this.port = port;
        created = System.currentTimeMillis();
        int version = GuestTls.version(client);
        if (version != 0x303 && version != 0x304) throw new SSLException("Unexpected negotiated TLS version");
        protocol = version == 0x304 ? "TLSv1.3" : "TLSv1.2";
        cipher = GuestTls.suiteName(GuestTls.cipher(client));
        ArrayList<byte[]> certificates = new ArrayList<>();
        for (int i = 0; i < 16; i++) {
            int length = GuestTls.peerDer(client, i, Address.fromInt(0), 0);
            if (length == 0) break;
            if (length < 0 || length > 65536) throw new SSLException("Invalid peer certificate");
            byte[] data = new byte[length];
            if (GuestTls.peerDer(client, i, Address.ofData(data), length) != length)
                throw new SSLException("Peer certificate changed during handshake");
            certificates.add(data);
        }
        if (certificates.isEmpty()) throw new SSLException("Authenticated peer did not supply a certificate");
        chain = certificates.toArray(new byte[0][]);
        valid = true;
    }

    @Override public String getProtocol() { return protocol; }
    @Override public String getCipherSuite() { return cipher; }
    @Override public String getPeerHost() { return peer; }
    @Override public int getPeerPort() { return port; }
    @Override public int getPacketBufferSize() { return GuestTls.WINDOW + 2048; }
    @Override public int getApplicationBufferSize() { return GuestTls.WINDOW; }
    @Override public long getCreationTime() { return created; }
    @Override public long getLastAccessedTime() { return created; }
    @Override public byte[] getId() { return new byte[0]; }
    @Override public boolean isValid() { return valid; }
    @Override public void invalidate() { valid = false; }
    @Override public SSLSessionContext getSessionContext() { return null; }
    @Override public Certificate[] getPeerCertificates() throws SSLPeerUnverifiedException {
        if (chain.length == 0) throw new SSLPeerUnverifiedException("No authenticated peer");
        try {
            CertificateFactory factory = CertificateFactory.getInstance("X.509");
            Certificate[] certificates = new Certificate[chain.length];
            for (int i = 0; i < chain.length; i++)
                certificates[i] = factory.generateCertificate(new ByteArrayInputStream(chain[i]));
            return certificates;
        } catch (CertificateException error) {
            SSLPeerUnverifiedException failure = new SSLPeerUnverifiedException("Cannot decode peer certificate");
            failure.initCause(error);
            throw failure;
        }
    }
    @Override public Principal getPeerPrincipal() throws SSLPeerUnverifiedException {
        return ((X509Certificate)getPeerCertificates()[0]).getSubjectX500Principal();
    }
    @Override public Certificate[] getLocalCertificates() { return null; }
    @Override public Principal getLocalPrincipal() { return null; }
    @Override public void putValue(String key, Object value) {
        if (key == null || value == null) throw new IllegalArgumentException();
        values.put(key, value);
    }
    @Override public Object getValue(String key) {
        if (key == null) throw new IllegalArgumentException();
        return values.get(key);
    }
    @Override public void removeValue(String key) {
        if (key == null) throw new IllegalArgumentException();
        values.remove(key);
    }
    @Override public String[] getValueNames() { return values.keySet().toArray(new String[0]); }
}
