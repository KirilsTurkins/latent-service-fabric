export interface InspectOptions {
  showHidden?: boolean;
  depth?: number | null;
  colors?: boolean;
  compact?: boolean | number;
  breakLength?: number;
  maxArrayLength?: number | null;
  maxStringLength?: number | null;
  sorted?: boolean | ((a: string, b: string) => number);
  numericSeparator?: boolean;
  customInspect?: boolean;
  getters?: boolean | 'get' | 'set';
}
export function format(format?: unknown, ...args: unknown[]): string;
export function formatWithOptions(options: InspectOptions, format?: unknown, ...args: unknown[]): string;
export function inspect(value: unknown, options?: InspectOptions): string;
export function inspect(value: unknown, showHidden: boolean, depth?: number | null, colors?: boolean): string;
export namespace inspect { const custom: unique symbol; }
declare const util: {format: typeof format; formatWithOptions: typeof formatWithOptions; inspect: typeof inspect};
export default util;
