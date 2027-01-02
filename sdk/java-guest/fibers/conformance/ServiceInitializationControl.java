import dev.latent.guest.runtime.Initialization;
import dev.latent.guest.runtime.ServiceRuntime;
import java.lang.reflect.InvocationTargetException;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicReference;

/** Host-JVM control for the coordination primitive used by the emitted direct-call wrappers. */
public final class ServiceInitializationControl {
    private static void require(boolean value) {
        if (!value) throw new AssertionError();
    }

    public static void main(String[] args) throws Exception {
        var state = Initialization.class.getDeclaredMethod("state", Class.class);
        var enter = Initialization.class.getDeclaredMethod("enter");
        var finish = Initialization.class.getDeclaredMethod("finish", Throwable.class);
        state.setAccessible(true);
        enter.setAccessible(true);
        finish.setAccessible(true);
        Object first = state.invoke(null, String.class);
        Object second = state.invoke(null, Object.class);
        require(first != second && first == state.invoke(null, String.class));
        require((boolean) enter.invoke(first));
        require(!(boolean) enter.invoke(first)); // Same-thread recursive use.
        var started = new CountDownLatch(1);
        var outcome = new AtomicReference<Throwable>();
        var waiter = Thread.ofPlatform().daemon().start(() -> {
            try {
                started.countDown();
                require(!(boolean) enter.invoke(first));
                require(Thread.currentThread().isInterrupted());
            } catch (Throwable failure) {
                outcome.set(failure);
            }
        });
        require(started.await(5, TimeUnit.SECONDS));
        long limit = System.nanoTime() + TimeUnit.SECONDS.toNanos(5);
        while (waiter.getState() != Thread.State.WAITING) {
            require(waiter.isAlive() && System.nanoTime() < limit);
            Thread.yield();
        }
        waiter.interrupt();
        require((boolean) enter.invoke(second));
        var error = new IllegalArgumentException("initializer failure");
        finish.invoke(second, error);
        try {
            enter.invoke(second);
            throw new AssertionError("failed class retried");
        } catch (InvocationTargetException problem) {
            require(problem.getCause() instanceof NoClassDefFoundError && problem.getCause().getCause() == error);
        }
        finish.invoke(first, (Object) null);
        waiter.join(5000);
        require(!waiter.isAlive() && outcome.get() == null && !(boolean) enter.invoke(first));
        for (int n : new int[]{Integer.MIN_VALUE, -10, -1, 0, 9, 10, 100, Integer.MAX_VALUE}) {
            require(ServiceRuntime.decimal(n).equals(Integer.toString(n)));
        }
        for (String name : new String[] { "UTF-8", "US-ASCII", "ISO-8859-1", "UTF-16", "UTF-16BE", "UTF-16LE" }) {
            require(ServiceRuntime.charset(name) == java.nio.charset.Charset.forName(name));
        }
        require(ServiceRuntime.charset("unknown") == null);
    }
}
