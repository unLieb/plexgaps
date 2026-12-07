"""Pflegt je Serienbibliothek eine Plex-Sammlung mit angefangenen Serien, denen Folgen fehlen.

Angefasst wird nur eine Sammlung, die PlexGaps selbst angelegt hat: ihre ID ist
gespeichert (tracked) UND sie heisst noch TITLE.
"""
import time

TITLE = "Angefangen: Folgen fehlen"
MONTH = 30.44 * 86400


def wanted_by_section(results, ignored, months, now=None):
    """{Bibliotheks-ID: {ratingKey, ...}} der Serien, die in die Sammlung gehoeren."""
    now = time.time() if now is None else now
    out = {str(k): set() for k in results["tv_sections"]}
    for show in results["tv"]:
        if show["key"] in ignored or not show.get("watched"):
            continue
        if months > 0 and (show.get("last_viewed") or 0) < now - months * MONTH:
            continue
        out.setdefault(str(show["library"]), set()).add(str(show["rating_key"]))
    return out


def sync(plex, results, ignored, tracked, save, enabled, months, now=None):
    """Gleicht die Sammlungen ab. Gibt (Anzahl Serien, Anzahl Sammlungen, Fehlerliste) zurueck."""
    if enabled:
        if "tv_sections" not in (results or {}):
            return 0, 0, ["Für die Sammlung ist zuerst ein neuer Scan nötig."]
        wanted = wanted_by_section(results, ignored, months, now)
    else:
        wanted = {}

    shows = collections = 0
    errors = []
    sections = {str(s["key"]): s.get("title", "") for s in plex.sections() if s.get("type") == "show"}
    for section in sorted(set(wanted) | set(tracked)):
        if section not in sections:  # Bibliothek gibt es nicht mehr
            tracked.pop(section, None)
            save(tracked)
            continue
        try:
            count = _sync_section(plex, section, wanted.get(section, set()), tracked, save)
            shows += count
            collections += 1 if count else 0
        except Exception as e:
            errors.append(f"{sections[section]}: {e}")
    return shows, collections, errors


def _sync_section(plex, section, wanted, tracked, save):
    existing = {str(c["ratingKey"]): c.get("title") for c in plex.collections(section)}
    own = tracked.get(section)
    if own and existing.get(own) != TITLE:  # geloescht oder umbenannt: nicht mehr unsere
        tracked.pop(section)
        save(tracked)
        own = None

    if not wanted:
        if own:
            plex.delete_collection(own)
            tracked.pop(section)
            save(tracked)
        return 0

    if not own:
        if TITLE in existing.values():
            raise RuntimeError(
                f"Eine Sammlung „{TITLE}“ gibt es schon, sie stammt aber nicht von PlexGaps. "
                "Bitte in Plex umbenennen oder löschen."
            )
        own = plex.create_collection(section, TITLE, sorted(wanted))
        tracked[section] = own
        save(tracked)
        # Serien sollen zusaetzlich normal in der Bibliothek sichtbar bleiben
        plex.show_collection_items(own)
        return len(wanted)

    current = {str(i["ratingKey"]) for i in plex.collection_items(own)}
    if wanted - current:
        plex.add_to_collection(own, sorted(wanted - current))
    for rating_key in sorted(current - wanted):
        plex.remove_from_collection(own, rating_key)
    return len(wanted)
