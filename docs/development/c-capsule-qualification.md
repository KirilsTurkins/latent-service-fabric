# Check C capsule authoring

Install the tools in the [C authoring guide](../component-development/c-authoring.md).
Run the following command on the supported Linux build host from the repository
root. Use a fresh output directory outside the checkout.

```sh
python3 tools/qualify_c_capsules.py --output /tmp/my-fresh-c-qualification
```

For a library built from source, add `--application-dependencies`. To test a
static archive, pass both `--application-dependencies` and
`--static-application-dependencies`. See [C dependencies](../component-development/c-dependencies.md)
for capture, ABI and rebuild requirements.

Check the process exit status and the final `qualification.json` in the output
directory. On failure, identify the first failed stage before repeating the
run. If a publication or deployment timed out, inspect its original operation
before submitting another request. A successful local run covers the selected
inputs and options. Check [installed application behavior](packaged-developer-qualification.md)
separately.
