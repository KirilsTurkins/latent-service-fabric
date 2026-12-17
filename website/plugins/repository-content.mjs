import fs from 'node:fs';
import path from 'node:path';
import {requireValue, websiteRoot} from '../lib/repository.mjs';
import {prepare} from '../lib/prepare.mjs';
import {buildSearch} from '../lib/search-build.mjs';

export default function repositoryContent(context, _options, prepared = prepare({baseUrl: context.siteConfig.baseUrl})) {
  const {manifest} = prepared;
  return {
    name: 'lsf-repository-content',
    configureWebpack() {
      // Rspack's final hash substitution also rewrites matching text in MDX,
      // including eight hex digits inside an immutable snapshot asset URL.
      // The compilation still supplies content hashes for the chunk filenames.
      return {optimization: {realContentHash: false}};
    },
    async postBuild({outDir}) {
      const relative = path.relative(path.join(websiteRoot, 'build'), outDir);
      requireValue(relative !== '..' && !relative.startsWith(`..${path.sep}`) && !path.isAbsolute(relative), 'Build output must stay within website/build');
      for (const page of manifest.pages) {
        const output = path.join(outDir, ...decodeURIComponent(page.route).split('/').filter(Boolean), 'index.html');
        requireValue(fs.existsSync(output), `Expected published page was not built: ${page.source}`);
      }
      fs.writeFileSync(path.join(outDir, 'site-manifest.json'), `${JSON.stringify(manifest, null, 2)}\n`);
      console.log(JSON.stringify({search: buildSearch(outDir, manifest)}));
      console.log(`Built ${manifest.pages.length} source-backed pages and ${manifest.assets.length} approved assets (${manifest.channel}, dirty=${manifest.dirty}).`);
    },
  };
}
