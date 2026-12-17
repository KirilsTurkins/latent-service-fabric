import {pathToFileURL} from 'node:url';

// A published library can attach methods to a locally declared function at
// module scope. Esbuild can retain those assignments and the function's unused
// imports. Rollup can track the local object through the complete linked ESM.
export async function optimizeOptionalBuiltins(tool, application, sourceMap, imports, optional, guard, footer) {
  const {rollup, VERSION} = await import(pathToFileURL(tool));
  if (VERSION !== '4.70.0' || !sourceMap || !application.text.startsWith(guard) ||
      !application.text.endsWith(footer + '\n')) throw new Error('typescript-optional-builtin-optimizer-input');
  const input = application.path;
  // The compiler owns both ends. Preserve the lines used by esbuild's input
  // map and put the original snapshot guard and footer back around the result.
  const source = '\n'.repeat(guard.split('\n').length - 1) +
    application.text.slice(guard.length, -footer.length - 1);
  const external = new Set(imports.map(edge => edge.path));
  const graph = await rollup({
    input,
    preserveEntrySignatures: 'strict',
    treeshake: {annotations: false, correctVarValueBeforeDeclaration: true},
    plugins: [{
      name: 'closed-esbuild-output',
      resolveId(id, importer) {
        if (id === input && importer === undefined) return input;
        if (importer === input && external.has(id))
          return {id, external: true, moduleSideEffects: !optional.has(id)};
        throw new Error('typescript-optional-builtin-unresolved-edge');
      },
      load(id) {
        if (id !== input) throw new Error('typescript-optional-builtin-unknown-source');
        return {code: source, map: JSON.parse(sourceMap.text)};
      },
    }],
  });
  try {
    const {output} = await graph.generate({
      file: input, format: 'es', banner: guard.trimEnd(), footer,
      sourcemap: 'hidden', sourcemapExcludeSources: true,
    });
    const chunks = output.filter(file => file.type === 'chunk');
    if (chunks.length !== 1 || !chunks[0].map || chunks[0].dynamicImports.length ||
        chunks[0].imports.some(id => !external.has(id))) throw new Error('typescript-optional-builtin-output');
    const chunk = chunks[0];
    if (!chunk.code.startsWith(guard) || !chunk.code.endsWith(footer + '\n'))
      throw new Error('typescript-optional-builtin-snapshot-boundary');
    return {text: chunk.code, map: JSON.parse(chunk.map.toString()), imports: new Set(chunk.imports)};
  } finally {
    await graph.close();
  }
}
