import type {Buffer, BufferEncoding} from 'node:buffer';
import {Readable} from 'node:stream';

type Path = string | Buffer;
type Mode = string | number;
type Callback<T> = (error: Error | null, result: T) => void;
export function openSync(path: Path, flags?: Mode, mode?: number): number;
export function open(path: Path, flags: Mode, callback: Callback<number>): void;
export function open(path: Path, flags: Mode, mode: number, callback: Callback<number>): void;
export function closeSync(fd: number): void;
export function close(fd: number, callback: (error?: Error | null) => void): void;
export function readSync(fd: number, buffer: ArrayBufferView, offset?: number, length?: number, position?: number | null): number;
export function readSync(fd: number, buffer: ArrayBufferView, options?: {offset?: number; length?: number; position?: number | null}): number;
export function read<T extends ArrayBufferView>(fd: number, buffer: T, offset: number, length: number, position: number | null,
  callback: (error: Error | null, bytesRead: number, buffer: T) => void): void;
interface Options {flag?: Mode; signal?: AbortSignal}
export function readFileSync(path: Path | number, options?: (Options & {encoding?: null}) | null): Buffer;
export function readFileSync(path: Path | number, options: BufferEncoding | (Options & {encoding: BufferEncoding})): string;
export function readFile(path: Path | number, callback: Callback<Buffer>): void;
export function readFile(path: Path | number, options: BufferEncoding | (Options & {encoding: BufferEncoding}), callback: Callback<string>): void;
export function existsSync(path: Path): boolean;
export function unlink(path: Path, callback: (error: Error | null) => void): void;
interface StreamOptions {
  encoding?: BufferEncoding; flags?: Mode; fd?: number; start?: number; end?: number;
  highWaterMark?: number; emitClose?: boolean; autoClose?: boolean; signal?: AbortSignal;
}
export class ReadStream extends Readable {
  constructor(path: Path, options?: StreamOptions | BufferEncoding);
  readonly path: Path | undefined;
  readonly fd: number | null;
  readonly pending: boolean;
  readonly bytesRead: number;
  close(callback?: () => void): void;
}
export function createReadStream(path: Path, options?: StreamOptions | BufferEncoding): ReadStream;
export const promises: {
  readFile(path: Path | number, options?: Options & {encoding?: null}): Promise<Buffer>;
  readFile(path: Path | number, options: BufferEncoding | (Options & {encoding: BufferEncoding})): Promise<string>;
};
declare const fs: {open: typeof open; openSync: typeof openSync; close: typeof close; closeSync: typeof closeSync;
  read: typeof read; readSync: typeof readSync; readFile: typeof readFile; readFileSync: typeof readFileSync;
  ReadStream: typeof ReadStream; createReadStream: typeof createReadStream; existsSync: typeof existsSync;
  unlink: typeof unlink; promises: typeof promises};
export default fs;
