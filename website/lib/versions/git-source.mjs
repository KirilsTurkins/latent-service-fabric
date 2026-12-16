import {execFileSync} from 'node:child_process';
import {canonicalPath, digest, LIMITS, revision} from '../../plugins/examples/io.mjs';
import {requireValue} from '../repository.mjs';

export const SNAPSHOT_LIMITS = Object.freeze({files: 2000, bytes: 32 * 1024 * 1024, versions: 3});
const environment = {...process.env, GIT_NO_REPLACE_OBJECTS: '1', GIT_NO_LAZY_FETCH: '1', GIT_TERMINAL_PROMPT: '0'};

export function gitBytes(root, args, maximum = 8 * 1024 * 1024, input) {
  return execFileSync('git', ['-c', 'gc.auto=0', ...args], {cwd: root, timeout: 15000, maxBuffer: maximum,
    env: environment, input, stdio: [input ? 'pipe' : 'ignore', 'pipe', 'pipe']});
}

// Feed Git only the object IDs from the verified tree. Check every declared
// size and the remaining corpus budget before reading any document bodies.
function readBlobs(root, objects, maximum, remaining) {
  const input = objects.join('\n') + '\n';
  const lines = gitBytes(root, ['cat-file', '--batch-check'], objects.length * 80, input)
    .toString('utf8').trimEnd().split('\n');
  requireValue(lines.length === objects.length, 'Incomplete snapshot object inventory');
  let length = 0;
  let payload = 0;
  const records = lines.map((line, index) => {
    const match = /^([a-f0-9]{40}) blob ([0-9]+)$/.exec(line);
    requireValue(match && match[1] === objects[index], 'Unexpected snapshot object');
    const size = Number(match[2]);
    requireValue(Number.isSafeInteger(size) && size <= maximum, 'Snapshot source size limit');
    payload += size;
    requireValue(payload <= remaining, 'Snapshot source corpus limit');
    const header = Buffer.from(line + '\n');
    length += header.length + size + 1;
    return {header, size};
  });
  const result = gitBytes(root, ['cat-file', '--batch'], length + 1, input);
  requireValue(result.length === length, 'Incomplete snapshot content');
  let offset = 0;
  return records.map(({header, size}) => {
    const start = offset + header.length;
    const end = start + size;
    requireValue(result.subarray(offset, start).equals(header) && result[end] === 10, 'Changed snapshot object framing');
    offset = end + 1;
    return result.subarray(start, end);
  });
}

export function committedTree(root, identity) {
  revision(identity);
  requireValue(gitBytes(root, ['rev-parse', '--verify', `${identity}^{commit}`], 1024).toString().trim() === identity, 'Missing exact local snapshot commit');
  const entries = gitBytes(root, ['ls-tree', '-rz', '--full-tree', identity]).toString('utf8').split('\0').filter(Boolean);
  requireValue(entries.length > 0 && entries.length <= 20000, 'Snapshot tree inventory limit');
  const result = new Map();
  const spellings = new Set();
  for (const entry of entries) {
    const match = /^(\d{6}) (blob|commit) ([a-f0-9]{40})\t(.+)$/.exec(entry);
    requireValue(match, 'Invalid snapshot tree entry');
    const [, mode, type, object, name] = match;
    requireValue(!spellings.has(name.toLowerCase()), 'Case-colliding snapshot tree');
    spellings.add(name.toLowerCase());
    result.set(name, {mode, type, object});
  }
  return result;
}

export function sourceReader(root, documentationRevision, sourceRevision = documentationRevision) {
  const trees = new Map();
  function tree(ref) {
    revision(ref);
    if (!trees.has(ref)) trees.set(ref, committedTree(root, ref));
    return trees.get(ref);
  }
  const inputs = new Map();
  let bytes = 0;
  function sourceObject(ref, name, optional) {
    canonicalPath(name);
    requireValue(/^(docs|adr|sdk|examples|tools|apps|crates|tests|website\/scripts)\//.test(name)
      || /^(benchmarks|packaging)\/.+\.md$/.test(name)
      || name === 'research/native-sfi/README.md'
      || /^(README|ARCHITECTURE|CONTRIBUTING|CODE_OF_CONDUCT|VALIDATION|CHANGELOG|SECURITY)\.md$/.test(name), `Unapproved snapshot content root: ${name}`);
    const entry = tree(ref).get(name);
    if (optional && !entry) return null;
    requireValue(entry?.type === 'blob' && ['100644', '100755'].includes(entry.mode), 'Missing, linked or nonregular snapshot source');
    return entry.object;
  }
  function readAt(ref, name, maximum = 2 * 1024 * 1024, optional = false) {
    const object = sourceObject(ref, name, optional);
    if (!object) return null;
    const [value] = readBlobs(root, [object], maximum, SNAPSHOT_LIMITS.bytes - bytes);
    bytes += value.length;
    return {bytes: value, text: new TextDecoder('utf-8', {fatal: true}).decode(value), sha256: digest(value), blob: object};
  }
  function documents(paths) {
    const names = paths.filter(name => /^docs\/(?!wiki\/).+\.mdx?$/.test(name));
    requireValue(names.length > 0 && names.length <= SNAPSHOT_LIMITS.files, 'Snapshot document count limit');
    const objects = names.map(name => sourceObject(documentationRevision, name, false));
    const bodies = readBlobs(root, objects, 2 * 1024 * 1024, SNAPSHOT_LIMITS.bytes - bytes);
    const decoder = new TextDecoder('utf-8', {fatal: true});
    return bodies.map((body, index) => {
      decoder.decode(body);
      bytes += body.length;
      return {source: names[index], bytes: body};
    });
  }
  return {
    inputs, tree, readAt, documents,
    read(name, maximum = LIMITS.fileBytes, optional = false) {
      const ref = name.startsWith('docs/') ? documentationRevision : sourceRevision;
      if (inputs.has(name)) {
        const cached = inputs.get(name);
        requireValue(cached.bytes.length <= maximum, 'Snapshot example file size limit');
        return cached;
      }
      requireValue(inputs.size < LIMITS.files, 'Snapshot example file count limit');
      const value = readAt(ref, name, maximum, optional);
      if (value) inputs.set(name, value);
      return value;
    },
    matches(ref, name, blob) { return tree(ref).get(name)?.object === blob; },
  };
}
