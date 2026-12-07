package dev.latent.app;

import java.io.IOException;

/** Hold distinct Java stacks and reachable arrays while every worker is parked. */
final class CoordinatedWorkers {
    private int ready;
    private boolean release;

    static String run() throws IOException, InterruptedException {
        return new CoordinatedWorkers().exercise();
    }

    private String exercise() throws IOException, InterruptedException {
        Thread[] workers = new Thread[12];
        int[] checksums = new int[workers.length];
        int accepted = 0;
        boolean refused = false;
        try {
            for (int i = 0; i < workers.length; i++) {
                final int index = i;
                Thread thread = new Thread(() -> {
                    byte[] capture = new byte[4096];
                    capture[0] = (byte)(index + 1);
                    capture[capture.length - 1] = (byte)(index + 3);
                    synchronized (this) {
                        ready++;
                        notifyAll();
                        try {
                            while (!release) wait();
                        } catch (InterruptedException stopped) {
                            Thread.currentThread().interrupt();
                            return;
                        }
                    }
                    checksums[index] = capture[0] + capture[capture.length - 1];
                });
                try {
                    thread.start();
                } catch (IllegalStateException failure) {
                    if (!"activation-runtime-register-ResourceExhausted".equals(failure.getMessage())) throw failure;
                    refused = true;
                    break;
                }
                workers[accepted++] = thread;
            }
            synchronized (this) {
                while (ready != accepted) wait();
            }
            System.gc();
        } finally {
            synchronized (this) {
                release = true;
                notifyAll();
            }
            for (int i = 0; i < accepted; i++) workers[i].join();
        }
        int total = 0;
        for (int i = 0; i < accepted; i++) {
            if (checksums[i] != 2 * i + 4) throw new IOException("lost worker capture");
            total += checksums[i];
        }
        return accepted + " workers/" + total + (refused ? "/refused" : "/complete");
    }
}
