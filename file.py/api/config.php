<?php
// Isi kredensial hosting melalui environment/server config, jangan commit file rahasia.
const APP_SECRET = 'GANTI_DENGAN_SECRET_RANDOM_PANJANG_MINIMAL_64_KARAKTER';
function db(): PDO {
    static $pdo = null;
    if ($pdo) return $pdo;
    $host = getenv('DB_HOST') ?: 'localhost';
    $name = getenv('DB_NAME') ?: 'NAMA_DATABASE';
    $user = getenv('DB_USER') ?: 'USER_DATABASE';
    $pass = getenv('DB_PASS') ?: 'PASSWORD_DATABASE';
    $pdo = new PDO("mysql:host=$host;dbname=$name;charset=utf8mb4", $user, $pass, [
        PDO::ATTR_ERRMODE => PDO::ERRMODE_EXCEPTION,
        PDO::ATTR_DEFAULT_FETCH_MODE => PDO::FETCH_ASSOC,
        PDO::ATTR_EMULATE_PREPARES => false,
    ]);
    return $pdo;
}
function respond($data, int $status=200): never {
    http_response_code($status); header('Content-Type: application/json; charset=utf-8');
    echo json_encode($data, JSON_UNESCAPED_UNICODE); exit;
}
function body_json(): array {
    $v = json_decode(file_get_contents('php://input'), true);
    if (!is_array($v)) respond(['ok'=>false,'message'=>'JSON tidak valid'],400);
    return $v;
}
function bearer(): string {
    $h = $_SERVER['HTTP_AUTHORIZATION'] ?? '';
    return preg_match('/Bearer\s+(.+)/i', $h, $m) ? trim($m[1]) : '';
}
function auth_user(): array {
    $token = bearer(); if (!$token) respond(['ok'=>false,'message'=>'Token tidak ada'],401);
    $hash = hash('sha256', $token);
    $q = db()->prepare('SELECT u.id,u.username,u.role FROM api_tokens t JOIN users u ON u.id=t.user_id WHERE t.token_hash=? AND t.expires_at>NOW() AND u.is_active=1');
    $q->execute([$hash]); $u=$q->fetch(); if (!$u) respond(['ok'=>false,'message'=>'Sesi tidak valid atau kedaluwarsa'],401);
    return $u;
}
function is_admin(array $u): bool { return $u['role']==='admin'; }
