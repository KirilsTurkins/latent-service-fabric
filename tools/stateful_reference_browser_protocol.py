"""Bounded private browser evidence; not a transport, grant or retry mechanism."""
from __future__ import annotations

from copy import deepcopy
import json
import math
import re
import time

MAX_MESSAGE_BYTES = 32768
MAX_MESSAGE_DEPTH = 16
LANGUAGES = ("rust", "c", "typescript", "go", "java", "dotnet")
SCOPES = {"single-backend": range(1, 2), "partial-backend-matrix": range(2, 6),
          "six-backend-matrix": range(6, 7)}
IDENTITY_FIELDS = {"language", "entity", "publication", "componentDigest", "compilerInputsDigest",
                   "compilerIdentityKind", "sourceSnapshotDigest", "hostAbiDigest", "companionDigest"}
OBSERVATION_FIELDS = {"language", "backendInput", "ssrDigest", "revisions", "commandPosts", "lostCommit", "deliveredCommits",
                      "lostRejection", "staleCommand", "originalEffectDispositions", "bobSsrDigest",
                      "sameTenantForeignResultStatus", "sameTenantForeignEffectStatus", "tokenRotationSameCommand"}


class BrowserProtocolError(RuntimeError):
    """Only fixed reason tokens may be supplied, never child output."""


def require(condition, reason: str) -> None:
    if not condition:
        raise BrowserProtocolError(reason)


def closed(value, fields: set[str], reason: str) -> None:
    require(type(value) is dict and value.keys() == fields, reason)


def matches(value, pattern: str) -> bool:
    return type(value) is str and re.fullmatch(pattern, value, flags=re.ASCII) is not None


def integer(value, minimum: int, maximum: int) -> bool:
    return type(value) is int and minimum <= value <= maximum


def identifier(value) -> bool:
    return matches(value, r"[0-9a-f]{64}")


def digest(value) -> bool:
    return matches(value, r"sha256:[0-9a-f]{64}")


def decode_message(raw: bytes) -> dict:
    require(type(raw) is bytes and 0 < len(raw) <= MAX_MESSAGE_BYTES, "browser-message-size")

    # Bound nesting independently of the interpreter's configurable recursion
    # limit. Delimiters in JSON strings, including escaped quotes, do not count.
    depth, quoted, escaped = 0, False, False
    for byte in raw:
        if quoted:
            if escaped:
                escaped = False
            elif byte == 92:
                escaped = True
            elif byte == 34:
                quoted = False
        elif byte == 34:
            quoted = True
        elif byte in (91, 123):
            depth += 1
            require(depth <= MAX_MESSAGE_DEPTH, "browser-message-depth")
        elif byte in (93, 125):
            depth -= 1

    def bounded_integer(text):
        require(len(text.lstrip("-")) <= 20, "browser-message-number-size")
        return int(text)

    def pairs(items):
        value = {}
        for key, item in items:
            require(key not in value, "browser-message-duplicate-field")
            value[key] = item
        return value

    def constant(_):
        raise BrowserProtocolError("browser-message-nonfinite")

    def finite_float(text):
        require(len(text) <= 64, "browser-message-number-size")
        value = float(text)
        require(math.isfinite(value), "browser-message-nonfinite")
        return value

    try:
        value = json.loads(raw.decode("utf-8"), object_pairs_hook=pairs,
                           parse_constant=constant, parse_float=finite_float, parse_int=bounded_integer)
    except (ValueError, UnicodeError, RecursionError):
        raise BrowserProtocolError("browser-message-json") from None
    require(type(value) is dict, "browser-message-object")
    return value


def read_message(process, deadline: float) -> dict:
    """Keep Process ownership/cancellation/output limits, but use browser framing.

    Process.line is a node-startup reader with a 16 KiB limit; browser emit allows
    32 KiB. Read through EOF, not leader exit, so buffered terminal frames survive.
    """
    require(type(deadline) in (float, int) and math.isfinite(deadline), "browser-message-deadline")
    while time.monotonic() < deadline:
        process.drain()
        buffer = process.buffers[0]
        newline = buffer.find(b"\n")
        if newline >= 0:
            require(newline <= MAX_MESSAGE_BYTES, "browser-message-size")
            raw = bytes(buffer[:newline])
            del buffer[:newline + 1]
            return decode_message(raw)
        require(len(buffer) <= MAX_MESSAGE_BYTES, "browser-message-size")
        require(process.streams[0] is not None, "browser-message-truncated")
        time.sleep(min(0.01, max(0, deadline - time.monotonic())))
    raise BrowserProtocolError("browser-message-deadline")


def validate_identity(value: dict) -> None:
    closed(value, IDENTITY_FIELDS, "browser-backend-identity-shape")
    require(value["language"] in LANGUAGES and value["entity"] == "alice"
            and matches(value["publication"], r"publication:sha256:[0-9a-f]{64}")
            and value["compilerIdentityKind"] == "ordinary-build-recorded-materials-and-parameters"
            and all(digest(value[key]) for key in ("componentDigest", "compilerInputsDigest",
                                                  "sourceSnapshotDigest", "hostAbiDigest", "companionDigest")),
            "browser-backend-identity")


def validate_original(value: dict, committed: bool) -> None:
    fields = {"commandId", "clientKey", "bodyDigest", "resultDigest", "effectIds"}
    closed(value, fields if committed else fields | {"reloadedBeforeLookup"}, "browser-original-shape")
    require(identifier(value["commandId"]) and matches(value["clientKey"], r"[A-Za-z0-9._-]{1,128}")
            and digest(value["bodyDigest"]) and digest(value["resultDigest"]), "browser-original-identity")
    effects = value["effectIds"]
    require(type(effects) is list and len(effects) == (2 if committed else 0)
            and all(identifier(item) for item in effects) and len(set(effects)) == len(effects),
            "browser-original-effects")
    require(committed or value["reloadedBeforeLookup"] is True, "browser-original-reload")


def validate_observation(row: dict, backend: dict, completion: list[str]) -> None:
    closed(row, OBSERVATION_FIELDS, "browser-observation-shape")
    validate_identity(row["backendInput"])
    require(row["language"] == backend["language"] and row["backendInput"] == backend,
            "browser-observation-backend")
    require(digest(row["ssrDigest"]) and digest(row["bobSsrDigest"]), "browser-observation-ssr")
    revisions = row["revisions"]
    require(type(revisions) is list and len(revisions) == 2
            and all(matches(item, r"0|[1-9][0-9]{0,19}") for item in revisions), "browser-revisions")
    before, after = map(int, revisions)
    require(after < 2**64 and after == before + 3, "browser-revision-progression")
    require(integer(row["commandPosts"], 5, 5), "browser-command-count")
    delivered = row["deliveredCommits"]
    require(type(delivered) is list and len(delivered) == 2, "browser-delivered-commits")
    for item in delivered:
        validate_original(item, True)
    validate_original(row["lostCommit"], True)
    validate_original(row["lostRejection"], False)
    require([row[key]["commandId"] for key in ("lostCommit", "lostRejection")] == completion,
            "browser-completion-originals")
    stale = row["staleCommand"]
    closed(stale, {"commandId", "status", "effectCount"}, "browser-stale-shape")
    require(identifier(stale["commandId"]) and integer(stale["status"], 409, 409)
            and integer(stale["effectCount"], 0, 0), "browser-stale-abort")
    dispositions = row["originalEffectDispositions"]
    # Shape only, not proof of provider success. Current effect attestation is separate.
    require(type(dispositions) is list and len(dispositions) == 2
            and all(matches(item, r"[a-z][a-z0-9-]{0,63}") for item in dispositions),
            "browser-effect-dispositions")
    require(integer(row["sameTenantForeignResultStatus"], 403, 403)
            and integer(row["sameTenantForeignEffectStatus"], 403, 403)
            and row["tokenRotationSameCommand"] is True, "browser-caller-isolation")


class BrowserEvidence:
    """One ordered phase sequence pinned to the conductor's actual publications."""

    def __init__(self, scope: str, backends: list[dict], frontend_digest: str):
        require(type(scope) is str and scope in SCOPES and type(backends) is list
                and len(backends) in SCOPES[scope] and digest(frontend_digest), "browser-evidence-input")
        for backend in backends:
            validate_identity(backend)
        languages = [row["language"] for row in backends]
        require(len(set(languages)) == len(languages)
                and (scope != "six-backend-matrix" or set(languages) == set(LANGUAGES)), "browser-evidence-matrix")
        self.scope, self.backends, self.frontend_digest = scope, deepcopy(backends), frontend_digest
        self.languages, self.completions = languages, []
        self.state = "waiting"

    def waiting(self, value: dict) -> dict:
        require(self.state == "waiting", "browser-event-order")
        require(value == {"event": "waiting", "phase": "backend-selected",
                          "language": self.languages[len(self.completions)]}, "browser-selection-phase")
        self.state = "complete"
        return deepcopy(value)

    def complete(self, value: dict) -> dict:
        require(self.state == "complete", "browser-event-order")
        closed(value, {"event", "phase", "language", "originalCommandIds"}, "browser-completion-shape")
        require(value["event"] == "complete" and value["phase"] == "backend-browser"
                and value["language"] == self.languages[len(self.completions)], "browser-completion-phase")
        originals = value["originalCommandIds"]
        require(type(originals) is list and len(originals) == 2 and all(identifier(item) for item in originals)
                and len(set(originals)) == 2
                and not (set(originals) & {item for pair in self.completions for item in pair}),
                "browser-completion-identities")
        self.completions.append(list(originals))
        self.state = "receipt" if len(self.completions) == len(self.backends) else "waiting"
        return deepcopy(value)

    def receipt(self, value: dict) -> dict:
        require(self.state == "receipt", "browser-event-order")
        closed(value, {"schemaVersion", "passed", "scope", "transport", "responseLoss", "requests",
                       "observedFrontendAssetDigest", "observations", "backendSelectionRequiresConductorAttestation"},
               "browser-receipt-shape")
        require(value["schemaVersion"] == "latent.stateful-reference.browser.v2" and value["passed"] is True
                and value["scope"] == self.scope and value["transport"] == "real-node-http"
                and value["responseLoss"] == "actual-terminal-reply-then-abort"
                and value["backendSelectionRequiresConductorAttestation"] is True
                and value["observedFrontendAssetDigest"] == self.frontend_digest
                and integer(value["requests"], 5 * len(self.backends), 256), "browser-receipt-contract")
        rows = value["observations"]
        require(type(rows) is list and len(rows) == len(self.backends), "browser-receipt-matrix")
        commands, keys, effects = set(), set(), set()
        for row, backend, completion in zip(rows, self.backends, self.completions):
            validate_observation(row, backend, completion)
            originals = [*row["deliveredCommits"], row["lostCommit"], row["lostRejection"]]
            ids = [item["commandId"] for item in originals] + [row["staleCommand"]["commandId"]]
            client_keys = [item["clientKey"] for item in originals]
            effect_ids = [effect for item in originals for effect in item["effectIds"]]
            require(len(set(ids)) == 5 and not commands.intersection(ids), "browser-command-reuse")
            require(len(set(client_keys)) == 4 and not keys.intersection(client_keys), "browser-client-key-reuse")
            require(len(set(effect_ids)) == 6 and not effects.intersection(effect_ids), "browser-effect-reuse")
            commands.update(ids)
            keys.update(client_keys)
            effects.update(effect_ids)
        self.state = "finished"
        return deepcopy(value)
