package dev.latent.guest.tls;

import org.teavm.interop.Address;
import org.teavm.interop.Import;

final class GuestTls {
    static final int WINDOW = 16384;
    static final int HANDSHAKE = 0, READ = 1, WRITE = 2, CLOSE = 3;
    static final int DONE = 0, NEED_INPUT = 1, NEED_OUTPUT = 2, PEER_CLOSED = 3;
    private static final String[] SUITES = {
        "TLS_AES_128_GCM_SHA256", "TLS_AES_256_GCM_SHA384",
        "TLS_ECDHE_ECDSA_WITH_AES_128_GCM_SHA256", "TLS_ECDHE_ECDSA_WITH_AES_256_GCM_SHA384",
        "TLS_ECDHE_RSA_WITH_AES_128_GCM_SHA256", "TLS_ECDHE_RSA_WITH_AES_256_GCM_SHA384"
    };
    private static final int[] CODES = {0x1301, 0x1302, 0xc02b, 0xc02c, 0xc02f, 0xc030};
    private GuestTls() { }
    static String[] suites() { return SUITES.clone(); }
    static String[] protocols() { return new String[] {"TLSv1.2", "TLSv1.3"}; }
    static int index(String value, String[] choices) {
        for (int i = 0; i < choices.length; i++) if (choices[i].equals(value)) return i;
        throw new IllegalArgumentException("Unsupported TLS option: " + value);
    }
    static int[] suiteCodes(String[] names) {
        int[] codes = new int[names.length];
        for (int i = 0; i < names.length; i++) codes[i] = CODES[index(names[i], SUITES)];
        return codes;
    }
    static String suiteName(int id) {
        for (int i = 0; i < CODES.length; i++) if (CODES[i] == id) return SUITES[i];
        return "SSL_NULL_WITH_NULL_NULL";
    }
    @Import(name = "lsf_java_tls_new") static native Address open(Address host, int size, int versions, Address suites, int count);
    @Import(name = "lsf_java_tls_queue") static native int queue(Address client, Address data, int size);
    @Import(name = "lsf_java_tls_step") static native int step(Address client, int operation, Address input,
        int length, int eof, Address output, int capacity, Address plain, int limit, Address progress);
    @Import(name = "lsf_java_tls_free") static native void free(Address client);
    @Import(name = "lsf_java_tls_version") static native int version(Address client);
    @Import(name = "lsf_java_tls_cipher") static native int cipher(Address client);
    @Import(name = "lsf_java_tls_peer_der") static native int peerDer(Address client, int index, Address buffer, int size);
}
