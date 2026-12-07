import type * as Contract from '../generated/interfaces/examples-tcp-client-api.js';
import { exchange } from './exchange';
export const api: typeof Contract = {
  async exchange(mode, host, peer, port) {
    try { return await exchange(mode, host, peer, port); }
    catch (error) {
      return 'TLS exchange failed: ' + (error instanceof Error ? error.message : String(error));
    }
  },
};
