# Service Laptop — Kivy + PHP API + MySQL

Paket ini memakai **MySQL di hosting sebagai penyimpanan utama**. Aplikasi Kivy tidak memakai JSON lokal, tidak membuat akun demo, dan tidak memiliki fallback offline. Login/registrasi serta pembacaan/penyimpanan state berjalan melalui PHP API.

## Isi paket
- `main.py`: aplikasi Kivy versi fitur admin, chat, promo, pesanan, status, dan profil dari `main(2).py`, dengan autentikasi/API server.
- `login.kv`: layout Kivy versi sebelumnya.
- `api/`: PHP API, konfigurasi DB, dan routing.
- `database.sql`: skema MySQL.
- `api/create_admin.php`: pembuatan akun admin melalui CLI (bukan akun demo).
- `beranda.webp`: gambar yang diunggah untuk beranda.

## A. Siapkan database di hosting
1. Buat database dan user database dari panel hosting.
2. Buka phpMyAdmin, pilih database tersebut, tab **Import**, lalu impor `database.sql`.
3. Catat host, nama database, user, dan password database.

## B. Pasang PHP API
1. Hosting harus mendukung PHP 8.1+ dengan ekstensi PDO MySQL (`pdo_mysql`) dan Apache mod_rewrite atau konfigurasi rewrite setara.
2. Unggah folder `api` ke hosting, misalnya menjadi `public_html/api/`.
3. Edit `api/config.php`: isi DB_HOST, DB_NAME, DB_USER, DB_PASS dengan kredensial database hosting. Ganti `APP_SECRET` dengan secret acak panjang (catatan: versi API ini tidak memakai APP_SECRET untuk token; token acak disimpan dalam bentuk hash di DB).
4. Pastikan HTTPS/SSL aktif. Jangan gunakan HTTP untuk produksi.
5. Uji `https://domain-anda/api/health`; hasil yang benar JSON `{"ok":true,...}`.

Jika hosting memakai Nginx, aturan rewrite `.htaccess` tidak berlaku; minta penyedia hosting mengarahkan `/api/*` ke `api/index.php`.

## C. Buat akun admin
Jangan membuat admin melalui form registrasi (form hanya membuat role user).

Jalankan dari terminal hosting/SSH di folder `api`:

```bash
php create_admin.php adminanda 'PasswordAdminPanjangMinimal12Karakter'
```

Jika hosting tidak menyediakan SSH/CLI, buat hash password menggunakan PHP `password_hash()` di lingkungan lokal tepercaya lalu masukkan record ke tabel `users` melalui phpMyAdmin dengan role `admin`. Jangan menyimpan password plaintext.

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

## E. Hal yang sudah dan belum
- Login memakai `password_verify()` di PHP; password disimpan sebagai hash.
- Token sesi acak berlaku 30 hari, yang disimpan di database hanya SHA-256 token.
- Registrasi publik hanya dapat membuat akun user. Admin dibuat secara terpisah.
- Promo, pesanan, chat, dan data resi tersimpan dalam tabel `app_state` MySQL dan dibaca lintas perangkat.
- Pengguna biasa dibatasi agar tidak mengubah promo/resi dan data pesanan/chat milik pengguna lain melalui endpoint state.
- Aplikasi melakukan polling sesuai interval yang sudah ada pada kode Kivy; chat bukan WebSocket, jadi bukan push instan.
- **Batasan penting:** kode lama menyimpan seluruh domain state sebagai satu dokumen JSON di satu row MySQL. Transaksi mengunci row saat menulis, tetapi snapshot dari client yang sudah usang masih berpotensi menimpa perubahan baru jika dua perangkat menulis hampir bersamaan. Ini lebih baik daripada file JSON lokal dan sudah memakai DB hosting, tetapi belum setara backend produksi multi-admin. Untuk produksi ramai, pecah state menjadi tabel `orders`, `messages`, `promos`, `service_status` dan endpoint CRUD transaksional per fitur.
- Upload bukti pembayaran yang ada di UI lama masih perlu ditingkatkan menjadi upload multipart ke server dengan validasi MIME/ukuran dan penyimpanan privat. Jangan anggap nama file lokal sebagai bukti yang sudah terunggah.
- UI Kivy tidak dapat diuji runtime di lingkungan penyusunan ini karena Kivy tidak tersedia. Python syntax dan struktur file diuji; uji akhir tetap perlu dilakukan di komputer/hosting kamu.

## Troubleshooting
- `SERVICE_API_URL belum diatur`: set environment variable seperti langkah D.
- HTTP 404: pastikan URL `/api/health` dapat dibuka dan rewrite aktif.
- HTTP 500: periksa kredensial DB, ekstensi `pdo_mysql`, dan PHP error log hosting.
- HTTP 401: login ulang; token mungkin kedaluwarsa.
- Jangan unggah kredensial database ke GitHub atau membagikannya di chat.
