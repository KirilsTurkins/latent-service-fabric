#!/bin/sh
# Use a clean, unprivileged Linux runner with lsf and its pinned tools installed.
set -eu
: "${LSF_BUILD_POLICY:?Choose the reviewed policy outside this checkout}"
: "${LSF_OUTPUT:?Choose a new directory outside the checkout}"
lsf restore --frozen --offline --no-prompt
lsf ci build --policy "$LSF_BUILD_POLICY" --out "$LSF_OUTPUT" --frozen --offline --no-prompt
lsf delivery inspect "$LSF_OUTPUT/artifact" --receipt "$LSF_OUTPUT/receipt.json" --offline
