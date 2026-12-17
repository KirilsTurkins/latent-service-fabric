package example.tls;

import java.io.EOFException;
import java.io.IOException;
import java.io.InputStream;
import java.net.Socket;
import java.nio.charset.StandardCharsets;
import javax.net.ssl.SSLSocket;
import javax.net.ssl.SSLSocketFactory;

/** One public JSSE exchange, shared by the stock JVM and component guest. */
public final class ClientExchange {
    private static String line(InputStream in) throws IOException {
        StringBuilder text = new StringBuilder();
        while (text.length() <= 64) {
            int c = in.read();
            if (c < 0) throw new EOFException("Peer closed before the line ended");
            if (c == 10) return text.toString();
            text.append((char)c);
        }
        throw new IOException("Reply exceeded 64 bytes");
    }

    public static String run(String mode, String destination, String peer, int port) throws IOException {
        SSLSocketFactory factory = (SSLSocketFactory)SSLSocketFactory.getDefault();
        if (mode.equals("direct")) {
            try (SSLSocket socket = (SSLSocket)factory.createSocket(destination, port)) {
                return exchange(socket, "TLSv1.3");
            }
        }
        try (Socket tcp = new Socket(destination, port)) {
            tcp.getOutputStream().write("STARTTLS\n".getBytes(StandardCharsets.US_ASCII));
            if (!line(tcp.getInputStream()).equals("OK")) throw new IOException("Peer declined TLS");
            try (SSLSocket socket = (SSLSocket)factory.createSocket(tcp, peer, port, false)) {
                return exchange(socket, "TLSv1.2");
            }
        }
    }

    private static String exchange(SSLSocket socket, String protocol) throws IOException {
        javax.net.ssl.SSLParameters params = socket.getSSLParameters();
        params.setProtocols(new String[] {protocol});
        params.setEndpointIdentificationAlgorithm("HTTPS");
        socket.setSSLParameters(params);
        socket.startHandshake();
        socket.getOutputStream().write("ping\n".getBytes(StandardCharsets.US_ASCII));
        String reply = line(socket.getInputStream());
        return socket.getSession().getProtocol() + ":" + reply;
    }
}
