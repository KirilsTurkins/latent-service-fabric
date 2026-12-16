"""Run one selected qualification action using the installed helper on its Linux host."""
import base64
import json
import os
import time

from tools.dev_workflow import helper, node_scenarios, paths, state, transaction_profile
from tools.dev_workflow.client import Client, successful
from tools.dev_workflow.common import decode, digest, encode, require
from tools.native_runtime import files

import dev_packaged_transaction_operator as operator
import dev_packaged_transaction_peer as peer


def qualification(layout):
    node = state.load(layout.node.parent, layout.node.name)
    return node['providers']['events']['deferred'][0]['qualification']


def lose_reply(root, layout, directory):
    """Stop delivery to the helper after a real commit, before journal settlement."""
    class Lost(BaseException):
        pass

    original = Client.call
    observed = []

    def intercept(client, *args, **options):
        reply = original(client, *args, **options)
        if args[:3] == ('--phase4', 'transaction', 'invoke'):
            command = successful(reply)['command']
            require(not observed and command['metadataDurable'] is True
                    and command['outcome'] == 'COMMAND_OUTCOME_COMMITTED'
                    and command['applicationStateCommitted'] is True and len(command['commit']['effectIds']) == 1,
                    'one-real-acknowledged-commit-before-response-loss')
            observed.append(command)
            raise Lost
        return reply

    with peer.running(directory) as broker:
        try:
            Client.call = intercept
            node_scenarios.run(root, {'environment': 'node', 'allowTransactionCommands': True,
                                      'selection': ['transactional-aggregate-update']})
        except Lost:
            pass
        finally:
            Client.call = original
        committed, = observed
        operator_cli, journal = helper.client(root)
        pending = journal.read()['pending']
        require(pending['kind'] == 'transaction-command' and pending['id'] == committed['key']['clientKey']
                and pending['intent']['caller'] == operator.USER, 'original-transaction-intent-retained')
        app, _ = transaction_profile.application_client(root, operator_cli, original=operator.USER)
        effect, = committed['commit']['effectIds']
        deadline = time.monotonic() + 30
        for _ in range(60):
            result = successful(app.call('transaction', 'effect', *operator.authority(root),
                '--operation', 'update', '--client-key', pending['id'], '--effect-id', effect))['effect']
            if result['disposition'] == 'EFFECT_DISPOSITION_PROVIDER_ACKNOWLEDGED':
                break
            require(time.monotonic() < deadline, 'provider-acknowledgement-deadline')
            time.sleep(0.25)
        require(result['disposition'] == 'EFFECT_DISPOSITION_PROVIDER_ACKNOWLEDGED'
                and result['commandId'] == committed['commandId'] and result['dispatchAttempt'] == 1,
                'first-dispatch-acknowledgement-required')
        stream = peer.accepted(broker, qualification(layout), effect)
        require(result['providerReceipt'] == f"DURABLE@{stream['streamCreated']}:1:duplicate=0",
                'exact-original-publish-acknowledgement')
        state.atomic(directory, 'discarded.json', committed)
    return {'operation': pending['id'], 'commandId': committed['commandId'], 'attemptId': committed['attemptId'],
            'commit': committed['commit'], 'applications': 1, 'accepted': stream}


def verify_original(original, current):
    """Match the durable record. A lookup also projects the result and a live recovery budget."""
    def identity(command, *, lookup):
        record = dict(command)
        record.pop('retainedResult', None)
        retention = dict(record['retention'])
        if 'remainingRecoveryMillis' in retention:
            remaining = retention['remainingRecoveryMillis']
            if lookup or remaining is not None:
                require(isinstance(remaining, str) and 1 <= len(remaining) <= 20
                        and remaining.isascii() and remaining.isdecimal() and str(int(remaining)) == remaining
                        and int(remaining) <= 2**64 - 1, 'invalid-original-recovery-budget')
            # Keep field presence, both absolute deadlines and every retained
            # identity. The invoke response has no observation-time countdown.
            retention['remainingRecoveryMillis'] = None
        return {**record, 'retention': retention}

    require(identity(current, lookup=True) == identity(original, lookup=False)
            and isinstance(current.get('retainedResult'), dict) and current['retainedResult'].get('kind') == 'success',
            'identical-original-command-and-retained-result-required')


def verify(root, layout, directory, *, after_edit=False):
    """Look up the original operation and read the actual guest count, including after a broken edit."""
    control, journal = helper.client(root)
    require(journal.read()['pending'] is None, 'recover-original-intent-first')
    original = state.load(directory, 'discarded.json')
    app, _ = transaction_profile.application_client(root, control, original=operator.USER)
    current = successful(app.call('transaction', 'lookup', *operator.authority(root),
        '--operation', 'update', '--client-key', original['key']['clientKey']))['command']
    verify_original(original, current)
    deployment = state.load(root, 'last-deployment.json')
    remote = successful(control.call('deployment', 'get', deployment['deployment'], '--operation-snapshot'))
    require(remote['deployment']['generation'] == deployment['generation']
            and remote['deployment']['manifest']['spec']['publication'] == deployment['publication'],
            'last-confirmed-deployment-changed')
    transaction_profile.ensure_prepared(control, deployment)
    language = state.load(root, 'project.json')['descriptor']['language']
    require(language in operator.SUPPORT, 'reviewed-transaction-runtime-required')
    state.atomic(directory, 'read.json', {'stateReadBytes': 4194304, 'stateWriteBytes': 0, 'effectCount': 0,
        'memoryBytes': 134217728 if language in {'dotnet', 'typescript'} else 67108864,
        'cpuFuel': 100000000 if language in {'c', 'rust'} else 1000000000, 'outboundRequests': 0, 'childCalls': 0,
        'blobReadBytes': 0, 'blobWriteBytes': 0, 'wallTimeLimitMillis': 120000, 'logBytes': 0})
    read = successful(app.call('transaction', 'query', '--namespace', operator.NAMESPACE, '--incarnation', '1',
        '--route', operator.NAME, '--service', operator.SERVICE, '--contract', operator.CONTRACT,
        '--function', 'query', '--input', '-', '--budget', directory / 'read.json', stdin=b'[]'))
    body = read['invocation']['result']['value']['payload']['data']
    value, = json.loads(base64.b64decode(body, validate=True))
    require(value['ok']['count'] == '1' and read['source']['publicationId'] == deployment['publication'],
            'original-application-revision-must-still-return-one')
    with peer.running(directory) as broker:
        accepted = peer.accepted(broker, qualification(layout), original['commit']['effectIds'][0])
    return {'retainedCount': '1', 'deploymentGeneration': deployment['generation'], 'publication': deployment['publication'],
            'commandId': original['commandId'], 'attemptId': original['attemptId'],
            'accepted': accepted, 'afterEdit': after_edit}


def workspace_language(workspace):
    schedule = {f'test-tx-{language}-direct': language for language in operator.SUPPORT}
    schedule.update({f'test-tx-c-{target}': 'c' for target in ('ssh', 'wsl', 'container')})
    require(isinstance(workspace, str) and workspace in schedule, 'closed-disposable-transaction-schedule')
    return schedule[workspace]


def run(workspace, mode, packet):
    require(os.geteuid() != 0, 'unprivileged-transaction-workspace-required')
    language = workspace_language(workspace)
    root = state.workspace(helper.root_directory(create=False), workspace)
    layout, current = helper.installation(root)
    node = decode(paths.read(layout.node.parent, layout.node.name))
    require(node['securityProfile'] == 'local-experimental-v1', 'disposable-local-runtime-only')
    from importlib.util import find_spec
    installed = find_spec('tools.dev_workflow.aggregate_operator') is not None
    if mode == 'operator-support':
        return {'installedOperator': installed}
    directory = root / 'transaction-peer'
    with state.lock(root):
        if installed:
            # The fault observer has no configuration role when the signed
            # helper owns the stream. It may discard or inspect one response.
            from tools.dev_workflow import aggregate_operator, aggregate_peer
            require(mode in {'lose', 'retained', 'after-edit'}, 'use-installed-aggregate-operator')
            _, _, current_node, selection = aggregate_operator.installed(root)
            directory, profile = aggregate_peer.checked(root, selection, current_node)
            require(digest(encode(profile)) == packet['owner'] and selection['language'] == language,
                    'original-installed-aggregate-profile-required')
            if mode == 'lose':
                return lose_reply(root, layout, directory)
            return verify(root, layout, directory, after_edit=mode == 'after-edit')
        if mode == 'part':
            return peer.receive(directory, packet)
        paths.private_root(directory)
        require(digest(paths.read(directory, 'owner', 32)) == packet['owner'], 'original-event-peer-owner')
        if mode == 'configure':
            require(packet['language'] == language, 'workspace-transaction-compiler-mismatch')
            return operator.configure(root, layout, current, directory, language)
        require(state.load(root, 'project.json')['descriptor']['language'] == language,
                'workspace-transaction-application-mismatch')
        if mode in {'review', 'activate'}:
            return operator.select(root, layout, current, directory, activate=mode == 'activate')
        if mode == 'policy':
            return operator.apply(root, directory)
        if mode == 'create':
            return operator.create(root, directory)
        if mode == 'lose':
            return lose_reply(root, layout, directory)
        if mode in {'retained', 'after-edit'}:
            return verify(root, layout, directory, after_edit=mode == 'after-edit')
        if mode == 'retire-peer':
            stopped = state.load(root, 'lifecycle.json')
            require(stopped['state'] == 'stopped' and stopped['reaped'] is True
                    and state.load(root, 'operations.json')['pending'] is None,
                    'stop-and-recover-before-peer-retirement')
            files.remove_tree(directory, maximum=256)
            return {'peerRetired': True}
        raise ValueError('unsupported-transaction-probe-action')
