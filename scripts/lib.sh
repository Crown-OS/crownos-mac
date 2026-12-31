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

# Releases built from the same commit can share createdAt for days. Only
# published releases are usable, including the packages-* prereleases.
latest_release() {
    gh release list --repo "$1" --limit 100 --json tagName,publishedAt,isDraft |
        jq -r --arg prefix "$2" '[.[] | select(.isDraft == false and .publishedAt and (.tagName | startswith($prefix)))]
            | max_by(.publishedAt) | .tagName // empty'
}

# Prints the [crownos] section for the update repository CHANNEL of installed
# Macs. An empty CHANNEL selects the unsigned rolling release of testing images.
update_repository_conf() {
    local channel=$1
    if [[ -z $channel ]]; then
        printf '%s\n' "# CrownOS testing updates for Macs, from github.com/$PUBLISH_REPO." '[crownos]' \
            'SigLevel = Optional TrustAll' "Server = https://github.com/$PUBLISH_REPO/releases/download/packages"
        return
    fi
    [[ $channel =~ ^(testing|v[0-9]+\.[0-9]+\.[0-9]+)$ ]] || die "invalid repository channel: $channel"
    # shellcheck disable=SC2016 # pacman expands $arch
    printf '%s\n' '# Signed CrownOS updates for Macs.' '[crownos]' 'SigLevel = Required DatabaseOptional' \
        "Server = $REPOSITORY_URL/$CROWNOS_PLATFORM/$channel/\$arch"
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
