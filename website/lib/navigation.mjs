function sections(items, groups, remainder) {
  const used = new Set();
  const result = [];
  for (const {label, ids = [], match = () => false, collapsed = true} of groups) {
    const selected = [...ids.flatMap(id => items.filter(item => item.id === id)),
      ...items.filter(item => !ids.includes(item.id) && match(item.id))]
      .filter(item => !used.has(item.id));
    for (const item of selected) used.add(item.id);
    if (selected.length) result.push({type: 'category', label, collapsed, items: selected});
  }
  const remaining = items.filter(item => !used.has(item.id));
  if (remaining.length) result.push({type: 'category', label: remainder, collapsed: true, items: remaining});
  return result;
}

export function buildSidebars(pages) {
  const sidebars = {start: [], learn: [], howTo: [], reference: [], understand: [], contribute: [], records: []};
  const start = new Set(['reference/standalone-node', 'installation']);
  const libraryGuides = ['rust-library-authoring', 'c-dependencies', 'typescript-library-authoring',
    'go-library-authoring', 'java-dependencies', 'dotnet-dependencies']
    .map(name => `component-development/${name}`);
  const generatorGuides = ['rust-dependencies', 'c-generators', 'typescript-generators', 'go-generators', 'java-generators']
    .map(name => `component-development/${name}`);
  const howTo = new Set(['package-delivery', 'component-development/portable-tests',
    'component-development/devcontainer', ...libraryGuides, ...generatorGuides]);
  const references = new Set(['package-operations', 'deployment-rollouts', 'deployment-rollback',
    'canary-promotion', 'canary-observation', 'deployment-audit',
    'component-development/guest-sdk',
    'component-development/packaging', 'component-development/sbom', 'component-development/static-sites',
    'component-development/application-dependencies', 'component-development/packaged-resources',
    'component-development/library-compatibility', 'component-development/go-dependencies', 'component-development/typescript-dependencies',
    'component-development/server-source', 'component-development/java-httpserver', 'component-development/java-http-context',
    'component-development/java-http-composition', 'component-development/java-httpurlconnection',
    ...['rust', 'c', 'typescript', 'go', 'java', 'dotnet'].map(language => `component-development/${language}-authoring`)]);
  const maintenance = new Set(['operations/maintained-security-monitoring', 'operations/native-release-promotion',
    'how-to/exercise-provider-failure-and-recovery']);
  for (const page of pages.filter(page => page.source.startsWith('docs/'))) {
    let group = 'understand';
    if (page.id === 'roadmap') group = 'records';
    else if (start.has(page.id) || page.id.startsWith('start/')) group = 'start';
    else if (references.has(page.id)) group = 'reference';
    else if (maintenance.has(page.id)) group = 'contribute';
    else if (howTo.has(page.id) || /^(operations|how-to)\//.test(page.id)) group = 'howTo';
    else if (page.id.startsWith('component-development/') || page.id.startsWith('learn/')) group = 'learn';
    else if (/^(reference|protocol)\//.test(page.id) || page.id === 'api-surface') group = 'reference';
    else if (page.id === 'development/engineering-records' || /^Phase [0-9]/.test(page.title)
      || /(?:evidence|acceptance|validation|gate|review|migration|cutover|feature-audit)/.test(page.id.replace(/^development\//, '')) && page.id.startsWith('development/')
      || /^testing\/(?:phase|sdk-provider-workflow)/.test(page.id)) group = 'records';
    else if (/^(contribute|development|testing)\//.test(page.id) || page.id === 'svg-style') group = 'contribute';
    sidebars[group].push({type: 'doc', id: page.id, label: page.title});
  }
  sidebars.start = sections(sidebars.start, [
    {label: 'Your first application', collapsed: false, ids: ['start/index', 'start/application-development', 'start/developer-setup', 'start/development-workspace']},
    {label: 'Install a node', ids: ['installation', 'reference/standalone-node']},
    {label: 'Build from source', ids: ['start/first-node']},
    {label: 'What’s new in beta.1', ids: ['start/development-changes']},
  ], 'Getting started');
  sidebars.learn = sections(sidebars.learn, [
    {label: 'Write and run capsules', collapsed: false, ids: ['learn/author-your-first-capsule',
      'learn/application-recipes', 'component-development/creating-a-capsule', 'learn/create-a-stateful-capsule', 'component-development/transactional-authoring',
      'learn/deliver-and-recover-a-capsule', 'learn/use-capabilities']},
    {label: 'Call services', ids: ['learn/use-a-client', 'learn/install-a-transaction-client', 'learn/call-a-stateful-capsule', 'learn/recover-a-draft']},
    {label: 'Build web applications', ids: ['learn/build-and-deliver-angular', 'component-development/angular-build']},
    {label: 'Contracts and execution', ids: ['learn/runtime-identities', 'learn/read-contracts-and-evidence']},
  ], 'Application concepts');
  sidebars.howTo = sections(sidebars.howTo, [
    {label: 'Small application projects', collapsed: false, ids: [
      'how-to/install-lsf', 'how-to/small-application-projects', 'how-to/application-interfaces',
      'how-to/application-libraries', 'how-to/application-access', 'how-to/application-state',
      'how-to/application-workspaces', 'how-to/application-web', 'how-to/application-delivery',
      'how-to/migrate-capsule', 'how-to/toolkit-maintenance']},
    {label: 'Developer tools', ids: ['how-to/developer-commands', 'how-to/inspect-a-composition',
      'component-development/portable-tests', 'component-development/devcontainer']},
    {label: 'Libraries and generated source', ids: ['how-to/add-application-libraries', 'how-to/choose-network-access', ...libraryGuides, ...generatorGuides]},
    {label: 'Transactions and effects', ids: ['operations/run-stateful-order-draft', 'operations/transaction-recovery']},
    {label: 'Web delivery', ids: ['how-to/deliver-a-website', 'how-to/serve-angular-and-docusaurus',
      'how-to/static-site-and-api', 'operations/static-release-workflow', 'operations/static-evidence-renewal',
      'operations/static-route-sets', 'operations/audit-journal-lifecycle',
      'operations/static-compression', 'operations/publication-retention', 'how-to/diagnose-angular-delivery']},
    {label: 'Run a container node', ids: ['operations/container-runtime', 'operations/local-storage-recovery',
      'operations/local-https-edge', 'operations/readiness-probes', 'operations/headless-publication-ci',
      'operations/container-handover']},
    {label: 'Operate a node', ids: ['how-to/operate-and-contribute', 'how-to/reconcile-a-policy-change', 'package-delivery',
      'how-to/operate-capability-providers'], match: id => id.startsWith('operations/')},
  ], 'Operations tasks');
  sidebars.reference = sections(sidebars.reference, [
    {label: 'Command-line tools', ids: ['reference/operator-cli']},
    {label: 'Capsule language profiles', ids: ['rust', 'c', 'typescript', 'go', 'java', 'dotnet'].map(language => `component-development/${language}-authoring`)},
    {label: 'Client SDKs', match: id => /^reference\/.+-client$/.test(id)},
    {label: 'Capsules and publication', ids: ['component-development/guest-sdk',
      'reference/developer-test-fixtures', 'component-development/packaging', 'component-development/sbom'],
      match: id => /^reference\/(?:publication|publisher|package|build-provenance|release|oci|raw-artifact)/.test(id)},
    {label: 'HTTP and web delivery', ids: ['component-development/static-sites', 'component-development/server-source',
      'component-development/java-httpserver', 'component-development/java-http-context', 'component-development/java-http-composition',
      'component-development/java-httpurlconnection'], match: id => /^reference\/(?:http|web)/.test(id)},
    {label: 'Application inputs', ids: ['component-development/application-dependencies',
      'component-development/packaged-resources', 'component-development/library-compatibility',
      'component-development/go-dependencies', 'component-development/typescript-dependencies']},
    {label: 'Rollouts and recovery', ids: ['package-operations', 'deployment-rollouts', 'canary-observation', 'canary-promotion', 'deployment-rollback', 'deployment-audit']},
  ], 'Protocols and management');
  sidebars.understand = sections(sidebars.understand, [
    {label: 'Architecture', ids: ['overview', 'control-plane', 'data-plane', 'execution-cells',
      'contracts-and-bindings', 'ingress-and-triggers', 'identity-and-capabilities', 'blob-model',
      'security', 'versioning-and-deployment'].map(name => `architecture/${name}`)},
    {label: 'Transactional state and recovery', ids: ['state-and-effects', 'application-schema-compatibility',
      'namespace-history-epochs', 'transaction-retention', 'logical-recovery-snapshot', 'offline-recovery-guard',
      'protected-offline-recovery', 'reviewed-older-history-restore', 'fixed-aggregate-offline-migration']
      .map(name => `architecture/${name}`)},
    {label: 'Planned cluster architecture', ids: ['architecture/cluster-topology', 'architecture/cluster-freshness-handoff']},
    {label: 'Runtime and capabilities', match: id => id.startsWith('runtime/')},
    {label: 'Security and trust', match: id => /^(?:security|trust)(?:\/|-)/.test(id)},
  ], 'Execution and data models');
  const contributionOrder = ['contribute/index', 'development/toolchain', 'development/local-tests', 'development/deterministic-tests', 'development/ci-profiles'];
  const introductory = contributionOrder.flatMap(id => sidebars.contribute.filter(item => item.id === id));
  const remaining = sidebars.contribute.filter(item => !contributionOrder.includes(item.id));
  const documentation = remaining.filter(item => item.id.startsWith('development/website') || item.id === 'svg-style');
  const engineering = remaining.filter(item => !documentation.includes(item));
  sidebars.contribute = [...introductory,
    ...(documentation.length ? [{type: 'category', label: 'Documentation and website', collapsed: true, items: documentation}] : []),
    ...(engineering.length ? [{type: 'category', label: 'Build and testing references', collapsed: true, items: engineering}] : []),
  ];
  if (sidebars.records.some(item => item.id === 'development/engineering-records')) {
    sidebars.contribute.push({type: 'link', label: 'Engineering records', href: '/docs/development/engineering-records/'});
    sidebars.records.sort((left, right) => Number(right.id === 'development/engineering-records') - Number(left.id === 'development/engineering-records'));
  }
  return sidebars;
}
