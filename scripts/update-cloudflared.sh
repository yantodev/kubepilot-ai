#!/bin/sh

# Update cloudflared and restart its service only when a new package is installed.
set -eu
umask 077

readonly PACKAGE_NAME='cloudflared'
readonly SERVICE_NAME='cloudflared.service'
readonly LOCK_FILE='/run/lock/kubepilot-cloudflared-update.lock'
readonly APT_LOCK_TIMEOUT_SECONDS=60

log() {
    printf '[cloudflared] %s\n' "$*"
}

die() {
    printf '[cloudflared] ERROR: %s\n' "$*" >&2
    exit 1
}

usage() {
    cat <<'USAGE'
Memperbarui paket cloudflared yang sudah terpasang.

Penggunaan:
  sudo sh scripts/update-cloudflared.sh
  sh scripts/update-cloudflared.sh --help

Script menyegarkan metadata APT, meng-upgrade cloudflared jika tersedia,
lalu me-restart cloudflared.service hanya jika versi paket berubah dan service
sebelumnya aktif. Script tidak memasang cloudflared dari nol.
USAGE
}

require_command() {
    command -v "$1" >/dev/null 2>&1 || die "Perintah '$1' belum tersedia."
}

main() {
    if [ "$#" -gt 0 ]; then
        case "$1" in
            --help|-h)
                usage
                return 0
                ;;
            *)
                die "Opsi tidak dikenal: $1. Gunakan --help."
                ;;
        esac
    fi

    [ "$(uname -s)" = 'Linux' ] || die 'Script ini hanya mendukung Linux.'

    if [ "$(id -u)" -ne 0 ]; then
        require_command sudo
        if [ -f "$0" ]; then
            exec sudo -- "$0" "$@"
        fi
        die 'Jalankan pipeline sebagai root, misalnya: curl ... | sudo sh -s --'
    fi

    for command in apt-get dpkg-query flock systemctl cloudflared uname; do
        require_command "$command"
    done

    exec 9>"$LOCK_FILE" || die "Tidak dapat membuka lock file $LOCK_FILE."
    flock -n 9 || die 'Update cloudflared lain sedang berjalan.'

    package_status=''
    before_version=''
    after_version=''
    load_state=''
    package_status="$(dpkg-query -W -f='${Status}' "$PACKAGE_NAME" 2>/dev/null || true)"
    [ "$package_status" = 'install ok installed' ] \
        || die "Paket $PACKAGE_NAME belum terpasang; script hanya melakukan upgrade."

    load_state="$(systemctl show "$SERVICE_NAME" --property=LoadState --value 2>/dev/null || true)"
    case "$load_state" in
        loaded|generated) ;;
        *) die "Unit $SERVICE_NAME tidak ditemukan." ;;
    esac

    before_version="$(dpkg-query -W -f='${Version}' "$PACKAGE_NAME")"
    service_was_active=false
    if systemctl is-active --quiet "$SERVICE_NAME"; then
        service_was_active=true
    fi

    log 'Memperbarui daftar paket...'
    if ! DEBIAN_FRONTEND=noninteractive apt-get \
        -o "DPkg::Lock::Timeout=$APT_LOCK_TIMEOUT_SECONDS" update; then
        die 'Gagal memperbarui daftar paket; cloudflared tidak diubah.'
    fi

    log "Meng-upgrade $PACKAGE_NAME..."
    if ! DEBIAN_FRONTEND=noninteractive apt-get \
        -o "DPkg::Lock::Timeout=$APT_LOCK_TIMEOUT_SECONDS" \
        install --only-upgrade --yes "$PACKAGE_NAME"; then
        die "Gagal meng-upgrade $PACKAGE_NAME; service tidak di-restart."
    fi

    after_version="$(dpkg-query -W -f='${Version}' "$PACKAGE_NAME")"
    if [ "$before_version" = "$after_version" ]; then
        log "$PACKAGE_NAME sudah versi terbaru ($after_version)."
        if [ "$service_was_active" != true ]; then
            log "Peringatan: $SERVICE_NAME sebelumnya tidak aktif; status tersebut dipertahankan."
        fi
        return 0
    fi

    log "Versi berubah dari $before_version menjadi $after_version."
    if [ "$service_was_active" != true ]; then
        log "Paket berhasil diperbarui; $SERVICE_NAME sebelumnya tidak aktif dan tidak dijalankan."
        return 0
    fi

    log "Me-restart $SERVICE_NAME..."
    if ! systemctl restart "$SERVICE_NAME"; then
        die "Gagal me-restart $SERVICE_NAME setelah upgrade."
    fi
    systemctl is-active --quiet "$SERVICE_NAME" \
        || die "$SERVICE_NAME tidak aktif setelah restart."
    log "Sukses: $PACKAGE_NAME diperbarui dan $SERVICE_NAME aktif."
}

main "$@"
