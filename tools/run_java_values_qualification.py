#!/usr/bin/env python3
"""Run one exact signed Java state-value or post-stage HTTP component.

This isolated fixture grants only state, staging and deferred-dispatch authority;
no immediate HTTP authority is granted to the guest. It retains failed evidence.
"""
from __future__ import annotations

import argparse
import base64
import os
from pathlib import Path
import re
import socket
import sys
import time

if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools import run_java_transaction_http_qualification as terminal
from tools import run_java_early_http_qualification as early
from tools.build_observation import build_environment, file_identity
from tools.build_process_signals import owned_cancellation
from tools.java_transaction_qualification import configuration as cfg, current_recipient, diagnostic_campaign
from tools.java_transaction_qualification import http, inputs, lifecycle, packaging, policies, acceptance_inputs, staging
from tools.java_transaction_qualification.evidence import encoded
from tools.java_transaction_qualification.campaign import Campaign, command_input, precondition, rpc_result
from tools.java_transaction_qualification.current_inputs import CurrentSelection
from tools.java_transaction_qualification import early_http_campaign, installed_inputs, poststage_http_inputs
from tools.java_transaction_qualification.evidence import Evidence, RecordingClient, native
from tools.phase2_operator_process import bounded_receipt, read_json, write_json
from tools.rust_capsule_build import Commands
from tools.rust_capsule_project import fresh, read_file

NAME = 'put-once-values'
POSTSTAGE = poststage_http_inputs.VARIANT
COLLECTORS = ('tools/run_java_values_qualification.py', 'tools/build_phase4_client_probes.py', 'tools/phase4_client_campaign.py',
              'tools/phase4_client_probes.py', 'tools/phase4_client_management.py', 'tools/run_phase4_client_reply_loss.py',
              'tools/owned_process_worker.py', 'tools/owned_test_process.py', 'tools/phase4_client_metrics.py',
              'tools/java_transaction_qualification/acceptance_inputs.py',
              'tools/java_transaction_qualification/early_http_campaign.py',
              'tools/java_transaction_qualification/poststage_http_inputs.py',
              'docs/testing/evidence/java-values-capture-5f-2026-11-05.json')


def selection(path, expected):
    inputs.require(path.is_absolute() and path.is_file() and not path.is_symlink()
                   and re.fullmatch(r'sha256:[0-9a-f]{64}', expected or ''), 'explicit-values-selection')
    raw = read_file(path, 8192)
    inputs.require(inputs.digest(raw) == expected, 'values-selection-digest')
    value = inputs.decode(raw, 8192)
    inputs.require(set(value) == {'schemaVersion', 'selection'}
                   and value['schemaVersion'] in ('latent.java.values-selection.v1', 'latent.java.poststage-selection.v1')
                   and isinstance(value['selection'], dict)
                   and set(value['selection']) == early.terminal_current_fields(), 'closed-values-selection')
    row = value['selection']
    result = CurrentSelection(row['sourceCommit'], row['variant'], row['reportDigest'],
                              row['componentDigest'], row['compilerInputsDigest'])
    poststage = value['schemaVersion'] == 'latent.java.poststage-selection.v1'
    result._validate((POSTSTAGE,) if poststage else (NAME,))
    inputs.require(not poststage or result.source_commit == installed_inputs.SOURCE, "installed-poststage-source")
    return result


def operations(item, publication, incarnation):
    raw = read_file(item.directory / 'project/transaction-binding.json', 131072)
    companion = inputs.decode(raw)
    inputs.require(inputs.digest(raw) == item.companion_digest and item.name in (NAME, POSTSTAGE)
        and item.requirements_digest is not None and companion['capsule'] == cfg.SERVICE
        and companion['deployment'] == companion['binding'] == cfg.DEPLOYMENT
        and companion['namespace'] == cfg.NAMESPACE
        and re.fullmatch(r'publication:sha256:[0-9a-f]{64}', publication)
        and re.fullmatch(r'[0-9a-f]{64}', incarnation), 'values-original-operation-identities')
    inputs.require(companion['operations'] == [
        {'operation': name, 'mode': 'strict-command' if name == 'update' else 'fresh-query',
         'inputFormat': 'lsf-wit-values-v1', 'resultFormat': 'lsf-wit-values-v1'}
        for name in ('update', 'query', 'scan')], 'values-exact-operations')
    rows = []
    for name in ('update', 'query', 'scan'):
        row = {'tenant': cfg.TENANT, 'componentDigest': item.component_digest, 'publication': publication,
            'contract': cfg.CONTRACT, 'function': name, 'deployment': cfg.DEPLOYMENT, 'route': cfg.DEPLOYMENT,
            'binding': cfg.DEPLOYMENT, 'companionDigest': item.companion_digest, 'incarnation': 1,
            'resultPolicy': cfg.RESULT_POLICY, 'statePolicies': [cfg.STATE_POLICY]}
        if name == 'update':
            row['deferredHttp'] = {'requirementsDigest': item.requirements_digest, 'providerId': 'http',
                'providerIncarnation': incarnation, 'credentialReference': 'java-current-http',
                'stagingBinding': 'java-staging-installed', 'stagingPolicies': [cfg.STAGING_POLICY],
                'dispatchBinding': 'java-dispatch-installed', 'dispatchPolicies': [cfg.DISPATCH_POLICY],
                'dispatchAuthority': {'formatVersion': 1, 'mode': (
                    'signed-service-integration-deny-guest-http' if item.name == POSTSTAGE
                    else 'signed-service-integration')}}
        rows.append(row)
    return rows


def package(args, item, output, timeout):
    output = fresh(output)
    commands = Commands(output, output, build_environment(output), deadline_seconds=timeout,
                        command_seconds=min(timeout, 600))
    group = "poststage" if item.name == POSTSTAGE else "values"
    inputs.require(item.name == NAME or (item.name == POSTSTAGE and item.compiler_source == installed_inputs.SOURCE),
                   "exact-installed-denial-or-values")
    mode = (installed_inputs.signing_mode(group, (item,)) if item.compiler_source == installed_inputs.SOURCE
            else 'fixture-sign-java-values-input')
    packaging.prepare(item, output / item.name, args.contracts_tool, args.signer, commands)
    commands.run('values-signing', args.signer, mode,
                 output / 'signed', item.compiler_source, output / item.name)
    releases = read_json(output / 'signed/release-set.json')
    inputs.require(releases['schemaVersion'] == 'latent.component.signing-fixture.v1'
        and releases['trust'] == 'ephemeral-native-package-test-only' and len(releases['releases']) == 1
        and releases['releases'][0]['componentDigest'] == item.component_digest
        and releases['releases'][0]['name'] == 'java718-' + item.name, 'exact-values-signed-package')
    write_json(output / 'package-fixture-receipt.json', {'passed': True, 'commands': commands.records,
        'input': item.observation(), 'guestCompiledAgain': False, 'signedExecutionQualified': False})
    return output / 'signed'


def scan_path(prefix, limit=1, cursor=None):
    raw = encoded([list(prefix), limit, {'none': None} if cursor is None else {'some': list(cursor)}])
    return lifecycle.PATHS['scan'] + '?input=' + base64.urlsafe_b64encode(raw).decode().rstrip('=')


def checked_page(campaign, prefix, limit, count):
    response = campaign.result(campaign.socket('scan', path=scan_path(prefix, limit)))
    inputs.require(response['disposition'] == 'query', 'actual-scan-read-only')
    frame = inputs.decode(http.canonical_base64(response['result']['body-base64'], 131072))
    inputs.require(isinstance(frame, list) and len(frame) == 1 and set(frame[0]) == {'ok'}, 'actual-scan-result')
    page = frame[0]['ok']
    inputs.require(set(page) == {'count', 'encoded-bytes', 'view-version', 'next-cursor'}
                   and type(page['count']) is int and page['count'] == count
                   and isinstance(page['encoded-bytes'], str)
                   and (0 < int(page['encoded-bytes']) <= 4194304 if count else page['encoded-bytes'] == '0')
                   and bytes(page['view-version']) == http.view_token(response['state-view']),
                   'signed-scan-page-view')
    return page


def refused_cursor(reply):
    body = inputs.decode(reply['body'], http.MAX_BODY)
    inputs.require(reply['status'] == 502 and set(body) == http.FIELDS
                   and body['profile'] == 'transaction-http-v1' and body['disposition'] == 'query'
                   and body['representation'] == 'receipt-only' and body['effect-ids'] == []
                   and all(body[field] is None for field in http.FIELDS - {
                       'profile', 'disposition', 'representation', 'effect-ids'})
                   and [v for k, v in reply['headers'] if k.lower() == 'cache-control'] == ['no-store']
                   and [v for k, v in reply['headers'] if k.lower() == 'content-type'] == [http.RESULT_MEDIA]
                   and not any(k.lower() == 'set-cookie' for k, _ in reply['headers']),
                   'stale-scan-cursor-refusal')


def scan_boundaries(campaign, publication, cursor):
    client = campaign.client
    before = lifecycle.inspect_namespace(client, publication)
    for path in (scan_path([256]), scan_path(b'aggregate/', cursor=[0, 256]), scan_path([255], 4294967296)):
        refused = campaign.socket('scan', path=path)
        inputs.require(refused['status'] == 400 and refused['body'] == b'Bad request\n',
                       'invalid-list-option-or-count-must-be-refused')
    # The first page predates two commits. A new activation may not resume it on the new view.
    stale = campaign.socket('scan', path=scan_path(b'aggregate/', cursor=cursor))
    refused_cursor(stale)
    empty = checked_page(campaign, [255], 1, 0)
    all_keys = checked_page(campaign, b'aggregate/', 2, 2)
    inputs.require(empty['next-cursor'] == all_keys['next-cursor'] == {'none': None}
                   and empty['view-version'] == all_keys['view-version'], 'recovered-scan-page')
    fresh, _ = campaign.query(18446744073709551615)
    after = lifecycle.inspect_namespace(client, publication)
    inputs.require(bytes(all_keys['view-version']) == http.view_token(fresh['state-view'])
                   and all(before[name] == after[name] for name in ('view', 'commandCount', 'pendingEffectCount')),
                   'signed-scan-no-persistent-change')
    client.evidence.passed('signed-java-query-value-boundaries', {
        'overLimit': ['prefix-u8', 'cursor-option-u8', 'page-u32'], 'staleStatus': stale['status'],
        'originalCursorBytes': len(cursor), 'empty': empty, 'page': all_keys, 'after': fresh})


def execute(client, configuration, path, signed, item, publication, documents, receipts, peer, node):
    campaign = Campaign(client, configuration, path, signed, (item,), {item.name: publication}, documents, receipts, peer, node)
    before, current = campaign.query(0)
    inputs.require(current['key-version'] == {'none': None}, 'values-initial-key-absent')
    # Use raw wire bytes for invalid input. The regular generated helper cannot
    # construct a WIT u32 outside its declared range.
    key = 'java-values-delta-over-limit'
    bad = campaign.socket('command', original_key=key, condition=precondition(current),
                          body=b'[{"delta":4294967296,"reject":false}]')
    inputs.require(bad['status'] == 400 and bad['body'] == b'Bad request\n',
                   'actual-unsigned-argument-refusal')
    inputs.require(campaign.socket('result', original_key=key)['status'] == 404
                   and lifecycle.inspect_namespace(client, publication)['commandCount'] == '0',
                   'invalid-value-must-not-create-command')
    fresh, current = campaign.query(0)
    inputs.require(current['key-version'] == {'none': None}, 'no-write-from-invalid-value')
    client.evidence.passed('signed-java-over-limit-input-and-fresh-query', {
        'status': bad['status'], 'after': fresh, 'commandCount': 0})
    observed = []
    for key, selector, expected in (('java-values-unsigned-input-maximum', 4294967295, 4294967295),
                                    ('java-values-high-bit', 4294967280, 9223372036854775808),
                                    ('java-values-unsigned-maximum', 4294967281, 18446744073709551615)):
        condition = precondition(current)
        body = command_input(selector)
        result = campaign.result(campaign.socket('command', original_key=key, body=body, condition=condition))
        inputs.require(result['disposition'] == 'committed' and http.aggregate(result)['count'] == str(expected),
                       'actual-full-width-unsigned-command-result')
        durable = lifecycle.lookup(client, publication, key)
        rpc_result(durable, result, publication, key)
        effect = campaign.wait_effect(publication, key, result)
        recipient = campaign.peer_record(result['effect-ids'][0])
        replay = campaign.result(campaign.socket('command', original_key=key, body=body, condition=condition))
        http.replay(result, replay)
        query, current = campaign.query(expected)
        if not observed:
            first = checked_page(campaign, b'aggregate/', 1, 1)
            cursor = first['next-cursor']['some']
            inputs.require(type(cursor) is list and 0 < len(cursor) <= 1024
                           and all(type(byte) is int and 0 <= byte <= 255 for byte in cursor),
                           'original-scan-cursor')
        # The guest throws unless the UTF-8 key/value and absent option survive
        # a fresh query; each entry also enforces a new static instance.
        observed.append({'command': result, 'durable': durable, 'effect': effect,
                         'recipientAcceptance': recipient, 'query': query, 'replay': replay})
    scan_boundaries(campaign, publication, cursor)
    node.stop()
    peer.stop()
    client.evidence.passed('signed-java-state-value-roundtrips', {'before': before, 'cases': observed,
        'recipientDeliveryQualified': False})
    return {'before': before, 'cases': observed, 'recipientDeliveryQualified': False}


def parse():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--client-products', type=Path, help='Run six prepared external SDKs with reply loss and restart')
    for name in ('cli', 'node', 'aot-compiler', 'contracts-tool', 'signer', 'capture', 'selection',
                 'current-http-endpoint', 'current-http-installation', 'current-http-tls', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    for name in ('selection-digest', 'native-source-commit', 'conductor-source-commit'):
        parser.add_argument('--' + name, required=True)
    parser.add_argument('--timeout', type=int, default=1200)
    args = parser.parse_args()
    inputs.require(sys.platform == 'linux' and sys.version_info >= (3, 13)
        and 0 < args.timeout <= 1200 and all(re.fullmatch(r'[0-9a-f]{40}', value)
        for value in (args.native_source_commit, args.conductor_source_commit)), 'explicit-values-linux-sources')
    for name in ('cli', 'node', 'aot_compiler', 'contracts_tool', 'signer'):
        path = getattr(args, name)
        inputs.require(path.is_absolute() and path.is_file() and not path.is_symlink(), 'actual-native-executable')
    inputs.require(args.capture.is_absolute() and args.capture.is_dir() and not args.capture.is_symlink()
                   and args.output.is_absolute(), 'explicit-values-roots')
    selection(args.selection, args.selection_digest)
    terminal.current_endpoint(args)
    terminal.current_installation(args)
    return args


def collector_identity():
    root = Path(__file__).resolve().parents[1]
    return terminal.collector_identity() | {
        name: file_identity(root / name, 'collector', 262144)['digest'] for name in COLLECTORS}


def environment(client, args, work, signed, item):
    endpoint = terminal.current_endpoint(args)
    installation = terminal.current_installation(args)
    tls = work / 'tls'
    tls.mkdir(mode=0o700)
    for name in ('ca.der', 'server.pem', 'key.pem'):
        with (tls / name).open('xb') as target:
            target.write(read_file(args.current_http_tls / name, 65536))
        (tls / name).chmod(0o600)
    credential_root = work / 'credentials'
    credential_root.mkdir(mode=0o700)
    credential = credential_root / 'put-once-header'
    with credential.open('xb') as output:
        output.write(b'Bearer ' + os.urandom(32).hex().encode())
    credential.chmod(0o600)
    recipient_root, node_root = work / 'recipient', work / 'node'
    recipient_root.mkdir(mode=0o700)
    node_root.mkdir(mode=0o700)
    declaration = work / 'current-http-endpoint.json'
    write_json(declaration, endpoint)
    declaration.chmod(0o600)
    peer = lifecycle.Peer(client, recipient_root, tls, credential, endpoint['endpointIncarnation'],
                          port=endpoint['origin']['port'], current_declaration=declaration)
    try:
        configuration = cfg.configure(node_root, signed, args.aot_compiler, tls, None, peer.port, credential,
                                      deferred_endpoint=endpoint, current_http_installation=installation)
        preview = inputs.decode(native(client, args.node, 'values-http-native-preview',
            'inspect-configured-http-effects', '--config', configuration.path, timeout=120), 65536)
        inputs.require(set(preview) == {'schemaVersion', 'adapters'}
            and preview['schemaVersion'] == 'latent.configured-http-effect-inspection.v1'
            and len(preview['adapters']) == 1, 'actual-java-values-preview')
        marker = inputs.decode(read_file(item.directory / 'project/java-current-http-profile.json', 8192))
        inputs.require(preview['adapters'][0]['profile']['idempotency_profile'] == marker['idempotencyProfile'],
                       'actual-values-profile-matches-capture')
        client.evidence.record('values-native-preview', preview)
        lifecycle.admission_lease_interval(client)
        node = lifecycle.Node(client, args.node, node_root, current_publication_program=True,
                              current_program='early-http-recovery' if args.client_products else 'early-http')
        return peer, configuration, node
    except BaseException:
        peer.close()
        raise


def run(args):
    work = fresh(args.output)
    work.chmod(0o700)
    evidence = Evidence(work / 'evidence')
    client_root = work / 'client'
    client_root.mkdir(mode=0o700)
    record = {'schemaVersion': 'latent.java.values-qualification.v1', 'passed': False,
        'trust': 'ephemeral-native-package-test-only', 'nativeSourceCommit': args.native_source_commit,
        'conductorSourceCommit': args.conductor_source_commit, 'sourceIdentityKind': 'supplied-build-identity',
        'guestCompiledAgain': False, 'signedGuestExecutionQualified': False,
        'valueRoundtripQualified': False, 'packagedDistributionQualified': False}
    started = time.monotonic()
    stage, node, peer, client = 'identity', None, None, None
    try:
        with owned_cancellation() as cancellation:
            clock = staging.clock(args.timeout)
            deadline = staging.deadline(clock, args.timeout)
            selected = selection(args.selection, args.selection_digest)
            poststage = selected.variant == POSTSTAGE
            inputs.require(not (poststage and args.client_products), "client-campaign-requires-values-guest")
            if args.client_products:
                from tools import phase4_client_campaign
                record.update(schemaVersion="latent.external-client-recovery.v1", externalRecoveryQualified=False)
            loader = poststage_http_inputs if poststage else acceptance_inputs
            if poststage:
                record.update(schemaVersion="latent.java.poststage-qualification.v1", postStageRollbackQualified=False)
            item = loader.load(args.capture, selected)
            tools = {name: file_identity(getattr(args, name), name, 1073741824)
                     for name in ('cli', 'node', 'aot_compiler', 'contracts_tool', 'signer')}
            collectors = collector_identity()
            record.update(nativeTools=tools, collectorDigests=collectors, input=item.observation(),
                compilerSourceCommit=item.compiler_source, selectionDigest=args.selection_digest,
                currentHttpEndpoint=terminal.current_endpoint(args),
                currentHttpInstallationInputs=terminal.current_installation_identity(args))
            client = RecordingClient(args.cli, client_root, cancellation, deadline, evidence, phase4=True)
            primary = None
            try:
                stage = 'package'
                signed = package(args, item, work / 'packages', max(1, int(min(600, deadline - time.monotonic()))))
                evidence.record('values-signed-package', read_json(work / 'packages/package-fixture-receipt.json'))
                stage = 'bootstrap'
                peer, configuration, node = environment(client, args, work, signed, item)
                stage = 'publish'
                node.start(configuration.path, current_session='publish')
                publication = early.publish(client, signed, item)
                node.stop()
                lifecycle.admission_lease_interval(client)
                rows = operations(item, publication, peer.incarnation)
                if args.client_products:
                    update, = [row for row in rows if row["function"] == "update"]
                    update["resultDelegation"] = dict(phase4_client_campaign.DELEGATION)
                path = configuration.selected(configuration.path.parent / 'values-runtime.json', rows)
                stage = 'inspection'
                value = inputs.decode(native(client, args.node, 'values-host-inspection',
                    'inspect-transaction-hosts', '--config', path, timeout=120), 262144)
                hosts = policies.ObservedHosts.read(value, rows, intent_operation='http', single_http=True)
                documents = policies.documents(hosts, {item.name: publication}, current_http_endpoint=terminal.current_endpoint(args),
                                               single_http=True)
                inputs.require({row['capability'] for row in documents['deploymentGrants']} == {
                    policies.STATE_CONTRACT, policies.INTENT_CONTRACT, *[v[0] for v in cfg.CLOCKS.values()]},
                    'values-guest-has-no-immediate-http-grant')
                evidence.record('values-native-hosts', value)
                evidence.record('values-policy-proposals', documents)
                lifecycle.admission_lease_interval(client)
                stage = 'authority'
                node.start(configuration.path, current_session='authority')
                if args.client_products:
                    documents["policies"][cfg.STATE_POLICY]["rules"].append(policies.rule(
                        "support-result-reader", "user", cfg.BOB, [publication], policies.STATE_CONTRACT,
                        ["read-delegated-result"], {"kind": "state", "scopes": [policies.scope(hosts.alice)]}))
                receipts = policies.apply(client, documents)
                lifecycle.deploy(client, signed, item, publication, documents['deploymentGrants'], configuration.authority)
                node.stop()
                lifecycle.admission_lease_interval(client)
                stage = 'namespace-create'
                node.start(path, current_session='namespace-create')
                lifecycle.create_namespace(client, item, publication)
                node.stop()
                lifecycle.admission_lease_interval(client)
                stage = 'actual-java-poststage' if poststage else 'actual-java-values'
                node.start(path, current_session='early-http-runtime')
                invocation = (client, configuration, path, signed, item, publication, documents, receipts)
                if args.client_products:
                    stage = "external-client-recovery"
                    record["campaign"] = phase4_client_campaign.execute(args.client_products, *invocation, peer, node)
                elif poststage:
                    record["campaign"] = early_http_campaign.execute(*invocation, node, poststage_peer=peer)
                else:
                    record["campaign"] = execute(*invocation, peer, node)
                sessions = 6 if args.client_products else 4
                inputs.require(node.ordinal == sessions and node.restore_authority_sessions == 0 and len(node.shutdown) == sessions,
                               'exact-values-retired-sessions')
                evidence.passed('values-physical-retirement', {'nodeSessions': node.shutdown, 'recipient': peer.shutdown})
                stage = 'identity-recheck'
                inputs.require(loader.load(args.capture, selection(args.selection, args.selection_digest)) == item
                    and collector_identity() == collectors
                    and {name: file_identity(getattr(args, name), name, 1073741824) for name in tools} == tools,
                    'values-qualification-input-changed')
                record.update(passed=True, signedGuestExecutionQualified=True)
            except BaseException as error:
                primary = error
                raise
            finally:
                terminal.close_owners(record, cancellation, node, peer, primary=primary)
    except BaseException as error:
        terminal.failure(record, stage, error)
    finally:
        record.update(seconds=round(time.monotonic() - started, 6), cliProcesses=client.calls if client else 0,
                      measuredCases=list(evidence.cases))
        if terminal.finalize_inventory(record, evidence, 'inventory') and record['passed']:
            field = 'postStageRollbackQualified' if 'postStageRollbackQualified' in record else 'valueRoundtripQualified'
            record['externalRecoveryQualified' if args.client_products else field] = True
        write_json(work / 'campaign-receipt.json', record)
    print(bounded_receipt(record))
    return 0 if record['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(run(parse()))
