import hashlib
import io

import httpx
from PIL import Image

from app.plex import Plex
from app.posters import sync

NOW = 1_800_000_000


def jpeg(color):
    out = io.BytesIO()
    Image.new("RGB", (400, 600), color).save(out, "JPEG")
    return out.getvalue()


class FakePlex:
    def __init__(self):
        self.images = {"agent://orig": jpeg("blue")}
        self.selected = "agent://orig"
        self.locked = False
        self.uploads = 0

    def metadata(self, key):
        fields = [{"name": "thumb", "locked": True}] if self.locked else []
        return {"thumb": self.selected, "Field": fields}

    def image(self, path):
        return self.images[path]

    def selected_poster(self, key):
        return self.selected

    def upload_poster(self, key, data):
        self.selected = "upload://" + hashlib.sha1(data).hexdigest()
        self.images[self.selected] = data
        self.locked = True
        self.uploads += 1

    def select_poster(self, key, poster):
        self.selected = poster

    def unlock_poster(self, key):
        self.locked = False


def run(plex, tracked, tmp_path, missing=3, enabled=True):
    results = {"tv_sections": ["1"], "tv": [{
        "key": "tv:1", "rating_key": "10", "title": "A", "watched": 2,
        "last_viewed": NOW, "missing": [{}] * missing}]}
    return sync(plex, results, set(), tracked, lambda t: None, tmp_path, enabled, 6, NOW)


def test_apply_update_and_restore(tmp_path):
    plex, tracked = FakePlex(), {}
    assert run(plex, tracked, tmp_path) == (1, [])
    first = plex.selected
    assert first.startswith("upload://")
    run(plex, tracked, tmp_path)
    assert plex.uploads == 1  # unveraendert: kein neuer Upload
    run(plex, tracked, tmp_path, missing=2)
    assert plex.selected != first and tracked["10"]["original"] == "agent://orig"
    assert run(plex, tracked, tmp_path, enabled=False) == (0, [])
    assert plex.selected == "agent://orig" and not plex.locked and tracked == {}
    assert not (tmp_path / "10.img").exists()


def test_user_changed_poster_is_kept(tmp_path):
    plex, tracked = FakePlex(), {}
    run(plex, tracked, tmp_path)
    plex.images["upload://mine"] = jpeg("green")
    plex.selected = "upload://mine"
    run(plex, tracked, tmp_path, enabled=False)
    assert plex.selected == "upload://mine"


def test_backup_used_if_original_cannot_be_selected(tmp_path):
    plex, tracked = FakePlex(), {}
    run(plex, tracked, tmp_path)

    def fail(key, poster):
        raise RuntimeError("weg")

    plex.select_poster = fail
    run(plex, tracked, tmp_path, enabled=False)
    assert plex.images[plex.selected] == plex.images["agent://orig"]


def test_interrupted_upload_never_stacks_banners(tmp_path):
    plex, tracked = FakePlex(), {}
    run(plex, tracked, tmp_path)
    tracked["10"]["banner"] = None  # Absturz zwischen Upload und Speichern
    run(plex, tracked, tmp_path)
    assert tracked["10"]["original"] == "agent://orig"
    assert (tmp_path / "10.img").read_bytes() == plex.images["agent://orig"]


def test_client_requests():
    seen = []

    def handler(request):
        seen.append((request.method, request.url.path, dict(request.url.params), request.content))
        return httpx.Response(200)

    plex = Plex("http://plex", "t", transport=httpx.MockTransport(handler))
    plex.upload_poster("10", b"img")
    plex.select_poster("10", "upload://posters/x")
    plex.unlock_poster("10")
    assert seen == [
        ("POST", "/library/metadata/10/posters", {}, b"img"),
        ("PUT", "/library/metadata/10/poster", {"url": "upload://posters/x"}, b""),
        ("PUT", "/library/metadata/10", {"thumb.locked": "0"}, b""),
    ]
