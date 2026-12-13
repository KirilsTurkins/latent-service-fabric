package dev.latent.app;

import jakarta.mail.Session;
import jakarta.mail.Transport;
import java.util.Properties;
import org.eclipse.angus.mail.smtp.SMTPTransport;

/** Ordinary public client, with no custom socket factory, executor or provider registry. */
public final class OutsideMail {
    private OutsideMail() {}

    public static String submit(int port) throws Exception {
        Properties p = new Properties();
        p.setProperty("mail.smtp.localhost", "client.example.test");
        p.setProperty("mail.smtp.connectiontimeout", "3000");
        p.setProperty("mail.smtp.timeout", "3000");
        p.setProperty("mail.smtp.writetimeout", "3000");
        Session session = Session.getInstance(p);
        try (Transport transport = new SMTPTransport(session, null)) {
            transport.connect("127.0.0.1", port, null, null);
            if (!transport.isConnected()) throw new IllegalStateException("lost SMTP connection");
            return "connected";
        }
    }

    public static void main(String[] args) throws Exception {
        System.out.println(submit(Integer.parseInt(args[0])));
    }
}
