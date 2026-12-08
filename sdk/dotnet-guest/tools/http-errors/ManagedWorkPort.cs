using Mono.Cecil;

internal static class ManagedWorkPort
{
    internal static (MethodDefinition[] Changed, object Receipt) Install(ModuleDefinition module,
        IReadOnlyDictionary<string, string> originalBodies)
    {
        var references = module.AssemblyReferences.Select(reference => reference.FullName).ToArray();
        var typeMetadata = module.GetTypes().ToDictionary(type => type.FullName, type => new {
            type.Attributes, Interfaces = type.Interfaces.Select(item => item.InterfaceType.FullName).ToArray(),
        });
        using var tool = ModuleDefinition.ReadModule(typeof(Lsf.CompilerOwned.ManagedWorkRuntime).Assembly.Location);
        var registry = new ManagedWorkCopy(module).Copy(tool);
        ManagedWorkContext.Install(module, registry);
        var hooks = new ManagedWorkHooks(module, registry).Install(originalBodies);
        if (!references.SequenceEqual(module.AssemblyReferences.Select(reference => reference.FullName)))
            throw new InvalidDataException("managed-work-new-assembly-reference");
        string[] contextTypes = ["System.Threading.Tasks.Task", "System.Threading.QueueUserWorkItemCallback",
            "System.Threading.QueueUserWorkItemCallback`1", "System.Threading.QueueUserWorkItemCallbackDefaultContext",
            "System.Threading.QueueUserWorkItemCallbackDefaultContext`1"];
        foreach (var type in module.GetTypes().Where(type => typeMetadata.ContainsKey(type.FullName)))
        {
            var before = typeMetadata[type.FullName];
            var interfaces = contextTypes.Contains(type.FullName)
                ? before.Interfaces.Append("Lsf.CompilerOwned.ManagedWorkRuntime/ContextSource") : before.Interfaces;
            if (type.Attributes != before.Attributes || !interfaces.SequenceEqual(type.Interfaces.Select(item => item.InterfaceType.FullName)))
                throw new InvalidDataException("managed-work-original-type-metadata");
        }
        var changed = hooks.Changed.ToDictionary(method => method.FullName,
            method => originalBodies[method.DeclaringType.FullName + "#" + method.DeclaringType.Methods.IndexOf(method)]);
        if (changed.Count != 38 || registry.Count != 80)
            throw new InvalidDataException("managed-work-selected-method-count");
        return (hooks.Changed, new {
            patch = "latent.dotnet.managed-accepted-work.v20",
            acquirePolling = "64-completed-empty-semaphore-reads-original-volatile-result",
            zeroSemaphoreWait = "original-WaitCore-zero-integer-or-TimeSpan-and-caller-token",
            threadLocal = "per-dispatched-worker-original-generic-slot-array-and-finalizer",
            spinUntil = "completed-predicate-published-user-work-original-timeout-and-context",
            tableAllocation = "first-admitted-producer-under-original-native-reservation",
            readiness = "original-prefetched-slot-or-counted-queues-and-polls",
            readinessControls = "four-actual-generated-slot-models",
            modifiedOriginalMethods = changed,
            copiedRegistryMethods = registry.Count,
            taskIdentity = "actual-task-unwrap-promise-and-inner",
            requiredContinuationIdentity = "actual-state-machine-box-before-await-registration",
            queueAdmission = "per-call-pre-insertion-queue-rollback-otherwise-retain-matching-owners",
            queueInsertionWitness = "before-original-local-push-or-global-enqueue-call",
            reservationAdmission = "provisional-task-and-queue-explicit-wit-refusal",
            admissionFinalization = "in-flight-count-before-allocation-and-join-drain-fence",
            resultTransition = "fenced-observation-and-one-attempt-fault-result-settlement",
            requiredResultReservation = "in-flight-required-and-provisional-result-with-observation",
            resultLookup = "exact-result-primary-before-parent-alias",
            taskLookup = "inactive-alias-fence-then-task-primary-otherwise-original-order",
            innerTaskAdmission = "independent-schedule-admits-inner-only-alias",
            unwrapMultiplicity = "same-outer-additional-proxies-retained-as-required",
            dispatchCustody = "original-queue-record-through-execute-and-thread-reset",
            dispatchCapacity = "64-shared-queued-and-running-records",
            inlinePopCustody = "original-queue-record-through-inline-scheduler-finally",
            inlinePrimaryCustody = "sealed-continuation-root-context-and-original-task-owner-only",
            resetContext = "null-context-refused-explicit-live-context-preserved",
            resetNative = "private-fenced-state-refuses-new-owner-registration",
            startupReservation = "dormant-root-native-refusal-ordered-cleanup-and-context-custody",
            startupReadiness = "pre-probe-sentinel-and-untracked-dispatch-poison",
            completion = "after-original-finish-continuations",
            context = "private-key-original-immutable-map-original-notifications",
            contextSourceTypes = contextTypes,
            closing = "original-native-close-and-live-parent-only",
            join = "original-task-wait-dispatch-with-readiness-each-iteration",
            unobservedFaults = "installed-fault-holder-state-after-original-transition",
            faultProducerCustody = "per-task-through-original-schedule-sync-and-inline-finally",
            privateRootBridge = "exact-Task-UnsafeAccessor-static-forwarders",
            structuralRecordLimit = 32, structuralQueueLimit = 64, structuralTimerLimit = 32,
            timerAdmission = "original-TimerQueueTimer-before-active-list-mutation",
            timerReservation = "provisional-timer-explicit-wit-refusal-and-unknown-custody",
            timerRetirement = "original-disarmed-no-accepted-queued-running-or-required-callback",
            timerCallbackContext = "original-ExecutionContext-values-with-private-live-timer-owner",
            authoritativeLimits = "original-activation-owner-ledger",
            newAssemblyReferences = 0,
            qualified = false,
        });
    }
}
