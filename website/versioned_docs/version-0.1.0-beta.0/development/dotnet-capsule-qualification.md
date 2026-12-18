# Check C# capsule authoring

Install the tools in the [C# authoring guide](../component-development/dotnet-authoring.md).
Run the following command on the supported Linux build host from the repository
root. Use a fresh output directory outside the checkout.

```sh
python3 tools/qualify_dotnet_capsules.py --tools "$LSF_DOTNET_TOOLS" \
  --output "$(mktemp -d)/dotnet-authoring"
```

Set `LSF_DOTNET_TOOLS` to the installed compiler directory. Add
`--application-dependencies` to include library capture and the offline build.
Confirm that the [selected runtime](../component-development/runtime-capabilities.md)
supports the scheduling and socket APIs used by those libraries.

Check the process exit status and the final `qualification.json` in the output
directory. On failure, identify the first failed stage before repeating the
run. If a publication or deployment timed out, inspect its original operation
before submitting another request. A successful local run covers the selected
inputs and options. Check [installed application behavior](packaged-developer-qualification.md)
separately.
