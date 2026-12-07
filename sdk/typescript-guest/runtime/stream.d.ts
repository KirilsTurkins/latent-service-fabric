import { EventEmitter } from 'node:events';
import type { Buffer, BufferEncoding } from 'node:buffer';

type Done = (error?: Error | null, data?: Uint8Array | string) => void;
type WriteCallback = (error?: Error | null) => void;
interface TransformOptions {
  highWaterMark?: number;
  readableHighWaterMark?: number;
  writableHighWaterMark?: number;
  transform?(chunk: Buffer, encoding: string, callback: Done): void;
  flush?(callback: Done): void;
}
export class Duplex extends EventEmitter {
  constructor(options?: {allowHalfOpen?: boolean; readableHighWaterMark?: number; writableHighWaterMark?: number});
  _read(size: number): void;
  _write(chunk: Buffer, encoding: string, callback: WriteCallback): void;
  push(chunk: Uint8Array | string | null, encoding?: BufferEncoding): boolean;
  write(chunk: Uint8Array | string, callback?: WriteCallback): boolean;
  write(chunk: Uint8Array | string, encoding: BufferEncoding, callback?: WriteCallback): boolean;
  end(callback?: WriteCallback): this;
  end(chunk: Uint8Array | string, callback?: WriteCallback): this;
  end(chunk: Uint8Array | string, encoding: BufferEncoding, callback?: WriteCallback): this;
  destroy(error?: Error): this;
  pause(): this;
  resume(): this;
  read(size?: number): Buffer | null;
  readonly destroyed: boolean;
  readonly readableEnded: boolean;
  readonly writableEnded: boolean;
}
export class Transform extends Duplex {
  constructor(options?: TransformOptions);
  _transform(chunk: Buffer, encoding: string, callback: Done): void;
  _flush?(callback: Done): void;
}
export class PassThrough extends Transform {}


type CompletionCallback = (error?: Error | null) => void;
interface FinishedOptions { readable?: boolean; writable?: boolean; error?: boolean; signal?: AbortSignal }
export function finished(stream: Transform, callback: CompletionCallback): () => void;
export function finished(stream: Transform, options: FinishedOptions, callback: CompletionCallback): () => void;
export function pipeline(streams: readonly Transform[], callback: CompletionCallback): Transform;
export function pipeline<T extends Transform>(first: Transform, ...rest: [...Transform[], T, CompletionCallback]): T;
export const promises: Pick<typeof import('node:stream/promises'), 'finished' | 'pipeline'>;
