# Start with LSF

LSF runs small programs called **capsules**. A **node** loads a capsule when you
call it, runs the requested function, and returns the result. You can deploy
several capsules to one node without starting a separate server for each one.

## Build your first application

Start with [Application development](application-development.md). Install
`lsf`, create a small project, see `Hello, Ada!` and change the reply.
Choose Rust, C, TypeScript, Go, Java or C#. The compiler and disposable
node live in a private workspace outside your repository.

Next, [build a quotation service](../learn/application-recipes.mdx) in
the same language. Define a public operation, test a price and a rejected
order, and share the project from a clean clone.

## Choose another starting point

| What you want to do | Start here |
| --- | --- |
| Add LSF to existing code | [Adopt a source directory](../how-to/small-application-projects.md#existing-code-and-editor-support) or [migrate a beta project](../how-to/migrate-capsule.md) |
| Call an installed service from Linux | [Install only the client tools](../how-to/install-lsf.md#connect-a-standalone-application) or read the [client SDK guide](../learn/use-a-client.mdx) |
| Keep state and recover an update | [Run a counter](../how-to/application-state.md), then [add a deferred effect](../learn/create-a-stateful-capsule.mdx) |
| Submit an edit from another process | [Call a stateful capsule](../learn/call-a-stateful-capsule.mdx) and [recover after a lost reply](../learn/recover-a-draft.mdx) |
| Connect two services | [Create a workspace](../how-to/application-workspaces.md) |
| Serve a website | [Preview a site and HTTP API](../how-to/application-web.md) or [deliver an existing site](../how-to/deliver-a-website.md) |
| Render Angular on the server | [Angular application guide](../learn/build-and-deliver-angular.mdx) |
| Try a Linux node as a regular user | [Rootless evaluation](../how-to/install-lsf.md#try-a-native-server) |
| Install a persistent node | [Native installation](../installation.md) |
| Manage each compiler and deployment step | [Get the developer tools](developer-setup.md), [set up a workspace](development-workspace.md) and [create a capsule](../component-development/creating-a-capsule.md) |
| Develop LSF itself | [Run your first node](first-node.md) from source |
| Find an option or see what changed | [Developer commands](../how-to/developer-commands.md) and [what’s new](development-changes.md) |

## A few terms you will use

| Term | Meaning |
| --- | --- |
| Capsule | Your program, packaged as a WebAssembly component with a description of its functions |
| Contract | The names and types of the inputs and outputs a capsule accepts |
| Publication | The node's record of a capsule you uploaded |
| Deployment | A named choice of which published capsule should answer a service's calls |
| Activation | One call to a capsule function |
| Command | A request with an identity you can use to look up its original outcome, including a business rejection |
| Fresh query | A read from a consistent view opened for this request. A later edit can make the displayed version stale |
| Effect | Work recorded with a committed command for separate delivery, such as a notification. Delivery has its own status |

You do not need to understand LSF's internal architecture to complete the first
application. Follow the working example and open the references when you need them.
