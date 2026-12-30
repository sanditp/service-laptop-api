<?php
require __DIR__.'/config.php';
header('Access-Control-Allow-Origin: *');
header('Access-Control-Allow-Headers: Content-Type, Authorization');
header('Access-Control-Allow-Methods: GET, POST, PUT, OPTIONS');
if ($_SERVER['REQUEST_METHOD']==='OPTIONS') { http_response_code(204); exit; }
$path = trim(parse_url($_SERVER['REQUEST_URI'], PHP_URL_PATH), '/');
$path = preg_replace('#^.*/api/?#','',$path);
$method = $_SERVER['REQUEST_METHOD'];
try {
 if ($method==='GET' && $path==='health') respond(['ok'=>true,'service'=>'service-laptop-api']);
 if ($method==='POST' && $path==='login') {
   $b=body_json(); $name=trim($b['username']??''); $pass=$b['password']??'';
   $q=db()->prepare('SELECT id,username,role,password_hash FROM users WHERE username=? AND is_active=1'); $q->execute([$name]); $u=$q->fetch();
   if (!$u || !password_verify($pass,$u['password_hash'])) respond(['ok'=>false,'message'=>'Username atau password salah'],401);
   $token=bin2hex(random_bytes(32)); $q=db()->prepare('INSERT INTO api_tokens(user_id,token_hash,expires_at) VALUES(?,?,DATE_ADD(NOW(), INTERVAL 30 DAY))'); $q->execute([$u['id'],hash('sha256',$token)]);
   respond(['ok'=>true,'token'=>$token,'user'=>['username'=>$u['username'],'role'=>$u['role']]]);
 }
 if ($method==='POST' && $path==='register') {
   $b=body_json(); $name=trim($b['username']??''); $pass=$b['password']??'';
   if (!preg_match('/^[A-Za-z0-9_.-]{3,32}$/',$name) || strlen($pass)<8) respond(['ok'=>false,'message'=>'Username 3-32 karakter; password minimal 8 karakter'],422);
   try { $q=db()->prepare("INSERT INTO users(username,password_hash,role) VALUES(?,?, 'user')"); $q->execute([$name,password_hash($pass,PASSWORD_DEFAULT)]); }
   catch(PDOException $e) { if ($e->getCode()==='23000') respond(['ok'=>false,'message'=>'Username sudah terdaftar'],409); throw $e; }
   respond(['ok'=>true,'message'=>'Akun berhasil dibuat']);
 }
 $u=auth_user();
 if ($method==='GET' && $path==='state') {
   $raw=db()->query('SELECT payload FROM app_state WHERE id=1')->fetchColumn();
   $state=$raw ? json_decode($raw,true) : ['promos'=>[],'orders'=>[],'messages'=>[],'service_resi'=>[]];
   if (is_admin($u)) { $names=db()->query("SELECT username FROM users WHERE role='user' AND is_active=1")->fetchAll(PDO::FETCH_COLUMN); $state['users']=array_fill_keys($names, true); } else { $state['users']=[]; } $state['admins']=[];
   respond(['ok'=>true,'data'=>$state]);
 }
 if ($method==='PUT' && $path==='state') {
   $b=body_json(); $incoming=$b['data']??null; if (!is_array($incoming)) respond(['ok'=>false,'message'=>'Data tidak valid'],422);
   $pdo=db(); $pdo->beginTransaction();
   $raw=$pdo->query('SELECT payload FROM app_state WHERE id=1 FOR UPDATE')->fetchColumn();
   $old=$raw ? json_decode($raw,true) : ['promos'=>[],'orders'=>[],'messages'=>[],'service_resi'=>[]];
   // Akun dan peran tidak pernah dapat ditulis melalui endpoint state.
   unset($incoming['users'],$incoming['admins']);
   if (!is_admin($u)) {
     foreach (['promos','service_resi'] as $k) if (($incoming[$k]??[]) !== ($old[$k]??[])) { $pdo->rollBack(); respond(['ok'=>false,'message'=>'Akses ditolak'],403); }
     $own=(string)$u['username'];
     $oldOrders=array_values(array_filter($old['orders']??[],fn($x)=>($x['user']??'')!==$own));
     $newOrders=array_values(array_filter($incoming['orders']??[],fn($x)=>($x['user']??'')!==$own));
     if ($oldOrders!==$newOrders) { $pdo->rollBack(); respond(['ok'=>false,'message'=>'Tidak boleh mengubah pesanan pengguna lain'],403); }
     $oldMsgs=array_values(array_filter($old['messages']??[],fn($x)=>($x['user']??'')!==$own));
     $newMsgs=array_values(array_filter($incoming['messages']??[],fn($x)=>($x['user']??'')!==$own));
     if ($oldMsgs!==$newMsgs) { $pdo->rollBack(); respond(['ok'=>false,'message'=>'Tidak boleh mengubah chat pengguna lain'],403); }
     $incoming['promos']=$old['promos']??[]; $incoming['service_resi']=$old['service_resi']??[];
   }
   $payload=json_encode(['promos'=>$incoming['promos']??[],'orders'=>$incoming['orders']??[],'messages'=>$incoming['messages']??[],'service_resi'=>$incoming['service_resi']??[]],JSON_UNESCAPED_UNICODE);
   $q=$pdo->prepare('INSERT INTO app_state(id,payload) VALUES(1,?) ON DUPLICATE KEY UPDATE payload=VALUES(payload)'); $q->execute([$payload]); $pdo->commit();
   respond(['ok'=>true]);
 }
 respond(['ok'=>false,'message'=>'Endpoint tidak ditemukan'],404);
} catch(Throwable $e) { if (isset($pdo) && $pdo->inTransaction()) $pdo->rollBack(); error_log($e->getMessage()); respond(['ok'=>false,'message'=>'Kesalahan server'],500); }
