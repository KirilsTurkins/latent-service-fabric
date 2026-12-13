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
            String text = "From: sender@example.test\r\nTo: receiver@example.test\r\n"
                    + "Subject: Guest mail\r\nMessage-ID: <guest@example.test>\r\n"
                    + "Content-Type: text/plain; charset=us-ascii\r\n\r\nHello\r\n.dot\r\n";
            var message = new jakarta.mail.internet.MimeMessage(session, new java.io.ByteArrayInputStream(
                    text.getBytes(java.nio.charset.StandardCharsets.US_ASCII)));
            transport.sendMessage(message, new jakarta.mail.Address[] {
                    new jakarta.mail.internet.InternetAddress("receiver@example.test") });
            return "delivered";
        }
    }

    public static void main(String[] args) throws Exception {
        System.out.println(submit(Integer.parseInt(args[0])));
    }
}
