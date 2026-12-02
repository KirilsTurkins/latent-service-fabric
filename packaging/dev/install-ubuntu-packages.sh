#!/bin/sh
set -eu

snapshot=$1
lock=$2
packages=$(mktemp -d)
trap 'rm -rf "$packages"' EXIT
chmod 0755 "$packages"
while read -r sha path; do
    file="$packages/${path##*/}"
    # Keep the repository's exact byte lock when live mirrors have retired this
    # version or the snapshot service is temporarily unavailable.
    downloaded=false
    for url in \
        "https://archive.ubuntu.com/ubuntu/$path" \
        "https://security.ubuntu.com/ubuntu/$path" \
        "https://snapshot.ubuntu.com/ubuntu/$snapshot/$path" \
        "https://launchpad.net/ubuntu/+archive/primary/+files/${path##*/}"
    do
        if /usr/lib/apt/apt-helper -o Acquire::https::Timeout=15 -o Acquire::Retries=1 \
                download-file "$url" "$file" "SHA256:$sha"; then
            downloaded=true
            break
        fi
    done
    if [ "$downloaded" = false ]; then
        printf 'Locked Ubuntu package unavailable: %s\n' "$path" >&2
        exit 1
    fi
    printf '%s  %s\n' "$sha" "$file" | sha256sum --check --status
done < "$lock"
apt-get -o Dir::Etc::sourcelist=/dev/null -o Dir::Etc::sourceparts=- \
    install -y --no-install-recommends "$packages"/*.deb
