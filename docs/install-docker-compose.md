# Instal Docker Compose di Linux

[`scripts/install-docker-compose.sh`](../scripts/install-docker-compose.sh)
memasang Docker Compose v2 sebagai CLI plugin resmi. Script ini hanya memasang
plugin Docker Compose; Docker Engine harus dipasang secara terpisah.

Script menggunakan sintaks POSIX `sh` dan mengunduh binary dari release resmi
Docker Compose melalui HTTPS.

## Prasyarat

- Linux dengan arsitektur `amd64`, `x86_64`, `arm64`, `aarch64`, `armv7`,
  `ppc64le`, atau `s390x`.
- `curl`, `install`, `mktemp`, `mkdir`, `mv`, `rm`, dan `uname`.
- Hak tulis ke direktori plugin, atau `sudo` untuk instalasi system-wide.
- Docker Engine bersifat opsional saat instalasi, tetapi diperlukan untuk
  menjalankan container.

## Instalasi untuk user saat ini

Plugin dipasang ke `${DOCKER_CONFIG:-$HOME/.docker}/cli-plugins/`:

```bash
sh scripts/install-docker-compose.sh
```

Jika `DOCKER_CONFIG` diset, gunakan nilai yang sama saat menjalankan Docker.

## Instalasi system-wide

Untuk memasang plugin agar tersedia bagi semua user:

```bash
sudo sh scripts/install-docker-compose.sh --system
```

Target system-wide adalah `/usr/local/lib/docker/cli-plugins/docker-compose`.

## Direktori instalasi khusus

`--install-dir` harus menggunakan path absolut:

```bash
sh scripts/install-docker-compose.sh \
  --install-dir "$HOME/.docker/cli-plugins"
```

`--system` dan `--install-dir` tidak boleh digunakan bersamaan.

## Dry-run

Gunakan dry-run untuk melihat arsitektur, target, dan URL tanpa mengunduh atau
mengubah file:

```bash
sh scripts/install-docker-compose.sh --dry-run
sudo sh scripts/install-docker-compose.sh --system --dry-run
```

## Menjalankan langsung melalui curl

Untuk instalasi user saat ini:

```bash
curl --fail --location --silent --show-error \
  --proto '=https' --proto-redir '=https' \
  https://raw.githubusercontent.com/yantodev/kubepilot-ai/main/scripts/install-docker-compose.sh \
  | sh -s --
```

Untuk instalasi system-wide:

```bash
curl --fail --location --silent --show-error \
  --proto '=https' --proto-redir '=https' \
  https://raw.githubusercontent.com/yantodev/kubepilot-ai/main/scripts/install-docker-compose.sh \
  | sudo sh -s -- --system
```

Pipeline langsung menjalankan script remote tanpa review. Untuk deployment
yang lebih aman, unduh ke file sementara, tinjau isinya, lalu jalankan:

```bash
installer_file="$(mktemp)"
trap 'rm -f "$installer_file"' EXIT

curl --fail --location --silent --show-error \
  --proto '=https' --proto-redir '=https' \
  https://raw.githubusercontent.com/yantodev/kubepilot-ai/main/scripts/install-docker-compose.sh \
  --output "$installer_file"

sed -n '1,220p' "$installer_file"
sh "$installer_file"
```

URL `main` mengambil versi terbaru dari branch tersebut. Untuk hasil yang
reproducible, ganti `main` dengan tag atau commit yang sudah ditinjau.

## Verifikasi

Setelah instalasi, verifikasi CLI plugin:

```bash
docker compose version
```

Jika Docker Engine belum terpasang, script tetap dapat memasang plugin dan
memberikan peringatan bahwa `docker compose` belum dapat menjalankan container.

## Memperbarui Docker Compose

Installer mengambil binary terbaru dari release resmi. Jalankan ulang perintah
instalasi yang sama untuk memperbarui plugin. Untuk instalasi system-wide,
gunakan kembali `--system`; untuk direktori khusus, gunakan kembali
`--install-dir` dengan target yang sama.

Script mengunduh ke file sementara, memvalidasi bahwa binary tidak kosong,
memasang permission `0755`, memindahkan file secara atomik ke target, lalu
memeriksa output `docker-compose version` sebelum menyatakan instalasi berhasil.
