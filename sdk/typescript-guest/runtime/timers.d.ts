import promises from './timer-promises';
export interface Timeout {
    ref(): this;
    hasRef(): boolean;
    refresh(): this;
    close(): this;
}
export function setTimeout<T extends any[]>(callback: (this: Timeout, ...args: T) => void,
    ms?: number, ...args: T): Timeout;
export function setInterval<T extends any[]>(callback: (this: Timeout, ...args: T) => void,
    ms?: number, ...args: T): Timeout;
export function clearTimeout(handle?: Timeout): void;
export function clearInterval(handle?: Timeout): void;
export const setImmediate: typeof globalThis.setImmediate;
export const clearImmediate: typeof globalThis.clearImmediate;
export {promises};
declare const timers: {
    setTimeout: typeof setTimeout;
    setInterval: typeof setInterval;
    setImmediate: typeof setImmediate;
    clearTimeout: typeof clearTimeout;
    clearInterval: typeof clearInterval;
    clearImmediate: typeof clearImmediate;
    promises: typeof promises;
};
export default timers;
