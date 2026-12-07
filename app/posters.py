"""Setzt ein Banner "n Folgen fehlen" auf das Plex-Poster und nimmt es wieder weg.

Vor jeder Aenderung wird das Originalposter gesichert: seine Plex-ID in `tracked`
und das Bild selbst im Sicherungsordner. Ein Banner wird nie als Original uebernommen.
"""
import io
import time

from PIL import Image, ImageDraw, ImageFont

from .plexcollection import MONTH

WIDTH = 1000  # Pixel, auf diese Breite wird das Poster gebracht
RED = (200, 30, 30)


def banner(image_bytes, count):
    img = Image.open(io.BytesIO(image_bytes)).convert("RGB")
    img = img.resize((WIDTH, round(img.height * WIDTH / img.width)), Image.LANCZOS)
    text = "1 FOLGE FEHLT" if count == 1 else f"{count} FOLGEN FEHLEN"
    height = WIDTH * 14 // 100
    top = img.height - height - WIDTH * 4 // 100  # unten bleibt Platz fuer Plex' Fortschrittsbalken
    draw = ImageDraw.Draw(img)
    draw.rectangle([0, top, WIDTH, top + height], fill=RED)
    font = ImageFont.load_default(size=WIDTH * 8 // 100)
    draw.text((WIDTH / 2, top + height / 2), text, font=font, fill="white", anchor="mm",
              stroke_width=1, stroke_fill="white")
    out = io.BytesIO()
    img.save(out, "JPEG", quality=92)
    return out.getvalue()


def wanted_shows(results, ignored, months, now=None):
    """{ratingKey: Anzahl fehlender Folgen} der Serien, die ein Banner bekommen."""
    now = time.time() if now is None else now
    return {
        str(s["rating_key"]): len(s["missing"])
        for s in results["tv"]
        if s["key"] not in ignored and s.get("watched")
        and (months <= 0 or (s.get("last_viewed") or 0) >= now - months * MONTH)
    }


def sync(plex, results, ignored, tracked, save, backup_dir, enabled, months, now=None):
    """Gleicht die Poster ab. Gibt (Anzahl Poster mit Banner, Fehlerliste) zurueck."""
    if enabled:
        if "tv_sections" not in (results or {}):
            return 0, ["Für die Poster ist zuerst ein neuer Scan nötig."]
        wanted = wanted_shows(results, ignored, months, now)
    else:
        wanted = {}

    errors = []
    titles = {str(s.get("rating_key")): s.get("title") for s in (results or {}).get("tv", [])}
    for key in sorted(set(wanted) | set(tracked)):
        try:
            if key in wanted:
                _apply(plex, key, wanted[key], tracked, save, backup_dir)
            else:
                _restore(plex, key, tracked, save, backup_dir)
        except Exception as e:
            errors.append(f"{titles.get(key) or key}: {e}")
    return sum(1 for r in tracked.values() if r.get("banner")), errors


def _apply(plex, key, count, tracked, save, backup_dir):
    item = plex.metadata(key)
    if item is None:  # Serie gibt es in Plex nicht mehr
        _forget(key, tracked, save, backup_dir)
        return
    backup = backup_dir / f"{key}.img"
    record = tracked.get(key)
    selected = plex.selected_poster(key)

    if record and record.get("banner"):
        if selected == record["banner"]:
            if record["count"] == count:
                return
        else:  # Poster wurde inzwischen in Plex geaendert: das ist das neue Original
            _forget(key, tracked, save, backup_dir)
            record = None
    elif record:  # beim letzten Mal abgebrochen: erst zuruecksetzen
        _put_back(plex, key, record, backup)
        selected = plex.selected_poster(key)
        item = plex.metadata(key)

    if not record or not record.get("banner"):
        original = plex.image(item["thumb"])
        backup_dir.mkdir(parents=True, exist_ok=True)
        backup.write_bytes(original)
        locked = any(f.get("name") == "thumb" and f.get("locked") for f in item.get("Field", []))
        record = {"original": selected, "locked": locked}

    image = banner(backup.read_bytes(), count)
    tracked[key] = {**record, "banner": None, "count": count}
    save(tracked)
    plex.upload_poster(key, image)
    uploaded = plex.selected_poster(key)
    if not uploaded or uploaded == record["original"]:
        raise RuntimeError("Plex hat das neue Poster nicht übernommen")
    tracked[key]["banner"] = uploaded
    save(tracked)


def _restore(plex, key, tracked, save, backup_dir):
    record = tracked[key]
    if plex.metadata(key) is not None:
        # hat der Benutzer selbst ein anderes Poster gewaehlt, bleibt es
        if not record.get("banner") or plex.selected_poster(key) == record["banner"]:
            _put_back(plex, key, record, backup_dir / f"{key}.img")
    _forget(key, tracked, save, backup_dir)


def _put_back(plex, key, record, backup):
    original = record.get("original")
    if original:
        try:
            plex.select_poster(key, original)
        except Exception:
            pass  # dann unten die Sicherung hochladen
    if not original or plex.selected_poster(key) != original:
        plex.upload_poster(key, backup.read_bytes())
    if not record.get("locked"):
        plex.unlock_poster(key)


def _forget(key, tracked, save, backup_dir):
    tracked.pop(key, None)
    save(tracked)
    (backup_dir / f"{key}.img").unlink(missing_ok=True)
