// Type-only shapes used in published declarations when the application has no @types/node package.
declare namespace NodeJS {
  interface Timeout {
    ref(): this;
    hasRef(): boolean;
    refresh(): this;
  }
  interface Dict<T> { [key: string]: T | undefined }
  interface ErrnoException extends Error {
    errno?: number;
    code?: string;
    path?: string;
    syscall?: string;
  }
}
declare module 'node:http' {
  export type OutgoingHttpHeader = number | string | string[];
  export interface OutgoingHttpHeaders extends NodeJS.Dict<OutgoingHttpHeader> {}
}
declare module 'node:os' {
  namespace os {
    interface NetworkInterfaceBase {
      address: string;
      netmask: string;
      mac: string;
      internal: boolean;
      cidr: string | null;
    }
    interface NetworkInterfaceInfoIPv4 extends NetworkInterfaceBase { family: 'IPv4' }
    interface NetworkInterfaceInfoIPv6 extends NetworkInterfaceBase { family: 'IPv6'; scopeid: number }
    type NetworkInterfaceInfo = NetworkInterfaceInfoIPv4 | NetworkInterfaceInfoIPv6;
  }
  export = os;
}
