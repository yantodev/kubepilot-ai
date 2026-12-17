#!/bin/sh
# Install the Docker Compose CLI plugin on Linux using the official release binary.
set -eu
umask 077

readonly RELEASE_BASE_URL="https://github.com/docker/compose/releases/latest/download"

log() {
  printf '[Docker Compose] %s\n' "$*"
}

die() {
  printf '[Docker Compose] ERROR: %s\n' "$*" >&2
  exit 1
}

usage() {
  cat <<'USAGE'
Installer Docker Compose CLI plugin untuk Linux.

Penggunaan:
  sh scripts/install-docker-compose.sh
  sudo sh scripts/install-docker-compose.sh --system
  sh scripts/install-docker-compose.sh --dry-run

Mode instalasi:
  (default)        Instal untuk user saat ini di ~/.docker/cli-plugins/
  --system         Instal untuk semua user di /usr/local/lib/docker/cli-plugins/
  --install-dir DIR
                   Instal ke direktori plugin DIR yang ditentukan.

Opsi:
  --dry-run         Tampilkan rencana instalasi tanpa mengunduh atau mengubah file.
  --help, -h        Tampilkan bantuan ini.

Catatan Linux:
  - Docker Compose v2 dipasang sebagai CLI plugin, sehingga perintahnya adalah
    "docker compose", bukan "docker-compose".
  - Docker Engine harus sudah terpasang untuk menjalankan container.
  - Script ini mengambil binary terbaru dari release resmi Docker Compose melalui curl.
  - Arsitektur yang didukung: amd64/x86_64, arm64/aarch64, armv7, ppc64le, s390x.
USAGE
}

require_command() {
  command -v "$1" >/dev/null 2>&1 || die "Perintah '$1' belum tersedia."
}

architecture_asset() {
  case "$(uname -m)" in
    x86_64|amd64) printf 'docker-compose-linux-x86_64\n' ;;
    aarch64|arm64) printf 'docker-compose-linux-aarch64\n' ;;
    armv7l|armv7) printf 'docker-compose-linux-armv7\n' ;;
    ppc64le) printf 'docker-compose-linux-ppc64le\n' ;;
    s390x) printf 'docker-compose-linux-s390x\n' ;;
    *) die "Arsitektur '$(uname -m)' belum didukung oleh script ini." ;;
  esac
}

parse_arguments() {
  DRY_RUN=false
  SYSTEM_INSTALL=false
  INSTALL_DIR=''

  while [ "$#" -gt 0 ]; do
    case "$1" in
      --dry-run)
        DRY_RUN=true
        ;;
      --system)
        SYSTEM_INSTALL=true
        ;;
      --install-dir)
        [ "$#" -ge 2 ] || die "--install-dir membutuhkan nilai direktori."
        INSTALL_DIR="$2"
        shift
        ;;
      --help|-h)
        usage
        exit 0
        ;;
      *)
        die "Opsi tidak dikenal: $1. Gunakan --help."
        ;;
    esac
    shift
  done

  if [ -n "$INSTALL_DIR" ] && [ "$SYSTEM_INSTALL" = true ]; then
    die "Gunakan salah satu --system atau --install-dir, bukan keduanya."
  fi

  if [ -z "$INSTALL_DIR" ]; then
    if [ "$SYSTEM_INSTALL" = true ]; then
      INSTALL_DIR='/usr/local/lib/docker/cli-plugins'
    else
      [ -n "${HOME:-}" ] || die 'Variabel HOME belum tersedia.'
      INSTALL_DIR="${DOCKER_CONFIG:-$HOME/.docker}/cli-plugins"
    fi
  fi
}

WORK_DIR=''
TEMPORARY_TARGET=''
DOWNLOAD_FILE=''
ASSET=''
DOWNLOAD_URL=''
TARGET=''
COMPOSE_VERSION=''

cleanup() {
  if [ -n "$WORK_DIR" ]; then
    rm -rf -- "$WORK_DIR"
  fi
  if [ -n "$TEMPORARY_TARGET" ]; then
    rm -f -- "$TEMPORARY_TARGET"
  fi
}

main() {
  parse_arguments "$@"
  require_command curl
  require_command install
  require_command mktemp
  require_command mkdir
  require_command mv
  require_command rm
  require_command id
  require_command uname

  [ "$(uname -s)" = 'Linux' ] || die 'Script ini khusus untuk Linux.'
  case "$INSTALL_DIR" in
    /*) ;;
    *) die 'Direktori instalasi harus berupa path absolut.' ;;
  esac
  [ "$INSTALL_DIR" != '/' ] || die 'Direktori instalasi tidak boleh root filesystem (/).'

  ASSET="$(architecture_asset)"
  DOWNLOAD_URL="$RELEASE_BASE_URL/$ASSET"
  TARGET="$INSTALL_DIR/docker-compose"

  if [ "$SYSTEM_INSTALL" = true ] && [ "$(id -u)" -ne 0 ]; then
    die 'Mode --system membutuhkan root. Jalankan ulang dengan sudo.'
  fi

  log "Platform: Linux/$(uname -m)"
  log "Target: $TARGET"
  log "Sumber: $DOWNLOAD_URL"

  if [ "$DRY_RUN" = true ]; then
    log 'Dry-run selesai; tidak ada file yang diubah.'
    return 0
  fi

  mkdir -p -- "$INSTALL_DIR"
  WORK_DIR="$(mktemp -d)"
  trap cleanup 0
  DOWNLOAD_FILE="$WORK_DIR/docker-compose"
  TEMPORARY_TARGET="$(mktemp "$INSTALL_DIR/.docker-compose.XXXXXX")"

  log 'Mengunduh Docker Compose menggunakan curl...'
  curl --fail --location --silent --show-error \
    --proto '=https' --proto-redir '=https' \
    --connect-timeout 10 --max-time 180 --retry 3 \
    --output "$DOWNLOAD_FILE" "$DOWNLOAD_URL"

  [ -s "$DOWNLOAD_FILE" ] || die 'File Docker Compose kosong setelah diunduh.'
  install -m 0755 -- "$DOWNLOAD_FILE" "$TEMPORARY_TARGET"
  mv -f -- "$TEMPORARY_TARGET" "$TARGET"
  TEMPORARY_TARGET=''

  if ! COMPOSE_VERSION="$("$TARGET" version 2>&1)"; then
    die 'Binary Docker Compose gagal menjalankan pemeriksaan versi.'
  fi
  case "$COMPOSE_VERSION" in
    *'Docker Compose version '*) ;;
    *) die "Output versi Docker Compose tidak dikenali: $COMPOSE_VERSION" ;;
  esac

  log 'Instalasi berhasil.'
  printf '%s\n' "$COMPOSE_VERSION"

  if command -v docker >/dev/null 2>&1; then
    log 'Docker Engine terdeteksi. Verifikasi perintah docker compose...'
    docker compose version
  else
    log 'Peringatan: Docker Engine belum terdeteksi; plugin sudah terpasang tetapi belum dapat menjalankan container.'
  fi
}

main "$@"
