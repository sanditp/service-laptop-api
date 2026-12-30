"""API Flask untuk aplikasi Service Laptop (klien: main.py), penyimpanan di TiDB/MySQL."""
import hashlib
import json
import os
import re
import secrets
import threading
from contextlib import contextmanager
from pathlib import Path

import certifi
import pymysql
from flask import Flask, jsonify, request
from werkzeug.exceptions import HTTPException
from werkzeug.security import check_password_hash, generate_password_hash

app = Flask(__name__)
app.config['MAX_CONTENT_LENGTH'] = 2 * 1024 * 1024

REQUIRED_ENV = ('TIDB_HOST', 'TIDB_USER', 'TIDB_PASSWORD')
SYSTEM_DATABASES = {'sys', 'mysql', 'information_schema', 'performance_schema', 'metrics_schema'}
USERNAME_RE = re.compile(r'[A-Za-z0-9_.-]{3,32}')
MIN_PASSWORD = 8

_schema_ready = False
_schema_lock = threading.Lock()


class ApiError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


# ---------- Database ----------
def database_name():
    name = os.environ.get('TIDB_DB_NAME') or 'service_laptop'
    if name.lower() in SYSTEM_DATABASES or not re.fullmatch(r'\w{1,64}', name):
        raise ApiError(f'TIDB_DB_NAME "{name}" tidak boleh dipakai. Gunakan misalnya service_laptop.', 503)
    return name


def connect(database=None):
    missing = [k for k in REQUIRED_ENV if not os.environ.get(k)]
    if missing:
        raise ApiError('Variabel belum diatur: ' + ', '.join(missing), 503)
    host = os.environ['TIDB_HOST']
    options = {}
    if host not in ('127.0.0.1', 'localhost'):
        # TiDB Cloud mewajibkan TLS.
        options = {'ssl_ca': certifi.where(), 'ssl_verify_cert': True, 'ssl_verify_identity': True}
    return pymysql.connect(
        host=host,
        port=int(os.environ.get('TIDB_PORT') or 4000),
        user=os.environ['TIDB_USER'],
        password=os.environ['TIDB_PASSWORD'],
        database=database,
        charset='utf8mb4',
        cursorclass=pymysql.cursors.DictCursor,
        connect_timeout=10,
        **options,
    )


def ensure_schema():
    """Buat database, tabel, dan akun admin (sekali per proses)."""
    global _schema_ready
    if _schema_ready:
        return
    with _schema_lock:
        if _schema_ready:
            return
        name = database_name()
        conn = connect()
        try:
            with conn.cursor() as cur:
                cur.execute(f'CREATE DATABASE IF NOT EXISTS `{name}`')
                cur.execute(f'USE `{name}`')
                sql = Path(__file__).with_name('database.sql').read_text(encoding='utf-8')
                for statement in filter(str.strip, sql.split(';')):
                    cur.execute(statement)
                create_admin(cur)
            conn.commit()
        finally:
            conn.close()
        _schema_ready = True


def create_admin(cur):
    username = os.environ.get('ADMIN_USERNAME', '')
    password = os.environ.get('ADMIN_PASSWORD', '')
    if not username or not password:
        return
    if not USERNAME_RE.fullmatch(username) or len(password) < MIN_PASSWORD:
        app.logger.warning('Admin tidak dibuat: ADMIN_USERNAME/ADMIN_PASSWORD tidak memenuhi syarat.')
        return
    # Akun yang sudah ada tidak diubah.
    cur.execute(
        "INSERT IGNORE INTO users(username,password_hash,role) VALUES(%s,%s,'admin')",
        (username, generate_password_hash(password)),
    )


@contextmanager
def transaction():
    ensure_schema()
    conn = connect(database_name())
    try:
        with conn.cursor() as cur:
            yield cur
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()


# ---------- Helper ----------
def json_body():
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        raise ApiError('Body harus berupa JSON.')
    return body


def credentials():
    body = json_body()
    username, password = body.get('username'), body.get('password')
    if not isinstance(username, str) or not isinstance(password, str) or not username or not password:
        raise ApiError('Username dan password wajib diisi.')
    return username.strip(), password


def token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def current_user(cur):
    header = request.headers.get('Authorization', '')
    if header.startswith('Bearer '):
        cur.execute(
            'SELECT u.username, u.role FROM api_tokens t JOIN users u ON u.id=t.user_id '
            'WHERE t.token_hash=%s AND t.expires_at > UTC_TIMESTAMP() AND u.is_active=1',
            (token_hash(header[7:]),),
        )
        user = cur.fetchone()
        if user:
            return user
    raise ApiError('Sesi tidak valid, silakan login ulang.', 401)


# ---------- State ----------
def load_state(cur, lock=False):
    cur.execute('SELECT payload FROM app_state WHERE id=1' + (' FOR UPDATE' if lock else ''))
    data = json.loads(cur.fetchone()['payload'])
    for key in ('promos', 'orders', 'messages'):
        data.setdefault(key, [])
    data['service_resi'] = data.get('service_resi') or {}
    return data


def records(value, key):
    if not isinstance(value, list) or not all(
        isinstance(item, dict) and type(item.get('id', 0)) is int for item in value
    ):
        raise ApiError(f'Format "{key}" tidak valid.')
    return value


def next_id(items):
    return max((item.get('id', 0) for item in items), default=0) + 1


def same_record(a, b, fields):
    return all(a.get(f) == b.get(f) for f in ('user',) + fields)


def merge_records(stored, incoming, fields, username, on_existing, on_new):
    """Gabungkan tanpa pernah menghapus, sehingga snapshot lama tidak menimpa data baru.

    username=None berarti admin. Selain itu hanya record milik user tersebut yang diterima.
    """
    by_id = {item.get('id'): item for item in stored}
    for item in incoming:
        if username is not None and item.get('user') != username:
            continue
        old = by_id.get(item.get('id'))
        if old is not None and same_record(old, item, fields):
            on_existing(old, item)
            continue
        new = dict(item)
        if old is not None or 'id' not in new:
            new['id'] = next_id(stored)
            # Record yang sama bisa sudah tersimpan dengan id lain (kirim ulang).
            if any(same_record(s, item, fields) for s in stored):
                continue
        on_new(new)
        stored.append(new)
        by_id[new['id']] = new


def merge_state(state, incoming, user):
    is_admin = user['role'] == 'admin'
    username = None if is_admin else user['username']

    def update_order(old, item):
        if is_admin:
            old.update(item)

    def add_order(order):
        if not is_admin:
            order['status'] = 'Menunggu Verifikasi'
        codes = {o.get('order_code') for o in state['orders']}
        if not order.get('order_code') or order['order_code'] in codes:
            number = order['id']
            while f'ORD-{number:03d}' in codes:
                number += 1
            order['order_code'] = f'ORD-{number:03d}'

    def update_message(old, item):
        for flag in ('read_by_admin',) if is_admin else ('read_by_user',):
            if item.get(flag):
                old[flag] = True

    def add_message(message):
        if not is_admin:
            message.update(sender='user', read_by_admin=False, read_by_user=True)

    if 'orders' in incoming:
        merge_records(state['orders'], records(incoming['orders'], 'orders'),
                      ('layanan', 'waktu'), username, update_order, add_order)
    if 'messages' in incoming:
        merge_records(state['messages'], records(incoming['messages'], 'messages'),
                      ('sender', 'text', 'time'), username, update_message, add_message)
    if is_admin:
        if 'promos' in incoming:
            state['promos'] = records(incoming['promos'], 'promos')
        if 'service_resi' in incoming:
            resi = incoming['service_resi'] or {}
            if not isinstance(resi, dict):
                raise ApiError('Format "service_resi" tidak valid.')
            state['service_resi'] = resi


def visible_state(state, user):
    if user['role'] == 'admin':
        return state
    mine = user['username']
    return {
        **state,
        'orders': [o for o in state['orders'] if o.get('user') == mine],
        'messages': [m for m in state['messages'] if m.get('user') == mine],
    }


# ---------- Endpoint ----------
@app.errorhandler(ApiError)
def handle_api_error(exc):
    return jsonify(ok=False, message=str(exc)), exc.status


@app.errorhandler(Exception)
def handle_unexpected(exc):
    if isinstance(exc, HTTPException):
        return jsonify(ok=False, message=exc.description), exc.code
    app.logger.exception('Kesalahan server')
    if isinstance(exc, pymysql.MySQLError):
        return jsonify(ok=False, message='Database tidak dapat diakses.'), 503
    return jsonify(ok=False, message='Terjadi kesalahan server.'), 500


@app.get('/')
def index():
    return jsonify(ok=True, message='Service Laptop API. Cek /api/health.')


@app.get('/api/health')
def health():
    with transaction() as cur:
        cur.execute('SELECT 1')
    return jsonify(ok=True, message='API dan database siap.')


@app.post('/api/register')
def register():
    username, password = credentials()
    if not USERNAME_RE.fullmatch(username):
        raise ApiError('Username 3-32 karakter: huruf, angka, titik, strip, atau garis bawah.')
    if len(password) < MIN_PASSWORD:
        raise ApiError(f'Password minimal {MIN_PASSWORD} karakter.')
    try:
        with transaction() as cur:
            # Role selalu 'user'; admin hanya dibuat lewat ADMIN_USERNAME.
            cur.execute('INSERT INTO users(username,password_hash) VALUES(%s,%s)',
                        (username, generate_password_hash(password)))
    except pymysql.err.IntegrityError:
        raise ApiError('Username sudah dipakai.', 409) from None
    return jsonify(ok=True), 201


@app.post('/api/login')
def login():
    username, password = credentials()
    with transaction() as cur:
        cur.execute('SELECT id, username, password_hash, role FROM users '
                    'WHERE username=%s AND is_active=1', (username,))
        user = cur.fetchone()
        # Klien memakai username persis seperti yang diketik, jadi huruf besar/kecil harus sama.
        if not user or user['username'] != username or not check_password_hash(user['password_hash'], password):
            raise ApiError('Username atau password salah.', 401)
        token = secrets.token_urlsafe(32)
        cur.execute('DELETE FROM api_tokens WHERE user_id=%s AND expires_at <= UTC_TIMESTAMP()', (user['id'],))
        cur.execute('INSERT INTO api_tokens(user_id,token_hash,expires_at) '
                    'VALUES(%s,%s,UTC_TIMESTAMP() + INTERVAL 30 DAY)', (user['id'], token_hash(token)))
    return jsonify(ok=True, token=token, user={'username': user['username'], 'role': user['role']})


@app.get('/api/state')
def get_state():
    with transaction() as cur:
        user = current_user(cur)
        state = load_state(cur)
    return jsonify(ok=True, data=visible_state(state, user))


@app.put('/api/state')
def put_state():
    incoming = json_body().get('data')
    if not isinstance(incoming, dict):
        raise ApiError('Field "data" wajib diisi.')
    with transaction() as cur:
        user = current_user(cur)
        state = load_state(cur, lock=True)
        merge_state(state, incoming, user)
        cur.execute('UPDATE app_state SET payload=%s WHERE id=1', (json.dumps(state, ensure_ascii=False),))
    return jsonify(ok=True)

@app.route('/api/admin/reset-password', methods=['POST'])
def reset_password_admin():
    body = request.get_json() or {}
    username = (body.get('username') or '').strip()
    reset_key = (body.get('reset_key') or '').strip()
    new_password = body.get('new_password') or ''

    expected_key = os.environ.get('ADMIN_RESET_KEY', '')
    if not expected_key or reset_key != expected_key:
        return jsonify({'ok': False, 'message': 'Kode pemulihan (ADMIN_RESET_KEY) salah!'}), 403

    if not username or not new_password:
        return jsonify({'ok': False, 'message': 'Username dan password baru wajib diisi!'}), 400

    # PENTING: Gunakan fungsi hash yang SAMA PERSIS dengan route /api/login
    pw_hash = generate_password_hash(new_password)

    conn = get_db_connection()
    try:
        with conn.cursor() as cur:
            # Cek apakah username sudah ada
            cur.execute("SELECT id FROM users WHERE username = %s", (username,))
            row = cur.fetchone()
            if row:
                cur.execute(
                    "UPDATE users SET password_hash = %s, role = 'admin' WHERE username = %s",
                    (pw_hash, username)
                )
            else:
                cur.execute(
                    "INSERT INTO users (username, password_hash, role) VALUES (%s, %s, 'admin')",
                    (username, pw_hash)
                )
        conn.commit()
    finally:
        conn.close()

    return jsonify({'ok': True, 'message': f'Password admin "{username}" berhasil direset!'})

@app.post('/api/admin/reset-password')
def reset_password_admin():
    body = json_body()
    username = (body.get('username') or '').strip()
    reset_key = (body.get('reset_key') or '').strip()
    new_password = body.get('new_password') or ''

    expected_key = os.environ.get('ADMIN_RESET_KEY', '')
    if not expected_key or reset_key != expected_key:
        raise ApiError('Kode pemulihan (ADMIN_RESET_KEY) salah atau belum diatur di Railway!', 403)

    if not USERNAME_RE.fullmatch(username):
        raise ApiError('Username 3-32 karakter: huruf, angka, titik, strip, atau garis bawah.')
    if len(new_password) < MIN_PASSWORD:
        raise ApiError(f'Password minimal {MIN_PASSWORD} karakter.')

    pw_hash = generate_password_hash(new_password)

    with transaction() as cur:
        cur.execute("SELECT id FROM users WHERE username=%s", (username,))
        row = cur.fetchone()
        if row:
            cur.execute(
                "UPDATE users SET password_hash=%s, role='admin', is_active=1 WHERE username=%s",
                (pw_hash, username),
            )
        else:
            cur.execute(
                "INSERT INTO users(username, password_hash, role, is_active) VALUES(%s, %s, 'admin', 1)",
                (username, pw_hash),
            )

    return jsonify(ok=True, message=f'Password admin "{username}" berhasil direset!')
