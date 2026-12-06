#!/bin/sh
set -eu

snapshot=$1
lock=$2
shift 2
packages=$(mktemp -d)
trap 'rm -rf "$packages"' EXIT
chmod 0755 "$packages"
preferred=azure
download_package() {
    sha=$1
    path=$2
    preferred=$3
    file="$packages/${path##*/}"
    tried=" "
    # Keep the last working origin first for the remaining locked packages.
    # An unresponsive origin must leave time for the rest of the image build.
    for origin in "$preferred" azure archive security snapshot launchpad; do
        case "$tried" in
            *" $origin "*) continue ;;
        esac
        tried="$tried$origin "
        case "$origin" in
            azure) url="https://azure.archive.ubuntu.com/ubuntu/$path" ;;
            archive) url="https://archive.ubuntu.com/ubuntu/$path" ;;
            security) url="https://security.ubuntu.com/ubuntu/$path" ;;
            snapshot) url="https://snapshot.ubuntu.com/ubuntu/$snapshot/$path" ;;
            launchpad) url="https://launchpad.net/ubuntu/+archive/primary/+files/${path##*/}" ;;
        esac
        # Never resume a partial response from a different origin.
        rm -f "$file"
        if timeout -k 2s 25s /usr/lib/apt/apt-helper -o Acquire::https::Timeout=10 -o Acquire::Retries=1 \
                download-file "$url" "$file" "SHA256:$sha"; then
            if ! printf '%s  %s\n' "$sha" "$file" | sha256sum -c >/dev/null; then
                printf 'Pinned Ubuntu package checksum failed: %s\n' "$path" >&2
                return 1
            fi
            printf '%s\n' "$origin" > "$file.origin"
            mv -f "$file.origin" "$packages/working-origin"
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
    download_package "$sha" "$path" "$preferred" &
    pids="$pids $!"
    count=$((count + 1))
    if [ "$count" -eq 4 ]; then
        wait_for_batch || exit 1
        IFS= read -r preferred < "$packages/working-origin"
        pids=
        count=0
    fi
done < "$lock"
wait_for_batch || exit 1
apt-get -o Dir::Etc::sourcelist=/dev/null -o Dir::Etc::sourceparts=- \
    install -y --no-install-recommends "$@" "$packages"/*.deb
