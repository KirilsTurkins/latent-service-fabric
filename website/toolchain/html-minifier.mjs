// Both Docusaurus and html-webpack-plugin require the legacy package name.
// The pinned html-minifier replacement exports its entry only for ESM.
// Node 24 can synchronously require that entry. Leave all other imports alone.
import {registerHooks} from 'node:module';

registerHooks({
  resolve(specifier, context, nextResolve) {
    if (specifier === 'html-minifier-terser' && context.conditions.includes('require')) {
      return nextResolve(specifier, {...context, conditions: [...context.conditions, 'import']});
    }
    return nextResolve(specifier, context);
  },
});
