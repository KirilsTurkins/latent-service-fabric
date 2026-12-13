package dev.latent.guest.socket.net;

/** Connection failure reported through the standard SocketException hierarchy. */
public class ConnectException extends java.net.SocketException {
    private static final long serialVersionUID = 3831404271622369215L;
    public ConnectException() { }
    public ConnectException(String message) { super(message); }
}
