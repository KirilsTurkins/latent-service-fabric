#!/bin/sh
set -eu

snapshot=$1
lock=$2
packages=$(mktemp -d)
trap 'rm -rf "$packages"' EXIT
chmod 0755 "$packages"
while read -r sha path; do
    file="$packages/${path##*/}"
    # Superseded packages can leave the live mirrors. Ubuntu's primary
    # publisher also retains individual files under their original basenames.
    for url in "https://archive.ubuntu.com/ubuntu/$path" \
               "https://security.ubuntu.com/ubuntu/$path" \
               "https://snapshot.ubuntu.com/ubuntu/$snapshot/$path" \
               "https://launchpad.net/ubuntu/+archive/primary/+files/${path##*/}"; do
        if /usr/lib/apt/apt-helper -o Acquire::https::Timeout=15 -o Acquire::Retries=1 \
                download-file "$url" "$file" "SHA256:$sha"; then
            break
        fi
    done
    printf '%s  %s\n' "$sha" "$file" | sha256sum --check --status
done < "$lock"
apt-get -o Dir::Etc::sourcelist=/dev/null -o Dir::Etc::sourceparts=- \
    install -y --no-install-recommends "$packages"/*.deb
