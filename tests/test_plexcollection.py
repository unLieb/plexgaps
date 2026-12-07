import httpx

from app.plex import Plex
from app.plexcollection import MONTH, TITLE, sync

NOW = 1_800_000_000


class FakePlex:
    def __init__(self):
        self.cols = {}  # id -> (section, title, items)

    def sections(self):
        return [{"key": "1", "title": "Serien", "type": "show"}]

    def collections(self, section):
        return [{"ratingKey": k, "title": t} for k, (s, t, _) in self.cols.items() if s == section]

    def create_collection(self, section, title, keys):
        self.cols["99"] = (section, title, set(keys))
        return "99"

    def show_collection_items(self, cid):
        pass

    def collection_items(self, cid):
        return [{"ratingKey": k} for k in self.cols[cid][2]]

    def add_to_collection(self, cid, keys):
        self.cols[cid][2].update(keys)

    def remove_from_collection(self, cid, key):
        self.cols[cid][2].remove(key)

    def delete_collection(self, cid):
        del self.cols[cid]


def show(key, watched=1, age_months=1):
    return {"key": f"tv:{key}", "rating_key": key, "library": "1", "watched": watched,
            "last_viewed": NOW - age_months * MONTH}


def run(plex, shows, tracked, ignored=(), enabled=True, months=6):
    results = {"tv_sections": ["1"], "tv": shows}
    return sync(plex, results, set(ignored), tracked, lambda t: None, enabled, months, NOW)


def test_create_update_and_remove():
    plex, tracked = FakePlex(), {}
    shows = [show("10"), show("11"), show("12", watched=0), show("13", age_months=12)]
    assert run(plex, shows, tracked) == (2, 1, [])
    assert plex.cols["99"] == ("1", TITLE, {"10", "11"})
    assert run(plex, shows, tracked, ignored={"tv:10"}, months=0) == (2, 1, [])
    assert plex.cols["99"][2] == {"11", "13"}
    run(plex, shows, tracked, enabled=False)
    assert plex.cols == {} and tracked == {}


def test_foreign_collection_is_never_touched():
    plex, tracked = FakePlex(), {}
    plex.cols["5"] = ("1", TITLE, {"77"})
    shows_count, _, errors = run(plex, [show("10")], tracked)
    assert shows_count == 0 and errors
    run(plex, [], tracked, enabled=False)
    assert plex.cols == {"5": ("1", TITLE, {"77"})}


def test_old_results_change_nothing():
    plex, tracked = FakePlex(), {"1": "99"}
    plex.cols["99"] = ("1", TITLE, {"10"})
    _, _, errors = sync(plex, {"tv": []}, set(), tracked, lambda t: None, True, 6, NOW)
    assert errors and plex.cols["99"][2] == {"10"}


def test_client_requests():
    seen = []

    def handler(request):
        seen.append((request.method, request.url.path, dict(request.url.params)))
        if request.url.path == "/identity":
            return httpx.Response(200, json={"MediaContainer": {"machineIdentifier": "abc"}})
        if request.method == "POST":
            return httpx.Response(200, json={"MediaContainer": {"Metadata": [{"ratingKey": "42"}]}})
        return httpx.Response(200)

    plex = Plex("http://plex", "t", transport=httpx.MockTransport(handler))
    assert plex.create_collection("1", TITLE, ["10", "11"]) == "42"
    plex.remove_from_collection("42", "10")
    plex.delete_collection("42")
    uri = "server://abc/com.plexapp.plugins.library/library/metadata/10,11"
    assert seen[1] == ("POST", "/library/collections",
                       {"type": "2", "title": TITLE, "smart": "0", "sectionId": "1", "uri": uri})
    assert [s[:2] for s in seen[2:]] == [("DELETE", "/library/metadata/42/items/10"),
                                         ("DELETE", "/library/metadata/42")]
