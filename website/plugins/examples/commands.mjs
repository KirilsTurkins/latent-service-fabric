// Match only the documented default argument. Neither URLs nor stored values
// are ever inserted into shell source. The plain Markdown remains runnable.
export const languageLabels = Object.freeze({
  rust: 'Rust', typescript: 'TypeScript', go: 'Go', c: 'C', java: 'Java', csharp: 'C#/.NET',
});

const argumentsByTarget = {
  guest: /(^lsf new [a-z][a-z0-9-]* --lang |--language |-Language |^source "\$WorkspaceScript" (?:--(?:reopen|resume) )?)rust(?=[ \n]|$)/gm,
  client: /^(Language=)rust$/gm,
};

export function installerCommand(source) {
  // A snapshot keeps its own release URL. Never take a package name, path,
  // version or interpreter from the query string or a stored preference.
  if (!/^python -I -m pip install --no-deps -r https:\/\/raw\.githubusercontent\.com\/KirilsTurkins\/latent-service-fabric\/\d+\.\d+\.\d+(?:-(?:alpha|beta|rc)\.\d+)?\/packaging\/dev\/lsf-requirements\.txt\n?$/.test(source)) {
    throw new Error('Expected the pinned launcher install command');
  }
  return source;
}

export function commandTarget(metadata) {
  if (!metadata?.includes('lsf-command')) return undefined;
  const match = /^lsf-command=(guest|client)$/.exec(metadata);
  if (!match) throw new Error('Language commands require one guest or client marker and no download metadata');
  return match[1];
}

export function languageCommand(target, source, language) {
  if (!Object.hasOwn(argumentsByTarget, target) || !Object.hasOwn(languageLabels, language)) {
    throw new Error('Unknown command target or language');
  }
  const occurrences = [...source.matchAll(argumentsByTarget[target])];
  if (occurrences.length !== 1) throw new Error('Expected one explicit default language argument');
  const match = occurrences[0];
  const index = match.index + match[1].length;
  const value = language === 'csharp' ? 'dotnet' : language;
  return source.slice(0, index) + value + source.slice(index + 'rust'.length);
}

// The setup guide uses the same group IDs. A choice of SSH applies to
// either frontend. WSL and the terminal container instructions use Windows.
export const setupHosts = [
  {value: 'linux', label: 'Linux', backend: 'linux'},
  {value: 'windows', label: 'WSL2', backend: 'wsl2'},
  {value: 'ssh', label: 'SSH', backend: 'ssh'},
  {value: 'container', label: 'Devcontainer', backend: 'devcontainer'},
];

export function downloadCommand(source, host) {
  if (!source.includes('starter/get-lsf-candidate.pyz')) return undefined;
  const matches = [...source.matchAll(/--backend (linux|wsl2)(?= --language )/g)];
  if (matches.length !== 1) throw new Error('Expected one supported guest download backend');
  const frontend = matches[0][1] === 'linux' ? 'linux' : 'windows';
  const options = setupHosts.filter(item => item.value === frontend || item.value === 'ssh'
    || (frontend === 'windows' && item.value === 'container'));
  const selected = options.find(item => item.value === host) ?? options[0];
  return {frontend, options, selected: selected.value,
    command: source.replace(matches[0][0], '--backend ' + selected.backend)};
}

const guides = new Set([
  'start/application-development', 'learn/application-recipes', 'how-to/small-application-projects',
  'start/developer-setup', 'start/development-workspace', 'development/windows-developer-workflow',
  'how-to/verify-candidate',
  'learn/create-a-stateful-capsule', 'learn/install-a-transaction-client', 'learn/call-a-stateful-capsule',
  'learn/recover-a-draft', 'component-development/transactional-authoring', 'component-development/devcontainer',
]);

// Tabs store clicks locally. A deep link can also select a language without
// a click. Carry those choices across the walkthrough, including its anchors.
export function guideLink(href, pathname, search, docsBase) {
  if (!search || !href?.startsWith(docsBase) || !pathname.startsWith(docsBase)) return href;
  const [path] = href.split('#', 1);
  const channel = pathname.slice(docsBase.length).match(/^[0-9][a-zA-Z0-9._-]{0,79}\//)?.[0] ?? '';
  const prefix = docsBase + channel;
  const isGuide = value => value.startsWith(prefix) && guides.has(value.slice(prefix.length).replace(/\/$/, ''));
  if (!isGuide(path) || !isGuide(pathname)) return href;
  const query = new URLSearchParams(search);
  const choices = new URLSearchParams();
  for (const key of ['lsf-guest-language', 'lsf-client-language']) {
    const value = query.get(key);
    if (value && Object.hasOwn(languageLabels, value)) choices.set(key, value);
  }
  return choices.size ? path + '?' + choices + href.slice(path.length) : href;
}
