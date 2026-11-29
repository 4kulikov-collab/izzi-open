"""Одноразовый ввод доступа к Библио-Глобусу.

Логин и пароль не проходят через чат и не попадают в логи: владелец открывает ссылку
с одноразовым ключом, вводит их на странице, значения пишутся в файл с правами 600,
ключ гасится. После этого `bg.py` авторизуется на login.bgoperator.ru/auth.
"""
import json
import os
import secrets
from pathlib import Path

DIR = Path("/opt/hermes-izzi/.hermes/profiles")
OUT = DIR / "bg.env"
TOKEN = DIR / "bg_input.token"


def new_token() -> str:
    tok = secrets.token_urlsafe(16)
    DIR.mkdir(parents=True, exist_ok=True)
    TOKEN.write_text(tok, encoding="utf-8")
    TOKEN.chmod(0o600)
    return tok


def _live() -> str:
    try:
        return TOKEN.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def valid(k: str) -> bool:
    live = _live()
    return bool(live) and secrets.compare_digest(live, (k or "").strip())


def have() -> bool:
    try:
        return "BG_LOGIN=" in OUT.read_text(encoding="utf-8")
    except OSError:
        return False


def save(login: str, pwd: str) -> None:
    login = (login or "").strip()
    pwd = (pwd or "").strip()
    if not login or not pwd:
        raise ValueError("нужны и логин, и пароль")
    DIR.mkdir(parents=True, exist_ok=True)
    OUT.write_text(f"BG_LOGIN={login}\nBG_PASSWORD={pwd}\n", encoding="utf-8")
    OUT.chmod(0o600)
    if TOKEN.exists():
        TOKEN.unlink()


PAGE = """<!doctype html><html lang="ru"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Доступ к Библио-Глобусу</title>
<style>body{font-family:-apple-system,Segoe UI,Roboto,sans-serif;background:#f4f7f8;color:#0d4653;
margin:0;display:flex;min-height:100vh;align-items:center;justify-content:center;padding:20px}
.card{background:#fff;border-radius:18px;padding:28px;max-width:420px;width:100%;
box-shadow:0 18px 40px rgba(13,70,83,.12)}h1{font-size:20px;margin:0 0 6px}
p{color:#5b7382;font-size:14px;margin:0 0 18px;line-height:1.5}
label{display:block;font-size:13px;color:#5b7382;margin:12px 0 6px}
input{width:100%;padding:12px 14px;border:1px solid #d7e2e7;border-radius:10px;font-size:15px;box-sizing:border-box}
button{margin-top:20px;width:100%;padding:14px;border:0;border-radius:12px;color:#fff;font-size:16px;
background:linear-gradient(135deg,#ff5a3c,#ff9f1c);cursor:pointer}
.ok{color:#0f8a5f;font-weight:600}.err{color:#c0392b;font-weight:600}</style></head><body>
<div class="card"><h1>Доступ к Библио-Глобусу</h1>
<p>Введи логин и пароль агентства. Они сохранятся на нашем сервере в закрытом файле —
в чат и в логи не попадут. Страница одноразовая: после сохранения ссылка перестанет работать.</p>
<label>Логин</label><input id="l" autocomplete="off" autocapitalize="off">
<label>Пароль</label><input id="p" type="password" autocomplete="off">
<button id="b">Сохранить</button>
<div id="r" style="margin-top:14px;font-size:14px"></div></div>
<script>
const K = new URLSearchParams(location.search).get('k') || '';
document.getElementById('b').onclick = async () => {
  const r = document.getElementById('r');
  r.className = ''; r.textContent = 'Сохраняю…';
  try {
    const res = await fetch('/app/bg-setup?k=' + encodeURIComponent(K), {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({login: document.getElementById('l').value, pwd: document.getElementById('p').value})
    });
    const j = await res.json();
    if (j.ok) { r.className = 'ok'; r.textContent = 'Готово. Можешь закрыть страницу — дальше я сам.'; }
    else { r.className = 'err'; r.textContent = j.answer || 'Не получилось, попробуй ещё раз.'; }
  } catch (e) { r.className = 'err'; r.textContent = 'Связь не прошла: ' + e; }
};
</script></body></html>"""
