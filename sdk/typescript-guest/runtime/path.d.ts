export interface ParsedPath {
  root: string;
  dir: string;
  base: string;
  ext: string;
  name: string;
}
export function basename(path: string, suffix?: string): string;
export function dirname(path: string): string;
export function extname(path: string): string;
export function isAbsolute(path: string): boolean;
export function normalize(path: string): string;
export function parse(path: string): ParsedPath;
export function join(...parts: string[]): string;
export const sep: '/';
export const delimiter: ':';
interface PosixPath {
  basename: typeof basename;
  dirname: typeof dirname;
  extname: typeof extname;
  isAbsolute: typeof isAbsolute;
  normalize: typeof normalize;
  parse: typeof parse;
  join: typeof join;
  sep: typeof sep;
  delimiter: typeof delimiter;
  posix: PosixPath;
}
export const posix: PosixPath;
export default posix;
