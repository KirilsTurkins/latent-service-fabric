/** Synchronous guest-local events from the reviewed events implementation. */
type Name = string | symbol;
type Listener = (...args: any[]) => void;
export class EventEmitter {
  constructor();
  on(event: Name, listener: Listener): this;
  addListener(event: Name, listener: Listener): this;
  once(event: Name, listener: Listener): this;
  prependListener(event: Name, listener: Listener): this;
  prependOnceListener(event: Name, listener: Listener): this;
  off(event: Name, listener: Listener): this;
  removeListener(event: Name, listener: Listener): this;
  removeAllListeners(event?: Name): this;
  emit(event: Name, ...args: any[]): boolean;
  eventNames(): Name[];
  listeners(event: Name): Listener[];
  rawListeners(event: Name): Listener[];
  listenerCount(event: Name): number;
  getMaxListeners(): number;
  setMaxListeners(value: number): this;
}
export function once(emitter: EventEmitter, event: Name): Promise<any[]>;
export default EventEmitter;
