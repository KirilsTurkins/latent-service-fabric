package dev.latent.app;

import java.io.IOException;
import java.io.InputStream;
import java.net.Socket;
import java.net.SocketException;
import java.net.SocketTimeoutException;

public final class QueuedSocketReads {
    private QueuedSocketReads() {}

    private static final class Reader implements Runnable {
        private final InputStream input;
        private final Thread thread = new Thread(this);
        private boolean started;
        private int value;
        private IOException failure;

        Reader(InputStream input) { this.input = input; }

        void start() throws InterruptedException {
            thread.start();
            synchronized (this) {
                while (!started) wait();
            }
        }

        @Override public void run() {
            synchronized (this) {
                started = true;
                notifyAll();
            }
            try { value = input.read(); }
            catch (IOException error) { failure = error; }
        }

        int result() throws IOException, InterruptedException {
            thread.join();
            if (failure != null) throw failure;
            return value;
        }

        void expectClosed() throws IOException, InterruptedException {
            try {
                result();
                throw new IOException("Read completed after local close");
            } catch (SocketException expected) {
                // Both the original reader and its queued sibling observe close.
            }
        }
    }

    public static String run(int port) throws IOException {
        try (Socket socket = new Socket("127.0.0.1", port)) {
            var input = socket.getInputStream();
            var output = socket.getOutputStream();
            output.write('Q');
            var first = new Reader(input);
            first.start();
            Thread.sleep(40);
            socket.setSoTimeout(180);
            boolean flag;
            Thread.currentThread().interrupt();
            try {
                input.read();
                throw new IOException("Queued read escaped its deadline");
            } catch (SocketTimeoutException expected) {
                if (expected.bytesTransferred != 0) throw expected;
            } finally {
                flag = Thread.interrupted();
            }
            if (!flag || socket.isClosed()) throw new IOException("Lost interrupt or live socket");
            output.write('T');
            if (first.result() != 'A') throw new IOException("Timed reader consumed its sibling's byte");

            socket.setSoTimeout(0);
            var left = new Reader(input);
            var right = new Reader(input);
            left.start();
            right.start();
            output.write('R');
            int one = left.result(), two = right.result();
            if (!((one == 'B' && two == 'C') || (one == 'C' && two == 'B')))
                throw new IOException("Concurrent readers lost bytes");

            var original = new Reader(input);
            var queued = new Reader(input);
            original.start();
            queued.start();
            output.write('C');
            socket.close();
            original.expectClosed();
            queued.expectClosed();
            return "timed reader kept interrupt, both bytes read, both readers closed";
        } catch (InterruptedException interrupted) {
            Thread.currentThread().interrupt();
            throw new IOException("Interrupted during socket coordination", interrupted);
        }
    }

    public static void main(String[] args) throws IOException {
        System.out.println(run(Integer.parseInt(args[0])));
    }
}
