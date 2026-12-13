package dev.latent.guest.tls.cert;

public abstract class Certificate {
    public abstract byte[] getEncoded();
    public abstract String getType();
}
