"""Fail-closed evidence publication after the existing browser process owner retires."""
from __future__ import annotations

from hashlib import sha256

from tools.stateful_reference_browser_protocol import BrowserProtocolError, require


def finalize(browser, report: dict, evidence, path, write, *, completed: bool,
             primary_error: BaseException | None) -> None:
    """Retain a refusal on cleanup failure without replacing an earlier exception.

    This does not invent another process owner or claim physical app dormancy.
    Raw child streams can include Playwright call logs and authorization headers;
    retain bounded counts/digests, not arbitrary stderr or unvalidated stdout.
    """
    report.update(passed=False, coreBrowserQualified=False, phase4ApplicationQualified=False,
                  browserProcessReaped=False, retryAuthorized=False)
    secondary_error = None
    if browser is not None:
        try:
            browser.close()
            require(browser.closed is True and browser.owner.finished is True,
                    "browser-process-not-reaped")
        except BaseException as error:
            secondary_error = error
            report["browserCleanupFailureType"] = type(error).__name__
        report["browserProcessReaped"] = browser.closed is True and browser.owner.finished is True
        try:
            evidence.record("browser-output-summary", {
                "totalBytes": browser.total,
                "unconsumedStreams": [
                    {"stream": name, "bytes": len(buffer), "sha256": sha256(buffer).hexdigest()}
                    for name, buffer in zip(("stdout", "stderr"), browser.buffers)
                ],
                "rawOutputRetained": False,
            })
        except BaseException as error:
            if secondary_error is None:
                secondary_error = error
            report["browserEvidenceFailureType"] = type(error).__name__
    elif completed:
        secondary_error = BrowserProtocolError("browser-process-missing")

    try:
        report["evidence"] = evidence.summary()
    except BaseException as error:
        if secondary_error is None:
            secondary_error = error
        report["browserEvidenceFailureType"] = type(error).__name__
        report["evidence"] = None
    if secondary_error is not None and primary_error is None:
        report.update(failureType=type(secondary_error).__name__, failureStage="browser-retirement")
    if completed and primary_error is None and secondary_error is None and report["browserProcessReaped"]:
        report.update(passed=True, coreBrowserQualified=True)
    try:
        write(path, report)
    except BaseException:
        report.update(passed=False, coreBrowserQualified=False)
        if primary_error is None and secondary_error is None:
            raise
    if primary_error is None and secondary_error is not None:
        raise secondary_error
