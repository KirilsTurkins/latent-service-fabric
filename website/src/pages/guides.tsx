import React from 'react';
import Layout from '@theme/Layout';
import Link from '@docusaurus/Link';
import {usePluginData} from '@docusaurus/useGlobalData';
import {useHistory, useLocation} from '@docusaurus/router';
import useIsBrowser from '@docusaurus/useIsBrowser';
import '../css/discovery.css';

type Guide = {id: string; title: string; topic: string; audience: string[]; languages: string[]; pages: {title: string; route: string; role: string; languageQuery?: string}[]};
const topics: Record<string, string> = {'evaluate-install-contribute': 'Evaluation and setup', 'capsule-delivery-recovery': 'Capsules and delivery',
  'executable-clients': 'Client SDKs', 'capabilities-operators': 'Capabilities and operations', 'angular-browser': 'Angular and browsers',
  'static-web-delivery': 'Static website delivery', 'container-operations': 'Container operations',
  'application-inputs': 'Application libraries and composition', 'transactions-effects': 'Transactions and effects',
  'reference-evidence': 'Architecture and reference'};
const audiences: Record<string, string> = {'capsule-author': 'Capsule authors', 'client-developer': 'Client developers', contributor: 'Contributors',
  evaluator: 'Evaluators', operator: 'Operators', 'web-developer': 'Web developers'};

export default function Guides(): React.ReactNode {
  const {guides, languageValues} = usePluginData('lsf-discovery') as {guides: Guide[]; languageValues: Record<string, string>};
  const location = useLocation();
  const history = useHistory();
  const browser = useIsBrowser();
  const params = new URLSearchParams(browser ? location.search : '');
  const selected = {audience: params.get('audience') ?? '', language: params.get('language') ?? '', topic: params.get('topic') ?? ''};
  const options = {audience: Array.from(new Set(guides.flatMap(guide => guide.audience))).sort(), language: Array.from(new Set(guides.flatMap(guide => guide.languages))).sort(),
    topic: Array.from(new Set(guides.map(guide => guide.topic))).sort()};
  const invalid = Object.entries(selected).some(([key, value]) => value && !options[key as keyof typeof options].includes(value));
  const matches = guides.filter(guide => (!selected.audience || guide.audience.includes(selected.audience))
    && (!selected.language || guide.languages.includes(selected.language)) && (!selected.topic || guide.topic === selected.topic));
  function pageLink(guide: Guide, page: Guide['pages'][number]) {
    const language = selected.language || (guide.languages.length === 1 ? guide.languages[0] : '');
    const value = languageValues[language];
    return page.languageQuery && value ? `${page.route}?${page.languageQuery}=${value}` : page.route;
  }
  function update(key: string, value: string) {
    const next = new URLSearchParams(selected);
    if (value) next.set(key, value); else next.delete(key);
    history.replace({pathname: location.pathname, search: `?${next}`});
  }
  return <Layout title="Guide catalogue" description="Find existing LSF documentation by task, audience, SDK language and topic.">
    <main className="container lsf-discovery">
      <h1>Guide catalogue</h1>
      <p>Choose a task in the development guides. For an installed release, select its version on the guide page. Clear the language filter to include tools and operations shared by all SDKs.</p>
      <div className="lsf-discovery-filters">{(['audience', 'language', 'topic'] as const).map(key => <div key={key}>
        <label htmlFor={`guide-${key}`}>{key === 'audience' ? 'Audience' : key === 'language' ? 'SDK language' : 'Topic'}</label>
        <select id={`guide-${key}`} value={selected[key]} onChange={event => update(key, event.target.value)}>
          <option value="">All {key === 'language' ? 'languages' : key === 'audience' ? 'audiences' : 'topics'}</option>
          {selected[key] && !options[key].includes(selected[key]) && <option value={selected[key]}>Unavailable filter</option>}
          {options[key].map(value => <option key={value} value={value}>{key === 'audience' ? audiences[value] : key === 'topic' ? topics[value] : value}</option>)}
        </select>
      </div>)}</div>
      <p role="status">{invalid ? 'That filter is unavailable. Choose one of the listed options.' : matches.length ? `${matches.length} ${matches.length === 1 ? 'task' : 'tasks'}.` : 'No tasks match these filters. Clear a filter to broaden the catalogue.'}</p>
      <p><Link to="/guides/">Clear filters</Link> · <Link to="/search/?version=development">Search development documentation</Link></p>
      <div className="foundation-grid">{!invalid && matches.map(guide => <section key={guide.id} data-guide={guide.id}>
        <h2>{guide.title}</h2><p>{topics[guide.topic]}{guide.languages.length ? ` · ${guide.languages.join(', ')}` : ''}</p>
        <ul>{guide.pages.map(page => <li key={page.route}><Link to={pageLink(guide, page)}>{page.title}</Link> <small>({page.role === 'guide' ? 'walkthrough' : 'reference'})</small></li>)}</ul>
      </section>)}</div>
    </main>
  </Layout>;
}
