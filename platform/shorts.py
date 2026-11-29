"""Индекс шортсов: видео из отелей для карточек (задача T019).

Источник данных — индекс shorts.json, который готовит T018:
  outbox/media/shorts/<имя>/<файлы>
  outbox/media/shorts/shorts.json

Формат записи индекса (ключи принимаются и по-русски, и по-английски):
  {
    "clips": [
      {
        "имя": "video_d9ff45571618",          // name
        "длительность": 6.0,                   // duration
        "отель": "Ajman Saray",                // hotel — может быть пустым
        "hotel_slug": "ajman-saray",           // необязательно
        "папка": "video_d9ff45571618",         // folder, если файлы в подпапке
        "файлы": {"bright": "…-clean.mp4", "soft": "…-soft.mp4"},
        "постер": "…-clean-poster.jpg"
      }
    ]
  }
Вместо объекта допускается просто список записей; вместо «файлы» — список
(первый = bright, второй = soft) или одна строка.

Правила:
  * нет индекса или записи — карточка собирается без видео, страница не падает;
  * видео НЕ грузится при открытии страницы: в разметке только постер,
    у <video> стоит preload="none" и адрес лежит в data-src, а не в src;
  * файл подставляется и запускается по клику (PLAY_JS);
  * отель не выдумываем: привязка идёт по hotel_slug/названию отеля из индекса
    либо по явному полю "shorts" в кампании.
"""
import html
import json
import os

BASE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.environ.get("PLATFORM_SHORTS_DIR") or "/opt/hermes-izzi/outbox/media/shorts"
INDEX = os.environ.get("PLATFORM_SHORTS_INDEX") or os.path.join(ROOT, "shorts.json")
URL_PREFIX = "/shorts"

# профили ролика: «яркий» стиль берёт bright, премиальный — soft
PROFILE = {"bright": "bright", "soft3d": "bright", "premium": "soft"}

BLOCK_CSS = """
.vblock{margin:14px 0 0;width:100%;max-width:240px;min-width:0}
.vframe{position:relative;width:100%;aspect-ratio:9/16;max-height:70vh;border-radius:14px;overflow:hidden;background:#0d1117}
.vframe video{display:block;width:100%;height:100%;object-fit:cover;background:#000}
.vplay{position:absolute;inset:0;width:100%;height:100%;border:0;background:rgba(8,14,20,.22);
       display:flex;flex-direction:column;align-items:center;justify-content:center;gap:9px;
       color:#fff;font:600 12px/1 -apple-system,"Segoe UI",Roboto,Helvetica,Arial,sans-serif;
       letter-spacing:.02em;cursor:pointer;padding:0}
.vplay i{display:flex;align-items:center;justify-content:center;width:46px;height:46px;border-radius:50%;
         background:rgba(255,255,255,.94);color:#111418;font-style:normal;font-size:15px;padding-left:3px}
.vblock.loaded .vplay{display:none}
.vblock figcaption{margin-top:7px;font-size:11.5px;color:#77879a;line-height:1.3}
"""

PLAY_JS = """<script>
document.addEventListener('click',function(e){var b=e.target.closest('.vplay');if(!b)return;
var f=b.parentNode,v=f&&f.querySelector('video');if(!v)return;e.preventDefault();
if(v.dataset.src&&!v.getAttribute('src')){v.setAttribute('src',v.dataset.src);v.load();}
v.controls=true;var p=v.play&&v.play();if(p&&p.catch)p.catch(function(){});
var box=b.closest('.vblock');if(box)box.classList.add('loaded');b.disabled=true;});
</script>"""


def _first(d, *keys, default=""):
    for k in keys:
        v = d.get(k)
        if v not in (None, ""):
            return v
    return default


def _norm_files(raw, folder):
    """Файлы и постеры по профилям.

    Принимает и простую форму {"bright": "a.mp4"}, и форму T018
    {"bright": {"файл": "a.mp4", "постер": "a.jpg"}}.
    """
    files, posters = {}, {}

    def put(key, value, extra=None):
        if isinstance(extra, dict):
            fn = _first(extra, "файл", "file", "путь", "path", "video")
            if isinstance(fn, str) and fn.strip():
                files[key] = _join(folder, fn.strip())
            ps = _first(extra, "постер", "poster")
            if isinstance(ps, str) and ps.strip():
                posters[key] = _join(folder, ps.strip())
        if isinstance(value, str) and value.strip():
            files[key] = _join(folder, value.strip())

    if isinstance(raw, dict):
        for k, v in raw.items():
            key = str(k).strip().lower()
            if isinstance(v, dict):
                put(key, None, v)
            else:
                put(key, v)
    elif isinstance(raw, list):
        names = ["bright", "soft"]
        for i, v in enumerate(raw[:2]):
            if isinstance(v, dict):
                put(names[i], None, v)
            else:
                put(names[i], v)
    elif isinstance(raw, str) and raw.strip():
        put("bright", raw.strip())
    return files, posters


def _join(folder, value):
    return os.path.join(folder, value) if folder and not _is_url(value) else value


def _is_url(s):
    return s.startswith(("http://", "https://", "/"))


def _norm_entry(raw):
    if not isinstance(raw, dict):
        return None
    name = str(_first(raw, "имя", "name", "id")).strip()
    files_raw = raw.get("файлы", raw.get("files"))
    folder = str(_first(raw, "папка", "folder", default=name)).strip()
    files, posters = _norm_files(files_raw, folder)
    if not files:
        one = _first(raw, "видео", "video", "файл", "file")
        if isinstance(one, str) and one.strip():
            files = {"bright": _join(folder, one.strip())}
    if not files or not name:
        return None
    poster = _first(raw, "постер", "poster")
    if poster:
        posters["bright"] = _join(folder, str(poster).strip())
    try:
        duration = float(_first(raw, "длительность", "duration", default=0) or 0)
    except (TypeError, ValueError):
        duration = 0.0
    return {
        "name": name,
        "duration": duration,
        "hotel": str(_first(raw, "отель", "hotel")).strip().lower(),
        "hotel_slug": str(_first(raw, "hotel_slug", "слаг", "slug")).strip().lower(),
        "files": files,
        "posters": posters,
        "note": str(_first(raw, "заметка", "note")).strip(),
    }


def load(path=None):
    """Читает индекс. Нет файла или он битый — пустой список, без исключений."""
    path = path or INDEX
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return []
    if isinstance(data, dict):
        raw = data.get("clips") or data.get("shorts") or data.get("ролики") or []
    else:
        raw = data
    if not isinstance(raw, list):
        return []
    out = []
    for item in raw:
        e = _norm_entry(item)
        if e:
            out.append(e)
    return out


def _url(path_val, root=None):
    """Путь файла -> URL, который отдаёт платформа. Вне корня индекса — пусто."""
    if not path_val:
        return ""
    if path_val.startswith(("http://", "https://")):
        return path_val
    if path_val.startswith("/"):
        return path_val
    root = os.path.abspath(root or ROOT)
    full = os.path.abspath(os.path.join(root, path_val))
    if not full.startswith(root + os.sep):
        return ""
    rel = os.path.relpath(full, root).replace(os.sep, "/")
    return f"{URL_PREFIX}/{rel}"


def pick(hotel, style="bright", index=None):
    """Ролик для отеля: явное поле кампании shorts/video или совпадение из индекса."""
    entries = load() if index is None else index
    if not entries:
        return None
    want_name = str(hotel.get("shorts") or hotel.get("video") or "").strip()
    slug = str(hotel.get("slug") or "").strip().lower()
    name = str(hotel.get("name") or "").strip().lower()
    entry = None
    if want_name:
        entry = next((e for e in entries if e["name"] == want_name), None)
    if entry is None:
        entry = next((e for e in entries if e["hotel_slug"] and e["hotel_slug"] == slug), None)
    if entry is None and name:
        entry = next((e for e in entries if e["hotel"] and e["hotel"] == name), None)
    if entry is None:
        return None
    profile = PROFILE.get(style, "bright")
    src = entry["files"].get(profile) or entry["files"].get("bright") or next(iter(entry["files"].values()))
    video = _url(src)
    if not video:
        return None
    posters = entry.get("posters") or {}
    poster = (posters.get(profile) or posters.get("bright")
              or next((p for p in posters.values() if p), ""))
    return {"video": video, "poster": _url(poster), "duration": entry["duration"],
            "name": entry["name"]}


def block(hotel, style="bright", index=None):
    """HTML блока «видео из отеля»; пустая строка, если ролика нет."""
    v = pick(hotel, style, index)
    if not v:
        return ""
    cap = "Видео из отеля"
    if v["duration"]:
        cap += f" · {round(v['duration'])} с"
    poster = (f' poster="{html.escape(v["poster"], quote=True)}"' if v["poster"] else "")
    return (
        '<figure class="vblock">'
        '<div class="vframe">'
        f'<video class="vmedia" preload="none"{poster} playsinline muted '
        f'data-src="{html.escape(v["video"], quote=True)}"></video>'
        f'<button type="button" class="vplay" aria-label="Смотреть видео из отеля {html.escape(hotel.get("name") or "", quote=True)}">'
        '<i>▶</i><span>Смотреть видео</span></button>'
        '</div>'
        f'<figcaption>{html.escape(cap)}</figcaption>'
        '</figure>'
    )
