# Windows developer support

Use the [workspace guide](../start/development-workspace.md) to choose a backend. The [packaged workflow](packaged-developer-qualification.md) describes the checks performed on a disposable host.

## Supported matrix

| Entry | Qualified path | Boundary |
| --- | --- | --- |
| Windows x86-64 / WSL2 | Native frontend, owned WSL distro, private Linux node users and guest compilers; all six languages | Linux executes the node and builds components; no Windows production runtime |
| Native Windows x86-64 | The exported components run after the owned WSL distro is purged | Controlled portable subset; no Linux admission/isolation or running-node cancellation claim |
| Direct Linux x86-64 | Installed frontend and helper on the qualified Ubuntu host | Explicit owned workspace and development security profile |
| Explicit SSH to Linux x86-64 | Pinned host key and helper, separate unprivileged account | No ambient agent forwarding or implicit remote target |
| Optional devcontainer | Generated terminal client with a separately selected Linux SSH peer | No privileged container, host-root/socket mount or default container requirement |

Mac, Lima, ARM64, unqualified guest distributions and production Windows nodes
are excluded. The selected node profile is `local-experimental-v1`; application
fixtures record their signed or trusted-local admission explicitly. This does
not certify `external-capsule-v1`, hostile multitenancy, production performance
or a general host/compiler RSS limit. Required unsupported portable cases fail
before execution; they never substitute for a Linux node result.
