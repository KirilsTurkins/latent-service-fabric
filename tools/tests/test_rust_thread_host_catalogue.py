"""Bounded host-side catalogue generation; no runtime qualification claim."""
from __future__ import annotations

import unittest
from unittest.mock import patch

from tools import rust_thread_host_catalogue as host
from tools import rust_thread_object_graph as graph


def number(value: int) -> bytes:
    result = bytearray()
    while value >= 128:
        result.append((value & 127) | 128)
        value >>= 7
    result.append(value)
    return bytes(result)


def section(kind: int, payload: bytes) -> bytes:
    return bytes([kind]) + number(len(payload)) + payload


class HostCatalogueTests(unittest.TestCase):
    def test_timer_host_records_match_captured_programmes_and_keep_compatibility_inputs(self):
        import json
        from pathlib import Path

        directory = Path(__file__).resolve().parents[2] / 'crates/latent-component-threading/src/rust_catalogue/timer-progress-v1'
        origin = json.loads((directory / 'origin.json').read_bytes())
        bodies = (directory / 'original-body-image.bin').read_bytes()
        records = (directory / 'catalogue.rs').read_bytes()
        self.assertEqual(graph.digest(bodies), host.PROGRESS_TIMER_BODY)
        self.assertEqual(origin['originalBodyImageDigest'], host.PROGRESS_TIMER_BODY)
        self.assertEqual(origin['originalBodyImageBytes'], len(bodies))
        self.assertEqual(origin['graphDescriptor'], host.PROGRESS_TIMER_GRAPH)
        self.assertEqual(origin['typedRecords'], graph.digest(records))
        for value in (host.PROGRESS_TIMER_BODY, origin['origin']['head'], origin['origin']['sourceRecipeDigest']):
            self.assertIn(value.encode(), records)
        self.assertEqual(records.count(b'Root { node:'), origin['roots'])
        self.assertEqual(records.count(b'Node { kind:'), origin['functions'] + origin['dataDefinitions'])
        self.assertEqual(records.count(b'Reference { offset:'), origin['relocatedReferences'])
        inputs = origin['catalogueInputs']
        self.assertEqual(len(inputs), 2)
        for key in ('sourceCapture', 'originalCore'):
            self.assertEqual(len({case[key] for case in inputs}), 2)
        for case in inputs:
            self.assertEqual(case['incomingPrivateUses'], case['incomingMatched'])
            self.assertGreater(case['incomingMatched'], 0)
            self.assertEqual(case['callbackRegistrationOffsets'], {'progress': 1228, 'release': 1234})
        for case in origin['applications']:
            for name in ('delta', 'normalDelta'):
                self.assertEqual(graph.digest((directory / case[name]).read_bytes()), case[name + 'Digest'])

    def test_retained_linux_normal_envelope_matches_exact_hosted_receipt(self):
        import hashlib
        import json
        from pathlib import Path

        base = (Path(__file__).resolve().parents[2] /
                'crates/latent-component-threading/src/rust_catalogue')
        origin = json.loads((base / 'origin.json').read_text(encoding='utf-8'))
        previous = origin['beforeRootRetirementRepair']
        envelope = previous['normalComponentEnvelope']
        candidate = origin['normalComponentEnvelope']
        component = (base / 'catalogue-normal-component.wasm').read_bytes()
        shell = (base / 'normal-component-shell.bin').read_bytes()
        records = (base.parent / 'rust_catalogue.rs').read_text(encoding='utf-8')
        self.assertEqual(origin['nodeCount'], 1221)
        self.assertEqual(previous['origin']['head'], 'f401e388a7542b8f9cd9bbd987dbcc65814262d6')
        self.assertFalse(origin['origin']['normalComponentProduced'])
        self.assertEqual(previous['normalComponentEnvelopeStatus'],
                         'actual current-source encoding retained; native normal proof and mandatory 76 controls pending')
        historical_envelope = previous['historicalCatalogueOrigin']['normalComponentEnvelope']
        self.assertEqual(previous['historicalNormalComponentFixture']['normalComponentEnvelope'],
                         historical_envelope)
        self.assertEqual(previous['historicalNormalComponentFixture']['head'],
                         '24737830b5ea01006b419c1196212f08db2d715a')
        self.assertEqual(previous['historicalNormalComponentFixture']['componentDigest'],
                         historical_envelope['componentDigest'])
        self.assertTrue(previous['currentSourceObservation']['normalComponentProduced'])
        self.assertFalse(previous['currentSourceObservation']['normalComponentObservation']['nativeNormalProofPassed'])
        self.assertEqual(envelope['candidateSource'], {
            'compilerRun': 41187066997,
            'compilerJob': 124496037081,
            'compilerHead': '24737830b5ea01006b419c1196212f08db2d715a',
            'compilerArtifact': 13036539476,
            'compilerArtifactZipSha256':
                'e15684a6a47091eec962a1044f21ab7f916c6477e2d864158cce27d2c1353644',
            'platform': 'ubuntu-24.04-x86_64',
            'toolReleaseAsset': 'lsf-bytecodealliance-actions-wasm-tools-1.254.0',
            'toolSha256': 'cc1f862d69363aac2d4a88f01c414a2dcf10858632d0c0a45e93ff60503979d6',
            'hostedConfirmation': True,
            'nativeNormalProofPassed': False,
            'mandatory76Reached': False,
        })
        self.assertEqual(envelope['derivedCoreDigest'],
                         'sha256:deae45d5e79418aaf552948f38afc5d8e98f2ccf494aa8ebe55842a4d3ecc423')
        raw_core = (base / 'catalogue-original-core.wasm').read_bytes()
        self.assertEqual('sha256:' + hashlib.sha256(raw_core).hexdigest(),
                         origin['currentSourceObservation']['rawCore']['digest'])
        self.assertIn('current2id3ID0', records)
        self.assertIn('current2id4ID32', records)
        self.assertNotIn('current2id2ID"', records)
        self.assertEqual(envelope['toolSha256'],
                         'cc1f862d69363aac2d4a88f01c414a2dcf10858632d0c0a45e93ff60503979d6')
        self.assertEqual(historical_envelope['candidateSource'], {
            'compilerRun': 41127291312,
            'compilerJob': 124309000420,
            'compilerHead': 'ef841ed1d5691b4bf25db48b9980a776b4b56bc5',
            'compilerArtifact': 13012116413,
            'compilerArtifactZipSha256':
                '1f1fc1598c340b22f74b2bdf6b361ad576168738bbd619043a136a5faefcf45e',
            'platform': 'ubuntu-24.04-x86_64',
            'toolReleaseAsset': 'lsf-bytecodealliance-actions-wasm-tools-1.254.0',
            'toolSha256': 'cc1f862d69363aac2d4a88f01c414a2dcf10858632d0c0a45e93ff60503979d6',
            'hostedConfirmation': True,
        })
        self.assertEqual(historical_envelope['previousHostedSource'], {
            'run': 41113065282,
            'job': 124260142818,
            'head': '9d9b4001bdefa57b6938c613d0fea13f8e638f83',
            'artifact': 13004447135,
            'artifactZipSha256': 'b7df73bbe827a016e45b1681db7304054a6d941c7d1844ebde87063417a58c37',
            'platform': 'ubuntu-24.04-x86_64-container',
            'componentDigest': 'sha256:1f49c19d412b36f9a28c6e867298f5f149df40452a2b179fad7eee46578f3a8f',
            'originalCoreDigest': 'sha256:ae5b68cec5fa2d68cdd65eb669844e0d2dd75d8a3fc7563d8fc0a272866b9c7b',
            'sourceControlsPassed': 76,
            'nativeControlsPassed': 29,
            'hostedConfirmation': True,
        })
        self.assertEqual(len(component), 250281)
        self.assertEqual(hashlib.sha256(component).hexdigest(),
                         '0d66c4828a608e9ec0048205ac6f38539e417f62dbdaeb6b7bdc245aa1c073c8')
        self.assertEqual(len(shell), 4422)
        self.assertEqual(hashlib.sha256(shell).hexdigest(),
                         '7640af9fd078983e33e464d5589e565a191686d0510ea5d5a4687bb886bf0e75')
        self.assertEqual(candidate['componentBytes'], len(component))
        self.assertEqual(candidate['componentDigest'],
                         'sha256:' + hashlib.sha256(component).hexdigest())
        retained_shell = next(row for row in envelope['files']
                              if row['name'] == 'normal-component-shell.bin')
        self.assertEqual(retained_shell, {
            'name': 'normal-component-shell.bin',
            'bytes': len(shell),
            'digest': 'sha256:' + hashlib.sha256(shell).hexdigest(),
        })


        self.assertEqual(origin['origin']['head'], '72707ee61ce4784f7c866f2835f474554df8d922')
        self.assertEqual(origin['origin']['event'], 'push')
        self.assertEqual(origin['referenceCount'], 5246)
        self.assertEqual(previous['referenceCount'], 5245)
        self.assertEqual(envelope['componentBytes'], 250260)
        self.assertEqual(envelope['componentDigest'],
                         'sha256:0ded5f17359bbff107af47e422549765de2e17f4829853ed2011225d85a56107')
        self.assertEqual(candidate['derivedCoreDigest'],
                         'sha256:e976d80b529cdc91e5a6f2255d4aeb8db6412a690b039578c75a7dbd76363c22')
        self.assertEqual(origin['normalComponentEnvelopeStatus'],
                         'source-projected candidate; exact hosted encoding and mandatory 76 controls pending')
        self.assertTrue(candidate['candidateSource']['sourceProjectionOnly'])
        self.assertFalse(candidate['candidateSource']['hostedConfirmation'])
        self.assertFalse(candidate['candidateSource']['nativeNormalProofPassed'])
        self.assertFalse(candidate['candidateSource']['mandatory76Reached'])
        self.assertFalse(origin['currentSourceObservation']['normalComponentProduced'])
        self.assertFalse(origin['runtimeQualified'])
        self.assertFalse(origin['generationGrantsAuthority'])
        self.assertEqual(origin['originalBodyImageDigest'],
                         'sha256:eca9883441a2e8ef0b4ea721c53932866d117503382c6e8805cb7d7661fd1b8b')
        self.assertEqual(origin['currentSourceObservation']['retirementNotification']['offset'], 816)

    def test_reviewed_roots_require_public_lifecycle_and_private_pool_entrypoints(self):
        nodes = ([{'id': index, 'originalSymbol': name}
                  for index, name in enumerate(host.ROOT_EXPORTS)]
                 + [{'id': index + len(host.ROOT_EXPORTS), 'originalSymbol': name}
                    for index, name in enumerate(host.ADDITIONAL_ROOT_SYMBOLS)])
        manifest = {'nodes': nodes, 'roots': [
            {'node': index, 'export': name} for index, name in enumerate(host.ROOT_EXPORTS)] + [
            {'node': index + len(host.ROOT_EXPORTS), 'export': None}
            for index, _ in enumerate(host.ADDITIONAL_ROOT_SYMBOLS)]}
        host.reviewed_roots(manifest)
        for change in ('missing', 'wrong-public', 'wrong-private'):
            with self.subTest(change=change):
                altered = {'nodes': [row.copy() for row in nodes],
                           'roots': [row.copy() for row in manifest['roots']]}
                if change == 'missing':
                    altered['roots'].pop()
                elif change == 'wrong-public':
                    altered['roots'][0]['export'] = 'forged'
                else:
                    altered['nodes'][-1]['originalSymbol'] = 'forged'
                with self.assertRaisesRegex(ValueError, 'rust-host-catalogue-reviewed-roots'):
                    host.reviewed_roots(altered)

    def test_component_section_bound_precedes_next_read_and_allocation(self):
        class CountingReader(graph.Reader):
            reads = 0

            def byte(self):
                CountingReader.reads += 1
                return super().byte()

        component = b'\0asm\x0d\0\x01\0' + b'\0\0' * 257
        with patch.object(graph, 'Reader', CountingReader):
            with self.assertRaisesRegex(ValueError, 'rust-host-normal-component-section-bound'):
                host.normal_component_envelope(b'', component)
        # One section id and one one-byte payload length, at most256sections.
        self.assertEqual(CountingReader.reads, 512)
        module = b'\0asm\x01\0\0\0'
        component = b'\0asm\x0d\0\x01\0' + section(1, module) * 3
        with self.assertRaisesRegex(ValueError, 'rust-host-normal-core-section-bound'):
            host.normal_component_envelope(module + b'\0\0' * 513, component)

    def test_main_bytes_preserved_except_exact_consumed_metadata_and_producer_merge(self):
        module = b'\0asm\x01\0\0\0'
        metadata = b'\x10component-type:xoriginal-metadata'
        producers = b'\x09producersoriginal'
        encoded_producers = b'\x09producersnormal-merge'
        code = section(10, b'\x01\x02\0\x0b')
        original = module + code + section(0, metadata) + section(0, producers)
        main = module + code + section(0, encoded_producers)
        component = (b'\0asm\x0d\0\x01\0' + section(1, main)
                     + section(1, module) + section(1, module))
        product = host.normal_component_envelope(original, component)
        self.assertEqual(product['original-wit-metadata.bin'], metadata)
        self.assertEqual(product['normal-component-shell.bin'],
                         b'\0asm\x0d\0\x01\0\x01\0' + section(1, module) * 2)
        changed = component.replace(code, code[:-1] + b'\x01', 1)
        with self.assertRaisesRegex(ValueError, 'rust-host-normal-main-byte-preservation'):
            host.normal_component_envelope(original, changed)


if __name__ == '__main__':
    unittest.main()
