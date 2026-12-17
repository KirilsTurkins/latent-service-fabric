export class URL {
    constructor(url: string | URL, base?: string | URL);
    href: string;
    protocol: string;
    username: string;
    password: string;
    host: string;
    hostname: string;
    port: string;
    pathname: string;
    search: string;
    hash: string;
    readonly origin: string;
    readonly searchParams: URLSearchParams;
    toString(): string;
    toJSON(): string;
}
export class URLSearchParams implements Iterable<[string, string]> {
    constructor(init?: string | Iterable<readonly [string, string]> | Record<string, string>);
    readonly size: number;
    append(name: string, value: string): void;
    delete(name: string, value?: string): void;
    get(name: string): string | null;
    getAll(name: string): string[];
    has(name: string, value?: string): boolean;
    set(name: string, value: string): void;
    sort(): void;
    toString(): string;
    entries(): IterableIterator<[string, string]>;
    keys(): IterableIterator<string>;
    values(): IterableIterator<string>;
    [Symbol.iterator](): IterableIterator<[string, string]>;
    forEach(callback: (value: string, name: string, parent: URLSearchParams) => void, thisArg?: unknown): void;
}

export type ParsedQuery = Record<string, string | string[]>;
export interface UrlObject {
    protocol?: string | null; slashes?: boolean | null; auth?: string | null;
    host?: string | null; port?: string | number | null; hostname?: string | null;
    hash?: string | null; search?: string | null; query?: string | ParsedQuery | null;
    pathname?: string | null; path?: string | null; href?: string;
}
export class Url {
    protocol: string | null; slashes: boolean | null; auth: string | null; host: string | null;
    port: string | null; hostname: string | null; hash: string | null; search: string | null;
    query: string | ParsedQuery | null; pathname: string | null; path: string | null; href: string;
    parse(input: string, parseQueryString?: boolean, slashesDenoteHost?: boolean): this;
    format(): string; resolve(to: string): string; resolveObject(to: string | Url): Url;
}
export function parse(input: string, parseQueryString?: boolean, slashesDenoteHost?: boolean): Url;
export function resolve(from: string, to: string): string;
export function resolveObject(from: string, to: string): Url | string;
export function format(input: string | UrlObject | URL, options?: {auth?: boolean; fragment?: boolean; search?: boolean; unicode?: boolean}): string;
export function domainToASCII(domain: string): string;
export function domainToUnicode(domain: string): string;
export function urlToHttpOptions(url: URL): {protocol: string; hostname: string; path: string; pathname: string; search: string; hash: string; href: string; port?: number; auth?: string};
declare const url: {Url: typeof Url; URL: typeof URL; URLSearchParams: typeof URLSearchParams; parse: typeof parse;
    resolve: typeof resolve; resolveObject: typeof resolveObject; format: typeof format;
    domainToASCII: typeof domainToASCII; domainToUnicode: typeof domainToUnicode; urlToHttpOptions: typeof urlToHttpOptions};
export default url;
