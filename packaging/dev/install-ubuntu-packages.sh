#!/bin/sh
set -eu

snapshot=$1
lock=$2
shift 2
packages=$(mktemp -d)
trap 'rm -rf "$packages"' EXIT
chmod 0755 "$packages"
download_package() {
    sha=$1
    path=$2
    file="$packages/${path##*/}"
    # Live pools can remove superseded packages. Keep both immutable archive
    # routes: a snapshot outage must not make the pinned image unrebuildable.
    for url in \
        "https://archive.ubuntu.com/ubuntu/$path" \
        "https://security.ubuntu.com/ubuntu/$path" \
        "https://snapshot.ubuntu.com/ubuntu/$snapshot/$path" \
        "https://launchpad.net/ubuntu/+archive/primary/+files/${path##*/}"; do
        # Never resume a partial response from a different origin.
        rm -f "$file"
        if timeout 45 /usr/lib/apt/apt-helper -o Acquire::https::Timeout=15 -o Acquire::Retries=1 \
                download-file "$url" "$file" "SHA256:$sha"; then
            if ! printf '%s  %s\n' "$sha" "$file" | sha256sum --check --status; then
                printf 'Pinned Ubuntu package checksum failed: %s\n' "$path" >&2
                return 1
            fi
            return 0
        fi
    done
    printf 'Pinned Ubuntu package unavailable from all origins: %s\n' "$path" >&2
    return 1
}

wait_for_batch() {
    failed=0
    for pid in $pids; do
        wait "$pid" || failed=1
    done
    return "$failed"
}

# Each locked basename owns a separate output. Validate the entire list before
# starting workers, then reap every worker before installation or cleanup.
if ! awk -F/ 'seen[$NF]++ { exit 1 }' "$lock"; then
    printf 'Duplicate pinned Ubuntu package filename\n' >&2
    exit 1
fi
pids=
count=0
while read -r sha path; do
    download_package "$sha" "$path" &
    pids="$pids $!"
    count=$((count + 1))
    if [ "$count" -eq 4 ]; then
        wait_for_batch || exit 1
        pids=
        count=0
    fi
done < "$lock"
wait_for_batch || exit 1
apt-get -o Dir::Etc::sourcelist=/dev/null -o Dir::Etc::sourceparts=- \
    install -y --no-install-recommends "$@" "$packages"/*.deb
