"""Explicit logical runtime for a disposable signed test node."""
from .common import members, require

SERVICE = "activation-host"
CAPABILITY = "latent:runtime/activation@0.1.0"
PROFILE = "activation-owned-v1"
OPERATIONS = ("register", "park", "wake", "settle", "close", "observe", "wait-for",
              "wait-until", "timer-start", "timer-next", "timer-stop")
LIMITS = {"tasks", "executors", "queuedWork", "waits", "timers", "results", "nativeOwners"}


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
