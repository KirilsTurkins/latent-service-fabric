# Understand your first capsule

The [packaged application walkthrough](../start/application-development.md)
creates a greeting program. Send `Ada` to receive `Hello, Ada!`. This page explains
the files you created and how an input becomes a typed answer. You can write the
same capsule in Rust, C, TypeScript, Go, Java or C#.

## 1. Read the contract

In the small project run `lsf api inspect --wit`. The SDK supplies this
contract. Your repository needs no copy. The greeting exports the following
function.

```wit
greet: func(name: string) -> result<string, string>;
```

`name: string` is the input. `result<string, string>` means the function returns
either a greeting or an explanation of invalid input. An **export** is a
function callers can use. An **import** is a function your capsule asks the
node to provide, such as a permitted clock or HTTP request.

The contract stays the same when you choose another programming language.
Generated bindings connect your language's types to that contract. The node
checks calls against the contract before running the function.

## 2. Follow the implementation

Open [your handler](../start/application-development.md#find-and-edit-your-code).
The example below shows the equivalent, explicit guest implementation
from the compiler tutorial. In a small project, LSF generates the
integration code around your handler.

<!-- lsf-example: guest/tutorial-greeting capsule -->

The program trims the supplied name, rejects empty or excessive input, and
returns the greeting. In the compact layout, edit `src` and run `lsf test`.
In the explicit compiler workflow, edit `app` and use `dev build`.
The [edit guide](deliver-and-recover-a-capsule.md)
also shows a Rust watch session that changes `Hello,` to `Welcome,` and keeps
the previous deployment working through a compiler error.

This code runs **inside** the capsule. A [client SDK](use-a-client.mdx) is a
separate application that calls the capsule from outside the node. Both offer
six language choices, but their libraries have different jobs.

## 3. Connect the project files

| File or directory | What you use it for |
| --- | --- |
| `src` | Implement your handler |
| `lsf.toml` | Describe the service, language and requested access |
| `lsf.lock` | Keep the verified compiler and SDK selection reproducible |
| `tests/cases.toml` | Check successful and rejected requests |
| Native project files | Resolve the libraries used by your language |

Use `lsf inspect` to see the service and limits. Run `lsf editor --tasks` to
preview private editor settings. `lsf build` produces a component and its
manifests outside the project. `lsf run` builds and deploys a reviewed
snapshot to the local development node and sends a request. To change
the contract, [add an operation](application-recipes.mdx).

Each call starts with fresh guest state. A global variable is not storage for
the next request. Host access needs an explicit deployment grant: importing a
capability alone does not authorize it. See [Use capabilities](use-capabilities.md)
when your program needs something beyond its input and local computation.

## 4. Compare a result and an error

The greeting's real-node scenarios include:

| Input | Expected answer | Meaning |
| --- | --- | --- |
| `Ada` | `Hello, Ada!` | The function returned a successful result |
| An empty name | A declared string error | The program rejected invalid input |

Run `dev test --environment node` with your workspace as shown in the capsule
walkthrough. Expect every greeting case to pass, including its declared-error
cases. A test passes when the observed outcome matches its expectation; an
expected application error is a useful successful test.

A connection failure, denied capability or exhausted execution budget is a
different outcome. Inspect the reported category and original operation status.
Do not repeat a call whose response was lost: it may already have executed.

## 5. Try a different purpose

[Creating a capsule](../component-development/creating-a-capsule.md)
shows how to select the `word-count` or `shipping` template. Use a new project
and disposable workspace for each example. Switch language above an example to
compare implementations while keeping the same contract and expected answers.

Use `dev down` to stop your node while retaining its data. Use the explicit
workspace purge from the [developer command guide](../how-to/developer-commands.md) when the disposable tutorial is finished.
Your application source remains available for the next edit.
