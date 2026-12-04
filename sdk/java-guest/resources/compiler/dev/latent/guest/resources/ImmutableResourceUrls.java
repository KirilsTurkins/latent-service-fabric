package dev.latent.guest.resources;

import java.io.FileNotFoundException;
import java.io.IOException;
import java.io.InputStream;
import java.net.URL;
import java.net.URLConnection;
import java.net.URLStreamHandler;
import java.util.Enumeration;
import java.util.NoSuchElementException;
import java.util.Objects;

/** URLs for immutable entries owned by the captured application classpath. */
public final class ImmutableResourceUrls {
    private static final String PROTOCOL = "lsf-resource";

    private ImmutableResourceUrls() {}

    public static Enumeration<URL> system(String name) throws IOException {
        return ClassLoader.getSystemClassLoader().getResources(name);
    }

    public static Enumeration<URL> lookup(ClassLoader loader, String name) throws IOException {
        Objects.requireNonNull(name);
        if (loader != ClassLoader.getSystemClassLoader()) {
            throw new UnsupportedOperationException("resource enumeration requires the captured system class loader");
        }
        int index = ImmutableResources.index(name);
        URL result = null;
        if (index >= 0) {
            String path = "/entry/" + index;
            result = new URL(PROTOCOL, "", -1, path, new Handler(name, path));
        }
        return new Entry(result);
    }

    private static final class Entry implements Enumeration<URL> {
        private URL next;

        Entry(URL next) {
            this.next = next;
        }

        @Override public boolean hasMoreElements() {
            return next != null;
        }

        @Override public URL nextElement() {
            if (next == null) throw new NoSuchElementException();
            URL result = next;
            next = null;
            return result;
        }
    }

    private static final class Handler extends URLStreamHandler {
        private final String name;
        private final String path;

        Handler(String name, String path) {
            this.name = name;
            this.path = path;
        }

        @Override protected URLConnection openConnection(URL url) throws IOException {
            if (!PROTOCOL.equals(url.getProtocol()) || !path.equals(url.getFile())
                    || !"".equals(url.getHost()) || url.getPort() != -1) {
                throw new FileNotFoundException();
            }
            return new URLConnection(url) {
                @Override public void connect() {
                    connected = true;
                }

                @Override public InputStream getInputStream() {
                    connect();
                    return ImmutableResources.open(name);
                }
            };
        }
    }
}
