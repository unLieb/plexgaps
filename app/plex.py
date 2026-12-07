import re

import httpx

LEGACY_AGENT = re.compile(r"agents\.(themoviedb|thetvdb|imdb)://([^/?]+)")
LEGACY_NAMES = {"themoviedb": "tmdb", "thetvdb": "tvdb", "imdb": "imdb"}


def parse_guids(item):
    """Return {'tmdb': ..., 'tvdb': ..., 'imdb': ...} for a Plex metadata item."""
    ids = {}
    for g in item.get("Guid") or []:
        src, _, val = g.get("id", "").partition("://")
        if src in ("tmdb", "tvdb", "imdb") and val:
            ids[src] = val
    m = LEGACY_AGENT.search(item.get("guid", ""))
    if m:
        ids.setdefault(LEGACY_NAMES[m.group(1)], m.group(2))
    return ids


class Plex:
    def __init__(self, url, token, transport=None):
        self.http = httpx.Client(
            base_url=url.rstrip("/"),
            headers={"X-Plex-Token": token, "Accept": "application/json"},
            timeout=60,
            transport=transport,
        )

    def _container(self, path, **params):
        r = self.http.get(path, params=params)
        r.raise_for_status()
        return r.json().get("MediaContainer", {})

    def sections(self):
        return self._container("/library/sections").get("Directory", [])

    def items(self, section_key):
        return self._container(
            f"/library/sections/{section_key}/all", includeGuids=1
        ).get("Metadata", [])

    def episodes(self, rating_key):
        return self._container(f"/library/metadata/{rating_key}/allLeaves").get(
            "Metadata", []
        )

    def _send(self, method, path, **params):
        r = self.http.request(method, path, params=params)
        r.raise_for_status()
        return r

    def _uri(self, rating_keys):
        machine = self._container("/identity")["machineIdentifier"]
        return (f"server://{machine}/com.plexapp.plugins.library/library/metadata/"
                + ",".join(rating_keys))

    def collections(self, section_key):
        return self._container(f"/library/sections/{section_key}/all", type=18).get("Metadata", [])

    def collection_items(self, collection_key):
        return self._container(f"/library/metadata/{collection_key}/children").get("Metadata", [])

    def create_collection(self, section_key, title, rating_keys):
        r = self._send("POST", "/library/collections", type=2, title=title, smart=0,
                       sectionId=section_key, uri=self._uri(rating_keys))
        return str(r.json()["MediaContainer"]["Metadata"][0]["ratingKey"])

    def show_collection_items(self, collection_key):
        self._send("PUT", f"/library/metadata/{collection_key}/prefs", collectionMode=2)

    def add_to_collection(self, collection_key, rating_keys):
        self._send("PUT", f"/library/metadata/{collection_key}/items", uri=self._uri(rating_keys))

    def remove_from_collection(self, collection_key, rating_key):
        self._send("DELETE", f"/library/metadata/{collection_key}/items/{rating_key}")

    def delete_collection(self, collection_key):
        # loescht nur die Sammlung, nicht die Serien darin
        self._send("DELETE", f"/library/metadata/{collection_key}")

    def metadata(self, rating_key):
        r = self.http.get(f"/library/metadata/{rating_key}")
        if r.status_code == 404:
            return None
        r.raise_for_status()
        found = r.json().get("MediaContainer", {}).get("Metadata", [])
        return found[0] if found else None

    def image(self, path):
        return self._send("GET", path).content

    def selected_poster(self, rating_key):
        for p in self._container(f"/library/metadata/{rating_key}/posters").get("Metadata", []):
            if p.get("selected"):
                return p.get("ratingKey")
        return None

    def upload_poster(self, rating_key, data):
        r = self.http.post(f"/library/metadata/{rating_key}/posters", content=data)
        r.raise_for_status()

    def select_poster(self, rating_key, poster):
        self._send("PUT", f"/library/metadata/{rating_key}/poster", url=poster)

    def unlock_poster(self, rating_key):
        self._send("PUT", f"/library/metadata/{rating_key}", **{"thumb.locked": 0})
