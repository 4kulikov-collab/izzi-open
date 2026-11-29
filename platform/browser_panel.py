"""Живой браузер Иззи: экран серверного Chrome в окне владельца.

Зачем: часть кабинетов (Яндекс.Бизнес и др.) не пускают серверный IP, но пускают настоящий
браузер. Здесь Chrome запускается не в headless, а на виртуальном экране Xvfb, а владелец
получает ссылку вида https://izzitravel.ru/app/browser?k=ТОКЕН — видит картинку и может
кликать/печатать, то есть на минуту становится руками и глазами.

Эндпоинты (все под /app/browser, требует токен):
    GET  /            страница с экраном
    GET  /frame.jpg   текущий кадр (JPEG)
    GET  /state       адрес и заголовок страницы
    POST /act         действие: click | type | key | scroll | goto | back | reload
"""

import base64
import json
import os
import secrets
import subprocess
import sys
import threading
import time

import requests
import websocket
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, Response

sys.path.insert(0, "/opt/hermes-izzi")

CHROME = "/opt/hermes-izzi/.hermes/tools/chromium-1248/chrome-linux64/chrome"
PROFILE = "/opt/hermes-izzi/.hermes/cache/izzi-browser"
SRC_PROFILE = "/opt/hermes-izzi/.hermes/cache/ya-profile"
CDP_PORT = 9223
DISPLAY = ":99"
W, H = 1440, 900
PROXY = "http://127.0.0.1:3128"
ENV = "/opt/hermes-izzi/.hermes/profiles/browser.env"

router = APIRouter()
_lock = threading.Lock()
_state = {"ws": None, "id": 0, "chrome_pid": None}

ONCE = "/opt/hermes-izzi/.hermes/profiles/browser-once.env"


def _cfg(name, default=""):
    """Настройки пульта из browser.env (PULT_*) — читаются на каждый запрос."""
    if not os.path.exists(ENV):
        return default
    for line in open(ENV, encoding="utf-8"):
        if line.startswith(name + "="):
            return line.split("=", 1)[1].strip()
    return default


def _once_code():
    """Одноразовый код на время работы: файл browser-once.env с PULT_CODE и PULT_UNTIL."""
    if not os.path.exists(ONCE):
        return ""
    vals = {}
    for line in open(ONCE, encoding="utf-8"):
        if "=" in line:
            k, v = line.split("=", 1)
            vals[k.strip()] = v.strip()
    try:
        if float(vals.get("PULT_UNTIL", "0")) < time.time():
            return ""
    except ValueError:
        return ""
    return vals.get("PULT_CODE", "")


# ---------------------------------------------------------------- токен доступа
def _token():
    if os.path.exists(ENV):
        for line in open(ENV, encoding="utf-8"):
            if line.startswith("BROWSER_TOKEN="):
                return line.split("=", 1)[1].strip()
    tok = secrets.token_urlsafe(18)
    os.makedirs(os.path.dirname(ENV), exist_ok=True)
    with open(ENV, "w", encoding="utf-8") as f:
        f.write("BROWSER_TOKEN=%s\n" % tok)
    os.chmod(ENV, 0o600)
    return tok


TOKEN = _token()


def _check(k=None, request=None):
    got = k
    if not got and request is not None:
        got = request.headers.get("x-token") or request.query_params.get("k")
    if not got:
        raise HTTPException(status_code=403, detail="нет доступа")
    if secrets.compare_digest(str(got), TOKEN):
        return
    once = _once_code()
    if once and secrets.compare_digest(str(got), once):
        return
    raise HTTPException(status_code=403, detail="нет доступа")


# ---------------------------------------------------------------- Chrome и CDP
def _xvfb():
    out = subprocess.run(["pgrep", "-f", "Xvfb %s" % DISPLAY], capture_output=True, text=True)
    if not out.stdout.strip():
        subprocess.Popen(["Xvfb", DISPLAY, "-screen", "0", "%dx%dx24" % (W, H)],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         preexec_fn=os.setsid)
        time.sleep(2)


def _cdp_alive():
    try:
        requests.get("http://127.0.0.1:%d/json/version" % CDP_PORT, timeout=2)
        return True
    except Exception:
        return False


def _start_chrome():
    _xvfb()
    profile = _cfg("PULT_PROFILE") or PROFILE
    start_url = _cfg("PULT_START_URL") or "https://yandex.ru/sprav/companies/"
    if not os.path.exists(profile):
        if _cfg("PULT_PROFILE"):
            os.makedirs(profile, exist_ok=True)  # чистый профиль, без чужих входов
        else:
            import shutil
            shutil.copytree(SRC_PROFILE, profile, ignore=shutil.ignore_patterns("Singleton*"))
    for f in ("SingletonLock", "SingletonSocket", "SingletonCookie"):
        p = os.path.join(profile, f)
        if os.path.exists(p):
            try:
                os.remove(p)
            except OSError:
                pass
    args = [CHROME, "--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu",
            "--user-data-dir=%s" % profile, "--remote-debugging-port=%d" % CDP_PORT,
            "--window-size=%d,%d" % (W, H), "--window-position=0,0", "--lang=ru-RU",
            "--no-first-run", "--no-default-browser-check", "--proxy-server=%s" % PROXY,
            start_url]
    proc = subprocess.Popen(args, env=dict(os.environ, DISPLAY=DISPLAY),
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            preexec_fn=os.setsid)
    _state["chrome_pid"] = proc.pid
    for _ in range(60):
        if _cdp_alive():
            return True
        time.sleep(0.5)
    return False


def _ws():
    if _state["ws"] is not None:
        return _state["ws"]
    if not _cdp_alive() and not _start_chrome():
        raise HTTPException(status_code=503, detail="браузер не поднялся")
    for _ in range(30):
        try:
            tabs = requests.get("http://127.0.0.1:%d/json/list" % CDP_PORT, timeout=2).json()
            pages = [t for t in tabs if t.get("type") == "page"]
            if pages:
                ws = websocket.create_connection(pages[0]["webSocketDebuggerUrl"],
                                                 timeout=60,
                                                 max_size=32 * 1024 * 1024)
                _state["ws"] = ws
                return ws
        except Exception:
            time.sleep(0.4)
    raise HTTPException(status_code=503, detail="нет вкладки Chrome")


def cdp(method, **params):
    with _lock:
        for attempt in (1, 2):
            try:
                ws = _ws()
                _state["id"] += 1
                mid = _state["id"]
                ws.send(json.dumps({"id": mid, "method": method, "params": params}))
                while True:
                    msg = json.loads(ws.recv())
                    if msg.get("id") == mid:
                        if "error" in msg:
                            raise RuntimeError(msg["error"])
                        return msg.get("result", {})
            except Exception:
                _state["ws"] = None
                if attempt == 2:
                    raise


def js(expr):
    r = cdp("Runtime.evaluate", expression=expr, returnByValue=True, userGesture=True)
    return r.get("result", {}).get("value")


# ---------------------------------------------------------------- страница
PAGE = """<!doctype html><html lang=ru><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1,maximum-scale=1">
<title>Браузер Иззи</title>
<style>
*{box-sizing:border-box}
body{margin:0;background:#111;color:#eee;font:15px/1.35 -apple-system,system-ui,sans-serif}
.bar{display:flex;gap:6px;padding:6px;background:#1c1c1e;position:sticky;top:0;z-index:5}
.bar input{flex:1;min-width:0;background:#2c2c2e;border:0;color:#eee;border-radius:8px;padding:9px 10px}
.bar button{background:#2c2c2e;border:0;color:#eee;border-radius:8px;padding:9px 11px;font-size:15px}
.wrap{position:relative;line-height:0}
.wrap img{width:100%;display:block;background:#000}
.dot{position:fixed;right:10px;top:52px;background:#0a0;border-radius:50%;width:9px;height:9px;opacity:.85}
.dot.off{background:#c00}
.keys{display:flex;gap:6px;padding:6px;flex-wrap:wrap;background:#1c1c1e}
.keys button{flex:1;min-width:64px;background:#2c2c2e;border:0;color:#eee;border-radius:8px;padding:11px 6px}
.msg{padding:6px 10px;color:#888;font-size:12px;line-height:1.2}
</style>
<div class=bar>
 <button onclick="act({kind:'back'})">←</button>
 <input id=url placeholder="адрес">
 <button onclick="act({kind:'goto',url:document.getElementById('url').value})">→</button>
 <button onclick="act({kind:'reload'})">⟲</button>
</div>
<div class=wrap><img id=v alt="экран"></div>
<div class=keys>
 <button onclick="act({kind:'key',key:'Enter'})">Enter</button>
 <button onclick="act({kind:'key',key:'Tab'})">Tab</button>
 <button onclick="act({kind:'key',key:'Escape'})">Esc</button>
 <button onclick="act({kind:'scroll',dy:-600})">▲</button>
 <button onclick="act({kind:'scroll',dy:600})">▼</button>
</div>
<div class=bar>
 <input id=txt placeholder="печатать текст" onkeydown="if(event.key==='Enter')sendText()">
 <button onclick="sendText()">Печатать</button>
</div>
<div class=msg id=msg></div>
<div class=dot id=dot></div>
<script>
const K = new URLSearchParams(location.search).get('k') || '';
const BASE = '/app/browser/';
const img = document.getElementById('v'), dot = document.getElementById('dot'),
      msg = document.getElementById('msg'), url = document.getElementById('url');
let busy = false, lastUrl = '';
async function act(body){
  body.k = K;
  try{
    const r = await fetch(BASE+'act',{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify(body)});
    const j = await r.json();
    msg.textContent = j.note || '';
    if(j.url && j.url !== lastUrl){ url.value = j.url; lastUrl = j.url; }
  }catch(e){ msg.textContent = 'сеть: '+e; }
  tick(true);
}
function sendText(){
  const t = document.getElementById('txt');
  if(!t.value) return;
  act({kind:'type', text:t.value});
  t.value='';
}
img.addEventListener('click', ev=>{
  const r = img.getBoundingClientRect();
  const x = Math.round((ev.clientX - r.left) * (img.naturalWidth / r.width));
  const y = Math.round((ev.clientY - r.top) * (img.naturalHeight / r.height));
  act({kind:'click', x, y});
});
async function tick(force){
  if(busy && !force) return;
  busy = true;
  try{
    const r = await fetch(BASE+'frame.jpg?k='+encodeURIComponent(K)+'&_='+Date.now());
    if(r.ok){
      const b = await r.blob();
      const old = img.src;
      img.src = URL.createObjectURL(b);
      if(old.startsWith('blob:')) URL.revokeObjectURL(old);
      dot.className = 'dot';
      const s = await (await fetch(BASE+'state?k='+encodeURIComponent(K))).json();
      if(s.url && s.url !== lastUrl && !document.activeElement.matches('input')){ url.value = s.url; lastUrl = s.url; }
    } else { dot.className='dot off'; }
  }catch(e){ dot.className='dot off'; }
  busy = false;
  setTimeout(tick, 700);
}
tick();
</script></html>"""


@router.get("/app/browser")
def page(k: str = ""):
    _check(k)
    return HTMLResponse(PAGE)


@router.get("/app/browser/frame.jpg")
def frame(request: Request):
    _check(request=request)
    r = cdp("Page.captureScreenshot", format="jpeg", quality=62,
            clip={"x": 0, "y": 0, "width": W, "height": H, "scale": 1})
    return Response(base64.b64decode(r["data"]), media_type="image/jpeg",
                    headers={"cache-control": "no-store"})


@router.get("/app/browser/state")
def state(request: Request):
    _check(request=request)
    return {"url": js("location.href") or "", "title": js("document.title") or ""}


@router.post("/app/browser/act")
async def act(request: Request):
    body = await request.json()
    _check(body.get("k"), request)
    kind = body.get("kind")
    note = ""

    if kind == "click":
        x, y = float(body.get("x", 0)), float(body.get("y", 0))
        for t in ("mousePressed", "mouseReleased"):
            cdp("Input.dispatchMouseEvent", type=t, x=x, y=y, button="left", clickCount=1)
        note = "клик %d,%d" % (x, y)
    elif kind == "type":
        cdp("Input.insertText", text=str(body.get("text", "")))
        note = "напечатал %d симв." % len(body.get("text", ""))
    elif kind == "key":
        key = body.get("key", "Enter")
        codes = {"Enter": 13, "Tab": 9, "Escape": 27, "Backspace": 8}
        cdp("Input.dispatchKeyEvent", type="keyDown", key=key,
            windowsVirtualKeyCode=codes.get(key, 13))
        cdp("Input.dispatchKeyEvent", type="keyUp", key=key,
            windowsVirtualKeyCode=codes.get(key, 13))
        note = "клавиша " + key
    elif kind == "scroll":
        cdp("Input.dispatchMouseEvent", type="mouseWheel", x=W // 2, y=H // 2,
            deltaX=0, deltaY=float(body.get("dy", 600)))
        note = "прокрутил"
    elif kind == "goto":
        cdp("Page.navigate", url=str(body.get("url", "")))
        time.sleep(1.2)
        note = "перешёл"
    elif kind == "back":
        js("history.back()")
        time.sleep(1.2)
        note = "назад"
    elif kind == "reload":
        cdp("Page.reload")
        time.sleep(1.2)
        note = "обновил"
    else:
        note = "неизвестное действие"

    return {"ok": True, "note": note, "url": js("location.href") or ""}
