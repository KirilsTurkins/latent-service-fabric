"""Exercise delivered transactional tools through a selected authenticated frontend."""
import base64
import io
import json
from pathlib import Path
import zipfile

if __package__:
    from .dev_packaged_guest import export, guest_argv
    from .dev_packaged_process import Command, MAX_COMMANDS, digest, read_json, require, write_json
else:
    from dev_packaged_guest import export, guest_argv
    from dev_packaged_process import Command, MAX_COMMANDS, digest, read_json, require, write_json

ARCHIVE = 'sha256:61c3d55f69f61ec616b75782250936445f2819e9e5f2ae6159b10a31abd2200c'
ABI = 'lsf-host-abi-phase4-v1'
SOURCES = {'c': 'app/src/main.c', 'dotnet': 'app/src/Main.cs', 'go': 'app/src/main.go',
           'java': 'app/src/dev/latent/app/Capsule.java', 'rust': 'app/src/lib.rs', 'typescript': 'app/src/main.ts'}
MODULES = ('dev_packaged_transaction_guest', 'dev_packaged_transaction_peer', 'dev_packaged_transaction_operator',
           'native_vm_counter', 'nats_test_support', 'nats_deferred_support')
LAUNCH = r"""
import base64, hashlib, json, os, stat, sys, tempfile
from pathlib import Path
os.umask(0o077)
def pin(raw, expected):
    if 'sha256:' + hashlib.sha256(raw).hexdigest() != expected:
        raise ValueError('transaction-conductor-or-helper-digest')
    return raw
helper, expected, probe, workspace, mode = sys.argv[1:]
selected=Path(helper)
if not selected.is_absolute() or '..' in selected.parts or os.geteuid()==0:
    raise ValueError('explicit-transaction-helper-path')
for parent in selected.parents:
    info=parent.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid not in (0, os.geteuid()) or (
        info.st_mode & 0o022 and not (info.st_uid == 0 and info.st_mode & stat.S_ISVTX)):
        raise ValueError('protected-transaction-helper-parent')
fd=os.open(helper, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
info=os.fstat(fd)
if (not stat.S_ISREG(info.st_mode) or info.st_nlink!=1 or info.st_uid not in (0,os.geteuid())
        or info.st_mode & 0o022 or not 1<=info.st_size<=16777216):
    raise ValueError('protected-transaction-helper')
with os.fdopen(os.dup(fd),'rb') as f:pin(f.read(16777217),expected)
packet=json.loads(sys.stdin.buffer.read(2097153))
with tempfile.TemporaryDirectory(prefix='lsf-qualified-') as temporary:
    archive=Path(temporary)/'probe.zip'
    archive.write_bytes(pin(base64.b64decode(packet.pop('probe'),validate=True),probe))
    sys.path[0:0]=['/proc/self/fd/'+str(fd),str(archive)]
    from dev_packaged_transaction_guest import run
    print(json.dumps(run(workspace,mode,packet),sort_keys=True))
"""


def pack(source, target):
    output = io.BytesIO()
    with zipfile.ZipFile(output, 'w') as archive:
        for name in MODULES:
            raw = (source / (name + '.py')).read_bytes()
            require(len(raw) <= 65536, 'bounded-transaction-conductor-module')
            entry = zipfile.ZipInfo(name + '.py', (2026, 9, 23, 0, 0, 0))
            archive.writestr(entry, raw, compress_type=zipfile.ZIP_DEFLATED)
    require(len(output.getvalue()) <= 65536, 'bounded-transaction-conductor')
    target.write_bytes(output.getvalue())
    return digest(target)


def guest(api, config, item, mode, **fields):
    require(len(api.report['commands']) < MAX_COMMANDS - 24, 'transaction-conductor-command-limit')
    backend = read_json(api.state / item['workspace'] / 'backend.json')
    require(backend['helperSha256'] == item['helperSha256'], 'transaction-conductor-helper-identity')
    probe = Path(config['faultProbe']).with_name('transaction-probe.zip')
    require(probe.stat().st_size <= 65536 and digest(probe) == config['transactionProbeSha256'],
            'reviewed-transaction-conductor-required')
    argv = guest_argv(api, item, ['/usr/local/bin/python3.13', '-I', '-B', '-c', LAUNCH,
                      backend.get('helper', '/opt/latent-dev/helper.pyz'), item['helperSha256'],
                      config['transactionProbeSha256'], item['workspace'], mode])
    payload = {'probe': base64.b64encode(probe.read_bytes()).decode(), 'owner': item.get('peerOwner'), **fields}
    command = Command(argv, api.root, api.env, input_bytes=json.dumps(payload).encode())
    try:
        require(command.finish(330) == 0, 'installed-transaction-' + mode + '-failed')
        return json.loads(command.raw())
    finally:
        try:
            command.abort_controller()
        finally:
            # Never include the input packet, broker credentials, or helper source.
            observation = command.receipt()
            observation.pop('argv')
            api.report['commands'].append({**observation, 'purpose': 'transaction-' + mode})


def operator_step(api, config, item, step, *options):
    if not item['installedOperator']:
        # Older approved candidates predate the optional installed steps.
        return guest(api, config, item, 'policy' if step == 'grant' else step)
    select = ['--publication', item['signedPublication']] if step != 'configure' else []
    result = api.call('prepare-aggregate', '--workspace', item['workspace'], '--consent-test-fixtures',
                      '--step', step, *select, *options, timeout=360)
    require(result['step'] == step and result['language'] == item['language'], 'installed-operator-step-identity')
    return result


def reviewed_grant(api, config, item):
    if not item['installedOperator']:
        return operator_step(api, config, item, 'grant')
    preview = operator_step(api, config, item, 'plan')
    plan = preview['plan']
    runtime = {'c': 0, 'go': 3, 'java': 2, 'rust': 0, 'typescript': 0, 'dotnet': 1}[item['language']]
    require(preview['changesApplied'] is False and plan['publication'] == item['signedPublication']
            and len(plan['operations']) == 3 and len(plan['grants']) == 6 + 2 * runtime
            and all(row['publication'] == item['signedPublication'] for row in plan['operations'])
            and all(row['document']['tenant'] == 'examples' for row in plan['grants']),
            'exact-aggregate-grant-set-required')
    granted = operator_step(api, config, item, 'grant', '--review-sha256', preview['reviewSha256'])
    require(granted['reviewSha256'] == preview['reviewSha256']
            and granted['granted'] == [row['id'] for row in plan['grants']], 'installed-aggregate-grant-set-changed')
    return granted


def initialize(api, config, item):
    archive = Path(config['faultProbe']).with_name('transaction-nats.tar.gz')
    require(not archive.is_symlink() and archive.stat().st_size == 6874606 and digest(archive) == ARCHIVE,
            'reviewed-jetstream-qualification-archive')
    selected = guest(api, config, item, 'operator-support')
    item['installedOperator'] = selected['installedOperator']
    require(type(item['installedOperator']) is bool and
            (item['installedOperator'] or config.get('conductorSourceCommit') != config['sourceCommit']),
            'same-source-candidate-requires-installed-operator')
    if item['installedOperator']:
        output = api.root / (item['workspace'] + '-profile.json')
        result = operator_step(api, config, item, 'configure', '--peer-archive', archive, '--output', output)
        require(digest(output) == result['profileSha256'] and read_json(output) == result['profile'],
                'original-installed-aggregate-profile-required')
        item['peerOwner'] = result['profileSha256']
        return result['profile']
    with archive.open('rb') as source:
        for index in range(5):
            data = base64.b64encode(source.read(1440000)).decode()
            result = guest(api, config, item, 'part', part=index, data=data)
            require(result['part'] == index and result['owner'] == item.setdefault('peerOwner', result['owner']),
                    'transaction-peer-transfer-owner')
    return guest(api, config, item, 'configure', language=item['language'])


def external_clients(api, config, installation, acquire):
    """Match the authenticated SDK cache with this actual native install."""
    source = config['sourceCommit']
    manifest = Path(config['artifacts']['native']) / 'release.json'
    require(installation['schemaVersion'] == 'latent.native-install-result.v1'
            and installation['version'] == config['version'] and installation['sourceCommit'] == source
            and digest(manifest) == installation['releaseManifestSha256'], 'transaction-client-native-installation')
    cached = acquire(api, config, config['artifacts']['clients'], 'linux-x86_64')
    require(cached['sourceCommit'] == source and cached['target'] == 'linux-x86_64'
            and cached['purpose'] == 'candidate', 'external-clients-wrong-candidate')
    bundle = cached['bundle']
    index = cached['clientIndexSha256']
    inventory = read_json(api.state / 'bundles' / bundle / 'external-clients.json')
    languages = ('c', 'dotnet', 'go', 'java', 'rust', 'typescript')
    require(set(inventory['clients']) == set(languages), 'client-bundle-missing-language')

    def select(language, destination, pin, runtime, *, rejection=None):
        return api.call('client', destination, '--language', language, '--bundle', bundle,
                        '--index-sha256', pin, '--runtime-manifest', manifest,
                        '--runtime-sha256', runtime, rejection=rejection)

    expected = installation['releaseManifestSha256']
    wrong = 'sha256:' + '0' * 64
    for pin, runtime, error in ((wrong, expected, 'client-index-pin-mismatch'),
                                (index, wrong, 'selected-runtime-manifest-changed')):
        destination = api.root / ('refused-' + error)
        select('c', destination, pin, runtime, rejection={error})
        require(not destination.exists(), 'invalid-client-selection-left-a-project')
    digests = {}
    for language in languages:
        destination = api.root / ('external-' + language)
        receipt = select(language, destination, index, expected)
        require(receipt == read_json(destination / 'client-selection.json')
                and receipt['language'] == language and receipt['sourceCommit'] == source
                and receipt['version'] == config['version'] and receipt['bundle'] == 'sha256:' + bundle
                and receipt['indexSha256'] == index and receipt['profile'] == inventory['profile']
                and receipt['clientSha256'] == inventory['clients'][language]
                and receipt['runtime'] == {'sourceCommit': source, 'manifestSha256': expected,
                                           'archiveSha256': installation['archiveSha256'], 'version': config['version']}
                and [item.name for item in (destination / 'clients').iterdir()] == [language]
                and digest(destination / 'sdk/profile/transaction-client-contract.json')
                    == receipt['profile']['contractSha256'], 'installed-client-selection')
        digests[language] = receipt['clientSha256']
    return {'bundle': bundle, 'indexSha256': index, 'sourceCommit': source, 'clients': digests,
            'releaseManifestSha256': expected, 'profile': inventory['profile'], 'execution': False}


def application(api, config, helper_sha, target, backend_config, project_parent, language):
    if __package__:
        from .dev_packaged_windows import acquire, inputs, configure_test
    else:
        from dev_packaged_windows import acquire, inputs, configure_test
    require(language in SOURCES and (language == 'c' or target == 'direct'), 'transaction-coverage-selection')
    workspace = 'test-tx-' + language + '-' + target
    if target == 'wsl':
        user = api.call('wsl-workspace', '--workspace', workspace, '--helper-sha256', helper_sha)['user']
    else:
        import os
        import pwd
        backend = read_json(backend_config)
        require(backend['helperSha256'] == helper_sha and backend['kind'] == ('linux' if target == 'direct' else 'ssh'),
                'explicit-transaction-test-backend')
        api.call('connect', '--workspace', workspace, '--backend-config', backend_config)
        user = backend.get('user', pwd.getpwuid(os.getuid()).pw_name)
    item = {'workspace': workspace, 'helperSha256': helper_sha, 'user': user, 'target': target, 'language': language}
    candidate = config['artifacts'][language + 'Transaction']
    runtime, tools = inputs(api, config, language, 19, transaction=True)
    item['installation'] = api.call('install', '--workspace', workspace, '--runtime-inputs', runtime, timeout=1200)
    if target == 'direct' and language == 'c':
        item['externalClientSelections'] = external_clients(api, config, item['installation'], acquire)
    item['tools'] = api.call('install-tools', '--workspace', workspace, '--tool-inputs', tools, timeout=1800)
    require(item['tools']['publisherAuthenticated'] is True and item['tools']['hostAbi'] == ABI
            and item['tools']['language'] == language
            and item['tools']['sourceCommit'] == config['sourceCommit'], 'authenticated-transaction-tools-required')
    cache = acquire(api, config, candidate, 'linux-x86_64')
    require(cache['bundle'] == item['tools']['bundle'], 'selected-transaction-template-must-match-compiler')
    templates = api.state / 'bundles' / cache['bundle']
    entry = read_json(templates / 'templates.json')['templates']['transactional-aggregate']
    relative = Path(entry['path']).relative_to('templates').as_posix()
    require(relative == language + '/transactional-aggregate', 'exact-transaction-language-template')
    profile = initialize(api, config, item)
    profile_path = api.root / 'transaction-profile.json'
    write_json(profile_path, profile)
    project = (project_parent or api.root) / ('Owned aggregate ' + target)
    api.call('init', project, '--bundle', cache['bundle'], '--template', relative,
             '--template-sha256', entry['identity'], '--transaction-profile', profile_path)
    item.update(project=str(project), transactionProfile=profile, template=entry['identity'])
    api.call('trust', '--workspace', workspace, '--project', project)
    item['build'] = api.call('build', '--workspace', workspace, '--project', project, timeout=1200)
    configure_test(api, item, 'signed-fixture')
    roots = api.call('prepare-state-roots', '--workspace', workspace, timeout=200)
    require(roots['createdStoreRoot'] and roots['createdCheckpointRoot'], 'protected-transaction-roots')
    return item


def deploy(api, config, item):
    name = item['workspace']
    item['bootstrap'] = api.start(name)
    published = api.call('deploy', '--workspace', name, '--publish-only', timeout=360)
    require(published['deployed'] is False
            and published['componentDigest'] == item['build']['artifacts']['component'], 'confirmed-signed-publication')
    api.down(name)
    item['signedPublication'] = published['publication']
    item['review'] = operator_step(api, config, item, 'review')
    api.start(name)
    item['authority'] = reviewed_grant(api, config, item)
    deployment = api.call('deploy', '--workspace', name, timeout=360)
    require(deployment['publication'] == published['publication'] == item['review']['publication']
            == item['authority']['publication'], 'original-publication-and-policy-required')
    item.update(publication=published, deployment=deployment)
    api.down(name)
    item['activation'] = operator_step(api, config, item, 'activate')
    # The first boot without this namespace exposes its management binding only.
    # A new owner captures the actual namespace incarnation on the following boot.
    item['management'] = api.start(name)
    item['namespace'] = operator_step(api, config, item, 'create')
    item['afterCreate'] = api.down(name)
    item['active'] = api.start(name)
    require(item['management']['node'] == item['afterCreate']['node'] == item['active']['node']
            and item['afterCreate']['cleanShutdown'] is True and item['afterCreate']['dataRetained'] is True,
            'transaction-namespace-restart-required')


def lookup_outcomes(api, item):
    """Resolve both decisions by original key after restart. Never issue another update."""
    workspace = item['workspace']
    rejected = item['rejected']['transactionCommand']
    lost = item['discarded']
    effect, = lost['commit']['effectIds']

    def lookup(key, *args, **options):
        return api.call('status', '--workspace', workspace, '--client-key', key, *args, **options)

    terminal = lookup(rejected['clientKey'])['transactionCommand']
    require(terminal['disposition'] == 'COMMAND_OUTCOME_REJECTED' and terminal['effectIds'] == []
            and terminal['applicationStateCommitted'] is False and terminal['receiptId'] is None
            and all(terminal[key] == rejected[key] for key in ('attemptId', 'commandId', 'receiptId', 'clientKey')),
            'recover-original-rejected-command')
    refused = lookup(rejected['clientKey'], '--effect-id', effect,
                     rejection={'transaction-status-effect-not-in-original-commit'})
    accepted = lookup(lost['operation'], '--effect-id', effect)
    current = accepted['transactionCommand']
    require(current['disposition'] == 'COMMAND_OUTCOME_COMMITTED' and current['applicationStateCommitted'] is True
            and current['clientKey'] == lost['operation'] and current['effectIds'] == [effect]
            and all(current[key] == lost['commit'][key] for key in ('attemptId', 'commandId', 'receiptId'))
            and accepted['effect']['effectId'] == effect and accepted['effect'] == item['observedEffect'],
            'recover-original-committed-command-and-effect')
    return {'rejected': terminal, 'committed': current, 'wrongEffect': refused['code']}


def exercise(api, config, item):
    name = item['workspace']

    def scenario(suffix, *options):
        result = api.call('test', '--workspace', name, '--environment', 'node', '--select',
                          'transactional-aggregate-' + suffix, *options, timeout=325)
        require(result['passed'] is True and len(result['results']) == 1
                and result['results'][0]['status'] == 'passed', 'actual-selected-transaction-scenario-required')
        return result['results'][0]

    item['firstRead'] = scenario('0')
    item['rejected'] = scenario('reject', '--allow-transaction-commands')
    discarded = guest(api, config, item, 'lose')
    item['afterLoss'] = api.down(name)
    api.start(name)
    result = api.call('recover', '--workspace', name)
    recovered = result['data']['command']
    require(result['category'] == 'success' and recovered['key']['clientKey'] == discarded['operation']
            and recovered['commandId'] == discarded['commandId'] and recovered['attemptId'] == discarded['attemptId']
            and recovered['commit'] == discarded['commit'], 'recover-original-transaction-no-replay')
    item['discarded'] = discarded
    if item['installedOperator']:
        effect, = discarded['commit']['effectIds']
        observation = operator_step(api, config, item, 'observe', '--client-key', discarded['operation'],
                                    '--effect-id', effect)
        require(observation['acknowledged'] is True and observation['stream'] == discarded['accepted']
                and observation['transactionCommand']['commandId'] == discarded['commandId']
                and observation['effect']['dispatchAttempt'] == 1, 'installed-aggregate-observation-changed')
        item['observedEffect'] = observation['effect']
        item['originalOutcomes'] = lookup_outcomes(api, item)
    item['freshRead'] = scenario('0')
    item['retained'] = guest(api, config, item, 'retained')
    require(item['retained']['accepted'] == discarded['accepted'], 'original-stream-message-must-survive-restart')
    api.down(name)


# Conditions from the maintained transactional-aggregate sources. The
# qualification edits only a disposable copy made by the installed frontend.
EDITS = {
    'rust': ('request.reject', 'request.delta == 0'),
    'c': ('frame->reject', 'frame->delta == 0'),
    'java': ('request.reject()', 'request.delta() == 0'),
    'go': ('request.Reject', 'request.Delta == 0'),
    'dotnet': ('request.reject', 'request.delta == 0'),
    'typescript': ('request.reject', 'request.delta === 0'),
}


def edit(language, before):
    condition, extra = EDITS[language]
    start, end = ('if ', ' {') if language in ('rust', 'go') else ('if (', ')')
    marker = (start + condition + end).encode()
    require(before.count(marker) == 1, 'specific-maintained-aggregate-source')
    replacement = start + condition + ' || ' + extra
    # Delete the right operand in the same expression for the broken save.
    return (before.replace(marker, (replacement + end).encode()),
            before.replace(marker, (replacement.removesuffix('0') + end).encode()))


def watch_result(event):
    # A save can overlap the watcher's read. It reports the unstable snapshot
    # and samples again without building. Keep that event in the transcript,
    # and wait under the original deadline for the actual compiler result.
    kind = event.get('event')
    if (kind == 'edit-failed' and event.get('phase') == 'source' and event.get('uncertain') is False
            and event.get('code') == 'source-changed-during-snapshot'):
        return False
    return kind in ('built', 'edit-failed', 'deployed')


def watch(api, config, item, *, tool_root=None):
    workspace = item['workspace']
    project = Path(item['project'])
    language = item['language']
    code = project / SOURCES[language]
    updated, broken = edit(language, code.read_bytes())
    api.start(workspace, project=project, build_only=True,
              **({'tool_root': tool_root} if tool_root is not None else {}))
    process = api.running[workspace]
    try:
        initial = process.until(lambda event: event.get('event') == 'built', 1200)
        require(initial['build']['artifacts']['component'] == item['build']['artifacts']['component'],
                'watch-original-compiled-component-required')
        after = len(process.events())
        code.write_bytes(updated)
        changed = process.until(watch_result, 1200, after=after)
        require(changed['event'] == 'built', 'edited-source-compiler-build-required')
        component = changed['build']['artifacts']['component']
        require(component != initial['build']['artifacts']['component'] and changed['publicationAttempted'] is False,
                'edited-component-must-remain-unpublished')
        after = len(process.events())
        code.write_bytes(broken)
        failure = process.until(watch_result, 1200, after=after)
        require(failure['event'] == 'edit-failed' and failure['phase'] == 'build' and failure['uncertain'] is False
                and failure['code'] == 'guest-build-failed-last-deployment-retained', 'real-compiler-failure-required')
        require(not any(event.get('event') == 'deployed' for event in process.events()), 'no-automatic-switch-on-edit')
        item['afterEdit'] = guest(api, config, item, 'after-edit')
        require(item['afterEdit'] == {**item['retained'], 'afterEdit': True}, 'unchanged-deployed-aggregate-after-edit')
        # An application can fix a compiler error without approving a new
        # publication. Require that the watcher actually resumes on the edit.
        after = len(process.events())
        code.write_bytes(updated)
        restored = process.until(watch_result, 1200, after=after)
        require(restored['event'] == 'built' and restored['publicationAttempted'] is False
                and restored['build']['artifacts']['component'] == component
                and not any(event.get('event') == 'deployed' for event in process.events()),
                'corrected-build-must-not-replace-the-running-deployment')
        item['editedComponent'] = component
        item['failedEdit'] = {'path': SOURCES[language], 'code': failure['code'], 'phase': failure['phase'],
                              'uncertain': failure['uncertain']}
        item['correctedBuild'] = restored['build']['attempt']
    finally:
        try:
            api.down(workspace)
        finally:
            # Remove only the injected compilation failure, even on a timeout.
            if code.read_bytes() == broken:
                code.write_bytes(updated)
    item['preservedSource'] = digest(code)
    require(code.read_bytes() == updated, 'watch-must-preserve-the-corrected-source')

    # Restart with the edited build cached and the original deployment still
    # selected. A fresh query and the original command must agree after boot.
    reboot = api.start(workspace)
    require(reboot['node'] == item['active']['node'], 'edited-project-must-restart-the-original-node')
    current = guest(api, config, item, 'after-edit')
    require(current == item['afterEdit'], 'restart-must-preserve-original-deployment-and-effect')
    if item['installedOperator']:
        # Resolve against the original records again. Remaining lifetimes can change.
        lookup_outcomes(api, item)
    item['afterEditRestart'] = current
    item['finalDown'] = api.down(workspace)
    require(item['finalDown']['cleanShutdown'] and item['finalDown']['dataRetained'],
            'edited-workspace-must-stop-before-purge')


def portable_refusal(api, item, bundle):
    """Use the Windows frontend on the exact build, with no Linux connection."""
    require(item['target'] == 'wsl' and item['workspace'] == 'test-tx-c-wsl'
            and item['language'] == 'c' and not api.running, 'stopped-wsl-aggregate-required')
    exported = export(api, item)
    workspace = 'test-portable-stateful'
    backend = api.state / workspace / 'backend.json'
    require(not backend.exists(), 'independent-portable-workspace-required')
    # The profile check must reject the project before any native host starts.
    # Supply the real, digest-checked files, so missing inputs cannot stand in for refusal.
    result = api.call('test', '--workspace', workspace, '--environment', 'portable',
                      '--project', item['project'], '--artifacts', exported['directory'],
                      '--portable-bundle', bundle, '--controlled-development', timeout=330,
                      rejection={'portable-transaction-profile-not-qualified'})
    require(not backend.exists() and not (api.state / workspace / 'test-report.json').exists(),
            'transaction-cannot-run-or-fall-back-from-portable')
    return {'export': exported, 'bundle': bundle, 'refusal': result}


def campaign(api, config, helper_sha, target, *, backend_config=None, project_parent=None, language='c',
             portable_bundle=None):
    require(target in {'direct', 'ssh', 'wsl', 'container'}, 'closed-transaction-platform')
    require((target == 'wsl') == (portable_bundle is not None), 'portable-bundle-only-for-wsl-control')
    item = application(api, config, helper_sha, target, backend_config, project_parent, language)
    source = Path(item['project']) / SOURCES[language]
    item['originalSource'] = digest(source)
    name = item['workspace']
    deploy(api, config, item)
    exercise(api, config, item)
    if target == 'wsl':
        item['portableBoundary'] = portable_refusal(api, item, portable_bundle)
    watch(api, config, item)
    item['watchExercised'] = True
    if not item['installedOperator']:
        item['retirement'] = guest(api, config, item, 'retire-peer')
    item['purge'] = api.call('purge', '--workspace', name, '--confirm-workspace', name, timeout=660)
    if item['installedOperator']:
        require('aggregate-peer-private' in item['purge']['fixtureDirectoriesRemoved'], 'installed-peer-purge-required')
        item['retirement'] = {'peerRetired': True}
    require(item['purge']['state'] == 'purged' and item['preservedSource'] == digest(source),
            'purge-only-owned-resources')
    item['passed'] = True
    return item
