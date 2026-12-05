"""Ordinary condition-variable callers for the selected finite NativeAOT profile."""

CASES = ('monitor-wait', 'monitor-timeout', 'monitor-pulse-all', 'monitor-validation')

SOURCE = '''
        case "monitor-timeout": {
            object condition = new();
            int sibling = 0;
            Task signalFree;
            lock (condition) {
                lock (condition) {
                    Monitor.Pulse(condition);
                    if (Monitor.Wait(condition, 0) || !Monitor.IsEntered(condition))
                        throw new Exception("unobserved pulse was retained");
                    signalFree = Task.Run(() => {
                        if (Monitor.IsEntered(condition)) throw new Exception("lock remained held");
                        lock (condition) sibling++;
                    });
                    long start = Environment.TickCount64;
                    if (Monitor.Wait(condition, 25) || !Monitor.IsEntered(condition)
                        || Environment.TickCount64 - start < 25 || sibling != 1)
                        throw new Exception("timeout, sibling progress or reacquisition changed");
                }
                if (!Monitor.IsEntered(condition)) throw new Exception("recursive ownership lost");
            }
            signalFree.GetAwaiter().GetResult();
            if (Monitor.IsEntered(condition)) throw new Exception("monitor leaked after timeout");
            break;
        }
        case "monitor-pulse-all": {
            object condition = new();
            int entered = 0, finished = 0;
            Task secondWaiter;
            Task? signal = null;
            lock (condition) {
                secondWaiter = Task.Run(() => {
                    if (Monitor.IsEntered(condition)) throw new Exception("first waiter kept the lock");
                    lock (condition) {
                        if (entered++ != 1) throw new Exception("second waiter entered out of order");
                        signal = Task.Run(() => {
                            if (Monitor.IsEntered(condition)) throw new Exception("second waiter kept the lock");
                            lock (condition) {
                                if (entered != 2 || finished != 0) throw new Exception("wrong waiters before pulse");
                                Monitor.PulseAll(condition);
                            }
                        });
                        if (!Monitor.Wait(condition, 5000) || !Monitor.IsEntered(condition))
                            throw new Exception("second waiter missed PulseAll");
                        finished++;
                    }
                });
                entered++;
                if (!Monitor.Wait(condition, 5000) || !Monitor.IsEntered(condition))
                    throw new Exception("first waiter missed PulseAll");
                finished++;
            }
            secondWaiter.GetAwaiter().GetResult();
            signal!.GetAwaiter().GetResult();
            if (finished != 2 || Monitor.IsEntered(condition)) throw new Exception("pulse-all ownership");
            break;
        }
        case "monitor-validation": {
            object condition = new();
            try { Monitor.Wait(condition, 0); throw new Exception("unowned wait succeeded"); }
            catch (SynchronizationLockException) { }
            try { Monitor.Pulse(condition); throw new Exception("unowned pulse succeeded"); }
            catch (SynchronizationLockException) { }
            try { Monitor.PulseAll(condition); throw new Exception("unowned pulse-all succeeded"); }
            catch (SynchronizationLockException) { }
            lock (condition) {
                try { Monitor.Wait(condition, -2); throw new Exception("invalid timeout accepted"); }
                catch (ArgumentOutOfRangeException) { }
                if (!Monitor.IsEntered(condition)) throw new Exception("validation released the lock");
            }
            break;
        }
'''
