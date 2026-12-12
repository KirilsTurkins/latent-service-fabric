export interface TimerOptions {
  signal?: AbortSignal;
  ref?: true;
}
export function setTimeout<T = void>(delay?: number, value?: T, options?: TimerOptions): Promise<T>;
export function setImmediate<T = void>(value?: T, options?: TimerOptions): Promise<T>;
export function setInterval<T = void>(delay?: number, value?: T, options?: TimerOptions): AsyncIterableIterator<T>;
export const scheduler: {
  wait(delay: number, options?: TimerOptions): Promise<void>;
  yield(): Promise<void>;
};
declare const timers: {
  setTimeout: typeof setTimeout;
  setImmediate: typeof setImmediate;
  setInterval: typeof setInterval;
  scheduler: typeof scheduler;
};
export default timers;
