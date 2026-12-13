package dev.latent.guest.runtime.concurrent;

import java.util.AbstractQueue;
import java.util.ArrayList;
import java.util.Collection;
import java.util.Collections;
import java.util.Iterator;
import java.util.LinkedList;
import java.util.Objects;
import java.util.concurrent.BlockingQueue;
import java.util.concurrent.TimeUnit;

/** A FIFO backed by the activation heap. Park only the waiting fiber. */
public class LinkedBlockingQueue<E> extends AbstractQueue<E> implements BlockingQueue<E> {
    private final Object lock = new Object();
    private final LinkedList<E> entries = new LinkedList<>();
    private final int capacity;

    public LinkedBlockingQueue() { this(Integer.MAX_VALUE); }

    public LinkedBlockingQueue(int capacity) {
        if (capacity <= 0) throw new IllegalArgumentException();
        this.capacity = capacity;
    }

    public LinkedBlockingQueue(Collection<? extends E> source) {
        this();
        for (E item : source) entries.add(Objects.requireNonNull(item));
    }

    @Override public int size() {
        synchronized (lock) { return entries.size(); }
    }

    @Override public int remainingCapacity() {
        synchronized (lock) { return capacity - entries.size(); }
    }

    @Override public E peek() {
        synchronized (lock) { return entries.peek(); }
    }

    private boolean enqueue(E item) {
        if (entries.size() == capacity) return false;
        entries.addLast(item);
        lock.notifyAll();
        return true;
    }

    private E dequeue() {
        E item = entries.pollFirst();
        if (item != null) lock.notifyAll();
        return item;
    }

    @Override public boolean offer(E item) {
        Objects.requireNonNull(item);
        synchronized (lock) { return enqueue(item); }
    }

    @Override public E poll() {
        synchronized (lock) { return dequeue(); }
    }

    @Override public void put(E item) throws InterruptedException {
        Objects.requireNonNull(item);
        synchronized (lock) {
            if (Thread.interrupted()) throw new InterruptedException();
            while (!enqueue(item)) lock.wait();
        }
    }

    @Override public E take() throws InterruptedException {
        synchronized (lock) {
            if (Thread.interrupted()) throw new InterruptedException();
            while (entries.isEmpty()) lock.wait();
            return dequeue();
        }
    }

    // Recheck the same deadline after each notification, including wakeups
    // consumed by a competing producer or consumer.
    private boolean await(long start, long nanos) throws InterruptedException {
        if (nanos <= 0) return false;
        long remaining = nanos - (System.nanoTime() - start);
        if (remaining <= 0) return false;
        lock.wait(remaining / 1_000_000L, (int) (remaining % 1_000_000L));
        return true;
    }

    @Override public boolean offer(E item, long timeout, TimeUnit unit) throws InterruptedException {
        Objects.requireNonNull(item);
        long nanos = unit.toNanos(timeout);
        synchronized (lock) {
            if (Thread.interrupted()) throw new InterruptedException();
            if (enqueue(item)) return true;
            long start = System.nanoTime();
            while (await(start, nanos)) if (enqueue(item)) return true;
            return false;
        }
    }

    @Override public E poll(long timeout, TimeUnit unit) throws InterruptedException {
        long nanos = unit.toNanos(timeout);
        synchronized (lock) {
            if (Thread.interrupted()) throw new InterruptedException();
            if (!entries.isEmpty()) return dequeue();
            long start = System.nanoTime();
            while (await(start, nanos)) if (!entries.isEmpty()) return dequeue();
            return null;
        }
    }

    @Override public boolean remove(Object item) {
        synchronized (lock) {
            if (!entries.remove(item)) return false;
            lock.notifyAll();
            return true;
        }
    }

    @Override public void clear() {
        synchronized (lock) {
            entries.clear();
            lock.notifyAll();
        }
    }

    @Override public int drainTo(Collection<? super E> target) {
        return drainTo(target, Integer.MAX_VALUE);
    }

    @Override public int drainTo(Collection<? super E> target, int maximum) {
        Objects.requireNonNull(target);
        if (target == this) throw new IllegalArgumentException();
        synchronized (lock) {
            int count = Math.min(entries.size(), Math.max(0, maximum));
            for (int i = 0; i < count; ++i) {
                target.add(entries.getFirst());
                dequeue();
            }
            return count;
        }
    }

    @Override public Iterator<E> iterator() {
        synchronized (lock) {
            return Collections.unmodifiableList(new ArrayList<>(entries)).iterator();
        }
    }
}
