#!/bin/sh
# Install the same Ubuntu bubblewrap selected for packaged project qualification.
set -eu

here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
lock=$(mktemp)
trap 'rm -f -- "$lock"' EXIT
awk '$2 ~ /^pool\/main\/b\/bubblewrap\/bubblewrap_[^/]+_amd64\.deb$/ { print }' \
    "$here/qualification-ubuntu.lock" > "$lock"
if [ "$(wc -l < "$lock")" -ne 1 ]; then
    echo 'Expected one pinned amd64 bubblewrap archive' >&2
    exit 1
fi

read -r digest archive < "$lock"
package=${archive##*/}
version=${package#bubblewrap_}
version=${version%_amd64.deb}
installed=$(dpkg-query -W -f='${db:Status-Status} ${Version} ${Architecture}' bubblewrap 2>/dev/null || true)
if [ "$installed" != "installed $version amd64" ] || [ ! -x /usr/bin/bwrap ]; then
    snapshot=$(sed -n 's/^ARG UBUNTU_SNAPSHOT=//p' "$here/qualification.Dockerfile")
    test -n "$snapshot"
    # This installer verifies the recorded SHA-256 and uses only the local deb.
    sh "$here/install-ubuntu-packages.sh" "$snapshot" "$lock" --allow-downgrades --reinstall
fi

test "$(dpkg-query -W -f='${db:Status-Status} ${Version} ${Architecture}' bubblewrap)" = "installed $version amd64"
/usr/bin/bwrap --version
