#!/usr/bin/env python3
"""Qualify independent Go builds, signed SDK execution, real node and printed guide."""
import argparse
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.qualify_rust_capsules import qualify
from tools.application_dependencies import verify_inputs
from tools.go_application_dependencies import materialize_reviewed_downloads


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--application-dependencies", action="store_true")
    parser.add_argument("--approved-generator", action="store_true")
    parser.add_argument("--sdk-downloads-from", type=Path,
                        help="Reuse a reviewed Go project's downloads for the standalone SDK and printed guide")
    args = parser.parse_args()
    with TemporaryDirectory(prefix="lsf-go-sdk-proxy-") as owned:
        proxy = None
        if args.sdk_downloads_from is not None:
            verified = verify_inputs(args.sdk_downloads_from, "go")
            if verified is None or args.application_dependencies:
                parser.error("--sdk-downloads-from needs a reviewed capture and standalone SDK projects")
            proxy = Path(owned) / "reviewed-downloads"
            materialize_reviewed_downloads(verified, proxy)
        print(json.dumps(qualify(args.output, language="go", application_dependencies=args.application_dependencies,
                                 approved_generator=args.approved_generator, go_sdk_proxy=proxy)))
