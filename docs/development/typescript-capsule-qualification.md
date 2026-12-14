# Check TypeScript capsule authoring

Install the tools in the [TypeScript authoring guide](../component-development/typescript-authoring.md).
Run the following command on the supported Linux build host from the repository
root. Use a fresh output directory outside the checkout.

```sh
python3 tools/qualify_typescript_capsules.py --tools "$LSF_TYPESCRIPT_TOOLS" \
  --output "$(mktemp -d)/typescript-authoring"
```

Set `LSF_TYPESCRIPT_TOOLS` to the installed compiler directory. Add
`--application-dependencies` to exercise captured npm packages. Use
`--standard-console` to include the console profile. For asynchronous APIs,
check the [import runtime](../component-development/typescript-import-runtime-candidate.md)
and [Fetch interface](../component-development/typescript-fetch-profiles.md) separately.

Check the process exit status and the final `qualification.json` in the output
directory. On failure, identify the first failed stage before repeating the
run. If a publication or deployment timed out, inspect its original operation
before submitting another request. A successful local run covers the selected
inputs and options. Check [installed application behavior](packaged-developer-qualification.md)
separately.
