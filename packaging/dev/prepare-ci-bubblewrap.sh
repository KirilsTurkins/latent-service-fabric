#!/bin/sh
# Use the packaged project compiler sandbox on disposable GitHub Linux runners.
set -eu

if [ "${GITHUB_ACTIONS:-}:${RUNNER_ENVIRONMENT:-}:${RUNNER_OS:-}:${RUNNER_ARCH:-}" != true:github-hosted:Linux:X64 ]; then
    echo 'Compiler sandbox setup requires a GitHub-hosted Linux x64 runner' >&2
    exit 1
fi

launcher=/usr/bin/bwrap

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
if [ "$installed" != "installed $version amd64" ] || [ ! -x "$launcher" ]; then
    snapshot=$(sed -n 's/^ARG UBUNTU_SNAPSHOT=//p' "$here/qualification.Dockerfile")
    test -n "$snapshot"
    # This installer verifies the recorded SHA-256 and uses only the local deb.
    sudo -n /bin/sh "$here/install-ubuntu-packages.sh" "$snapshot" "$lock" --allow-downgrades --reinstall
fi

test "$(dpkg-query -W -f='${db:Status-Status} ${Version} ${Architecture}' bubblewrap)" = "installed $version amd64"
# Check the same executable as the installed-project qualification before use.
printf '%s  %s\n' 'e318903862396f96de3df57264e0158682b952fd3fb53ac23d876413e7b30f71' "$launcher" | sha256sum --check
probe() {
    "$launcher" --unshare-all --ro-bind / / -- /usr/bin/true
}

# Some Ubuntu images already allow the compiler sandbox to create namespaces.
# Leave the host-wide AppArmor setting alone on every path.
if ! probe; then
    test "$(cat /proc/sys/kernel/apparmor_restrict_unprivileged_userns)" = 1
    sudo -n apparmor_parser -a <<'PROFILE'
abi <abi/4.0>,
/usr/bin/bwrap flags=(unconfined) {
  userns,
}
PROFILE
    probe
fi
