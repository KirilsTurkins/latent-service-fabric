package dev.latent.guest.tls.ssl;

public interface HostnameVerifier {
    boolean verify(String name, javax.net.ssl.SSLSession session);
}
