# Авторизация менеджеров без внешних зависимостей: PBKDF2 для паролей, HMAC-подпись для cookie-сессии.
# Турист не логинится вообще, поэтому B2B-данные ему не отдаются на уровне сервера, а не только скрываются CSS.
import base64
import hashlib
import hmac
import os
import secrets
import time

import config
from core import db

COOKIE_NAME = 'th_session'
PBKDF2_ROUNDS = 200_000
SESSION_TTL = 30 * 24 * 3600     # 30 дней, одинаково для подписи и для срока cookie
STAFF_ROLES = ('manager', 'admin')

# Защита от перебора пароля: не больше LOGIN_MAX неудач за LOGIN_WINDOW секунд на один логин.
# Счётчик в памяти процесса: при нескольких воркерах лимит фактически умножается на их число.
LOGIN_MAX = 10
LOGIN_WINDOW = 15 * 60
_fails: dict[str, list[float]] = {}

_secret_cache: bytes | None = None
_dummy_hash: str | None = None


def _secret() -> bytes:
    # Ключ подписи живёт в файле data/.secret, создаётся один раз, права только владельцу.
    # Файл создаётся сразу с правами 600 (O_EXCL), без окна, когда он читается всеми.
    # Содержимое никуда не печатается и в логи не попадает.
    global _secret_cache
    if _secret_cache is None:
        path = config.SECRET_FILE
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            try:
                fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(fd, 'wb') as f:
                    f.write(secrets.token_bytes(32))
            except FileExistsError:
                pass   # файл успел создать соседний воркер
        data = path.read_bytes()
        if len(data) < 32:
            raise RuntimeError('Файл секрета пуст или повреждён: удалите его и перезапустите приложение')
        _secret_cache = data
    return _secret_cache


def _sign(payload: str) -> str:
    return hmac.new(_secret(), payload.encode(), hashlib.sha256).hexdigest()


def hash_password(password: str, salt: str | None = None) -> str:
    # Формат хранения: pbkdf2$соль$хеш. Соль своя у каждого пользователя.
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac('sha256', password.encode(), salt.encode(), PBKDF2_ROUNDS)
    return f'pbkdf2${salt}${digest.hex()}'


def verify_password(password: str, stored: str) -> bool:
    parts = (stored or '').split('$')
    if len(parts) != 3 or parts[0] != 'pbkdf2':
        return False
    return hmac.compare_digest(hash_password(password, parts[1]).encode(), stored.encode())


def make_token(user_id: int) -> str:
    # Токен = user_id:срок:подпись, всё в base64
    payload = f'{user_id}:{int(time.time()) + SESSION_TTL}'
    return base64.urlsafe_b64encode(f'{payload}:{_sign(payload)}'.encode()).decode()


def read_token(token: str) -> int | None:
    # Возвращает user_id, если подпись верна и срок не вышел
    try:
        raw = base64.urlsafe_b64decode(token.encode()).decode()
        payload, sig = raw.rsplit(':', 1)
        user_id, expires = payload.split(':')
        if hmac.compare_digest(sig.encode(), _sign(payload).encode()) and int(expires) > time.time():
            return int(user_id)
    except Exception:
        pass
    return None


def set_session_cookie(response, user_id: int) -> None:
    # HttpOnly — скрипты страницы cookie не видят; SameSite=Lax — чужой сайт не отправит с ней POST;
    # Secure — только по https (на http браузеры принимают такую cookie лишь для localhost).
    response.set_cookie(COOKIE_NAME, make_token(user_id), max_age=SESSION_TTL, path='/',
                        httponly=True, samesite='lax', secure=True)


def clear_session_cookie(response) -> None:
    response.delete_cookie(COOKIE_NAME, path='/', httponly=True, samesite='lax', secure=True)


def current_user(request) -> dict | None:
    # Пользователь из cookie или None (значит, турист)
    token = request.cookies.get(COOKIE_NAME)
    user_id = read_token(token) if token else None
    if user_id is None:
        return None
    with db.connect() as con:
        row = con.execute('SELECT id, username, role FROM users WHERE id=?', (user_id,)).fetchone()
    return dict(row) if row else None


def authenticate(username: str, password: str) -> dict | None:
    global _dummy_hash
    with db.connect() as con:
        row = con.execute('SELECT * FROM users WHERE username=?', (username,)).fetchone()
    if row is None:
        # Считаем хеш и для несуществующего логина, чтобы по времени ответа нельзя было угадать логины
        if _dummy_hash is None:
            _dummy_hash = hash_password(secrets.token_hex(8))
        verify_password(password, _dummy_hash)
        return None
    if verify_password(password, row['password_hash']):
        return {'id': row['id'], 'username': row['username'], 'role': row['role']}
    return None


def create_user(username: str, password: str, role: str = 'manager') -> None:
    # Создаёт менеджера или обновляет пароль существующего. В БД уходит только хеш.
    if role not in STAFF_ROLES:
        raise ValueError('Роль должна быть manager или admin')
    with db.connect() as con:
        con.execute(
            'INSERT INTO users(username, password_hash, role) VALUES(?,?,?) '
            'ON CONFLICT(username) DO UPDATE SET password_hash=excluded.password_hash, role=excluded.role',
            (username, hash_password(password), role),
        )


def is_staff(user: dict | None) -> bool:
    return bool(user) and user['role'] in STAFF_ROLES


# --- Защита от перебора пароля ---

def _fail_key(username: str) -> str:
    return username.strip().lower()[:80]


def login_blocked(username: str) -> bool:
    key, now = _fail_key(username), time.time()
    recent = [t for t in _fails.get(key, []) if now - t < LOGIN_WINDOW]
    if recent:
        _fails[key] = recent
    else:
        _fails.pop(key, None)
    return len(recent) >= LOGIN_MAX


def login_failed(username: str) -> None:
    if len(_fails) > 10_000:   # не даём раздуть память перебором выдуманных логинов
        _fails.clear()
    _fails.setdefault(_fail_key(username), []).append(time.time())


def login_succeeded(username: str) -> None:
    _fails.pop(_fail_key(username), None)


# --- CSRF для форм сотрудника ---
# Токен привязан к cookie сессии: другой сайт её не знает, значит и форму подделать не сможет.

def csrf_token(request) -> str:
    cookie = request.cookies.get(COOKIE_NAME, '')
    return _sign('csrf:' + cookie)


def csrf_ok(request, value: str) -> bool:
    if not value or not request.cookies.get(COOKIE_NAME):
        return False
    return hmac.compare_digest(csrf_token(request).encode(), value.encode())
