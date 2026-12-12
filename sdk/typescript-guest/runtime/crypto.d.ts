import type {Buffer, BufferEncoding} from 'node:buffer';
import {Transform} from 'node:stream';

type Data = string | ArrayBufferView;
type Material = Data | ArrayBuffer;
type Encoding = 'hex' | 'base64' | 'base64url' | 'latin1';
type Options = {outputLength?: number; encoding?: BufferEncoding; highWaterMark?: number};
export class Hash extends Transform {
    constructor(name: string, options?: Options);
    update(data: Data, inputEncoding?: BufferEncoding): this;
    digest(encoding?: 'buffer'): Buffer;
    digest(encoding: Encoding): string;
    copy(options?: Options): Hash;
}
export class Hmac extends Transform {
    constructor(name: string, key: Material, options?: Options);
    update(data: Data, inputEncoding?: BufferEncoding): this;
    digest(encoding?: 'buffer'): Buffer;
    digest(encoding: Encoding): string;
}
export function createHash(name: string, options?: Options): Hash;
export function createHmac(name: string, key: Material, options?: Options): Hmac;
export function getHashes(): string[];
export function hash(name: string, data: Data, encoding?: Encoding): string;
export function hash(name: string, data: Data, encoding: 'buffer'): Buffer;
export function hkdfSync(name: string, ikm: Material, salt: Material, info: Material, keyLength: number): ArrayBuffer;
export function pbkdf2Sync(password: Material, salt: Material, iterations: number, keyLength: number, digest: string): Buffer;
export function randomBytes(size: number): Buffer;
export function randomBytes(size: number, callback: (error: Error | null, bytes: Buffer) => void): void;
export function randomUUID(): string;
declare const crypto: {Hash: typeof Hash; Hmac: typeof Hmac; createHash: typeof createHash; createHmac: typeof createHmac;
    getHashes: typeof getHashes; hash: typeof hash; hkdfSync: typeof hkdfSync; pbkdf2Sync: typeof pbkdf2Sync;
    randomBytes: typeof randomBytes; randomUUID: typeof randomUUID};
declare namespace crypto {
    // Published types can describe optional signing transports. No signing
    // key is constructible through this profile.
    type KeyLike = never;
    type SignKeyObjectInput = never;
    type SignPrivateKeyInput = never;
    type Hash = import('node:crypto').Hash;
    type Hmac = import('node:crypto').Hmac;
}
export default crypto;
