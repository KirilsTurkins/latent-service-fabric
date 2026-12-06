"""Explicit phase ABI/policy parity; source controls do not qualify transport execution."""
import copy
import hashlib
import json
from pathlib import Path
import re
import struct
import unittest

from jsonschema import Draft202012Validator
from tools.tests import test_capability_policy_schema as policy_controls

ROOT = Path(__file__).resolve().parents[2]
PHASE = 'latent:http/phase-timing@0.4.0'


class HttpPhaseContract(unittest.TestCase):
    def test_explicit_raw_reason_capture_moves_prepaid_owner_without_legacy_parser_fallback(self):
        network = (ROOT/'crates/latent-http/src/network.rs').read_text()
        self.assertIn('pub(crate) struct ResponseSettings', network)
        reason = (ROOT/'crates/latent-http/src/reason.rs').read_text()
        exchange = (ROOT/'crates/latent-http/src/streaming/exchange.rs').read_text()
        response = (ROOT/'crates/latent-http/src/streaming/response.rs').read_text()
        start = exchange.index('let reason = if inner.phase_timing {')
        connect = exchange.index('network::connect_with_reason(', start)
        self.assertIn('MAXIMUM_HTTP_REASON_BYTES', exchange[start:connect])
        self.assertIn('None', exchange[start:connect])
        legacy = network.split('pub(crate) async fn connect_for(', 1)[1].split(
            'pub(crate) async fn connect_with_reason(', 1)[0]
        self.assertIn('reason: None', legacy)
        self.assertIn('let before = buffer.filled().len();', network)
        self.assertIn('reason.observe(&buffer.filled()[before..]);', network)
        self.assertIn('settings.reason.is_none() || http.reason.is_some()', network)
        self.assertIn('.take()', network.split('pub fn take_reason(', 1)[1].split('pub(crate) struct OwnedRequestBody', 1)[0])
        self.assertIn('connection.take_reason(reply.version(), reply.status().as_u16())?', response)
        self.assertNotIn('canonical_reason()', response)
        self.assertNotIn('hyper::ext::ReasonPhrase', response)
        self.assertIn('self.parser.status != status', reason)
        self.assertIn('self.buffer.advance_written(self.parser.length)?;', reason)
        self.assertIn('self.observed > 32768', reason)
        self.assertIn('self.length == MAXIMUM_HTTP_REASON_BYTES', reason)
        self.assertIn('self.status != 101', reason)
        self.assertNotIn('Vec<', reason)

    def test_explicit_v7_matrix_retains_v6_sources_and_exact_native_identity(self):
        previous = json.loads((ROOT/'wit/host-abi-phase3-v6.json').read_bytes())
        matrix = json.loads((ROOT/'wit/host-abi-phase3-v7.json').read_bytes())
        Draft202012Validator(json.loads((ROOT/'schemas/host-abi-profile.schema.json').read_bytes())).validate(matrix)
        self.assertEqual(matrix['interfaces'][:-1], previous['interfaces'])
        self.assertEqual(matrix['interfaces'][-1]['interface'], PHASE)
        self.assertIs(matrix['interfaces'][-1]['installed'], False)
        self.assertEqual(matrix['id'], 'lsf-host-abi-phase3-v7')
        self.assertEqual(matrix['world'], 'latent:platform/capsule@0.7.0')
        self.assertEqual(matrix['wasmtimeVersion'], previous['wasmtimeVersion'])
        self.assertEqual(matrix['guestGenerator'], previous['guestGenerator'])
        digest = hashlib.sha256(b'lsf-host-abi-profile-v1\0')
        def frame(value):
            digest.update(struct.pack('<Q',len(value)));digest.update(value)
        frame(matrix['id'].encode());digest.update(struct.pack('<Q',len(matrix['interfaces'])))
        for entry in matrix['interfaces']:
            raw=(ROOT/entry['source']).read_bytes()
            self.assertNotIn(b'\r',raw)
            self.assertEqual(entry['sourceSha256'],'sha256:'+hashlib.sha256(raw).hexdigest())
            frame(entry['interface'].encode());frame(entry['package'].encode())
            digest.update(bytes([entry['binding']=='provider',entry['asynchronous']]))
            frame(raw)
        self.assertEqual(matrix['digest'],'sha256:'+digest.hexdigest())
        world=(ROOT/'wit/platform/runtime-phase3-http-phases/world.wit').read_text()
        self.assertEqual(set(re.findall(r'^\s*import ([^;]+);',world,re.M)),
            {entry['interface'] for entry in matrix['interfaces']})

    def test_v7_never_changes_the_frozen_default_or_old_manifest(self):
        raw = (ROOT/'wit/host-abi-phase3-v6.json').read_bytes()
        self.assertEqual(json.loads(raw)['wasmtimeVersion'], '48.0.11')
        self.assertEqual(raw.count(b'48.0.11'), 1)
        self.assertEqual(hashlib.sha256(raw.replace(b'48.0.11', b'48.0.6')).hexdigest(),
            '64464b6e67fc84d6fa18495bfe8a8c00b08135aa7f8fe49bcb00039809275632')
        core=(ROOT/'crates/latent-core/src/host_profile.rs').read_text()
        self.assertIn('pub const PHASE3_HOST_ABI_CURRENT: HostAbiProfile = PHASE3_HOST_ABI_V5;',core)
        selected=re.search(r'const PHASE3_V7_INTERFACES:.*?= \[(.*?)\n\];',core,re.S).group(1)
        self.assertEqual([int(x) for x in re.findall(r'PHASE3_V6_INTERFACES\[(\d+)\]',selected)],list(range(16)))
        self.assertIn('interface: "'+PHASE+'"',selected)
        self.assertIn('http_phase_timing: false',(ROOT/'crates/latent-wasmtime/src/config.rs').read_text())
        policy=(ROOT/'crates/latent-policy/src/capability.rs').read_text()
        supported=policy.split('fn supported_contract(value: &str) -> bool {',1)[1].split('\nfn operation(',1)[0]
        self.assertIn('"latent:http/phase-timing@0.4.0"',supported)
        self.assertIn('latent_core::PHASE3_HOST_ABI_CURRENT',supported)
        control=(ROOT/'crates/latent-capabilities/src/broker/io.rs').read_text()
        self.assertIn('type OperationWeak = SharedWeak<Operation>;',control)
        stop = re.search(r'pub struct IoStopHandle\s*\{([^}]*)\}', control).group(1)
        self.assertEqual(re.findall(r'(\w+)\s*:\s*([^,]+)', stop),
            [('operation', 'OperationWeak')])
        for name in ('streaming.rs','streaming/exchange.rs'):
            operation=(ROOT/'crates/latent-http/src'/name).read_text()
            retained=operation.index('let original_owner =')
            released=operation.index('drop(original_owner);',retained)
            self.assertIn('.await;',operation[retained:released])

    def test_new_schema_rules_preserve_every_original_constraint(self):
        expected={'capability-policy':'61da651075da1823bd7b3e7b5e4d05485e9269a418cc9a1f712fe2f024ea351c',
            'capability-provider-binding':'58095d3571f1c06ce0f3c0d6229e3ea3357ef284e51c0977b7ea077fbe310c51'}
        for name,identity in expected.items():
            value=json.loads((ROOT/f'schemas/{name}.schema.json').read_bytes())
            subject=value['$defs']['rule'] if name=='capability-policy' else value
            subject['properties']['capability']['enum'].remove(PHASE)
            added=[row for row in subject['allOf'] if row['if']['properties']['capability']['const']==PHASE]
            self.assertEqual(len(added),1)
            original=next(row for row in subject['allOf']
                if row['if']['properties']['capability']['const']=='latent:http/streaming@0.3.0')
            same=copy.deepcopy(added[0]);same['if']['properties']['capability']['const']='latent:http/streaming@0.3.0'
            self.assertEqual(same,original)
            subject['allOf'].remove(added[0])
            state = next(row for row in subject['allOf']
                if row['if']['properties']['capability']['const'] == 'latent:state/key-value@0.2.0')
            properties = state['then']['properties']
            if name == 'capability-provider-binding':
                properties = properties['restriction']['properties']
            operations = properties['operations']['items']['enum']
            # Independently added state operations do not alter the frozen baseline.
            for operation in ('namespace-enroll-inbox-source', 'read-delegated-result',
                              'reclaim-retired-payload'):
                self.assertEqual(operations.count(operation), 1)
                operations.remove(operation)
            stream = next(row for row in subject['allOf']
                          if row['if']['properties']['capability']['const'] == 'latent:network/streams@0.1.0')
            stream_properties = stream['then']['properties']
            if name == 'capability-provider-binding':
                stream_properties = stream_properties['restriction']['properties']
            stream_ops = stream_properties['operations']['items']['enum']
            self.assertEqual(stream_ops.count('resolve-ipv4'), 1)
            self.assertEqual(stream_ops.index('resolve-ipv4'), stream_ops.index('connect') + 1)
            stream_ops.remove('resolve-ipv4')
            canonical=json.dumps(value,sort_keys=True,separators=(',',':')).encode()
            self.assertEqual(hashlib.sha256(canonical).hexdigest(),identity)

    def test_explicit_phase_policy_retains_http_resources_limits_and_closed_operations(self):
        validator=policy_controls.CapabilityPolicySchemaTests().validator('capability-policy')
        rule={'id':'phase','effect':'allow','principals':[{'kind':'user','subject':'alice'}],
            'services':['test'],'publications':['publication:sha256:'+'1'*64],
            'capability':PHASE,'operations':['open','finish','read'],
            'resources':{'kind':'http','origins':[{'scheme':'http','host':'127.0.0.1','port':80}],
                'methods':['GET'],'paths':['/'],'pathPrefixes':[]},
            'ceiling':{'operations':3,'inputBytes':0,'outputBytes':128,'wallTimeMillis':100}}
        value={'formatVersion':1,'tenant':'test','rules':[rule]}
        validator.validate(value)
        for changes in ({'operations':['connect']},{'operations':['open','open']},
                {'resources':{'kind':'context'}},{'capability':'latent:http/phase-timing@0.3.0'},
                {'ceiling':{**rule['ceiling'],'outputBytes':67108865}}):
            self.assertFalse(validator.is_valid({**value,'rules':[{**rule,**changes}]}))
