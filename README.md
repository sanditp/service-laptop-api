# Service Laptop — Kivy + API Flask + TiDB

`main.py` adalah aplikasi Kivy. `server.py` adalah API Flask yang menyimpan data di TiDB (kompatibel MySQL). Tidak ada mode demo/offline.

## A. Variabel server
Isi di tab Variables pada service Railway. Jangan simpan kredensial di repo.

| Nama | Keterangan |
|---|---|
| `TIDB_HOST`, `TIDB_PORT`, `TIDB_USER`, `TIDB_PASSWORD` | Dari tombol Connect di konsol TiDB Cloud |
| `TIDB_DB_NAME` | Default `service_laptop`; database sistem seperti `sys` ditolak |
| `ADMIN_USERNAME`, `ADMIN_PASSWORD` | Akun admin pertama (password minimal 8 karakter). Akun yang sudah ada tidak diubah |

Database dan tabel dari `database.sql` dibuat otomatis saat permintaan pertama.

## B. Cek
Buka `https://domain-anda/api/health`; hasil yang benar `{"ok":true,...}`.

## C. Endpoint
- `POST /api/register`, `POST /api/login`
- `GET /api/state`, `PUT /api/state` (Bearer token, berlaku 30 hari)

Pengguna biasa hanya melihat dan menambah pesanan serta chat miliknya. Promo dan data resi hanya bisa diubah admin. Pesanan dan chat tidak pernah terhapus oleh snapshot lama.

## D. Jalankan aplikasi Kivy
Install dependensi:

```bash
python -m pip install -r requirements.txt
```

Windows PowerShell, dari folder aplikasi:

```powershell
$env:SERVICE_API_URL = "https://domain-anda"
python main.py
```

`SERVICE_API_URL` adalah domain dasar, jangan tambahkan `/api` di akhir karena aplikasi menambahkannya sendiri.

## E. Hal yang belum
- Semua data aplikasi masih disimpan sebagai satu dokumen JSON di tabel `app_state`. Untuk pemakaian ramai, pecah menjadi tabel per fitur.
- Belum ada pembatasan percobaan login.
- Upload bukti pembayaran yang ada di UI lama masih perlu ditingkatkan menjadi upload multipart ke server dengan validasi MIME/ukuran dan penyimpanan privat. Jangan anggap nama file lokal sebagai bukti yang sudah terunggah.
- UI Kivy tidak dapat diuji runtime di lingkungan penyusunan ini karena Kivy tidak tersedia. Python syntax dan struktur file diuji; uji akhir tetap perlu dilakukan di komputer/hosting kamu.

## Troubleshooting
- `SERVICE_API_URL belum diatur`: set environment variable seperti langkah D.
- HTTP 503 "Variabel belum diatur": lengkapi variabel di langkah A.
- HTTP 401: login ulang; token mungkin kedaluwarsa.
