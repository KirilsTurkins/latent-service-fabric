"""Host schedules over the installed command. Only fixture directories may be modified."""
from __future__ import annotations

from tools import compact_budget as budget
from tools.dev_workflow.common import require
from . import invocations, measure

BUILD = ('workspace', 'distribution', 'remote', 'build')
TEST = (*BUILD, 'fixture')
REMOTE = ('ssh', 'devcontainer')


def stop(app, directory, *, remove=True):
    app.call(directory, 'stop')
    if remove:
        app.call(directory, 'clean', approve=('clean',))


def suite(app, directory, history, *, include_native=False):
    listing = app.call(directory, 'test', '--list')
    names = [case['name'] for case in listing['cases']]
    require(len(names) == history.cases, 'test listing lost assertions')
    observed = app.call(directory, 'test', approve=TEST)
    invocations.assertions(observed, names)
    if include_native:
        native = app.call(directory, 'test', '--native', approve=(*BUILD, 'native'))
        require(native['passed'] and native['environment'] != 'node', 'native test execution missing')
    history.capture('tested')
    return names


def editor(app, directory, history):
    options = ['editor', '--prepare', '--tasks', '--apply']
    if app.backend not in REMOTE:
        options.append('--offline')
    prepared = app.call(directory, *options, approve=(*BUILD, 'editor'))
    require(prepared['preparedFiles'] > 0 or prepared['language'] == 'rust', 'missing editor inputs')
    history.capture('editor')
    app.call(directory, *options, approve=(*BUILD, 'editor'))
    history.capture('editor-refresh')


def greeting(app, work, language):
    """Two commands at the terminal. No script, policy document or pre-reviewed hash in the project."""
    directory = work / 'hello'
    prompts = ['workspace', 'build', 'fixture']
    if app.backend == 'wsl2':
        prompts.append('distribution')
    if app.backend in REMOTE:
        prompts.append('remote')
    app.first(work, 'create', ['new', 'hello', '--lang', language], ['download'], b'cd hello')
    # No extra LSF command between creation and response.
    cases = budget.BASELINE[language][0][2]
    history = measure.Project(directory, cases=cases)
    app.first(directory, 'cold', ['run'], prompts, b'Hello, Ada!')
    history.capture('first-reply')
    require(app.rows[-1]['downloadBytes'] == 0, 'compiler fetched again after creation')
    description = app.call(directory, 'inspect')
    require(description['language'] == language and description['backend'] == app.backend and
            description['pins']['source'] == app.source, 'the selected build did not own the active project')
    first = app.call(directory, 'status')
    require(first['active']['deployment'] and not first['uncertain'], 'unobserved first publication')
    names = suite(app, directory, history, include_native=language in ('rust', 'go'))
    editor(app, directory, history)
    app.call(directory, 'update')
    history.capture('upgrade-declined')
    timings = []
    for _ in range(3):
        value = app.call(directory, 'run', 'Mira', label='reused', approve=TEST)
        invocations.reply(value, 'Hello, Mira!')
        timings.append(app.rows[-1]['elapsedMillis'])
    handler = next(file for file in sorted((directory / 'src').rglob('*')) if file.is_file()
                   and not file.name.endswith('_test.go') and b'Hello, ' in file.read_bytes())
    name = handler.relative_to(directory).as_posix()
    before = handler.read_bytes()
    after = before.replace(b'Hello, ', b'Morning, ', 1)
    require(before != after, 'handler edit not applied')
    handler.write_bytes(after)
    changed = app.call(directory, 'run', 'Mira', label='edited', approve=TEST)
    invocations.reply(changed, 'Morning, Mira!')
    require(changed['build']['buildKey'] != value['build']['buildKey'], 'edited input reused an old artifact')
    history.commit('one-line-edit', {name})
    # The old test should now explain a mismatch in the user's case file.
    failure = app.call(directory, 'test', names[0], expect=3)
    require(any(row.get('reproduce') and row.get('line') for row in failure['tests']), 'missing mismatch details')
    handler.write_bytes(after + b'\nthis is not valid guest code ! ! !\n')
    refused = app.call(directory, 'run', expect=2, label='failed-build')
    require(not refused.get('uncertain') and any(d.get('path') == name and d['line'] > 0
            for d in refused.get('diagnostics', [])), 'compiler error did not name the application source')
    history.capture('failed-build', changed={name}, clean=False)
    require(app.call(directory, 'status')['active']['workspace'] == changed['workspace'],
            'failed edit changed the last working revision')
    handler.write_bytes(before)
    history.commit('source-recovery', {name})
    invocations.reply(app.call(directory, 'run', label='recovery', approve=TEST), 'Hello, Ada!')
    events = []
    if language in ('c', 'typescript') and app.backend in ('linux', 'wsl2'):
        from . import composition
        events = composition.watch(app, directory, name, history)
    stop(app, directory, remove=False)
    history.capture('stopped')
    clone = history.clone(work / 'second checkout')
    require(app.call(clone, 'review')['decisions'] and
            not any(d['approved'] for d in app.call(clone, 'review')['decisions']), 'cloned approvals')
    refused = app.call(clone, 'run', expect=4)
    require(refused['request']['scope'] in BUILD, 'unapproved clone dispatch')
    before_second = measure.storage(app.store)
    second = app.call(clone, 'run', 'Clone', approve=TEST, label='clone-run')
    invocations.reply(second, 'Hello, Clone!')
    require(second['workspace'] != changed['workspace'], 'clone has the same workspace')
    after_second = measure.storage(app.store)
    measure.unchanged_shared(before_second, after_second, downloaded=app.rows[-1]['downloadBytes'])
    require(measure.blobs(clone) == history.original, 'clone run changed files')
    stop(app, clone)
    history.capture('second-clone-cleanup')
    return {'journey': history.report(), 'warmMillis': timings, 'warm': measure.distribution(timings),
            'firstApplication': before_second, 'secondApplication': after_second, 'cases': names,
            'workspaceDistinct': True, 'handler': name, 'watchEvents': events}


def editable_source(directory):
    # The C counter supplies its rules in a header included by the SDK's
    # private translation unit. Other starters provide an implementation.
    for file in sorted((directory / 'src').rglob('*')):
        if (file.is_file() and file.suffix in ('.rs', '.c', '.go', '.java', '.ts', '.cs', '.h')
                and not file.name.endswith(('_test.go', '.d.ts'))):
            return file
    require(False, f'no editable application source in {directory.name}')


def lifecycle(app, directory, history, *, persistent=False):
    """Measure edit, failure, repair and clone separately from the semantic greeting edit."""
    info = app.call(directory, 'inspect')
    path = editable_source(directory)
    relative = path.relative_to(directory).as_posix()
    original = path.read_bytes()
    path.write_bytes(original + b'\n// Application edit\n')
    history.commit('source-edit', {relative})
    # Never run an unapproved transaction or change a persistent namespace
    # to measure source churn. This path only compiles the new snapshot.
    if not persistent:
        built = app.call(directory, 'build', approve=BUILD)
        require(built['build']['buildKey'], 'missing rebuilt capsule')
        history.capture('rebuilt')
        path.write_bytes(path.read_bytes() + b'\nthis is not valid guest code ! ! !\n')
        failure = app.call(directory, 'build', label='rejected-edit', expect=2)
        require(not failure.get('uncertain') and failure.get('diagnostics'), 'no compiler diagnostic for failed edit')
        history.capture('failed-build', changed={relative}, clean=False)
    path.write_bytes(original)
    history.commit('source-recovery', {relative})
    if not persistent:
        ready = app.call(directory, 'build', approve=BUILD)
        require(ready['build']['buildKey'], 'cannot restore original working build')
        history.capture('recovered-build')
    clone = history.clone(directory.with_name(directory.name + '-clone'))
    restored = app.call(clone, 'restore', '--offline', '--frozen')
    require(restored['identity'] == info['identity'] and measure.blobs(clone) == history.original,
            'restored clone differs from the accepted project')
    history.capture('reopened')


def desktop_check(app, directory, history):
    # The C shipping component has no provider dependencies. Run its actual
    # bytes in the separate portable host before allowing node admission.
    plan = app.call(directory, 'review', '--portable')
    scopes = {entry['scope'] for entry in plan['decisions']}
    require('portable' in scopes and 'fixture' not in scopes, 'unexpected portable permissions')
    result = app.call(directory, 'test', '--portable', '--raw', 'shipping-0', approve=(*BUILD, 'portable'))
    require(result['passed'] and result['environment'] == 'portable' and result['productionNode'] is False
            and result['cleanup'] == 'owned-native-host-reaped'
            and 'deployment' in result['excludedChecks'] and len(result['tests']) == 1
            and result['tests'][0]['id'] == 'shipping-0'
            and result['tests'][0]['observed']['typed'] == [{'ok': 650}], 'portable execution missing')
    output = directory.parent / 'unqualified-transfer'
    refusal = app.call(directory, 'package', '--out', str(output), expect=2)
    require('full lsf test' in refusal['code'] and not output.exists(), 'portable result qualified a deployment')
    history.capture('portable-only')


def standard(app, work, language, template):
    directory = work / ('quotes' if template == 'blank' else template)
    app.call(work, 'new', directory.name, '--lang', language, '--template', template,
             *(['--package', 'shop:quotes'] if template == 'blank' else []))
    info = app.call(directory, 'inspect')
    count = len(info['cases'])
    history = measure.Project(directory, cases=count)
    if language == 'c' and template == 'shipping':
        desktop_check(app, directory, history)
    sample = app.call(directory, 'run', approve=TEST)
    require(sample['passed'] and sample['response']['activation'], 'no example response')
    history.capture('first-reply')
    suite(app, directory, history, include_native=language == 'go' and template in ('shipping', 'word-count'))
    editor(app, directory, history)
    lifecycle(app, directory, history)
    if template == 'blank':
        from . import article
        article.quote(app, directory, language, history, TEST)
    stop(app, directory)
    if template != 'blank':
        history.capture('stopped')
    return history.report()


def counter(app, work, language):
    path = work / 'inventory'
    app.call(work, 'new', 'inventory', '--lang', language, '--template', 'counter', approve=('download',))
    history = measure.Project(path, cases=len(app.call(path, 'inspect')['cases']))
    approved = (*TEST, 'storage', 'namespace', 'state-access')
    zero = app.call(path, 'run', approve=approved)
    require(zero['fresh'] and zero['count'] == '0', 'fresh counter missing')
    history.capture('first-reply')
    # Each mutation has its own stable name and exactly one dispatch. Reopen
    # the stopped node in a new process for each subsequent inspection.
    app.discard_counter_reply(path)
    app.call(path, 'stop')
    committed = app.call(path, 'state', 'recover', 'accepted')
    require(committed['committed'] and committed['operation'] == 'accepted', 'original result missing')
    app.call(path, 'state', 'add', 'accepted', '9', '--apply', expect=2, label='duplicate-name')
    again = app.call(path, 'state', 'recover', 'accepted')
    require(again['committed'] and again['disposition'] == committed['disposition'], 'duplicate changed outcome')
    rejected = app.call(path, 'state', 'add', 'rejected', '3', '--reject', '--apply')
    app.call(path, 'stop')
    recovery = app.call(path, 'state', 'recover', 'rejected')
    require(not rejected['committed'] and not recovery['committed'] and recovery['operation'] == 'rejected'
            and recovery['disposition'] == rejected['disposition'], 'recovery changed a rejected result')
    final = app.call(path, 'test')
    require(final['count'] == '3' and final['fresh'], 'rejected or recovered command changed the value')
    history.capture('recovered')
    app.call(path, 'clean', expect=2)
    app.call(path, 'state', 'remove', '--apply', approve=('remove-state',))
    history.capture('removed')
    editor(app, path, history)
    lifecycle(app, path, history, persistent=True)
    return history.report()


def transactions(app, work, language):
    # Reuse the separately maintained transaction conductor for effect delivery.
    # This schedule checks the actual compact projection in each compiler.
    reports = {'counter': counter(app, work, language)}
    for template in ('order-draft', 'transactional-aggregate'):
        path = work / template
        app.call(work, 'new', template, '--lang', language, '--template', template)
        description = app.call(path, 'inspect')
        history = measure.Project(path, cases=len(description['cases']))
        result = app.call(path, 'build', approve=BUILD)
        require(result['build']['buildKey'], 'missing transaction build')
        history.capture('built')
        listing = app.call(path, 'test', '--list')
        require(listing['cases'] == description['cases'], 'transaction scenarios disappeared')
        history.capture('test-list')
        editor(app, path, history)
        lifecycle(app, path, history)
        stop(app, path)
        history.capture('stopped')
        reports[template] = history.report()
    return reports
