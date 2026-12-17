import type { Transform } from 'node:stream';

interface FinishedOptions {
  readable?: boolean;
  writable?: boolean;
  error?: boolean;
  cleanup?: boolean;
  signal?: AbortSignal;
}

interface PipelineOptions {
  signal?: AbortSignal;
  end?: boolean;
}

export function finished(stream: Transform, options?: FinishedOptions): Promise<void>;
export function pipeline(streams: readonly Transform[], options?: PipelineOptions): Promise<void>;
export function pipeline(first: Transform, second: Transform, ...rest: [...Transform[], PipelineOptions] | Transform[]): Promise<void>;

declare const promises: {finished: typeof finished; pipeline: typeof pipeline};
export default promises;
