package example.tls;

public final class Reference {
    public static void main(String[] args) throws Exception {
        try {
            System.out.println(ClientExchange.run(args[0], args[1], args[2], Integer.parseInt(args[3])));
        } catch (javax.net.ssl.SSLHandshakeException error) {
            System.out.println("TLS peer rejected");
        }
    }
}
