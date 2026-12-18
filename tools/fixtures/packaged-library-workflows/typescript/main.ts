import type * as Contract from '../generated/interfaces/examples-greeting-api.js';
import parse from './third_party/uuid/parse.js';
import stringify from './third_party/uuid/stringify.js';
export const api: typeof Contract = {
    greet(name) {
        try { return stringify(parse(name)); }
        catch { throw 'Invalid UUID.'; }
    }
};
