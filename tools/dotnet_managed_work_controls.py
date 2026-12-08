"""Actual CLR Task controls for the copied registry core, with explicit test ports."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import shutil
import sys

if __package__ in {None, ''}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.build_observation import build_environment, file_identity
from tools.dotnet_guest import http_errors, managed_work
from tools.phase2_operator_process import require
from tools.rust_capsule_build import Commands
from tools.rust_capsule_project import ROOT, fresh, inventory, read_file, snapshot, write_json

FIXTURE = 'sdk/dotnet-guest/tests/fixtures/managed-work-state-control'
BRIDGE_FIXTURE = FIXTURE+'/ReserveBridgeControl.cs.in'
SOURCES = (FIXTURE+'/Control.csproj', FIXTURE+'/Program.cs', FIXTURE+'/Bindings.cs',
    'sdk/dotnet-guest/tools/http-errors/ManagedWorkRuntime.cs',
    'sdk/dotnet-guest/tools/http-errors/ManagedWorkTimers.cs', 'sdk/dotnet-guest/global.json',
    'tools/dotnet_guest/async_exports.py', BRIDGE_FIXTURE)
BRIDGE_CASES = tuple((kind, mode) for kind in (0, 3, 5, 6, 7)
    for mode in ('refusal', 'ok', 'zero-both', 'zero-generation', 'zero-id', 'exception'))
SETTLEMENT_CASES = ('dequeue-settlement-refusal-retains-owner',)
QUEUE_SETTLEMENT_CASES = (
    'queue-dequeue-refusal-prevents-retry', 'queue-dequeue-unknown-prevents-retry')
INLINE_QUEUE_SETTLEMENT_CASES = ('inline-pop-ack-refused', 'inline-pop-ack-unknown')
INLINE_OWNER_SETTLEMENT_CASES = ('inline-pop-owner-settlement-refused', 'inline-pop-owner-settlement-unknown')
INLINE_PRIMARY_SETTLEMENT_CASES = ('inline-primary-settlement-refused', 'inline-primary-settlement-unknown')
ROLLBACK_SETTLEMENT_CASES = (
    'queue-before-insertion-refusal-retains-owner', 'queue-before-insertion-unknown-retains-owner')
OWNER_SETTLEMENT_CASES = (
    'task-settlement-refusal-revokes-context',
    'task-settlement-unknown-revokes-context',
    'callback-settlement-refusal-prevents-retry',
    'callback-settlement-unknown-prevents-retry')
RESULT_SETTLEMENT_CASES = (
    'result-settlement-refusal-prevents-finalization',
    'result-settlement-unknown-prevents-finalization')
CONVERSION_SETTLEMENT_CASES = (
    'fault-conversion-refusal-retains-both', 'fault-conversion-unknown-retains-both',
    'fault-dispatch-settlement-refusal-preserves-error', 'fault-dispatch-settlement-unknown-preserves-error')
OBSERVED_RESULT_SETTLEMENT_CASES = (
    'observed-result-settlement-refusal-retains-custody', 'observed-result-settlement-unknown-retains-custody')
REQUIRED_RESULT_SETTLEMENT_CASES = (
    'required-result-settlement-refusal-retains-custody', 'required-result-settlement-unknown-retains-custody')
ROOT_SETTLEMENT_CASES = (
    'storage-settlement-refusal-fences-root', 'storage-settlement-unknown-fences-root',
    'root-settlement-refusal-fences-finalization', 'root-settlement-unknown-fences-finalization',
    'root-context-clear-failure-fences-finalization',
    'storage-and-context-clear-fail-fences-finalization')
CASES = (
    'synchronous-work-tables-stay-empty', 'first-producer-publishes-all-work-tables',
    'startup-preinstall-producers-unchanged', 'startup-native-refusal-settles-root',
    'startup-pre-root-allocation-failure',
    'startup-readiness-failure-before-install', 'startup-readiness-failure-before-root',
    'startup-readiness-failure-after-root-publication',
    'startup-initial-ready-remains-retryable', 'startup-initial-ready-after-execution-poisons',
    'startup-initial-readiness-error-after-execution', 'startup-untracked-enter-initial-probe',
    'startup-readiness-failure-after-root', 'startup-readiness-failure-after-native',
    'startup-readiness-failure-after-context', 'startup-ready-during-allocation', 'startup-ready-during-root-publication',
    'startup-ready-during-root-reservation', 'startup-ready-during-native-reservation', 'startup-ready-during-context',
    'startup-untracked-enter-root', 'startup-untracked-enter-root-publication',
    'startup-untracked-unwrap-root', 'startup-untracked-inner-native',
    'startup-untracked-schedule-root', 'startup-untracked-continuation-native',
    'startup-untracked-created-async-context', 'startup-untracked-required-transport-root',
    'startup-untracked-continuation-failed-native', 'startup-untracked-observed-context',
    'startup-untracked-ensure-join-ready-native',
    'startup-untracked-dequeue-native', 'startup-untracked-pop-context',
    'startup-untracked-bind-allocation', 'startup-untracked-timer-accepted-root', 'startup-untracked-timer-enter-native',
    'startup-untracked-timer-deleted-context', 'startup-untracked-enqueue-success-root',
    'startup-untracked-enqueue-fault-native', 'startup-untracked-timer-changed-context',
    'startup-untracked-timer-leave-root', 'startup-untracked-exit-native',
    'startup-untracked-callback-completed-context', 'startup-untracked-completed-allocation',
    'startup-poisoned-cleanup-preserves-primary',
    'startup-native-refusal-root-settlement-refused', 'startup-native-refusal-root-settlement-unknown',
    'startup-native-reservation-unknown', 'startup-native-reservation-malformed-generation',
    'startup-native-reservation-unknown-after-untracked', 'startup-native-refusal-after-untracked-retains-root',
    'startup-native-reservation-malformed-zero-both', 'startup-root-reservation-malformed-zero-both',
    'startup-native-reservation-malformed-id', 'startup-allocation-cleanup-succeeds',
    'startup-allocation-native-settlement-refused', 'startup-allocation-native-settlement-unknown',
    'startup-allocation-root-settlement-refused', 'startup-allocation-root-settlement-unknown',
    'startup-context-failure-before-mutation', 'startup-context-failure-after-mutation',
    'startup-context-and-clear-failure', 'startup-context-failure-retains-native-child',
    'startup-context-reentry-fences-producers', 'startup-allocation-reentry-fences-producers',
    'startup-reservation-reentry-fences-producers',
    'native-task-admission', 'unwrap-inner-actual-completion', 'queued-admission-rollback',
    'root-task-refusal-fences-reinstallation', 'root-task-unknown-fences-reinstallation',
    'root-task-malformed-generation-fences-reinstallation', 'root-task-malformed-id-fences-reinstallation',
    'pre-ticket-queue-reservation-unknown-fences-drain', 'pre-ticket-task-reservation-unknown-fences-drain',
    'pre-ticket-borrowed-owner-unknown-fences-drain', 'pre-ticket-queue-allocation-fails-before-owner',
    'schedule-unknown-reservation-fences-retry', 'unwrap-unknown-reservation-fences-retry',
    'queue-allocation-reentry-before-scan', 'context-reentry-keeps-other-queued-item',
    'context-reentry-error-keeps-other-queued-item', 'context-reentry-reuses-scheduled-task',
    'context-reentry-reuses-unwrapped-task', 'context-reentry-same-item-is-fenced',
    'context-reentry-result-owner-is-fenced', 'context-reentry-drain-fences-null-owner',
    'queue-refusal-dormant-owner-fences-entry', 'record-allocation-reuses-same-task',
    'record-allocation-preserves-other-task', 'record-allocation-fences-result-owner',
    'schedule-allocation-reuses-same-task', 'record-allocation-retired-parent-is-fenced',
    'record-allocation-result-parent-is-fenced', 'record-allocation-closing-root-is-fenced',
    'queue-allocation-finalization-is-fenced', 'schedule-allocation-finalization-is-fenced',
    'unwrap-allocation-finalization-is-fenced',
    'pre-ticket-owner-rollback-refusal-preserves-error', 'pre-ticket-owner-rollback-unknown-preserves-error',
    'pre-ticket-queue-malformed-generation-fences-drain', 'pre-ticket-queue-malformed-id-fences-drain',
    'pre-ticket-task-malformed-generation-fences-drain', 'pre-ticket-task-malformed-id-fences-drain',
    'enqueue-failure-retains-uncertain-owners', 'enqueue-before-insertion-retains-created-owner',
    'enqueue-before-insertion-keeps-borrowed-owner', 'enqueue-before-insertion-retains-reentrant-work',
    'enqueue-before-insertion-retains-captured-context', 'continuation-failure-before-acceptance',
    'local-pop-releases-queue-only', 'join-real-required-task', 'callback-retains-async-void-task',
    'live-descendant-during-closing', 'closing-rejects-independent',
    'unobserved-original-fault-result', 'observed-fault-does-not-become-unhandled',
    'bounded-required-continuations', 'opaque-pending-is-not-quiescent',
    'untracked-startup-refused-before-admission', 'fault-conversion-success-is-idempotent',
    'fault-conversion-at-record-capacity', 'multiple-fault-conversions-retain-distinct-tokens',
    'result-observed-during-context-clear', 'result-observed-during-reservation',
    'result-observed-during-task-settlement', 'result-observed-during-result-settlement',
    'result-reservation-refusal-restores-owner', 'result-reservation-unknown-retains-custody',
    'result-reservation-malformed-generation-retains-custody', 'result-reservation-malformed-id-retains-custody',
    'result-context-clear-failure-before-mutation', 'result-context-clear-failure-after-mutation',
    'result-context-restore-failure-before-mutation', 'result-context-restore-failure-after-mutation',
    'result-refusal-restore-observation-and-reentry',
    'required-result-observed-during-allocation', 'required-result-observed-after-publication',
    'required-result-observed-during-reservation', 'required-result-observed-after-return',
    'required-result-observed-during-settlement', 'required-result-unknown-retains-custody',
    'required-result-malformed-generation-retains-custody', 'required-result-malformed-id-retains-custody',
    'required-result-refusal-restores-pending', 'required-result-slot-reentry-preserves-owner',
    'required-result-transport-after-publication', 'required-result-transport-during-reservation',
    'required-result-allocation-failure-preserves-parent',
    'required-result-active-alias-observation', 'required-result-uncertain-alias-fences-entry',
    'required-result-ordinary-alias-preserves-parent',
    'attached-fault-observed-after-cancellation', 'attached-fault-unobserved-after-cancellation',
    'scheduler-fault-after-observed-inline-task',
    'independent-inner-observed-fault', 'inner-scheduled-after-alias',
    'independent-inner-releases-capacity', 'shared-inner-scheduled-before-alias',
    'shared-inner-scheduled-after-alias', 'independent-inner-reentrant-admission',
    'independent-inner-admission-refusal', 'independent-inner-admission-unknown',
    'inner-and-outer-alias-no-duplicate', 'inner-and-outer-alias-reentrant-no-duplicate',
    'inner-and-inactive-outer-alias-fenced',
    'inactive-inner-alias-fences-primary', 'inactive-inner-result-transition-fences-primary',
    'multiple-unwrap-first-unobserved', 'multiple-unwrap-second-unobserved',
    'multiple-unwrap-both-observed', 'multiple-unwrap-neither-observed',
    'multiple-unwrap-first-completes-before-pending', 'multiple-unwrap-second-completes-before-pending',
    'multiple-unwrap-required-capacity',
    'successful-unwrap-releases-capacity', 'inline-pop-retains-unwrap-owner',
    'inline-pop-original-owner-must-survive-frame', 'inline-pop-false-preserves-normal-dequeue',
    'inline-pop-exception-retains-frame', *INLINE_QUEUE_SETTLEMENT_CASES, *INLINE_OWNER_SETTLEMENT_CASES,
    'inline-pop-reentrant-fences-same-task', 'inline-pop-reentrant-normal-dequeue',
    'inline-pop-reset-fenced-retains-uncertainty', 'inline-pop-required-continuation-keeps-parent-frame',
    'inline-primary-owner-retained', 'inline-primary-unowned-falls-back',
    'inline-primary-reference-continuation-producer', 'inline-primary-real-continuation-host-port',
    'inline-primary-other-type-falls-back', 'inline-primary-required-owner-falls-back',
    'inline-primary-foreign-current-falls-back', 'inline-primary-current-task-falls-back',
    'inline-primary-captured-owner-falls-back', 'inline-primary-captured-root-retained',
    'inline-primary-captured-context-reentry-falls-back', 'inline-primary-reset-allocation-reentry-falls-back',
    'inline-primary-current-owner-reentry-retained', 'inline-primary-allocation-failure-falls-back',
    'inline-primary-full-table-falls-back', 'inline-primary-alias-allocation-reentry-falls-back',
    'inline-primary-late-alias-keeps-primary', 'inline-primary-completed-task-falls-back',
    'inline-primary-started-cancellation', 'inline-primary-unexpected-pop-fenced',
    'inline-primary-exception-retains-frame', *INLINE_PRIMARY_SETTLEMENT_CASES,
    'dispatch-reset-early-exposes-capacity', 'dispatch-reset-retains-owner',
    'dispatch-reset-nested-frame-identity', 'dispatch-reset-transition-preserves-queued-work',
    'dispatch-reset-null-context-refused',
    'dispatch-reset-explicit-root-context', 'dispatch-execute-throw-retains-owner',
    'dispatch-reset-throw-retains-owner', 'dispatch-reset-throwing-notification',
    'dispatch-queue-ack-refused', 'dispatch-queue-ack-unknown',
    'dispatch-owner-ack-refused', 'dispatch-owner-ack-unknown',
    'dispatch-identity-change-fences-frame',
    'dispatch-exit-failure-retains-frame',
    'dispatch-reset-entry-failure-before', 'dispatch-reset-entry-failure-after',
    'dispatch-reset-return-failure-before', 'dispatch-reset-return-failure-after',
    'dispatch-direct-task-success', 'dispatch-direct-task-observed-fault',
    'dispatch-queued-sibling-retains-owner',
    *SETTLEMENT_CASES, *QUEUE_SETTLEMENT_CASES, *ROLLBACK_SETTLEMENT_CASES,
    *OWNER_SETTLEMENT_CASES, *RESULT_SETTLEMENT_CASES,
    *CONVERSION_SETTLEMENT_CASES, *OBSERVED_RESULT_SETTLEMENT_CASES,
    *REQUIRED_RESULT_SETTLEMENT_CASES, *ROOT_SETTLEMENT_CASES)


def verify(dotnet: Path, output: Path) -> dict:
    from tools.dotnet_guest.async_exports import managed_root_support
    output = fresh(Path(output).absolute())
    source = output/'source'
    for name in SOURCES:
        path = source/name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(read_file(ROOT/name))
    config = source/'sdk/dotnet-guest/nuget.config'
    config.write_text('<configuration><packageSources><clear/></packageSources></configuration>', encoding='utf8')
    bridge = source/'bridge-control'; bridge.mkdir()
    bindings = output/'bridge-bindings'; bindings.mkdir()
    namespace = 'BridgeControl.wit.Imports.latent.dotnetManagedWork'
    signatures = ('public static unsafe Result<(ulong, ulong), uint> Reserve(uint kind, ulong parentGeneration, ulong parentId)',
        'public static unsafe Result<None, uint> Settle(ulong generation, ulong id)',
        'public static unsafe Result<None, uint> Close()', 'public static unsafe void Context(ulong generation, ulong id)')
    (bindings/'Test.IOwnerImports.cs').write_text('namespace '+namespace+';\n'+'\n'.join(signatures)+'\n', encoding='utf8')
    (bindings/'Test.OwnerImportsInterop.cs').write_text('\n'.join(
        'DllImportAttribute("latent:dotnet-managed-work/owner@0.1.0", EntryPoint = "'+operation+'")'
        for operation in ('reserve', 'settle', 'close', 'context')), encoding='utf8')
    support = managed_root_support(bindings)
    require(support is not None, 'managed-reserve-control-generated-bridge')
    (bridge/'Support.cs').write_text(support, encoding='utf8')
    (bridge/'Program.cs').write_bytes(read_file(source/BRIDGE_FIXTURE))
    (bridge/'global.json').write_bytes(read_file(source/'sdk/dotnet-guest/global.json'))
    (bridge/'nuget.config').write_bytes(read_file(config))
    (bridge/'Bridge.csproj').write_text('<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup>'
        '<TargetFramework>net10.0</TargetFramework><OutputType>Exe</OutputType><ImplicitUsings>enable</ImplicitUsings>'
        '<Nullable>enable</Nullable><UseSharedCompilation>false</UseSharedCompilation><NuGetAudit>false</NuGetAudit>'
        '</PropertyGroup></Project>', encoding='utf8')
    before = inventory(snapshot(source))
    project = source/FIXTURE/'Control.csproj'
    commands = Commands(project.parent, output, build_environment(output), deadline_seconds=300, command_seconds=120)
    require(commands.run('state-control-dotnet-version', dotnet, '--version').strip() == b'10.0.100',
        'managed-work-state-control-sdk')
    commands.run('state-control-build', dotnet, 'build', project, '-c', 'Release',
        '--output', output/'bin', '--artifacts-path', output/'artifacts',
        '-p:RestoreConfigFile='+str(config), '-p:NuGetAudit=false', '-nodeReuse:false')
    rows = []
    for name in CASES:
        raw = commands.run('state-control-'+name, dotnet, output/'bin/Control.dll', name)
        expected = {'control': name, 'passed': True, 'registryCore': 'production-source',
            'nativeLedger': 'explicit-test-port', 'dispatcher': 'explicit-test-port',
            'actualClrTasks': True, 'guestQualified': False}
        if name == 'multiple-fault-conversions-retain-distinct-tokens':
            expected.update(settlementRefusals=2, retainedTasks=3, retainedResults=2, rootSuccess=False)
        elif name in INLINE_QUEUE_SETTLEMENT_CASES:
            expected.update(settlementRefusals=1, retainedTasks=2,
                            retainedQueuedOwners=0 if name.endswith('unknown') else 1,
                            controlDispatches=0, automaticRetries=0, rootSuccess=False)
        elif name in INLINE_OWNER_SETTLEMENT_CASES:
            expected.update(settlementRefusals=1, retainedTasks=1 if name.endswith('unknown') else 2,
                            retainedQueuedOwners=0, controlDispatches=0, automaticRetries=0, rootSuccess=False)
        elif name in INLINE_PRIMARY_SETTLEMENT_CASES:
            expected.update(settlementRefusals=1, retainedTasks=1 if name.endswith('unknown') else 2,
                            retainedQueuedOwners=0, controlDispatches=0, automaticRetries=0, rootSuccess=False)
        elif name in SETTLEMENT_CASES:
            expected.update(settlementRefusals=1, retainedTasks=2, retainedQueuedOwners=1,
                            controlDispatches=0, automaticRetries=0, rootSuccess=False)
        elif name in QUEUE_SETTLEMENT_CASES:
            expected.update(settlementRefusals=1, retainedTasks=2,
                            retainedQueuedOwners=0 if '-unknown-' in name else 1,
                            controlDispatches=0, automaticRetries=0, rootSuccess=False)
        elif name in ROLLBACK_SETTLEMENT_CASES:
            unknown = '-unknown-' in name
            expected.update(settlementRefusals=1, retainedTasks=2,
                            retainedQueuedOwners=0 if unknown else 1,
                            controlDispatches=0, automaticRetries=0, rootSuccess=False)
        elif name in OWNER_SETTLEMENT_CASES:
            expected.update(settlementRefusals=1, retainedTasks=1 if '-unknown-' in name else 2,
                            retainedQueuedOwners=0, controlDispatches=0, automaticRetries=0, rootSuccess=False)
        elif name in RESULT_SETTLEMENT_CASES:
            expected.update(settlementRefusals=1, retainedTasks=1, retainedQueuedOwners=0,
                            controlDispatches=0, automaticRetries=0, rootSuccess=False)
        elif name in CONVERSION_SETTLEMENT_CASES:
            expected.update(settlementRefusals=1, retainedTasks=1 if '-unknown-' in name else 2,
                            retainedQueuedOwners=0, controlDispatches=0, automaticRetries=0, rootSuccess=False)
        elif name in OBSERVED_RESULT_SETTLEMENT_CASES:
            expected.update(settlementRefusals=1, retainedTasks=1,
                            retainedQueuedOwners=0, controlDispatches=0, automaticRetries=0, rootSuccess=False)
        elif name in REQUIRED_RESULT_SETTLEMENT_CASES:
            expected.update(settlementRefusals=1, retainedTasks=2,
                            retainedQueuedOwners=0, controlDispatches=0, automaticRetries=0, rootSuccess=False)
        elif name in ROOT_SETTLEMENT_CASES:
            is_storage = name.startswith('storage-')
            is_unknown = '-unknown-' in name
            is_context_failure = 'context-clear-fail' in name
            context_only = name == 'root-context-clear-failure-fences-finalization'
            expected.update(settlementRefusals=0 if context_only else 1,
                            retainedTasks=0 if context_only or (is_unknown and not is_storage) else 1,
                            retainedNativeOwners=1 if is_storage and not is_unknown else 0,
                            rootSettlements=0 if is_storage else 1, storageSettlements=1,
                            contextClearAttempts=1 if is_context_failure else 0, finalizationSuccess=False)
        require(len(raw) <= 1024 and json.loads(raw) == expected, 'managed-work-state-control-result')
        rows.append(expected)
    commands.run('reserve-bridge-control-build', dotnet, 'build', bridge/'Bridge.csproj', '-c', 'Release',
        '--output', output/'bridge-bin', '--artifacts-path', output/'bridge-artifacts',
        '-p:RestoreConfigFile='+str(bridge/'nuget.config'), '-p:NuGetAudit=false', '-nodeReuse:false')
    bridge_rows = []
    for kind, mode in BRIDGE_CASES:
        raw = commands.run('reserve-bridge-'+str(kind)+'-'+mode, dotnet, output/'bridge-bin/Bridge.dll', str(kind), mode)
        expected = {'control': str(kind)+'-'+mode, 'passed': True, 'actualGeneratedBridge': True,
            'nativeImport': 'explicit-test-port', 'guestQualified': False}
        require(len(raw) <= 1024 and json.loads(raw) == expected, 'managed-reserve-bridge-control-result')
        bridge_rows.append(expected)
    require(inventory(snapshot(source)) == before, 'managed-work-state-control-source-changed')
    value = {'profile': 'dotnet-managed-work-state-controls-v1', 'source': json.loads(before),
        'cases': rows, 'bridgeCases': bridge_rows, 'commands': commands.records, 'guestQualified': False,
        'productionContextDispatcherAndNativeLedgerQualified': False}
    write_json(output/'state-controls.json', value)
    return value


TIMER_CASES = (
    'native-storage-refusal-rolls-back-root', 'timer-admission-before-mutation-and-fresh',
    'timer-reservation-unknown-retains-custody',
    'timer-reservation-malformed-generation-retains-custody', 'timer-reservation-malformed-id-retains-custody',
    'timer-reservation-reentry-preserves-distinct-owners',
    'timer-reservation-refusal-reentry-preserves-custody',
    'timer-allocation-reentry-reuses-same-owner', 'timer-allocation-reentry-preserves-other-owner',
    'timer-second-allocation-reentry-preserves-other-owner',
    'timer-allocation-fences-retired-parent',
    'change-reuses-original-owner', 'failed-change-rolls-back-unused-owner',
    'one-shot-delete-is-not-callback-return', 'multiple-queued-callbacks-retain-one-timer',
    'running-dispatches-consume-original-queue-slots',
    'disposed-queued-callback-retires-after-cancelled-fire', 'callback-required-task-survives-return',
    'live-timer-descendant-during-closing', 'callback-throw-never-refunds-original-running-owner',
    'timer-pending-peer-failure-blocks-commit',
    'timer-pre-ticket-refusal-rolls-back-current', 'timer-pre-ticket-unknown-retains-current',
    'timer-required-result-unknown-retains-parent',
    'timer-required-result-observed-before-parent-retirement',
    'timer-required-result-settlement-refusal-retains-parent',
    'timer-required-result-settlement-unknown-retains-parent',
    'timer-pending-duplicate-preserves-committed-owner', 'timer-pending-admission-blocks-dequeue',
    'timer-rollback-refusal-retains-accepted-owner', 'timer-rollback-unknown-retains-accepted-owner',
    'timer-queue-fault-before-insertion-rolls-back-current', 'timer-queue-fault-during-insertion-retains-owners',
    'timer-queue-fault-after-insertion-retains-owners',
    'timer-queue-refusal-fences-readmission', 'timer-queue-unknown-fences-readmission',
    'timer-settlement-refusal-restores-context', 'timer-settlement-refusal-prevents-retry',
    'timer-settlement-unknown-outcome-prevents-retry',
    'timer-settlement-refusal-revokes-captured-context',
    'timer-settlement-unknown-outcome-revokes-captured-context', 'timer-structural-bound-before-ledger')

TIMER_WAIT_CASES = (
    'accepted_wait_can_start_after_closing_and_parent_return',
    'delayed_wait_outlives_its_creator_task',
    'dropping_before_first_poll_releases_the_original_wait',
    'invalid_constructor_parent_is_still_refused_without_leak',
    'invalid_explicit_wait_token_is_never_ambiently_replaced',
    'later_ambient_task_cannot_reparent_an_already_owned_wait',
    'reset_fence_refuses_managed_and_native_before_registration')


TIMER_PUMP_CASES = (
    'async_poll_does_not_retire_a_polled_pending_wait',
    'async_poll_retires_only_never_polled_timers',
    'failed_reentrant_timer_admission_retains_provisional_wait',
    'failed_host_settlement_is_not_retried_or_a_successful_host_retirement',
    'in_flight_owner_counts_during_reentry_and_nested_poll',
    'interrupted_retirement_fences_final_drain_without_retry',
    'repeated_async_polls_reuse_the_existing_capacity')


TIMER_READY_CASES = (
    'interrupted_ready_reap_does_not_retry_and_fences_final_drain',
    'ready_block_retires_the_original_unpolled_timer',
    'ready_poll_keeps_the_input_timer_alias_live_while_reaping_another',
    'ready_poll_leaves_the_started_wait_for_the_original_drain',
    'ready_poll_rechecks_readiness_after_reentrant_retirement',
    'ready_poll_reentry_keeps_the_in_flight_original_owner',
    'ready_poll_retires_the_original_unpolled_timer',
    'ready_poll_without_a_retired_timer_does_not_create_a_pump',
    'repeated_ready_polls_after_reap_create_no_canonical_work')


def verify_timer_wait(output: Path) -> dict:
    """Compile the actual Rust Timer/Owner source with closed dependency ports."""
    output = fresh(Path(output).absolute())
    fixture = 'tools/fixtures/dotnet-timer-wait-control.rs'
    pump_fixture = 'tools/fixtures/timer-pump-source-control.rs'
    names = (fixture, pump_fixture, 'sdk/dotnet-guest/runtime/http/owner.rs',
        'sdk/dotnet-guest/runtime/http/managed.rs', 'sdk/dotnet-guest/runtime/http/timer.rs',
        'sdk/dotnet-guest/runtime/http/pump.rs')
    source = output/'source'
    for name in names:
        path = source/name; path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(read_file(ROOT/name))
    before = inventory(snapshot(source))
    environment = build_environment(output)
    environment.update(RUSTUP_TOOLCHAIN='1.97.1', RUSTUP_AUTO_INSTALL='0')
    commands = Commands(source, output, environment, deadline_seconds=120, command_seconds=60)
    rustc = shutil.which('rustc', path=commands.environment['PATH'])
    require(rustc is not None and commands.run('timer-wait-rustc-version', rustc, '--version').strip()
        == b'rustc 1.97.1 (8bab26f4f 2026-07-14)', 'timer-wait-source-control-rustc')
    executable = output/('timer-wait-control.exe' if sys.platform == 'win32' else 'timer-wait-control')
    commands.run('timer-wait-source-compile', rustc, '--edition=2021', '--test', source/fixture, '-o', executable)
    raw = commands.run('timer-wait-source-execute', executable, '--test-threads=1')
    require(len(raw) <= 16384 and b'test result: ok. 7 passed; 0 failed; 0 ignored;' in raw,
        'timer-wait-source-control-summary')
    rows = []
    for name in TIMER_WAIT_CASES:
        require(raw.count(('test '+name+' ... ok').encode('ascii')) == 1, 'timer-wait-source-control-case')
        rows.append({'control': name, 'passed': True, 'productionTimerOwnerSource': True,
            'ledgerClockPumpQuota': 'explicit-test-ports', 'guestQualified': False})
    pump_executable = output/('timer-pump-control.exe' if sys.platform == 'win32' else 'timer-pump-control')
    commands.run('timer-pump-source-compile', rustc, '--edition=2021', '--test', source/pump_fixture, '-o', pump_executable)
    pump_raw = commands.run('timer-pump-source-execute', pump_executable, '--test-threads=1')
    require(len(pump_raw) <= 16384 and b'test result: ok. 7 passed; 0 failed; 0 ignored;' in pump_raw,
        'timer-pump-source-control-summary')
    pump_rows = []
    for name in TIMER_PUMP_CASES:
        require(pump_raw.count(('test '+name+' ... ok').encode('ascii')) == 1, 'timer-pump-source-control-case')
        pump_rows.append({'control': name, 'passed': True, 'productionTimerPumpOwnerSource': True,
            'ledgerClockAbiQuota': 'explicit-test-ports', 'guestQualified': False})
    require(inventory(snapshot(source)) == before, 'timer-wait-source-control-source-changed')
    # Preserve the original seven-case fixture and receipt shape. The ready-path
    # source-splice control has a distinct, separately retained receipt.
    original_commands = list(commands.records)
    ready_fixture = 'tools/fixtures/timer-ready-source-control.rs'
    ready_names = (ready_fixture, 'sdk/dotnet-guest/runtime/http/owner.rs',
        'sdk/dotnet-guest/runtime/http/timer.rs', 'sdk/dotnet-guest/runtime/http/pump.rs',
        'sdk/dotnet-guest/runtime/http/poll.rs')
    ready_source = output/'ready-source'
    for name in ready_names:
        path = ready_source/name; path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(read_file(ROOT/name))
    ready_before = inventory(snapshot(ready_source))
    ready_executable = output/('timer-ready-control.exe' if sys.platform == 'win32' else 'timer-ready-control')
    commands.run('timer-ready-source-compile', rustc, '--edition=2021', '--test',
        ready_source/ready_fixture, '-o', ready_executable)
    ready_raw = commands.run('timer-ready-source-execute', ready_executable, '--test-threads=1')
    require(len(ready_raw) <= 16384 and b'test result: ok. 9 passed; 0 failed; 0 ignored;' in ready_raw,
        'timer-ready-source-control-summary')
    ready_rows = []
    for name in TIMER_READY_CASES:
        require(ready_raw.count(('test '+name+' ... ok').encode('ascii')) == 1,
            'timer-ready-source-control-case')
        ready_rows.append({'control': name, 'passed': True, 'productionTimerPollPumpOwnerSource': True,
            'ledgerClockAbiResourceQuota': 'explicit-test-ports', 'guestQualified': False})
    require(inventory(snapshot(ready_source)) == ready_before, 'timer-ready-source-control-source-changed')
    write_json(output/'logs/timer-ready-source-controls.json', {
        'profile': 'dotnet-ready-timer-source-controls-v1', 'source': json.loads(ready_before),
        'cases': ready_rows, 'commands': commands.records[len(original_commands):], 'guestQualified': False,
        'actualCanonicalBorrowAndNativeLedgerQualified': False})
    value = {'profile': 'dotnet-deferred-timer-source-controls-v1', 'source': json.loads(before),
        'cases': rows, 'pumpCases': pump_rows, 'commands': original_commands, 'guestQualified': False,
        'actualHostClockAndNativeLedgerQualified': False}
    write_json(output/'timer-wait-source-controls.json', value)
    return value


def verify_timers(dotnet: Path, output: Path) -> dict:
    output = fresh(Path(output).absolute())
    fixture = 'sdk/dotnet-guest/tests/fixtures/managed-timer-state-control'
    names = (fixture+'/Control.csproj', fixture+'/Program.cs', fixture+'/Bindings.cs',
        'sdk/dotnet-guest/tools/http-errors/ManagedWorkRuntime.cs',
        'sdk/dotnet-guest/tools/http-errors/ManagedWorkTimers.cs', 'sdk/dotnet-guest/global.json')
    source = output/'source'
    for name in names:
        path = source/name; path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(read_file(ROOT/name))
    before = inventory(snapshot(source))
    config = source/'sdk/dotnet-guest/nuget.config'
    config.write_text('<configuration><packageSources><clear/></packageSources></configuration>', encoding='utf8')
    before = inventory(snapshot(source))
    project = source/fixture/'Control.csproj'
    commands = Commands(project.parent, output, build_environment(output), deadline_seconds=300, command_seconds=120)
    require(commands.run('timer-control-dotnet-version', dotnet, '--version').strip() == b'10.0.100',
        'managed-timer-state-control-sdk')
    commands.run('timer-control-build', dotnet, 'build', project, '-c', 'Release',
        '--output', output/'bin', '--artifacts-path', output/'artifacts',
        '-p:RestoreConfigFile='+str(config), '-p:NuGetAudit=false', '-nodeReuse:false')
    rows = []
    for name in TIMER_CASES:
        raw = commands.run('timer-control-'+name, dotnet, output/'bin/Control.dll', name)
        expected = {'control': name, 'passed': True, 'registryCore': 'production-source',
            'nativeLedger': 'explicit-test-port', 'timerProducerState': 'explicit-test-port',
            'actualClrTasks': True, 'guestQualified': False}
        require(len(raw) <= 1024 and json.loads(raw) == expected, 'managed-timer-state-control-result')
        rows.append(expected)
    require(inventory(snapshot(source)) == before, 'managed-timer-state-control-source-changed')
    value = {'profile': 'dotnet-managed-timer-state-controls-v1', 'source': json.loads(before),
        'cases': rows, 'commands': commands.records, 'guestQualified': False,
        'originalCoreLibProducerAndNativeLedgerQualified': False}
    write_json(output/'timer-state-controls.json', value)
    return value


def verify_timer_driver(dotnet: Path, tools: Path, output: Path) -> dict:
    """Execute the real selected driver CIL with explicit bounded queue ports."""
    from tools.dotnet_guest import task_wait
    output = fresh(Path(output).absolute())
    source = output/'source'; source.mkdir()
    fixture = 'tools/fixtures/dotnet-timer-driver-queue-control.cs'
    (source/'Program.cs').write_bytes(read_file(ROOT/fixture))
    (source/'global.json').write_bytes(read_file(ROOT/'sdk/dotnet-guest/global.json'))
    (source/'nuget.config').write_text('<configuration><packageSources><clear/></packageSources></configuration>', encoding='utf8')
    (source/'Control.csproj').write_text('<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup>'
        '<TargetFramework>net10.0</TargetFramework><OutputType>Exe</OutputType><ImplicitUsings>enable</ImplicitUsings>'
        '<Nullable>enable</Nullable><UseSharedCompilation>false</UseSharedCompilation><NuGetAudit>false</NuGetAudit>'
        '</PropertyGroup><ItemGroup><Reference Include="Mono.Cecil" HintPath="$(LsfCecilPath)" /></ItemGroup></Project>', encoding='utf8')
    before = inventory(snapshot(source))
    original = task_wait.source_path(tools/'packages')
    original_identity = task_wait.original(original)
    cecil = http_errors.cecil_path(tools)
    tool = http_errors.verify_installed(ROOT/'sdk/dotnet-guest', tools)
    commands = Commands(source, output, build_environment(output), deadline_seconds=300, command_seconds=120)
    require(commands.run('driver-control-dotnet-version', dotnet, '--version').strip() == b'10.0.100',
        'timer-driver-control-sdk')
    commands.run('driver-control-build', dotnet, 'build', source/'Control.csproj', '-c', 'Release',
        '--output', output/'bin', '--artifacts-path', output/'artifacts',
        '-p:LsfCecilPath='+str(cecil), '-nodeReuse:false')
    guard = commands.run('driver-control-parameter-guard', dotnet, output/'bin/Control.dll',
        'parameter-guard', original, tools/'http-errors/HttpErrors.dll')
    require(len(guard) <= 1024 and json.loads(guard) == {
        'optional': True, 'constant': True, 'orphanDefault': True, 'guestQualified': False},
        'managed-work-copy-parameter-guard')
    assembly = output/'derived-CoreLib.dll'
    commands.run('driver-control-current-normal-rewrite', dotnet, tools/'http-errors/HttpErrors.dll',
        '--managed-task-wait', original, assembly, output/'rewrite.json')
    rewrite = json.loads(read_file(output/'rewrite.json', http_errors.MAX_RECEIPT))
    task_wait.validate_receipt(rewrite, finite=True, managed=True)
    derived_identity = file_identity(assembly, 'driver-control-corelib', task_wait.MAX_ASSEMBLY)
    rows = []
    names = ['SetNextTimer', 'LsfTimerDriverToken', 'LsfTimerDriverRegister',
        'LsfTimerDriverCallback', 'LsfTimerDriverRetireIfIdle']
    for variant in ('old', 'new'):
        raw = commands.run('driver-control-copy-'+variant, dotnet, output/'bin/Control.dll',
            'graft', assembly, tools/'http-errors/HttpErrors.dll', output/variant, variant)
        require(len(raw) <= 1024 and json.loads(raw) == {'copiedActualDriverMethods': names,
            'testOnlyOriginalOptionProjection': variant == 'old', 'guestQualified': False}, 'timer-driver-closed-copy')
        for mode in (variant, 'success', 'fault'):
            raw = commands.run('driver-control-'+variant+'-'+mode, dotnet, output/variant/'Control.dll', 'execute', mode)
            require(len(raw) <= 2048, 'timer-driver-control-result-bound')
            value = json.loads(raw)
            if mode in ('old', 'new'):
                expected_trace = ['enqueued:1'] + (['enqueued:2', 'refused:2'] if mode == 'old' else ['enqueued:2'])
                expected_trace += ['dequeued:1', 'dequeued:0', 'enqueued:1', 'enqueued:2', 'refused:2',
                    'dequeued:1', 'enqueued:2', 'dequeued:1', 'dequeued:0']
                expected = {'passed': True, 'mode': mode, 'afterCancellation': 2 if mode == 'old' else 1,
                    'requiredContinuationRan': mode == 'new', 'actualQueuedCeiling': 2, 'maximumQueued': 2,
                    'originalCapacityRefusal': mode == 'old', 'threeRealEntriesStillRefused': True,
                    'freshSameBudget': True, 'guestQualified': False, 'queueAndNativeImports': 'explicit-test-ports',
                    'trace': expected_trace}
            else:
                expected = {'passed': True, 'mode': mode, 'originalCompletionPath': True,
                    'guestQualified': False, 'actualQueuedCeiling': 2}
            require(value == expected, 'timer-driver-exact-actual-clr-outcome')
            rows.append({'variant': variant, **value})
    require(inventory(snapshot(source)) == before and task_wait.original(original) == original_identity
        and file_identity(assembly, 'driver-control-corelib', task_wait.MAX_ASSEMBLY) == derived_identity
        and http_errors.verify_installed(ROOT/'sdk/dotnet-guest', tools) == tool,
        'timer-driver-control-original-source-tool-and-derived-unchanged')
    value = {'profile': 'dotnet-private-timer-driver-queue-controls-v1', 'cases': rows,
        'source': json.loads(before), 'original': original_identity, 'derived': derived_identity,
        'tool': tool, 'commands': commands.records, 'guestQualified': False,
        'queueAndNativeImports': 'explicit-test-ports'}
    write_json(output/'timer-driver-controls.json', value)
    return value


def verify_abort(dotnet: Path, tools: Path, output: Path) -> dict:
    """Run the real source-bound rewriter over exact original cleanup bodies."""
    output = fresh(Path(output).absolute())
    fixture = 'sdk/dotnet-guest/tests/fixtures/http-abort-control'
    names = (fixture+'/Control.csproj', fixture+'/Program.cs', 'sdk/dotnet-guest/global.json',
        *('sdk/dotnet-guest/tools/http-errors/'+name for name in (
            'Program.cs', 'TaskWait.cs', 'AggregateTaskWait.cs', 'MonitorCondition.cs', 'IdleTimerDriver.cs', 'ClosedFilesystem.cs',
            'ManagedWorkRuntime.cs', 'ManagedWorkTimers.cs', 'ManagedWorkBindings.cs', 'ManagedWorkCopy.cs',
            'ManagedWorkContext.cs', 'ManagedWorkHooks.cs', 'ManagedWorkPort.cs', 'ManagedHttpWork.cs')))
    source = output/'source'
    for name in names:
        path = source/name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(read_file(ROOT/name))
    before = inventory(snapshot(source))
    original = http_errors.source_paths(tools)[0]
    original_identity = http_errors.require_digest(original, http_errors.SOURCE_DIGEST, 'abort-control-original')
    cecil = http_errors.cecil_path(tools)
    cecil_identity = http_errors.require_digest(cecil, http_errors.CECIL_DIGEST, 'abort-control-cecil')
    tool_identity = http_errors.verify_installed(ROOT/'sdk/dotnet-guest', tools)
    config = output/'nuget.config'
    config.write_text('<configuration><packageSources><clear/></packageSources></configuration>', encoding='utf8')
    project = source/fixture/'Control.csproj'
    commands = Commands(project.parent, output, build_environment(output), deadline_seconds=300, command_seconds=120)
    require(commands.run('abort-control-dotnet-version', dotnet, '--version').strip() == b'10.0.100',
        'http-abort-control-sdk')
    commands.run('abort-control-build', dotnet, 'build', project, '-c', 'Release',
        '--output', output/'bin', '--artifacts-path', output/'artifacts',
        '-p:RestoreConfigFile='+str(config), '-p:LsfCecilPath='+str(cecil), '-p:NuGetAudit=false', '-nodeReuse:false')
    rows = []
    for mode, corrected in (('old', False), ('new', True)):
        raw = commands.run('abort-control-derive-'+mode, dotnet, output/'bin/Control.dll',
            'derive', original, output/mode, mode)
        value = json.loads(raw)
        expected = {'sourceHttp': http_errors.SOURCE_DIGEST.removeprefix('sha256:'),
            'copiedActualBodies': 3, 'corrected': corrected,
            'copiedGeneratedHelpers': 1 if corrected else 0,
            'assembly': file_identity(output/mode/'Control.dll', 'control', 2*1024*1024)['digest'].removeprefix('sha256:'),
            'guestQualified': False}
        require(len(raw) <= 1024 and value == expected, 'http-abort-control-derive')
        raw = commands.run('abort-control-execute-'+mode, dotnet, output/mode/'Control.dll', 'execute', mode)
        expected = {'corrected': corrected, 'copiedActualBodies': 3,
            'originalExceptionPreserved': corrected,
            'failedEvents': ['stream-drop', 'body-abort', 'input-drop', 'future-drop'] if corrected
                else ['stream-drop', 'body-finish'],
            'successEvents': ['stream-drop', 'body-finish'],
            'nativeResources': 'explicit-test-ports', 'guestQualified': False}
        require(len(raw) <= 1024 and json.loads(raw) == expected, 'http-abort-control-execute')
        rows.append(expected)
    commands.run('abort-control-full-rewrite', dotnet, tools/'http-errors/HttpErrors.dll', '--managed-sync-read',
        original, output/'System.Net.Http.dll', output/'rewrite.json')
    rewrite = json.loads(read_file(output/'rewrite.json', http_errors.MAX_RECEIPT))
    managed_work.validate_http_rewrite(rewrite['requiredContentWork'])
    managed_work.validate_abort_rewrite(rewrite['requestAbortCleanup'])
    require(inventory(snapshot(source)) == before, 'http-abort-control-source-changed')
    require(http_errors.require_digest(original, http_errors.SOURCE_DIGEST, 'abort-control-original') == original_identity
        and http_errors.require_digest(cecil, http_errors.CECIL_DIGEST, 'abort-control-cecil') == cecil_identity,
        'http-abort-control-original-changed')
    require(http_errors.verify_installed(ROOT/'sdk/dotnet-guest', tools) == tool_identity,
        'http-abort-control-rewriter-changed')
    value = {'profile': 'dotnet-http-abort-cleanup-controls-v1', 'source': json.loads(before),
        'original': original_identity, 'cecil': cecil_identity, 'cases': rows, 'rewrite': rewrite,
        'commands': commands.records, 'guestQualified': False}
    write_json(output/'abort-controls.json', value)
    return value


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dotnet', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--http-abort-tools', type=Path)
    modes.add_argument('--timers', action='store_true')
    modes.add_argument('--timer-wait-source', action='store_true')
    modes.add_argument('--timer-driver-tools', type=Path)
    args = parser.parse_args()
    value = (verify_timer_driver(args.dotnet.resolve(strict=True), args.timer_driver_tools.resolve(strict=True), args.output)
        if args.timer_driver_tools is not None else verify_timer_wait(args.output) if args.timer_wait_source else
        verify_abort(args.dotnet.resolve(strict=True), args.http_abort_tools.resolve(strict=True), args.output)
        if args.http_abort_tools is not None else verify_timers(args.dotnet.resolve(strict=True), args.output)
        if args.timers else verify(args.dotnet.resolve(strict=True), args.output))
    print(json.dumps({'cases': len(value['cases']), 'guestQualified': False}))


if __name__ == '__main__':
    main()
