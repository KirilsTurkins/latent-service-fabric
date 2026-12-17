import fs from 'node:fs';
import path from 'node:path';
import {parse} from 'parse5';
import MiniSearch from 'minisearch';
import {SEARCH_LIMITS, searchFile, searchOptions} from './search.mjs';
import {htmlElements, requireValue} from './repository.mjs';

const attribute = (node, name) => node.attrs?.find(item => item.name === name)?.value;
function text(node) {
  if (['script', 'style', 'button', 'nav'].includes(node.tagName) || attribute(node, 'aria-hidden') === 'true') return '';
  if (node.nodeName === '#text') return node.value;
  return (node.childNodes ?? []).map(text).join(' ');
}
const normalize = value => value.replace(/\s+/g, ' ').trim();

export function pageRecords(html, page, profile) {
  const tree = parse(html);
  let content;
  let excluded = false;
  htmlElements(tree, node => {
    if (node.tagName === 'meta' && attribute(node, 'name')?.toLowerCase() === 'robots'
      && /(?:^|,)\s*noindex\b/i.test(attribute(node, 'content') ?? '')) excluded = true;
    if (attribute(node, 'class')?.split(' ').includes('theme-doc-markdown')) content = node;
  });
  if (excluded) return [];
  requireValue(content, `Missing rendered search content: ${page.route}`);
  const sections = [{heading: page.title, anchor: '', text: ''}];
  for (const node of content.childNodes ?? []) {
    if (/^h[2-6]$/.test(node.tagName ?? '')) sections.push({heading: normalize(text(node)), anchor: attribute(node, 'id') ?? '', text: ''});
    else sections.at(-1).text += ` ${text(node)}`;
  }
  const records = [];
  for (const section of sections) {
    const value = normalize(section.text);
    requireValue(value.length <= 256 * 1024, `Search section exceeds its reviewed limit: ${page.route}`);
    for (let start = 0; start < Math.max(value.length, 1); start += 6000) {
      const chunk = value.slice(start, start + 6000);
      records.push({title: page.title, heading: section.heading, route: page.route + (section.anchor ? `#${encodeURIComponent(section.anchor)}` : ''),
        version: page.channel ?? 'development', profile, text: chunk, excerpt: chunk.slice(0, 180)});
    }
  }
  return records;
}

// Build and verify one complete channel at a time. An unrelated snapshot
// must cost the browser neither download bytes nor indexing work.
function channelIndex(output, manifest, profiles, channel) {
  const records = [];
  let indexedPages = 0;
  for (const page of manifest.pages) {
    if ((page.channel ?? 'development') !== channel) continue;
    const filename = path.join(output, ...decodeURIComponent(page.route).split('/').filter(Boolean), 'index.html');
    requireValue(fs.statSync(filename).size <= 4 * 1024 * 1024, 'Oversized search HTML input');
    const selected = pageRecords(fs.readFileSync(filename, 'utf8'), page, profiles.get(channel));
    if (selected.length) indexedPages++;
    records.push(...selected);
    requireValue(records.length <= SEARCH_LIMITS.records,
      `Search record budget exceeded: ${records.length} > ${SEARCH_LIMITS.records} at ${page.route}`);
  }
  const index = new MiniSearch(searchOptions);
  index.addAll(records.map((record, id) => ({id, ...record})));
  const document = {schema: 2, sourceRevision: manifest.revision, baseUrl: manifest.baseUrl,
    channels: [...profiles.keys()], channel, indexedPages, records: records.length, index: JSON.stringify(index)};
  const json = JSON.stringify(document) + '\n';
  const bytes = Buffer.byteLength(json);
  requireValue(bytes <= SEARCH_LIMITS.bytes, `Search index exceeds its reviewed byte budget for ${channel}`);
  return {json, indexedPages, records: records.length, bytes};
}

function searchIndexes(output, manifest, write) {
  const profiles = new Map([['development', 'Development preview'],
    ...manifest.versions.map(version => [version.version, `Version ${version.runtimeVersion}`])]);
  requireValue(profiles.size === manifest.versions.length + 1, 'Duplicate search version');
  requireValue(manifest.pages.every(page => profiles.has(page.channel ?? 'development')), 'Unregistered search version');
  const files = new Set([...profiles.keys()].map(searchFile));
  for (const name of fs.readdirSync(output)) {
    if (/^search-index(?:-.*)?\.json$/i.test(name)) requireValue(files.has(name), 'Stale search version');
  }
  const receipt = {indexedPages: 0, records: 0, bytes: 0, channels: []};
  for (const channel of profiles.keys()) {
    const filename = path.join(output, searchFile(channel));
    const {json, indexedPages, records, bytes} = channelIndex(output, manifest, profiles, channel);
    if (write) {
      fs.writeFileSync(filename, json);
    } else {
      requireValue(fs.lstatSync(filename).isFile() && fs.statSync(filename).size <= SEARCH_LIMITS.bytes
        && fs.readFileSync(filename, 'utf8') === json, 'Search index differs from the actual built pages or publication identity');
    }
    receipt.channels.push({channel, indexedPages, records, bytes});
    receipt.indexedPages += indexedPages;
    receipt.records += records;
    receipt.bytes += bytes;
  }
  return receipt;
}

export const buildSearch = (output, manifest) => searchIndexes(output, manifest, true);
export const validateSearch = (output, manifest) => searchIndexes(output, manifest, false);
