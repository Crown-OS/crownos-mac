# Shared by the scripts. Source it; do not run it.
# shellcheck shell=bash

root_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
readonly root_dir

# shellcheck source=config/crownos-mac.env
set -a
source "$root_dir/config/crownos-mac.env"
set +a

die() {
    printf 'error: %s\n' "$*" >&2
    exit 1
}

log() {
    printf '==> %s\n' "$*" >&2
}

require_tools() {
    local tool
    for tool; do
        command -v "$tool" >/dev/null || die "$tool is required"
    done
}

# Prints the non-comment, non-empty lines of a list file.
read_list() {
    grep -Ev '^[[:space:]]*(#|$)' "$1"
}

# A mirror can serve a database and its detached signature from different
# updates. Force a fresh download on retries and require normal verification.
sync_databases() {
    local delay
    pacman -Sy --noconfirm && return 0
    for delay in 15 45 90; do
        log "Database sync failed, refreshing all databases in ${delay}s"
        sleep "$delay"
        pacman -Syy --noconfirm && return 0
    done
    die "Could not synchronize verified package databases"
}
