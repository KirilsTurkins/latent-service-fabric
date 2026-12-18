// Compiler-private resolver. No application path, package identity or authority
// can select another implementation. Both spellings share one esbuild identity.
export const BUFFER_PROFILE = 'lsf-node-buffer-v1';
export const BUFFER_MODULE = 'node:buffer';
export const BUFFER_IMPLEMENTATION = 'lsf-internal:buffer-implementation';
const publicModule = 'export { Buffer, SlowBuffer, constants, kMaxLength, kStringMaxLength, default } from ' +
  JSON.stringify(BUFFER_IMPLEMENTATION) + ';';
export function bufferBuiltin(source) {
  if (typeof source !== 'string' || !source.length || source.length > 128 * 1024)
    throw new Error('compiler-owned-buffer-source-bound');
  let selected = false;
  return {
    resolve(path, importer) {
      const ownedNet = importer?.namespace === 'lsf-owned-node-net' && importer.importer === 'node:net';
      const ownedBuffer = importer?.namespace === 'lsf-owned-node-buffer' && importer.importer === BUFFER_MODULE;
      if (path === BUFFER_IMPLEMENTATION || path === './node_buffer.mjs' && ownedNet) {
        if (!ownedNet && !ownedBuffer) return {errors: [{text: 'compiler-private-buffer-implementation'}]};
        return {path: BUFFER_IMPLEMENTATION, namespace: 'lsf-owned-node-buffer'};
      }
      if (path !== 'buffer' && path !== BUFFER_MODULE) return undefined;
      selected = true;
      return {path: BUFFER_MODULE, namespace: 'lsf-owned-node-buffer'};
    },
    load(args) {
      if (args.namespace === 'lsf-owned-node-buffer' && args.path === BUFFER_IMPLEMENTATION)
        return {contents: source, loader: 'js'};
      if (args.path !== BUFFER_MODULE || args.namespace !== 'lsf-owned-node-buffer')
        throw new Error('compiler-owned-buffer-module-identity');
      return {contents: publicModule, loader: 'js'};
    },
    selection() { return selected ? [BUFFER_MODULE] : []; },
  };
}
