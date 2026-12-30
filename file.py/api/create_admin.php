<?php
// Jalankan via CLI saja: php create_admin.php username password
if (PHP_SAPI !== 'cli') { http_response_code(403); exit('CLI only'); }
require __DIR__.'/config.php';
if ($argc < 3) { fwrite(STDERR, "Usage: php create_admin.php USERNAME PASSWORD\n"); exit(1); }
$username=$argv[1]; $password=$argv[2];
if (!preg_match('/^[A-Za-z0-9_.-]{3,32}$/',$username) || strlen($password)<12) { fwrite(STDERR,"Username invalid atau password admin kurang dari 12 karakter.\n"); exit(1); }
$q=db()->prepare("INSERT INTO users(username,password_hash,role) VALUES(?,?, 'admin')");
$q->execute([$username,password_hash($password,PASSWORD_DEFAULT)]);
echo "Admin berhasil dibuat. Simpan password dengan aman.\n";
