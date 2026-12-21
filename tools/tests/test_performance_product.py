"""Guard the origin, applicability and scope of installable timing inputs."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from tools.performance import product


class Products(unittest.TestCase):
    def test_in_flight_catalog_reply_retains_its_own_revision(self):
        from tools.performance.catalog_service import verify_pins
        old, new = (3, 'a'), (4, 'b')
        windows = {"cold": {"pins": [old]}, "warm": {"pins": [old]},
                   "during": [{"pins": [old, new]}], "after": {"pins": [new]}}
        verify_pins(windows)
        for pin in ((3, 'b'), (4, 'a'), (5, 'c')):
            with self.subTest(pin=pin), self.assertRaisesRegex(ValueError, 'wrong revision'):
                verify_pins({**windows, "during": [{"pins": [pin]}]})
        with self.assertRaisesRegex(ValueError, 'wrong revision'):
            verify_pins({**windows, "after": {"pins": [old]}})

    def test_latency_profile_respects_guest_and_limits(self):
        for java, capacity in ((False, 1), (False, 4), (True, 1), (True, 4)):
            config = {"limits": {"maximumConnections": 3}, "engine": {"javaGuest": java},
                      "cells": [{"capacity": capacity}]}
            product.configuration({"engine": "latency"})(config)
            self.assertEqual(config["limits"], {"maximumConnections": 3})
            self.assertEqual(config["engine"], {"javaGuest": java, "optimization": "fast-compile",
                                                "allocator": "on-demand" if java or capacity == 1 else "pooling"})
        self.assertIsNone(product.configuration({}))
        with self.assertRaises(ValueError):
            product.configuration({"engine": "latency"})({"engine": {"threadingProfile": "profile"}})

    def test_shipped_profile_matches_checkout_and_every_native_executable(self):
        sha = "a" * 40
        source = {"commit": sha, "compiler": "test", "lock": "sha256:" + "c" * 64}
        profile = {"sourceCommit": sha, "crateLockSha256": "c" * 64, "profileSha256": "7" * 64}
        parameters = {"profile": profile, "rustc": "test\n",
                      "rustflags": "-C target-cpu=x86-64 -Cprofile-use=<generated-profile>"}
        definition = {"internalParameters": parameters, "externalParameters": {"sourceCommit": sha}}
        identity = {"target": "x86_64-unknown-linux-gnu", "sourceCommit": sha}

        def write(path, value):
            path.write_text(json.dumps(value), encoding="utf-8")

        with tempfile.TemporaryDirectory() as work:
            root = Path(work).resolve()
            (root / "bin").mkdir()
            hashes = []
            for name in ("bin/latent", "bin/latentd", "bin/latent-aot-compiler"):
                data = name.encode()
                (root / name).write_bytes(data)
                hashes.append({"name": name, "digest": {"sha256": hashlib.sha256(data).hexdigest()}})
            file = root / "release-source.json"
            write(file, identity)
            write(root / "build-provenance.json", {"predicate": {"buildDefinition": definition}, "subject": hashes})
            self.assertEqual(product.package(root, source)["recipe"], profile)
            for changed in ({"compiler": "different"}, {"commit": "b" * 40}, {"lock": "sha256:" + "f" * 64}):
                with self.assertRaises(ValueError):
                    product.package(root, {**source, **changed})
            write(file, {**identity, "developmentTest": {}})
            with self.assertRaises(ValueError):
                product.package(root, source)
            write(file, identity)
            (root / "bin/latentd").write_bytes(b"unexpected rebuild")
            with self.assertRaises(ValueError):
                product.package(root, source)
