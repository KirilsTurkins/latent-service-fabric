import isPortReachable from 'is-port-reachable';

export const api = {
  async reachable(port: number): Promise<boolean> {
    return isPortReachable(port, {host: '127.0.0.1', timeout: 5000});
  },
};
