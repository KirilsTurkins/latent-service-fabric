"""Explicit logical runtime for a disposable signed test node."""
from .common import members, require

SERVICE = "activation-host"
CAPABILITY = "latent:runtime/activation@0.1.0"
PROFILE = "activation-owned-v1"
OPERATIONS = ("register", "park", "wake", "settle", "close", "observe", "wait-for",
              "wait-until", "timer-start", "timer-next", "timer-stop")
LIMITS = {"tasks", "executors", "queuedWork", "waits", "timers", "results", "nativeOwners"}
NATIVE = ("latent:runtime-native/threads@0.1.0", "conservative-native-total-starts-v1", "start", "context")
THREAD_PROFILES = {"c": "c-context144-sync-cooperative-v1", "rust": "rust-context40-sync-cooperative-v1"}


def thread_profile(fixtures, language):
    profile = fixtures.get("nativeThreadProfile")
    require(language in THREAD_PROFILES and profile == THREAD_PROFILES[language]
            and validate(fixtures.get("activationRuntime"))["nativeOwners"] > 0,
            "native-thread-fixture-language-and-owners")
    return profile


def native_initialized(providers):
    actual = (providers or {}).get("nativeThreads", {})
    return (actual.get("id") == "activationRuntime" and actual.get("tenant") == "examples"
            and actual.get("service") == SERVICE and actual.get("capability") == NATIVE[0]
            and actual.get("profile") == NATIVE[1] and actual.get("configurationEpoch") == "1")


def clocks(names):
    from tools.guest_runtime_profiles import RUNTIME
    require(isinstance(names, list) and 1 <= len(names) <= 2
            and all(name in ("clockMonotonic", "clockWall") for name in names)
            and len(names) == len(set(names)), "explicit-runtime-clock-selection")
    return {name: RUNTIME[name] for name in names}


def clocks_initialized(names, providers):
    for name, (capability, profile, _, _) in clocks(names).items():
        actual = (providers or {}).get(name, {})
        if (actual.get("id") != name or actual.get("tenant") != "examples"
                or actual.get("service") != "runtime-host" or actual.get("capability") != capability
                or actual.get("profile") != profile or actual.get("configurationEpoch") != "1"):
            return False
    return True


def validate(value):
    members(value, LIMITS)
    require(all(type(count) is int and count >= 0 for count in value.values())
            and 1 <= sum(value.values()) <= 8192, "activation-fixture-owner-capacity")
    return value


def provider():
    return CAPABILITY, PROFILE, list(OPERATIONS), "clock"


def initialized(selected, providers):
    validate(selected)
    actual = (providers or {}).get("activationRuntime", {})
    return (actual.get("id") == "activationRuntime" and actual.get("tenant") == "examples"
            and actual.get("service") == SERVICE and actual.get("capability") == CAPABILITY
            and actual.get("profile") == PROFILE and actual.get("configurationEpoch") == "1")
