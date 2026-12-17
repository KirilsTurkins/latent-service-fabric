"""Optional socket catalogue from the existing signed workflow archives.

This module is used only for the historical report. Selectors identify the
published library in each test, never a package accepted by the compiler.
"""
from __future__ import annotations

import re

from tools.compatibility_catalogue import identity
from tools.sdk_network_cases import digest, require
from tools.sdk_runtime_costs import SESSION_BYTES

DIRECTORIES = {
    'c': ('c-hiredis/client-0/authoring', 'c-hiredis/client-1/authoring'),
    'rust': ('rust-wasi-smtp/first/authoring', 'rust-wasi-smtp/renamed/authoring'),
    'go': ('outside/original/authoring', 'outside/renamed/authoring'),
    'java': ('mail-authoring',),
    'dotnet': ('dotnet-mailkit-host/authoring',),
    'typescript': ('artifact',),
}
CLIENTS = {'c': 'redis/hiredis', 'rust': 'lettre', 'go': 'github.com/emersion/go-smtp',
           'java': 'org.eclipse.angus:angus-mail', 'dotnet': 'mailkit', 'typescript': 'is-port-reachable'}


def selected(language, artifact):
    name = CLIENTS[language]
    metadata = artifact['metadata']
    if language == 'rust':
        return metadata.get('package') == name
    if language == 'go':
        return metadata.get('effectiveModule') == name
    if language == 'typescript':
        return metadata.get('nativeLocation') == 'node_modules/' + name
    if language == 'java':
        return ('/' not in artifact['id'] and artifact['id'].rpartition(':')[0] == name
                and len(artifact['files']) == 1 and artifact['files'][0]['path'].endswith('.jar'))
    return artifact['id'].rpartition('/')[0] == name


def package(language, graph, variant):
    choices = [item for item in graph['artifacts'] if item['role'] == 'application' and selected(language, item)]
    require(len(choices) == 1, 'socket catalogue client missing or ambiguous')
    item, = choices
    metadata = item['metadata']
    name = CLIENTS[language]
    observed = digest(item['original']['digest'])
    extra = {}
    if language == 'rust':
        version = metadata['version']
        require(version == variant['clientVersion'], 'different lettre version')
        extra['upstreamArchive'] = digest('sha256:' + metadata['vendorChecksum']['package'])
    elif language == 'go':
        version = metadata['effectiveVersion']
    elif language == 'typescript':
        coordinate, _, version = variant['coordinate'].rpartition('@')
        require(coordinate == name and item['id'] == 'npm-archive/' + observed[7:], 'different npm capture')
    elif language == 'java':
        version = item['id'].rsplit(':', 1)[1]
    else:
        version = item['id'].rsplit('/', 1)[1]
        if language == 'c':
            require('v' + version == variant['clientVersion']
                    and metadata['upstreamArchiveSha256'] == variant['upstreamSource'], 'different hiredis release')
            extra['upstreamArchive'] = digest(variant['upstreamSource'])
        else:
            require(observed == variant['packageDigest'], 'different MailKit archive')
    require(re.fullmatch(r'v?[0-9][0-9A-Za-z.+-]{0,126}', version), 'invalid library version')
    return {'coordinate': name, 'version': version, 'captureFormat': item['format'], 'originalDigest': observed,
            'selectedTree': digest(item['treeDigest']), **extra}


def entries(read, language, variants):
    """Caller has checked the job, checkout, archive and signed client outcomes."""
    rows = []
    for directory, variant in zip(DIRECTORIES[language], variants, strict=True):
        resolved = variant['sourceResolution']
        require(resolved and variant['nodeResidency'], 'catalogue needs captured sources and a measured node')
        graph = read(directory + '/application-dependencies.json', resolved['captureReceiptDigest'])
        require(graph['language'] == language and graph['lockDigest'] == resolved['lockDigest']
                and graph['inputIdentity'] == resolved['inputIdentity'], 'different catalogue source')
        if language == 'go':
            build = read(directory.removesuffix('/authoring') + '-signed/result.json')['compile']
            inputs = {'compilerInputs': digest(build['compilerInputsDigest'])}
            observation = build['authoringObservationDigest']
        else:
            build = read(directory + '/BUILD-COMPLETE.json')
            inputs = {'sdkBindings': digest(build['sdkBindingDigest'])}
            observation = build['observationDigest']
        require(observation == variant['buildObservation'] and build['componentDigest'] == variant['componentDigest'],
                'catalogue build and installed component differ')
        profile = graph['selection']['runtimeProfile']
        require(re.fullmatch(r'[a-z0-9][a-z0-9.-]{0,127}', profile), 'invalid catalogue runtime')
        row = {'language': language, 'package': package(language, graph, variant),
               'directory': directory, 'profile': profile, 'selectionDigest': identity(graph['selection']),
               'transformationDigest': identity(graph['transformations']), 'lockDigest': digest(graph['lockDigest']),
               'captureReceipt': digest(resolved['captureReceiptDigest']), 'buildObservation': digest(observation),
               'source': digest(build['sourceDigest']), 'component': digest(variant['componentDigest']),
               'node': digest(variant['nodeResidency']['node']['executableSha256']), **inputs,
               'permitted': variant['permittedCase'], 'denied': variant['deniedCase']}
        rows.append({'identity': identity(row), **row})
    return rows


def cost_row(language, row, variant):
    """Keep the guest budget observation and process samples on their original calls."""
    resident = variant['nodeResidency']
    require(row['component'] == variant['componentDigest'] and row['buildObservation'] == variant['buildObservation']
            and row['node'] == resident['node']['executableSha256'] and row['permitted'] == variant['permittedCase'],
            'catalogue costs belong to a different build')
    guest = variant['invocationCosts'][row['permitted']]['peakGuestBytes']
    before, held, after = resident['checkpoints'][-3:]
    require([p['phase'] for p in (before, held, after)] == (
        ['after-first-calls', 'parked', 'retired'] if language == 'typescript' else ['before', 'connected', 'after']),
        'catalogue process samples out of order')
    def mib(size):
        return '—' if size is None else f'{size / 1048576:.2f}'
    size = mib(variant['buildCosts']['componentBytes'])
    seconds = variant['buildCosts']['authoringSeconds']
    build = '—' if seconds is None else f'{seconds:.1f}'
    rss = ' / '.join(mib(point['rootRssBytes']) for point in (before, held, after))
    return (f"| {language} | `{row['component'][7:19]}` | {build} | {size} | {mib(guest)} | "
            f"{resident['case']} | {rss} |")


def ownership_rows(language, row, resident):
    samples = resident.get('runtimeCostWithRefusal', [])
    if 'runtimeCost' in resident:
        samples = [resident['runtimeCost']]
    for index, sample in enumerate(samples, 1):
        peak = sample['peakSums']
        memory = sample.get('nativeMemory')
        native = ('n/a | n/a' if memory is None else
                  f"{memory['reservedPeakSumBytes']:,} | {memory['confirmedPeakSumBytes']:,}")
        call = resident['case'] + (f' + refusal {index}' if 'runtimeCostWithRefusal' in resident else '')
        yield (f"| {language} | `{row['component'][7:19]}` | {call} | {sample['pendingMappedBytes']:,} | "
               f"{sample['guardedStacks']['unmappedBytes']:,} | {peak['timers']} | {peak['native_owners']} | "
               f"{sample['reusableStores']} | {native} |")


def markdown(report):
    """Render a complete signed report without opening another archive."""
    require(report['complete'] and set(report['languages']) == set(CLIENTS), 'catalogue needs all six languages')
    lines = ['# Standard socket observations', '',
             'The following clients ran in signed components at `' + report['commit'] + '`.',
             'This historical report grants no authority and has no role in dependency resolution.',
             'Each row refers to one application build. Repeated clients used different outside coordinates.',
             'The linked job supplies the runtime measurements and peer outcomes.', '',
             '| Guest | Published client | Runtime profile | Permitted case | Denied case | Component |',
             '| --- | --- | --- | --- | --- | --- |']
    costs, ownership, memory, preparations = [], [], [], []
    for language in CLIENTS:
        programme = report['programmes'][report['languages'][language]['workflow']]
        rows = programme['socketCatalogue'][language]
        require(programme['status'] == 'passed' and programme['checkout'] == report['commit']
                and len(rows) == len(DIRECTORIES[language]), 'incomplete catalogue programme')
        for row, variant in zip(rows, programme['languages'][language], strict=True):
            require(row['identity'] == identity({k: v for k, v in row.items() if k != 'identity'}),
                    'catalogue identity changed')
            package_id = row['package']['coordinate'] + ' ' + row['package']['version']
            costs.append(cost_row(language, row, variant))
            setup = variant.get('releasePreparation')
            if setup:
                preparations.append(f"| {language} | `{row['component'][7:19]}` | {setup['lifecycleGeneration']} | "
                                    f"{setup['elapsedNanos'] / 1_000_000:,.2f} |")
            session = variant['nodeResidency'].get('sessionMemory')
            if session:
                values = ('busy | busy | busy | busy' if 'unavailable' in session else
                          ' | '.join(f'{session[key]:,}' for key in SESSION_BYTES))
                memory.append(f"| {language} | `{row['component'][7:19]}` | {values} |")
            ownership.extend(ownership_rows(language, row, variant['nodeResidency']))
            if 'managedSocket' in variant:
                for sample in variant['managedSocket']['samples']:
                    ownership.extend(ownership_rows(language, variant['managedSocket'], sample))
            job = programme.get('jobsByLanguage', {}).get(language, programme)
            lines.append(f"| {language} | [{package_id}]({job['jobUrl']}) | `{row['profile']}` | "
                         f"{row['permitted']} | {row['denied']} | `{row['component'][7:19]}` |")
    if preparations:
        lines += ['', '## Preparing installed releases', '',
                  'The CLI prepared each listed publication before deployment. This interval includes',
                  'process startup and the prepare RPC. The node still requires execution grants.',
                  'Components without a recorded preparation are omitted.', '',
                  '| Guest | Component | Lifecycle generation | Prepare (ms) |', '| --- | --- | ---: | ---: |',
                  *preparations]
    lines += ['', '## Build and memory observations', '',
              'Authoring time is in seconds. Sizes are in MiB. The guest peak belongs to the permitted case above.',
              'RSS covers the entire node process before, during and after the indicated peer wait.',
              'TypeScript uses the warm baseline after the first calls. A dash means no sample was recorded.',
              'These are individual measurements on different runners. RSS includes shared code and caches.', '',
              '| Guest | Component | Build (s) | Binary | Guest peak | Peer wait | Node RSS before / held / after |',
              '| --- | --- | ---: | ---: | ---: | --- | --- |', *costs]
    if memory:
        lines += ['', '## Session memory during the peer wait', '',
                  'The tenant had one occupied session. All values are bytes. Confirmed native allocations',
                  'are included in the reservation. Runtime peaks and pending growth can overlap these values.',
                  'A busy ledger has no reading. Node RSS includes other allocations and shared mappings.', '',
                  '| Guest | Component | Native reserved | Native confirmed | Runtime peak sum | Pending growth |',
                  '| --- | --- | ---: | ---: | ---: | ---: |', *memory]
    if ownership:
        lines += ['', '## Runtime ownership', '',
                  'The stack columns count bytes held and released by the guarded stack allocator.',
                  'Zero means this allocator recorded no such bytes. Other stacks can contribute to RSS.',
                  'Peaks are sums of per-root reservation peaks. Each TypeScript round includes a competing',
                  'request refused by the provider after the held sample. Store counts reflect reuse decisions.',
                  'The last two columns sum the native peaks recorded at final ledger release. A missing',
                  'measurement appears as n/a. The peak sums can exceed simultaneous usage.', '',
                  '| Guest | Component | Call | Held bytes | Released bytes | Timer peaks | Native owner peaks | Stores | Reserved bytes | Confirmed bytes |',
                  '| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |', *ownership]
    java = report['programmes'][report['languages']['java']['workflow']]
    if transport := java.get('smtpTransport'):
        lines += ['', '## Java SMTP connection', '',
                  'An ungranted port returned a catchable denial with no peer contact. The next invocation succeeded.',
                  f"The stock JDK and signed component `{transport['componentDigest']}` each opened one TCP connection.",
                  f"The public `{transport['client']}` exchanged EHLO, NOOP and QUIT with a loopback peer."]
        if transport['delivery']:
            lines += ['The local peer accepted one fixed message per connection, including the escaped leading dot.',
                      'The transport used cleartext TCP without credentials. The peer has no relay.']
        else:
            lines += ['This case covers session setup and shutdown. Message delivery and TLS are outside this exchange.']
        if source := transport.get('sourceResolution'):
            costs = transport['buildCosts']
            lines += ['', f"The {costs['componentBytes']:,}-byte component used `{transport['profile']}` "
                      f"with TeaVM `{transport['optimization']}`. The build took {costs['authoringSeconds']:.1f} seconds.",
                      f"The captured files totaled {source['uniqueFileBytes']:,} bytes after deduplication "
                      f"under lock `{source['lockDigest']}`."]
        if samples := transport.get('invocations'):
            lines += ['', 'The client time includes the CLI call. The node reports guest peak memory separately.',
                      '', '| Java SMTP call | Client ms | CPU fuel | Guest peak bytes | Outbound requests |',
                      '| --- | ---: | ---: | ---: | ---: |']
            for name in ('denied', 'send'):
                row = samples[name]
                lines.append(f"| {name} | {row['clientNanos'] / 1e6:.2f} | {row['cpuFuel']:,} | "
                             f"{row['peakMemoryBytes']:,} | {row['outboundRequests']} |")
    go = report['programmes'][report['languages']['go']['workflow']]
    for encrypted in go.get('guestTls', {}).get('go', []):
        if 'mutualStarttls' in encrypted['exchanges']:
            lines += ['', '## Go client certificate rotation', '',
                      f"The [signed client]({go['jobUrl']}) used component `{encrypted['componentDigest']}`.",
                      'The protected reader supplied the client key to guest Go code. The peer verified',
                      'both identities with TLS 1.2 and TLS 1.3. It refused the original certificate',
                      'after rotation. The replaced grant denied the old secret before another dial.', '',
                      f"Original certificate `{encrypted['previousCertificate']}`", '',
                      f"Replacement certificate `{encrypted['currentCertificate']}`"]
            if 'protectedInputs' in encrypted:
                lines += ['', 'Startup refused a missing bundle, a group-writable file, a symbolic link',
                          'and an oversized bundle. After successful startup both files were replaced',
                          'with public placeholders. The two handshakes per identity used the credentials',
                          'loaded at startup under the original secret provider generation.']
            if 'liveRotation' in encrypted:
                lines += ['', 'The peer switched trust from Ed25519 to ECDSA P-256 after receiving',
                          'the original TLS 1.2 NOOP and before replying. The original session',
                          'completed QUIT with its existing identity. The next handshake with that',
                          'identity failed before the peer accepted an encrypted SMTP command.']
            if 'retiredHandshake' in encrypted:
                journal = encrypted['retiredHandshake']
                if journal['unknownOutcomes']:
                    lines += ['', f"The last write at sequence {journal['uncertainWriteSequence']} had an unknown outcome.",
                              f"Only close followed it, completing at sequence {journal['closeSequence']}."]
                else:
                    lines += ['', 'The rejected handshake had no unresolved stream operations.']
            if 'operatorAudit' in encrypted:
                report = encrypted['operatorAudit']
                attempts = sum(row['attempts'] for row in report['operations'].values())
                lines += ['', f"The operator matched {attempts} stream attempts and their outcomes",
                          f"against {report['pages']} tenant journal page(s) for the refused handshake."]
            if 'foreignRecovery' in encrypted:
                recovery = encrypted['foreignRecovery']
                lines += ['', f"A second tenant completed {recovery['reusedStores']} calls on the same cell.",
                          'It held no stream or secret grant. It read its own resource after each refusal,',
                          'trapped after the retired certificate was rejected and read the resource again',
                          'without contacting either peer.']
    lines += ['', '## Scope', '',
              'Read the full identities under `programmes.*.socketCatalogue` in the companion JSON.',
              'A directory digest identifies its captured inventory. The hiredis and lettre records',
              'also bind the upstream archive. The selected tree and transformations identify the',
              'build inputs. A package version alone cannot reproduce a result.', '',
              'The cases exercise explicit destinations on a controlled Linux node. TLS, live recovery',
              'and resource pressure have separate observations. Production installation and other',
              'configurations require their own qualification.']
    return '\n'.join(lines) + '\n'
