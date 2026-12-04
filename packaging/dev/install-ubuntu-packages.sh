#!/bin/sh
set -eu

snapshot=$1
lock=$2
shift 2
packages=$(mktemp -d)
trap 'rm -rf "$packages"' EXIT
chmod 0755 "$packages"
while read -r sha path; do
    file="$packages/${path##*/}"
    downloaded=false
    # Live pools can remove superseded packages. Keep both immutable archive
    # routes: a snapshot outage must not make the pinned image unrebuildable.
    for url in \
        "https://archive.ubuntu.com/ubuntu/$path" \
        "https://security.ubuntu.com/ubuntu/$path" \
        "https://snapshot.ubuntu.com/ubuntu/$snapshot/$path" \
        "https://launchpad.net/ubuntu/+archive/primary/+files/${path##*/}"; do
        # Never resume a partial response from a different origin.
        rm -f "$file"
        if /usr/lib/apt/apt-helper -o Acquire::https::Timeout=15 -o Acquire::Retries=3 \
                download-file "$url" "$file" "SHA256:$sha"; then
            if ! printf '%s  %s\n' "$sha" "$file" | sha256sum --check --status; then
                printf 'Pinned Ubuntu package checksum failed: %s\n' "$path" >&2
                exit 1
            fi
            downloaded=true
            break
        fi
    done
    if [ "$downloaded" != true ]; then
        printf 'Pinned Ubuntu package unavailable from all origins: %s\n' "$path" >&2
        exit 1
    fi
done < "$lock"
apt-get -o Dir::Etc::sourcelist=/dev/null -o Dir::Etc::sourceparts=- \
    install -y --no-install-recommends "$@" "$packages"/*.deb
