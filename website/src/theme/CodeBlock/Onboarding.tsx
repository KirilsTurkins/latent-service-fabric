import React from 'react';
import Tabs from '@theme/Tabs';
import TabItem from '@theme/TabItem';
import CodeBlock from '@theme-original/CodeBlock';
import {installerCommand, languageCommand, languageLabels} from '../../../plugins/examples/commands.mjs';

const handlers = {
  rust: 'src/lib.rs',
  c: 'src/main.c',
  typescript: 'src/main.ts',
  go: 'src/greeting/greeting.go',
  java: 'src/app/Handler.java',
  csharp: 'src/Main.cs',
} satisfies Record<keyof typeof languageLabels, string>;

export function QuickStart({source}: {source: string}) {
  return <Tabs groupId="lsf-example-guest" queryString="lsf-guest-language" defaultValue="rust" lazy>
    {Object.entries(handlers).map(([id, path]) =>
      <TabItem key={id} value={id} label={languageLabels[id as keyof typeof handlers]}>
        <CodeBlock language="bash">{languageCommand('guest', source, id)}</CodeBlock>
        <p>Open <code>{path}</code> to edit the greeting.</p>
      </TabItem>,
    )}
  </Tabs>;
}

export function Install({source}: {source: string}) {
  const command = installerCommand(source);
  return <Tabs groupId="lsf-application-os" defaultValue="linux" lazy>
    <TabItem value="linux" label="Ubuntu">
      <p>Use an ordinary account. Confirm that <code>/usr/local/bin/python3.13 --version</code> reports
        Python 3.13.17. Install into your own Python environment.</p>
      <CodeBlock language="bash">{command}</CodeBlock>
      <p>In a fresh shell with that environment on PATH, <code>type -a lsf</code> should list your launcher first.</p>
    </TabItem>
    <TabItem value="windows" label="Windows">
      <p>Use PowerShell on Windows. Check <code>wsl --status</code> first. LSF can create its own Linux
        distribution when you start a project.</p>
      <CodeBlock language="powershell">{command}</CodeBlock>
      <p>In a fresh PowerShell with that environment on PATH, <code>Get-Command lsf</code> should find your launcher.</p>
    </TabItem>
  </Tabs>;
}
