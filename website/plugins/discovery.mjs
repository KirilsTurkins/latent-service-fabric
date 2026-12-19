import {slug} from 'github-slugger';
import {prepare} from '../lib/prepare.mjs';
import {readSource, repositoryRoot, requireValue} from '../lib/repository.mjs';

const languages = {'client-rust': 'Rust', 'client-typescript': 'TypeScript', 'client-go': 'Go', 'client-c': 'C', 'client-java': 'Java', 'client-dotnet': 'C#/.NET'};
const languageValues = Object.fromEntries(Object.entries(languages).map(([id, label]) =>
  [label, id === 'client-dotnet' ? 'csharp' : id.slice('client-'.length)]));
const languageQueries = new Map([
  ['docs/learn/create-a-stateful-capsule.mdx', 'lsf-guest-language'],
  ['docs/learn/use-a-client.mdx', 'lsf-client-language'],
  ['docs/learn/install-a-transaction-client.mdx', 'lsf-client-language'],
  ['docs/learn/call-a-stateful-capsule.mdx', 'lsf-client-language'],
  ['docs/learn/recover-a-draft.mdx', 'lsf-client-language'],
]);
// Keep the original review outcomes in the acceptance matrix. Readers choose
// a task using the features in the current guides.
const taskTitles = {
  'evaluate-boundary': 'Choose a release and a development environment',
  'install-auth-readiness': 'Install a node, sign in and check readiness',
  'contributor-checks': 'Choose checks for a contribution',
  'author-capsule': 'Build a capsule from a WIT contract',
  'package-sign-publish': 'Sign, deploy and invoke a capsule',
  'rollout-uncertain-recovery': 'Recover an interrupted rollout or rollback',
  ...Object.fromEntries(Object.entries(languages).map(([id, name]) => [id, `Connect to a node from ${name}`])),
  'grants-bindings': 'Grant a capability to a capsule',
  'http-streaming': 'Stream an HTTP response within a budget',
  'local-s3-blobs': 'Read and write local or S3 objects',
  'local-vault-secrets': 'Use local secrets or Vault',
  'nats-events-triggers': 'Publish events and recover a trigger delivery',
  'local-calls-descendants': 'Call a second service on the same node',
  'randomness-metrics': 'Request random bytes and record metrics',
  'operator-security-recovery': 'Diagnose denied calls and resource limits',
  'angular-build-profile': 'Build an Angular application for LSF',
  'angular-publication-routing': 'Publish Angular routes and assets',
  'angular-browser-workflow': 'Verify rendering and hydration in a browser',
  'reference-contracts': 'Find WIT, RPC, SDK and configuration contracts',
  'trust-resource-architecture': 'Trace permissions and resource ownership',
  'retained-performance-evidence': 'Interpret a performance measurement',
  'later-phase-boundary': 'Compare single-node transactions with planned clustering and workflows',
};

const operatorTasks = [
  ['native-counter', 'Check the bundled counter after installation', 'docs/installation.md', [
    'Check a native counter after installation',
    'Recover and read after restart',
  ]],
  ['transaction-inbox', 'Check a redelivery and its deferred effects', 'docs/operations/transaction-recovery.md', [
    'Recover an original inbox delivery',
    'Inspect the commit and effect separately',
  ]],
  ['transaction-store', 'Operate and restore a transaction store', 'docs/operations/transaction-recovery.md', [
    'Observe state store pressure',
    'Recover a fixed aggregate migration',
    'Stage and review an older-history restore',
  ]],
];

const integrationGuides = [
  ['create-application', 'Install LSF and make your first call', 'evaluate-install-contribute',
    ['evaluator', 'capsule-author'], Object.values(languages), ['start/application-development', 'how-to/install-lsf']],
  ['quote-orders', 'Add a typed operation and test a rejected order', 'application-inputs',
    ['capsule-author'], Object.values(languages), ['learn/application-recipes.mdx', 'how-to/application-interfaces']],
  ['adopt-project', 'Adopt existing code or convert a beta project', 'application-inputs',
    ['capsule-author'], Object.values(languages), ['how-to/small-application-projects', 'how-to/migrate-capsule']],
  ['restore-offline', 'Restore a clone, update tools and reclaim disk space', 'application-inputs',
    ['capsule-author'], Object.values(languages), ['how-to/toolkit-maintenance', 'how-to/application-libraries']],
  ['counter', 'Keep state and recover one update without a broker', 'transactions-effects',
    ['capsule-author'], Object.values(languages), ['how-to/application-state']],
  ['service-pair', 'Connect two services with a shared contract', 'application-inputs',
    ['capsule-author'], ['TypeScript', 'C'], ['how-to/application-workspaces', 'how-to/application-access']],
  ['web-preview', 'Preview a site with an optional HTTP API', 'static-web-delivery',
    ['web-developer', 'capsule-author'], ['TypeScript'], ['how-to/application-web']],
  ['application-delivery', 'Hand a tested package to an operator', 'evaluate-install-contribute',
    ['capsule-author', 'operator'], Object.values(languages), ['how-to/application-delivery']],
  ['development-changes', 'See what changed in beta.1', 'evaluate-install-contribute', ['capsule-author', 'operator', 'contributor'], [],
    ['start/development-changes']],
  ['application-libraries', 'Add, review and update application libraries', 'application-inputs', ['capsule-author'], Object.values(languages),
    ['how-to/application-libraries', 'how-to/add-application-libraries']],
  ...[['rust', 'Rust', 'rust-library-authoring'], ['c', 'C', 'c-dependencies'],
    ['typescript', 'TypeScript', 'typescript-library-authoring'], ['go', 'Go', 'go-library-authoring'],
    ['java', 'Java', 'java-dependencies'], ['dotnet', 'C#/.NET', 'dotnet-dependencies']]
    .map(([language, label, page]) => [`libraries-${language}`, `Capture ${label} application dependencies`, 'application-inputs',
      ['capsule-author'], [label], [`component-development/${page}`]]),
  ['packaged-resources', 'Capture immutable application resources', 'application-inputs', ['capsule-author'], Object.values(languages),
    ['component-development/packaged-resources']],
  ['java-processors', 'Approve Java source generators and annotation processors', 'application-inputs', ['capsule-author'], ['Java'],
    ['component-development/java-generators']],
  ['inspect-composition', 'Check composition, preparation and activation diagnostics', 'application-inputs', ['capsule-author', 'operator'], [],
    ['how-to/inspect-a-composition']],
  ['java-server', 'Compile ordinary Java HttpServer registrations', 'static-web-delivery', ['capsule-author', 'web-developer'], ['Java'],
    ['component-development/java-httpserver']],
  ['transactional-guest', 'Create a stateful capsule', 'transactions-effects', ['capsule-author'], Object.values(languages),
    ['learn/create-a-stateful-capsule.mdx', 'component-development/transactional-authoring']],
  ['transaction-client', 'Install a client and call a stateful capsule', 'transactions-effects', ['client-developer'], Object.values(languages),
    ['learn/install-a-transaction-client.mdx', 'learn/call-a-stateful-capsule.mdx', 'learn/recover-a-draft.mdx']],
  ['order-draft', 'Run the Order Draft application', 'transactions-effects', ['operator', 'web-developer', 'capsule-author'], Object.values(languages),
    ['operations/run-stateful-order-draft']],
  ['transaction-recovery', 'Recover original commands and inspect deferred effects', 'transactions-effects', ['operator', 'client-developer'], Object.values(languages),
    ['operations/transaction-recovery']],
  ['deliver-website', 'Deliver an existing website', 'static-web-delivery', ['web-developer', 'operator'], [],
    ['how-to/deliver-a-website', 'how-to/serve-angular-and-docusaurus']],
  ['publish-static-build', 'Sign and publish a frontend build', 'static-web-delivery', ['web-developer', 'operator'], [],
    ['operations/static-release-workflow']],
  ['recover-static-routes', 'Update or roll back GET and HEAD routes', 'static-web-delivery', ['operator'], [],
    ['operations/static-route-sets']],
  ['static-site-api', 'Combine a static site and a TypeScript API', 'static-web-delivery', ['web-developer', 'capsule-author'], ['TypeScript'],
    ['how-to/static-site-and-api']],
  ['compress-static-assets', 'Serve smaller static downloads with gzip', 'static-web-delivery', ['web-developer', 'operator'], [],
    ['operations/static-compression']],
  ['publication-capacity', 'Plan publication storage and maintenance', 'static-web-delivery', ['operator'], [],
    ['operations/publication-retention']],
  ['container-node', 'Run a non-root Linux container node', 'container-operations', ['operator', 'evaluator'], [],
    ['operations/container-runtime']],
  ['container-backup', 'Back up and restore complete node state', 'container-operations', ['operator'], [],
    ['operations/local-storage-recovery']],
  ['local-https-edge', 'Configure an HTTPS edge for a local node', 'container-operations', ['operator'], [],
    ['operations/local-https-edge']],
  ['private-readiness', 'Check real node readiness over private HTTP', 'container-operations', ['operator'], [],
    ['operations/readiness-probes']],
  ['headless-publication', 'Publish sites from a private CI runner', 'container-operations', ['operator'], [],
    ['operations/headless-publication-ci']],
  ['container-handover', 'Replace a container with exclusive state ownership', 'container-operations', ['operator'], [],
    ['operations/container-handover']],
];
export default function discovery(_context, _options, prepared = prepare()) {
  const {index} = prepared;
  const coverage = JSON.parse(readSource(repositoryRoot, 'website/content/coverage.json').toString());
  const pageFor = (sourcePath, role) => {
    const source = index.pages.find(item => item.source === sourcePath);
    requireValue(source, `Guide catalogue page is not published: ${sourcePath}`);
    return {title: source.title, route: source.route, role, languageQuery: languageQueries.get(sourcePath)};
  };
  const guides = coverage.rows.map(row => ({id: row.id, title: taskTitles[row.id], topic: row.area, audience: row.audience,
    languages: row.id === 'author-capsule' ? Object.values(languages) : languages[row.id] ? [languages[row.id]] : [],
    pages: row.pages.map(page => pageFor(page.path, page.role))}));
  requireValue(guides.every(guide => guide.title), 'Missing task title for a reviewed guide');
  guides.push(...integrationGuides.map(([id, title, topic, audience, supportedLanguages, pages]) => ({
    id, title, topic, audience, languages: supportedLanguages, pages: pages.map(page => pageFor(`docs/${page}${page.endsWith('.mdx') ? '' : '.md'}`, 'guide')),
  })));
  for (const [id, title, sourcePath, sections] of operatorTasks) {
    const source = index.pages.find(item => item.source === sourcePath);
    requireValue(source, `Missing operations guide: ${sourcePath}`);
    const pages = sections.map(heading => {
      const anchor = slug(heading);
      requireValue(source.anchors.includes(anchor), `Missing guide section: ${sourcePath}#${anchor}`);
      return {title: heading, route: `${source.route}#${anchor}`, role: 'guide'};
    });
    guides.push({id, title, topic: 'transactions-effects', audience: ['operator'], languages: [], pages});
  }
  requireValue(new Set(guides.map(guide => guide.id)).size === guides.length, 'Duplicate guide catalogue task');
  return {name: 'lsf-discovery', async contentLoaded({actions}) { actions.setGlobalData({guides, languageValues}); }};
}
