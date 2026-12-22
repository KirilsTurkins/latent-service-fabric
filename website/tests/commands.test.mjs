import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {commandTarget, downloadCommand, guideLink, installerCommand, languageCommand, languageLabels} from '../plugins/examples/commands.mjs';
import {LANGUAGES} from '../plugins/examples/extract.mjs';
import {transformDocument} from '../plugins/repository-links.mjs';

test('the installed CLI uses all six maintained language identifiers', () => {
  assert.deepEqual(Object.keys(languageLabels), LANGUAGES);
  for (const [file, count, target] of [
    ['start/application-development.md', 1, 'guest'],
    ['learn/application-recipes.mdx', 1, 'guest'],
    ['start/developer-setup.md', 2, 'guest'],
    ['how-to/verify-candidate.md', 2, 'guest'],
    ['learn/create-a-stateful-capsule.mdx', 4, 'guest'],
    ['development/windows-developer-workflow.md', 2, 'guest'],
    ['learn/install-a-transaction-client.mdx', 1, 'client'],
  ]) {
    const guide = readFileSync(new URL('../../docs/' + file, import.meta.url), 'utf8');
    const examples = [...guide.matchAll(/^```(bash|powershell) (lsf-command=\w+)\r?\n([\s\S]*?)^```/gm)];
    assert.equal(examples.length, count, file);
    for (const [, , meta, body] of examples) {
      assert.equal(commandTarget(meta), target);
      for (const name of LANGUAGES) {
        const expected = name === 'csharp' ? 'dotnet' : name;
        assert.equal(languageCommand(target, body, name), body.replace(/\brust\b/, expected));
      }
    }
  }
});

test('both host tabs use the exact reviewed wheel command for the published release', () => {
  const page = name => readFileSync(new URL('../../docs/' + name, import.meta.url), 'utf8');
  const source = page('start/application-development.md');
  const command = source.match(/^```bash lsf-install\r?\n(.+)\r?\n```/m)[1].trim();
  assert.equal(installerCommand(command), command);
  assert.ok(page('how-to/install-lsf.md').includes(command));
  // The workspace can advance before the next release has a signed installer.
  const requirements = readFileSync(new URL('../../packaging/dev/lsf-requirements.txt', import.meta.url), 'utf8');
  const version = requirements.match(/^https:\/\/github\.com\/KirilsTurkins\/latent-service-fabric\/releases\/download\/([^/]+)\/latent_service_fabric-[^ ]+\.whl --hash=sha256:[a-f0-9]{64}\r?$/m)[1];
  assert.ok(command.endsWith('/' + version + '/packaging/dev/lsf-requirements.txt'));
  for (const invalid of [command.replace('KirilsTurkins', 'mirror'), command.replace(version, 'main'),
    command + ' --extra-index-url https://example.invalid', command + '\nlsf run']) {
    assert.throws(() => installerCommand(invalid));
  }
  assert.throws(() => languageCommand('guest', 'lsf new hello --lang rust\nlsf new other --lang rust', 'java'));
});

test('download commands use the selected backend only on compatible frontends', () => {
  const linux = 'starter/get-lsf-candidate.pyz --backend linux --language go --output "$HOME/linux"';
  const windows = 'starter/get-lsf-candidate.pyz --backend wsl2 --language dotnet --output "$Inputs"';
  for (const [source, expected] of [[linux, ['linux', 'ssh']], [windows, ['wsl2', 'ssh', 'devcontainer']]]) {
    const {options} = downloadCommand(source, 'ssh');
    assert.deepEqual(options.map(row => row.backend), expected);
    for (const option of options) {
      const result = downloadCommand(source, option.value);
      assert.equal(result.command, source.replace('--backend ' + expected[0], '--backend ' + option.backend));
    }
    assert.equal(downloadCommand(source, 'ssh --resume').command, source);
  }
  assert.equal(downloadCommand(linux, 'container').command, linux);
  assert.equal(downloadCommand(windows, 'linux').command, windows);
  assert.equal(downloadCommand('dev setup-transaction --language go', 'ssh'), undefined);
  assert.throws(() => downloadCommand('starter/get-lsf-candidate.pyz --backend invalid', 'ssh'), /backend/);
});

test('only marked language arguments change, never paths, identifiers, downloads or unknown values', () => {
  const script = 'source "$WorkspaceScript" --reopen rust test-rust "$HOME/rust" 8080 transaction "$SelectionSha256"';
  assert.equal(languageCommand('guest', script, 'go'), script.replace('reopen rust', 'reopen go'));
  assert.equal(commandTarget('download=setup-lsf-workspace.sh'), undefined);
  for (const bad of ['dotnet', 'toString', '__proto__', 'rust --resume', 'invalid']) {
    assert.throws(() => languageCommand('guest', script, bad), /Unknown command/);
  }
  for (const value of ['cd rust', 'Language=rust', '--language rust --language rust']) {
    assert.throws(() => languageCommand('guest', value, 'go'), /explicit default/);
  }
  const block = {type: 'code', lang: 'bash', value: script, meta: 'lsf-command=guest'};
  const transform = (...children) => transformDocument({type: 'root', children}, {}, 'guide.md', {});
  assert.throws(() => transform({type: 'html', value: '<!-- lsf-download: shell.sh -->'}, {...block}), /download metadata/);
  assert.throws(() => transform({...block, lang: 'python'}), /shell command/);
  assert.throws(() => transform({...block, meta: 'lsf-command=unknown'}), /guest or client/);
  assert.throws(() => transform({...block, meta: 'lsf-command=client'}), /explicit default/);
});

test('guide links retain separate explicit choices, existing anchors and version boundaries', () => {
  for (const base of ['/docs/', '/latent-service-fabric/docs/']) {
    const current = base + 'learn/create-a-stateful-capsule/';
    const destination = base + 'start/developer-setup/';
    const query = '?lsf-guest-language=csharp&lsf-client-language=go';
    const fragment = '#download-development-candidates';
    const review = base + 'how-to/verify-candidate/';
    assert.equal(guideLink(review, destination, query, base), review + query);
    assert.equal(guideLink(destination + fragment, current, query + '&unrelated=1', base), destination + query + fragment);
    assert.equal(guideLink(destination, current, '?lsf-guest-language=__proto__&lsf-client-language=c', base),
      destination + '?lsf-client-language=c');
    for (const link of [undefined, '#here', 'https://other.invalid' + destination, destination + '?fixed=1',
      base + '0.1.0-alpha.5/start/developer-setup/', base + '0.1.0-beta.0/start/developer-setup/',
      base + 'roadmap/']) {
      assert.equal(guideLink(link, current, query, base), link);
    }
    assert.equal(guideLink(destination, base + 'roadmap/', query, base), destination);
    const versioned = base + '0.1.0-beta.0/';
    const guest = versioned + 'learn/create-a-stateful-capsule/';
    const client = versioned + 'learn/install-a-transaction-client/';
    const setup = versioned + 'start/developer-setup/';
    assert.equal(guideLink(setup + fragment, guest, query, base), setup + query + fragment);
    assert.equal(guideLink(client, guest, query, base), client + query);
    for (const other of [destination, base + '0.1.0-alpha.5/start/developer-setup/',
      base + '0.1.0-beta.0-docs.1/start/developer-setup/', versioned + 'roadmap/']) {
      assert.equal(guideLink(other, guest, query, base), other);
    }
  }
});
