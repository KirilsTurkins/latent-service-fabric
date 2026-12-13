import { Duplex } from 'node:stream';
import type { Socket } from 'node:net';

export type SecureVersion = 'TLSv1.2' | 'TLSv1.3';
export interface ConnectionOptions {
  host?: string;
  port?: number | string;
  socket?: Socket;
  servername?: string;
  minVersion?: SecureVersion;
  maxVersion?: SecureVersion;
  rejectUnauthorized?: true;
  allowHalfOpen?: boolean;
}
export class TLSSocket extends Duplex {
  constructor(socket: Socket, options?: ConnectionOptions);
  readonly encrypted: true;
  readonly authorized: boolean;
  readonly authorizationError: string | null;
  readonly servername: string;
  getProtocol(): SecureVersion | null;
  getCipher(): {name: string; standardName: string; version: SecureVersion} | null;
  setTimeout(milliseconds: number, listener?: () => void): this;
}
export function connect(options: ConnectionOptions, listener?: () => void): TLSSocket;
export function connect(port: number | string, host?: string, options?: ConnectionOptions, listener?: () => void): TLSSocket;
export function connect(port: number | string, host: string, listener: () => void): TLSSocket;
export function connect(port: number | string, options?: ConnectionOptions, listener?: () => void): TLSSocket;
declare const tls: {connect: typeof connect; TLSSocket: typeof TLSSocket};
declare namespace tls {
  type ConnectionOptions = import('node:tls').ConnectionOptions;
  type TLSSocket = import('node:tls').TLSSocket;
}
export default tls;
