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


def _secret() -> bytes:
    # Ключ подписи живёт в файле data/.secret, создаётся один раз, права только владельцу
    if not config.SECRET_FILE.exists():
        config.SECRET_FILE.parent.mkdir(parents=True, exist_ok=True)
        config.SECRET_FILE.write_bytes(secrets.token_bytes(32))
        os.chmod(config.SECRET_FILE, 0o600)
    return config.SECRET_FILE.read_bytes()


def hash_password(password: str, salt: str | None = None) -> str:
    # Формат хранения: pbkdf2$соль$хеш
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac('sha256', password.encode(), salt.encode(), PBKDF2_ROUNDS)
    return f'pbkdf2${salt}${digest.hex()}'


def verify_password(password: str, stored: str) -> bool:
    try:
        _, salt, _ = stored.split('$')
    except ValueError:
        return False
    return hmac.compare_digest(hash_password(password, salt), stored)


def make_token(user_id: int) -> str:
    # Токен = user_id:срок:подпись, всё в base64
    payload = f'{user_id}:{int(time.time()) + config.SESSION_TTL}'
    sig = hmac.new(_secret(), payload.encode(), hashlib.sha256).hexdigest()
    return base64.urlsafe_b64encode(f'{payload}:{sig}'.encode()).decode()


def read_token(token: str) -> int | None:
    # Возвращает user_id, если подпись верна и срок не вышел
    try:
        raw = base64.urlsafe_b64decode(token.encode()).decode()
        payload, sig = raw.rsplit(':', 1)
        user_id, expires = payload.split(':')
        good = hmac.new(_secret(), payload.encode(), hashlib.sha256).hexdigest()
        if hmac.compare_digest(sig, good) and int(expires) > time.time():
            return int(user_id)
    except Exception:
        pass
    return None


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
    with db.connect() as con:
        row = con.execute('SELECT * FROM users WHERE username=?', (username,)).fetchone()
    if row and verify_password(password, row['password_hash']):
        return {'id': row['id'], 'username': row['username'], 'role': row['role']}
    return None


def create_user(username: str, password: str, role: str = 'manager') -> None:
    # Создаёт менеджера или обновляет пароль существующего
    with db.connect() as con:
        con.execute(
            'INSERT INTO users(username, password_hash, role) VALUES(?,?,?) '
            'ON CONFLICT(username) DO UPDATE SET password_hash=excluded.password_hash, role=excluded.role',
            (username, hash_password(password), role),
        )


def is_staff(user: dict | None) -> bool:
    return bool(user) and user['role'] in ('manager', 'admin')
