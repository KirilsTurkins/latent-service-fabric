import type {ExampleLanguage} from './resolve.mjs';

export type CommandTarget = 'guest' | 'client';
export const languageLabels: Readonly<Record<ExampleLanguage, string>>;
export function installerCommand(source: string): string;
export function commandTarget(metadata?: string): CommandTarget | undefined;
export function languageCommand(target: CommandTarget, source: string, language: string): string;
type SetupHost = {value: string; label: string; backend: string};
export const setupHosts: SetupHost[];
export function downloadCommand(source: string, host: string): {
  frontend: 'linux' | 'windows'; options: SetupHost[]; selected: string; command: string;
} | undefined;
export function guideLink(href: string | undefined, pathname: string, search: string, docsBase: string): string | undefined;
