package dev.latent.guest.tls.ssl;

import dev.latent.guest.tls.ClientFactory;
import java.io.IOException;
import java.net.Socket;
import javax.net.SocketFactory;

public abstract class SSLSocketFactory extends SocketFactory {
    private static final SocketFactory DEFAULT = new ClientFactory();
    protected SSLSocketFactory() { }
    public static SocketFactory getDefault() { return DEFAULT; }
    public abstract String[] getDefaultCipherSuites();
    public abstract String[] getSupportedCipherSuites();
    public abstract Socket createSocket(Socket socket, String host, int port, boolean autoClose) throws IOException;
}
