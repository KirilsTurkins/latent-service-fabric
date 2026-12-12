/** lsf-node-net-tcp-v1: finite activation-local TCP API, not a full Node host.
 * Requires the exact stream interface/runtime and independently granted TCP
 * endpoint. Root completion requires acknowledged close, not end/destroy initiation.
 * No TLS/DNS API, listeners, descriptors, address export, persistent idle pools,
 * custom lookup, family fallback, proxy or arbitrary socket options.
 */
import type {Buffer} from 'node:buffer';
declare global {
  interface SymbolConstructor { readonly asyncDispose: unique symbol; }
}
type BufferEncoding = NonNullable<Parameters<Buffer['toString']>[0]>;
export interface SocketOptions {allowHalfOpen?: boolean; highWaterMark?: number;}
export interface TcpConnectOptions {host?: string; port: number | string;}
export interface TcpConnectionOptions extends TcpConnectOptions, SocketOptions {
  timeout?: number;
  allowInternalNetworkInterfaces?: false;
}
export interface SocketError extends Error {
  code: string; syscall: string; streamCode?: string;
  acceptedPrefixBytes: number; mayHaveApplied: boolean;
  nativeAcceptedPrefixBytes?: number; nativeMayHaveApplied?: boolean;
  cause?: unknown;
}
export interface SocketPipeDestination {
  write(chunk: Uint8Array | string): boolean;
  end(): unknown;
  on(event: 'drain' | 'finish' | 'close', listener: () => void): unknown;
  prependListener(event: 'error', listener: (error: Error) => void): unknown;
  removeListener(event: 'drain' | 'finish' | 'close' | 'error', listener: (...args: any[]) => void): unknown;
  emit(event: 'pipe' | 'unpipe', source: Socket<Buffer | string>, info?: {hasUnpiped: boolean}): boolean;
  listenerCount(event: 'error'): number;
}
export interface SocketEvents<Chunk extends Buffer | string = Buffer> {
  connect: []; ready: []; data: [Chunk]; drain: []; end: []; finish: [];
  error: [Error]; close: [boolean]; timeout: [];
  pipe: [Socket<Buffer | string>]; unpipe: [Socket<Buffer | string>, {hasUnpiped: boolean}?];
}
export class Socket<Chunk extends Buffer | string = Buffer> implements AsyncIterable<Chunk> {
  [Symbol.asyncIterator](): AsyncIterableIterator<Chunk>;
  iterator(options?: {destroyOnReturn?: boolean}): AsyncIterableIterator<Chunk>;
  [Symbol.asyncDispose](): Promise<void>;
  constructor(options?: SocketOptions);
  connect(options: TcpConnectOptions, listener?: () => void): this;
  connect(port: number | string, host?: string, listener?: () => void): this;
  connect(port: number | string, listener?: () => void): this;
  on<K extends keyof SocketEvents<Chunk>>(event: K, listener: (...args: SocketEvents<Chunk>[K]) => void): this;
  prependListener<K extends keyof SocketEvents<Chunk>>(event: K, listener: (...args: SocketEvents<Chunk>[K]) => void): this;
  addListener<K extends keyof SocketEvents<Chunk>>(event: K, listener: (...args: SocketEvents<Chunk>[K]) => void): this;
  once<K extends keyof SocketEvents<Chunk>>(event: K, listener: (...args: SocketEvents<Chunk>[K]) => void): this;
  off<K extends keyof SocketEvents<Chunk>>(event: K, listener: (...args: SocketEvents<Chunk>[K]) => void): this;
  removeListener<K extends keyof SocketEvents<Chunk>>(event: K, listener: (...args: SocketEvents<Chunk>[K]) => void): this;
  removeAllListeners(event?: keyof SocketEvents): this;
  listenerCount(event: keyof SocketEvents): number;
  emit<K extends keyof SocketEvents<Chunk>>(event: K, ...args: SocketEvents<Chunk>[K]): boolean;
  write(data: string | Uint8Array, callback?: (error?: Error) => void): boolean;
  write(data: string, encoding: BufferEncoding, callback?: (error?: Error) => void): boolean;
  end(callback?: () => void): this;
  end(data: string | Uint8Array, callback?: () => void): this;
  end(data: string, encoding: BufferEncoding, callback?: () => void): this;
  destroySoon(): void;
  destroy(error?: Error): this;
  cork(): void; uncork(): void;
  pipe<T extends SocketPipeDestination>(destination: T, options?: {end?: boolean}): T;
  unpipe(destination?: SocketPipeDestination): this;
  pause(): this; resume(): this; isPaused(): boolean;
  setEncoding(encoding?: BufferEncoding | null): Socket<string>;
  readonly readableEncoding: BufferEncoding | null;
  setTimeout(milliseconds: number, callback?: () => void): this;
  readonly connecting: boolean; readonly pending: boolean; readonly destroyed: boolean;
  readonly closed: boolean; readonly readable: boolean; readonly writable: boolean;
  readonly readableEnded: boolean; readonly writableEnded: boolean; readonly writableFinished: boolean;
  readonly readableFlowing: boolean | null; readonly readableLength: number;
  readonly writableCorked: number; readonly writableLength: number; readonly writableHighWaterMark: number; readonly writableNeedDrain: boolean;
  readonly bytesRead: number; readonly bytesWritten: number;
  readonly timeout: number | undefined; readonly remotePort: number | undefined;
  readonly readyState: 'opening' | 'open' | 'readOnly' | 'writeOnly' | 'closed';
}
export function createConnection(options: TcpConnectionOptions, listener?: () => void): Socket;
export function createConnection(port: number | string, host?: string, listener?: () => void): Socket;
export function createConnection(port: number | string, listener?: () => void): Socket;
export const connect: typeof createConnection;
export function isIP(input: string): 0 | 4 | 6;
export function isIPv4(input: string): boolean;
export function isIPv6(input: string): boolean;
declare const net: {
  Socket: typeof Socket; createConnection: typeof createConnection; connect: typeof connect;
  isIP: typeof isIP; isIPv4: typeof isIPv4; isIPv6: typeof isIPv6;
};
declare namespace net {
  type Socket = import('node:net').Socket;
  type LookupFunction = never;
}
export default net;
