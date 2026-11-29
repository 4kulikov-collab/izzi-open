"""Наполнение кеша из наших инспекций (famtrip) — реальные данные, где есть."""
import json, os, glob
import core

BASE_FT = "/opt/hermes-izzi/knowledge/famtrip"

def parse_front(path):
    s = open(path, encoding="utf-8").read()
    if not s.startswith("---"):
        return {}
    fm = s.split("---")[1]
    d = {}
    for line in fm.splitlines():
        if ":" in line and not line.startswith(" "):
            k, v = line.split(":", 1)
            d[k.strip()] = v.strip()
    return d

def main():
    core.init()
    for tid in ("travelhub63", "turmarket", "pegas-turkey", "funsun-turkey"):
        core.ensure_tenant(tid)

    cards = glob.glob(os.path.join(BASE_FT, "*/*/*/card.md"))
    demo_prices = {"voyage-kundu": 148900, "ajman-saray": 289400}
    for card in cards:
        slug = os.path.basename(os.path.dirname(card))
        fm = parse_front(card)
        media_dir = os.path.join(os.path.dirname(card), "media")
        import shutil
        photos = []
        for src in sorted(glob.glob(os.path.join(media_dir, "*.jpg")))[:3]:
            dst_name = f"{slug}-{os.path.basename(src)}"
            dst = os.path.join("/opt/hermes-izzi/platform/static/img", dst_name)
            if os.path.exists(src) and not os.path.exists(dst):
                shutil.copyfile(src, dst)
            photos.append(f"/static/img/{dst_name}")
        for tid in ("travelhub63", "turmarket"):
            hid = core.upsert_hotel(tid, slug, fm.get("hotel", slug), fm.get("country", ""),
                                    fm.get("region", ""), official_name_checked=1,
                                    famtrip_card=card, media=json.dumps(photos, ensure_ascii=False))
            price = demo_prices.get(slug)
            if price:
                core.add_observation(tid, hid, "Coral Travel", price, nights=10, meal="Всё включено",
                                     source="demo-seed")
                # немного истории, чтобы была видна динамика
                for delta, days in ((4, 3), (-3, 1)):
                    core.add_observation(tid, hid, "Coral Travel", int(price*(1+delta/100)), nights=10,
                                         meal="Всё включено", source="demo-seed")
    print("кеш наполнен")

if __name__ == "__main__":
    main()
