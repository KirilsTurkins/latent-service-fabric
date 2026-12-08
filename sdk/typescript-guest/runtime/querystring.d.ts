import {Buffer} from 'node:buffer';

export type ParsedQuery = Record<string, string | string[]>;
type Primitive = string | number | boolean | bigint;
export function parse(query: string, separator?: string, equals?: string, options?: {maxKeys?: number; decodeURIComponent?: (value: string) => string}): ParsedQuery;
export function stringify(query: Record<string, Primitive | readonly Primitive[]>, separator?: string, equals?: string, options?: {encodeURIComponent?: (value: string) => string}): string;
export function escape(input: string): string;
export function unescape(input: string): string;
export function unescapeBuffer(input: string, decodeSpaces: boolean): Buffer;
export {parse as decode, stringify as encode};
declare const querystring: {parse: typeof parse; decode: typeof parse; stringify: typeof stringify; encode: typeof stringify;
    escape: typeof escape; unescape: typeof unescape; unescapeBuffer: typeof unescapeBuffer};
export default querystring;
