# Check Go capsule authoring

Install the tools in the [Go authoring guide](../component-development/go-authoring.md).
Run the following command on the supported Linux build host from the repository
root. Use a fresh output directory outside the checkout.

```sh
python3 tools/qualify_go_capsules.py --output /tmp/my-fresh-go-qualification
```

Use `--application-dependencies` to exercise captured modules. For an SDK-only
run, `--sdk-downloads-from` can use the verified downloads of a captured Go
project. The two options are mutually exclusive. For networking, check
[HTTP transport selection](go-standard-http-candidate.md) and
[the socket profile](../component-development/go-authoring.md#standard-tcp-projects)
against the imports of the actual application.

Check the process exit status and the final `qualification.json` in the output
directory. On failure, identify the first failed stage before repeating the
run. If a publication or deployment timed out, inspect its original operation
before submitting another request. A successful local run covers the selected
inputs and options. Check [installed application behavior](packaged-developer-qualification.md)
separately.
