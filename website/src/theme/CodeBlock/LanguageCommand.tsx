import React from 'react';
import {useTabsContextValue} from '@docusaurus/theme-common/internal';
import CodeBlock from '@theme-original/CodeBlock';
import type {Props} from '@theme/CodeBlock';
import {downloadCommand, languageCommand, languageLabels, setupHosts, type CommandTarget} from '../../../plugins/examples/commands.mjs';

const choices = Object.entries(languageLabels).map(([value, label]) => ({value, label}));

export default function LanguageCommand({target, source, ...props}: Omit<Props, 'children'> & {
  target: CommandTarget; source: string;
}) {
  // Join the matching CodeExample tabs so keyboard changes, direct links and
  // reloads agree, including pages that have both a client and a guest.
  const {selectedValue, selectValue} = useTabsContextValue({
    children: null, values: choices, defaultValue: 'rust',
    groupId: `lsf-example-${target}`, queryString: `lsf-${target}-language`,
  });
  const host = useTabsContextValue({
    children: null, values: setupHosts, defaultValue: 'linux', groupId: 'transaction-setup-host',
  });
  const command = languageCommand(target, source, selectedValue);
  const download = target === 'guest' ? downloadCommand(command, host.selectedValue) : undefined;
  return <div data-command-target={target} data-command-language={selectedValue}>
    <div className="lsf-command-choices">
      <label className="lsf-command-language">
        {target === 'guest' ? 'Guest language' : 'Client language'}
        <select value={selectedValue} onChange={event => selectValue(event.currentTarget.value)}>
          {choices.map(({value, label}) => <option key={value} value={value}>{label}</option>)}
        </select>
      </label>
      {download && <label className="lsf-command-language">
        {download.frontend === 'linux' ? 'Linux backend' : 'Windows backend'}
        <select value={download.selected} onChange={event => host.selectValue(event.currentTarget.value)}>
          {download.options.map(({value, label}) => <option key={value} value={value}>{label}</option>)}
        </select>
      </label>}
    </div>
    <CodeBlock {...props} key={selectedValue + (download?.selected ?? '')} metastring={undefined}>
      {download?.command ?? command}
    </CodeBlock>
  </div>;
}
