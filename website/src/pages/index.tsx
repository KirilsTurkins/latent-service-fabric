import React from 'react';
import Layout from '@theme/Layout';
import Link from '@docusaurus/Link';

const sections = [
  ['Start', '/docs/start/', 'Install the developer tools, create an application and run its tests.'],
  ['Learn', '/docs/learn/application-recipes/', 'Add a typed operation to a quotation service and test a rejected order.'],
  ['How-to', '/docs/how-to/developer-commands/', 'Find developer commands, web delivery, container operations and recovery procedures.'],
  ['Reference', '/docs/reference/operator-cli/', 'Consult CLI, API, configuration and protocol references.'],
  ['Understand', '/docs/architecture/overview/', 'Learn how execution, permissions and resources fit together.'],
  ['Contribute', '/docs/contribute/', 'Set up a checkout, make a change, run checks and open a pull request.'],
];

export default function Home(): React.ReactNode {
  return <Layout title="LSF documentation" description="Build capsules in six languages, deliver websites and operate an LSF node.">
    <main className="container foundation-home">
      <p className="lsf-eyebrow">Bounded execution. Explicit authority.</p>
      <h1>Latent Service Fabric documentation</h1>
      <p>Build capsules in Rust, C, TypeScript, Go, Java or C#. The <code>lsf</code> command installs the tools your project needs. Keep your source, tests and a short lock file in Git.</p>
      <p><Link className="button button--primary" to="/docs/start/application-development/">Create your first application</Link></p>
      <p>Already have a project? <Link to="/docs/how-to/small-application-projects/#existing-code-and-editor-support">Add a capsule</Link>, <Link to="/docs/how-to/migrate-capsule/">migrate an older project</Link> or <Link to="/docs/how-to/install-lsf/#connect-a-standalone-application">install a client</Link>.</p>
      <p><Link to="/docs/how-to/install-lsf/#try-a-native-server">Try a server without root</Link>, <Link to="/docs/installation/">install a persistent node</Link> or <Link to="/docs/start/first-node/">build LSF from source</Link>.</p>
      <p>Need durable state? <Link to="/docs/how-to/application-state/">Start with a counter</Link>.  <Link to="/docs/learn/create-a-stateful-capsule/">Create a stateful capsule</Link>, <Link to="/docs/learn/call-a-stateful-capsule/">call it from a client</Link> or <Link to="/docs/learn/recover-a-draft/">recover an Order Draft after restart</Link>.</p>
      <p>Have an existing frontend? <Link to="/docs/how-to/application-web/">Preview a site with an API</Link> or <Link to="/docs/how-to/deliver-a-website/">Deliver a website</Link> with the static Angular/PrimeNG or Docusaurus recipes, then publish and recover updates independently of your node.</p>
      <p><Link className="button button--primary margin-right--sm" to="/guides/">Find a guide by task</Link> <Link to="/search/">Search documentation</Link></p>
      <p>Use the version menu to choose a released documentation snapshot or the current development guides. Each snapshot keeps its own examples and supported features.</p>
      <div className="foundation-grid">{sections.map(([label, route, description]) =>
        <section key={label}><h2><Link to={route}>{label}</Link></h2><p>{description}</p></section>,
      )}</div>
      <p>Working on LSF itself? Read the <Link to="/decisions/">architecture decisions</Link> and the <Link to="/docs/contribute/">contribution guide</Link>.</p>
    </main>
  </Layout>;
}
