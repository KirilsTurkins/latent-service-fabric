import type * as Contract from '../generated/interfaces/examples-tcp-client-api.js';
import { exchange } from './exchange';
export const api: typeof Contract = {
  async exchange(mode, host, peer, port) {
    try { return await exchange(mode, host, peer, port); }
    catch (error) {
      const code = error instanceof Error && 'code' in error ? String(error.code) : '';
      const message = error instanceof Error ? error.message : String(error);
      return 'TLS exchange failed: ' + (code ? code + ' ' : '') + message;
    }
  },
};
