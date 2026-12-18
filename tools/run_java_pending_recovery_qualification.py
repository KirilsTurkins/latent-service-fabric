#!/usr/bin/env python3
"""Finite signed pending-effect backup/restore or mixed-writer schema migration.

Uses the same frozen native tuple, six captured inputs and original owner limits.
This creates one fresh private root and retains every failure. It does not qualify
a packaged operator distribution, immediate HTTP denial or the Phase 4 gate.
"""
from __future__ import annotations

from pathlib import Path
import sys
import time

if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools import run_java_transaction_http_qualification as terminal
from tools.build_observation import file_identity
from tools.build_process_signals import owned_cancellation
from tools.java_transaction_qualification import current_campaign, inputs, packaging, staging
from tools.java_transaction_qualification.campaign import Campaign
from tools.java_transaction_qualification.evidence import Evidence, RecordingClient
from tools.java_transaction_qualification.pending_campaign import PendingCampaign
from tools.java_transaction_qualification.pending_migration import PendingMigration
from tools.phase2_operator_process import bounded_receipt, read_json, write_json
from tools.rust_capsule_project import fresh

EXTRA_COLLECTORS = ('tools/run_java_pending_recovery_qualification.py',
                    'tools/java_transaction_qualification/pending_campaign.py',
                    'tools/java_transaction_qualification/pending_migration.py',
                    'tools/java_transaction_qualification/pending_controls.py')


def parse():
    args = terminal.parse(pending=True)
    inputs.require(args.current_selections is not None and args.current_http_endpoint is not None
                   and args.recovery_helper is not None and args.resume_candidate is None
                   and not args.prepare_authority_only, 'explicit-separate-current-pending-inputs')
    return args


def collector_identity():
    root = Path(__file__).resolve().parents[1]
    return terminal.collector_identity() | {
        name: file_identity(root / name, 'collector', 262144)['digest'] for name in EXTRA_COLLECTORS}


def run(args):
    work = fresh(args.output)
    work.chmod(0o700)
    evidence = Evidence(work / 'evidence')
    client_root = work / 'client'
    client_root.mkdir(mode=0o700)
    migration = args.pending_migration
    mode = 'pending-migration' if migration else 'pending-close'
    scenario = PendingMigration if migration else PendingCampaign
    qualification = 'signedPendingMigrationQualified' if migration else 'signedPendingRestoreCloseQualified'
    schema = 'pending-migration' if migration else 'pending-recovery'
    record = {'schemaVersion': f'latent.java-transaction.{schema}.v1', 'passed': False,
              'trust': 'ephemeral-native-package-test-only', 'nativeSourceCommit': args.native_source_commit,
              'recoverySourceCommit': args.recovery_source_commit, 'conductorSourceCommit': args.conductor_source_commit,
              'sourceIdentityKind': 'supplied-build-identity', 'guestCompiledAgain': False,
              qualification: False,
              'packagedDistributionQualified': False, 'immediateHttpDenialQualified': False,
              'postStageImmediateHttpRollbackQualified': False}
    started = time.monotonic()
    stage, node, peer, client = 'identity', None, None, None
    try:
        with owned_cancellation() as cancellation:
            clock = staging.clock(args.timeout)
            deadline = staging.deadline(clock, args.timeout)
            tools, collectors = terminal.tool_identity(args), collector_identity()
            items, diagnostic = terminal.loaded_inputs(args, work)
            record.update(nativeTools=tools, collectorDigests=collectors, compilerSourceCommit=items[0].compiler_source)
            terminal.input_identity(record, items, diagnostic)
            record['currentHttpEndpoint'] = terminal.current_endpoint(args)
            record['currentHttpEndpointInput'] = file_identity(args.current_http_endpoint, 'endpoint-declaration', 8192)
            record['currentHttpInstallationInputs'] = terminal.current_installation_identity(args)
            client = RecordingClient(args.cli, client_root, cancellation, deadline, evidence, phase4=True)
            primary = None
            try:
                stage = 'package'
                selected = current_campaign.selections(args.portable, args.current_selections,
                                                       args.current_selections_digest)
                signed = packaging.package_current(selected, work / 'packages', args.contracts_tool, args.signer,
                    timeout=max(1, int(min(600, deadline - time.monotonic()))))
                evidence.record('actual-package-fixture', read_json(work / 'packages/package-fixture-receipt.json'))
                stage = 'bootstrap'
                peer, configuration, node = terminal.prepare_environment(client, args, work, signed,
                                                                         node_program=mode)
                stage = 'current-authority'
                full_path, publications, proposals, receipts = terminal.provision(
                    client, args, signed, items, peer, configuration, node)
                stage = 'actual-signed-' + schema
                campaign = Campaign(client, configuration, full_path, signed, items, publications,
                                    proposals, receipts, peer, node)
                record['campaign'] = scenario(campaign, args.recovery_helper, work / schema).execute()
                node.stop()
                peer.stop()
                ordinary, restore = (8, 0) if migration else (6, 1)
                inputs.require(node.ordinal == len(node.shutdown) == ordinary + restore
                               and node.restore_authority_sessions == restore and peer.session == 1,
                               'original-bounded-pending-session-program')
                evidence.passed('actual-pending-physical-retirement', {
                    'ordinaryNodeSessions': ordinary, 'restoreAuthoritySessions': restore,
                    'originalNodeReports': node.shutdown, 'recipient': peer.shutdown})
                stage = 'identity-recheck'
                inputs.require(terminal.tool_identity(args) == tools and collector_identity() == collectors,
                               'qualification-input-changed')
                terminal.recheck_inputs(args, work, record)
                record.update(passed=True)
                record[qualification] = True
            except BaseException as error:
                primary = error
                raise
            finally:
                terminal.close_owners(record, cancellation, node, peer, primary=primary)
    except BaseException as error:
        terminal.failure(record, stage, error)
        record[qualification] = False
    finally:
        record.update(seconds=round(time.monotonic() - started, 6),
                      cliProcesses=client.calls if client else 0, measuredCases=list(evidence.cases))
        if not terminal.finalize_inventory(record, evidence, 'inventory'):
            record[qualification] = False
        write_json(work / 'campaign-receipt.json', record)
    print(bounded_receipt(record))
    return 0 if record['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(run(parse()))
