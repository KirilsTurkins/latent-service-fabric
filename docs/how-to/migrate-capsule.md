# Move an existing capsule to a small project

Migration requires the beta.1 launcher. On Development, check for the
matching [release](https://github.com/KirilsTurkins/latent-service-fabric/releases)
or use an [approved candidate](../start/developer-setup.md#install-the-candidate-launcher).

You can continue using a beta.0 project with its matching `latent-dev dev`
installation. Keep that installation and the working project until you
have compared the new application on your test node.

## Preview a project

Use the [installed command](install-lsf.md). Restore the matching guest
outside the checkout first, for example `lsf restore --lang c`. Add
`--template order-draft` for a transaction project. The preview does not
install tools, download dependencies, compile code or contact a node.

From the directory containing `latent.project.json`, run the following.

```console
lsf migrate --json
```

Read the **service**, **language**, **template** and **abi** first. Compare
the source and selected revisions and the old and new recipes. Check the
WIT digests, operations, limits, cases, transaction binding, resources and
libraries. The file list and savings include dotfiles, native manifests
and any retained notices. A different adapter or compiler can change
component bytes even if all these inputs agree.

The reader matches the original `snapshot.json` and recipe against the
authenticated starter. It reads the actual bytes separately. It can import
compatible handler edits, typed fixtures, public assets and verified
application captures from standard projects. Large text fixtures appear
in `tests/data`. Keep original third-party licensing with the code.

If an SDK edit, custom build, test assertion, unrecognized WIT or extra
file cannot be represented, the command stops. Review the named input.
Keep the original project for custom worlds, changed state bindings or
an unrecognized toolchain. Move private files and unrelated build output
outside the project before another preview. Avoid overwriting a snapshot,
deleting a test or hiding files with ignore rules to force a conversion.

## Compare two checkouts

```console
lsf migrate --to ../converted --apply
cd ../converted
lsf review
lsf test
lsf stop
```

Choose a new directory. Without `--to`, the sibling has the original
directory name with `-compact` appended. Review the compiler and test
requests independently. Compare the actual replies, declared failures
and contract with your original service, including its non-default cases.
For transactions, compare the state schema and use an isolated test
installation. Never point a migration exercise at a live namespace.
No approvals, credentials, publications or effect requests are transferred.

Captured library objects enter the private verified store during application.
The project lock identifies them. Before sharing a clone, review
the `libraries` section in the migration preview and the [library transfer procedure](application-libraries.md).
Imported captures are treated as private. Transfer an approved pack
separately, then try `lsf restore --offline --frozen --libraries PATH`
with the matching toolkit on the second host. Keep author-maintained
library source, package declarations and license files with the project.

## Optional in-place change

For a clean, backed-up checkout on the same filesystem as the private
store, preview `lsf migrate --in-place`. Use `lsf migrate --in-place --apply`
only after reviewing the diff. The private backup holds both versions
during the move. Repeat the same command after an interruption. To reverse
it, preview `lsf migrate --undo` and then use `lsf migrate --undo --apply`.
Save later edits separately first. The reader refuses to overwrite a
changed file.

Migration never stages files, commits, edits Git metadata or rewrites
history. The smaller working tree affects future snapshots. Existing
Git objects still contain the original files.
