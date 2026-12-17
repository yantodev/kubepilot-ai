# Memperbarui cloudflared

[`scripts/update-cloudflared.sh`](../scripts/update-cloudflared.sh) memperbarui
paket `cloudflared` yang sudah terpasang melalui APT. Jika versi paket berubah,
script me-restart `cloudflared.service` hanya bila service tersebut sebelumnya
aktif. Script tidak mengubah konfigurasi tunnel dan tidak memerlukan token atau
kredensial di command line.

## Prasyarat

- Host Linux Debian/Ubuntu dengan `apt-get` dan `systemd`.
- Paket `cloudflared` sudah terpasang dari repository paket yang digunakan host.
- Service bernama `cloudflared.service` sudah terdaftar.
- Akses internet ke repository APT dan `raw.githubusercontent.com`.
- Akses `sudo` atau shell root.

Pastikan service memang tersedia sebelum menjalankan update:

```bash
systemctl status cloudflared.service --no-pager
cloudflared version
```

Jika repository sudah tersedia di host, jalankan langsung:

```bash
sudo sh scripts/update-cloudflared.sh
```

## Update dari repository menggunakan curl

Unduh script ke file sementara terlebih dahulu agar isinya dapat ditinjau
sebelum dijalankan:

```bash
update_script="$(mktemp)"
trap 'rm -f "$update_script"' EXIT

curl --fail --location --silent --show-error \
  --proto '=https' --proto-redir '=https' \
  https://raw.githubusercontent.com/yantodev/kubepilot-ai/main/scripts/update-cloudflared.sh \
  --output "$update_script"

sed -n '1,120p' "$update_script"
sudo sh "$update_script"
```

URL di atas mengambil script dari branch `main`. Untuk deployment yang
memerlukan reproducibility, ganti `main` dengan tag atau commit yang sudah
ditinjau, misalnya:

```text
https://raw.githubusercontent.com/yantodev/kubepilot-ai/<TAG-ATAU-COMMIT>/scripts/update-cloudflared.sh
```

Jangan menjalankan script dari URL yang tidak dipercaya. Mengunduh ke file
sementara dan meninjaunya lebih aman daripada langsung menjalankan hasil pipe
`curl` ke `sh`.

Jika memang menginginkan pola satu baris seperti installer k3s, gunakan `sh`
sebagai root karena sintaks script ini kompatibel dengan POSIX `sh` pada Linux:

```bash
curl --fail --location --silent --show-error \
  --proto '=https' --proto-redir '=https' \
  https://raw.githubusercontent.com/yantodev/kubepilot-ai/main/scripts/update-cloudflared.sh \
  | sudo sh -s --
```

Pipeline langsung tidak memberi kesempatan untuk meninjau isi script dan tidak
memiliki `pipefail` portabel di POSIX `sh`; gunakan metode file sementara untuk
mendeteksi kegagalan download dan melakukan review sebelum eksekusi.

## Verifikasi setelah update

Jika service aktif sebelum update dan versi paket berubah, script memeriksa
bahwa service aktif setelah restart. Verifikasi tambahan:

```bash
cloudflared version
systemctl is-active --quiet cloudflared.service
systemctl status cloudflared.service --no-pager
```

Jika service gagal aktif, periksa log unit:

```bash
sudo journalctl -u cloudflared.service -n 100 --no-pager
```

## Perilaku dan batasan

- `apt-get update` menyegarkan metadata repository.
- `apt-get install --only-upgrade -y cloudflared` hanya meng-upgrade paket yang
  sudah ada; script tidak memasang `cloudflared` dari nol.
- Service hanya di-restart jika versi paket berubah dan service aktif sebelum
  update.
- Jika service sebelumnya tidak aktif, status tersebut dipertahankan.
- Jika restart gagal atau service tidak aktif setelah restart, script keluar
  dengan status gagal.
- Lock file mencegah dua proses update berjalan bersamaan.
- Kredensial tunnel yang sudah dikonfigurasi pada host tidak dicetak atau
  dikirim melalui `curl`.

Operasi ini adalah perubahan pada host Linux, bukan perubahan Kubernetes dan
tidak dijalankan oleh KubePilot API atau Hermes connector.
