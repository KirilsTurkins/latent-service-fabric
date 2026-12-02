#!/bin/sh
set -eu

snapshot=$1
lock=$2
packages=$(mktemp -d)
trap 'rm -rf "$packages"' EXIT
chmod 0755 "$packages"
while read -r sha path; do
    file="$packages/${path##*/}"
    for origin in https://archive.ubuntu.com/ubuntu https://security.ubuntu.com/ubuntu "https://snapshot.ubuntu.com/ubuntu/$snapshot"; do
        if /usr/lib/apt/apt-helper -o Acquire::https::Timeout=15 -o Acquire::Retries=1 \
                download-file "$origin/$path" "$file" "SHA256:$sha"; then
            break
        fi
    done
    printf '%s  %s\n' "$sha" "$file" | sha256sum --check --status
done < "$lock"
apt-get -o Dir::Etc::sourcelist=/dev/null -o Dir::Etc::sourceparts=- \
    install -y --no-install-recommends "$packages"/*.deb
