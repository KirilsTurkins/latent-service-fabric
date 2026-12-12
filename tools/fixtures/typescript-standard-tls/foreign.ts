import type * as Contract from '../generated/interfaces/examples-greeting-api.js';

let calls = 0;
export const api: typeof Contract = {
  async greet(name) {
    if (++calls !== 1) throw 'previous invocation retained';
    const local = new Uint8Array([0x4c, 0x53, 0x46]);
    return await new Promise<string>((resolve) => {
      setTimeout(() => {
        if (name === 'trap') {
          local[0] = 0;
          throw new Error('foreign timer failure');
        }
        resolve(name + ':' + local.join('-'));
      }, 5);
    });
  },
};
