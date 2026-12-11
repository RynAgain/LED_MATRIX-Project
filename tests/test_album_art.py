"""Album art slideshow: iTunes matching, disk cache, transitions and the show loop."""

import json
import random
from unittest.mock import MagicMock, create_autospec

import pytest
import requests
from PIL import Image

import src.display.album_art as aa
from src.display.album_art import covers, transitions
from src.simulator.matrix import RGBMatrix

SIZE = covers.SIZE


def solid(color):
    return Image.new("RGB", (SIZE, SIZE), color)


RED, BLUE, GREEN = solid((200, 0, 0)), solid((0, 0, 200)), solid((0, 200, 0))


def album(name, artist="Someone", tracks=10, art="https://x/100x100bb.jpg", artist_id=None):
    return {"wrapperType": "collection", "collectionName": name, "artistName": artist,
            "artistId": artist_id, "trackCount": tracks, "artworkUrl100": art}


class Resp:
    def __init__(self, payload=None, content=b"", status=200):
        self._payload, self.content, self.status_code = payload, content, status

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(str(self.status_code))


def png_bytes(color, size=600):
    import io
    buf = io.BytesIO()
    Image.new("RGB", (size, size), color).save(buf, "PNG")
    return buf.getvalue()


@pytest.fixture
def cache(tmp_path, monkeypatch):
    monkeypatch.setattr(covers, "CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setattr(covers, "_last_search", 0.0)
    monkeypatch.setattr(covers.time, "sleep", lambda _s: None)
    return tmp_path / "cache"


@pytest.fixture
def itunes(monkeypatch):
    """Fake iTunes: album/artist search and artist lookup; artwork is a red PNG."""
    calls = []
    state = {"results": [album("Abbey Road", "The Beatles")], "artists": [], "lookup": {},
             "fail": None, "calls": calls}

    def get(url, params=None, timeout=None):
        calls.append((url, params))
        if state["fail"]:
            raise state["fail"]
        if url == covers.SEARCH_URL:
            key = "results" if params["entity"] == "album" else "artists"
            return Resp({"results": state[key]})
        if url == covers.LOOKUP_URL:
            return Resp({"results": [{"wrapperType": "artist"}] + state["lookup"].get(params["id"], [])})
        return Resp(content=png_bytes((220, 10, 10)))

    monkeypatch.setattr(covers.requests, "get", get)
    return state


def art_urls(calls):
    return [url for url, _ in calls if url not in (covers.SEARCH_URL, covers.LOOKUP_URL)]


# --- matching -----------------------------------------------------------------

def test_tokens_fold_accents_and_case():
    assert covers.tokens("DeBí TiRAR MáS FOToS!") == ["debi", "tirar", "mas", "fotos"]


def test_best_match_prefers_most_shared_words():
    results = [album("Crystal Castles"), album("Crystal Castles (II)")]
    assert covers.best_match("crystal castles II", results)["collectionName"] == "Crystal Castles (II)"


def test_best_match_keeps_itunes_order_on_ties():
    results = [album("Abbey Road", "The Beatles"), album("Abbey Road (Remaster)", "The Beatles")]
    assert covers.best_match("abbey road beatles", results) is results[0]


def test_best_match_prefers_full_album_over_single():
    results = [album("Dark Side of the Moon - Single", "Jacob", tracks=1),
               album("The Dark Side of the Moon", "Pink Floyd", tracks=10)]
    assert covers.best_match("dark side of the moon", results)["artistName"] == "Pink Floyd"


def test_best_match_ignores_results_without_art_or_shared_words():
    assert covers.best_match("ok computer", [album("OK Computer", art="")]) is None
    assert covers.best_match("ok computer", [album("Thriller", "Michael Jackson")]) is None
    assert covers.best_match("ok computer", []) is None


def test_best_match_penalises_extra_words():
    results = [album("Currents B-Sides & Remixes - EP", "Tame Impala", tracks=5),
               album("Currents", "Tame Impala", tracks=13)]
    assert covers.best_match("currents tame impala", results)["collectionName"] == "Currents"


@pytest.mark.parametrize("artist, named", [
    ("The Beatles", True), ("Tyler, The Creator", True), ("AC/DC", True),
    ("Piano Tribute Players", False), ("The", False), ("", False)])
def test_names_artist(artist, named):
    assert covers.names_artist("abbey road beatles tyler creator back in black ac dc", artist) is named


def test_real_album_is_found_through_the_named_artist(cache, itunes):
    itunes["results"] = [album("Piano Tribute to Nirvana: Nevermind", "Piano Tribute Players", artist_id=9)]
    itunes["artists"] = [{"artistName": "Nirvana", "artistId": 7}, {"artistName": "Nirvana (UK)", "artistId": 8}]
    itunes["lookup"] = {7: [album("Nevermind", "Nirvana", artist_id=7, art="https://real/100x100bb.jpg")]}
    assert covers.load_cover("nevermind nirvana") is not None
    looked_up = [p["id"] for url, p in itunes["calls"] if url == covers.LOOKUP_URL]
    assert looked_up == [7]
    assert art_urls(itunes["calls"]) == ["https://real/600x600bb.jpg"]


def test_artist_search_falls_back_to_the_last_words(cache, itunes, monkeypatch):
    queries = []
    real_get = covers.requests.get

    def get(url, params=None, timeout=None):
        if url == covers.SEARCH_URL and params["entity"] == "musicArtist":
            queries.append(params["term"])
            itunes["artists"] = ([{"artistName": "Bad Bunny", "artistId": 3}]
                                 if params["term"] == "bad bunny" else [])
        return real_get(url, params=params, timeout=timeout)

    monkeypatch.setattr(covers.requests, "get", get)
    itunes["results"] = []
    itunes["lookup"] = {3: [album("DeBÍ TiRAR MáS FOToS", "Bad Bunny", artist_id=3)]}
    assert covers.load_cover("debi tirar mas fotos bad bunny") is not None
    assert queries == ["debi tirar mas fotos bad bunny", "fotos bad bunny", "bad bunny"]


def test_artist_lookups_are_capped():
    results = [album(f"A{i}", "Nirvana", artist_id=i) for i in range(1, 6)]
    assert covers.named_artists("nirvana", results) == list(range(1, covers.ARTIST_LOOKUPS + 1))


def test_cache_path_is_stable_and_distinct(cache):
    assert covers.cache_path("Kid A") == covers.cache_path("Kid A")
    assert covers.cache_path("kid a") != covers.cache_path("Kid A")
    assert covers.cache_path("???").startswith(str(cache))


# --- fetching and the cache -----------------------------------------------------

def test_load_cover_downloads_600px_art_and_caches_it(cache, itunes):
    img = covers.load_cover("abbey road beatles")
    assert img.size == (SIZE, SIZE) and img.mode == "RGB"
    assert img.getpixel((10, 10))[0] > 200
    searches = [p for url, p in itunes["calls"] if url == covers.SEARCH_URL]
    assert {p["entity"] for p in searches} == {"album", "musicArtist"}
    assert searches[0] == {"term": "abbey road beatles", "entity": "album", "limit": covers.SEARCH_LIMIT}
    assert art_urls(itunes["calls"]) == ["https://x/600x600bb.jpg"]
    with Image.open(covers.cache_path("abbey road beatles")) as saved:
        assert saved.size == (SIZE, SIZE)


def test_cached_cover_needs_no_network(cache, itunes):
    covers.load_cover("abbey road beatles")
    itunes["calls"].clear()
    itunes["fail"] = requests.ConnectionError("offline")
    assert covers.load_cover("abbey road beatles") is not None
    assert itunes["calls"] == []


@pytest.mark.parametrize("fail", [requests.ConnectionError("down"), requests.Timeout("slow"), ValueError("bad json")])
def test_network_failure_returns_none_and_caches_nothing(cache, itunes, fail):
    itunes["fail"] = fail
    assert covers.load_cover("kid a") is None
    assert not cache.exists() or not any(cache.iterdir())


def test_http_error_returns_none(cache, monkeypatch):
    monkeypatch.setattr(covers.requests, "get", lambda *a, **k: Resp(status=503))
    assert covers.load_cover("kid a") is None


def test_no_match_returns_none(cache, itunes):
    itunes["results"] = [album("Thriller", "Michael Jackson")]
    assert covers.load_cover("in rainbows radiohead") is None


def test_corrupt_cache_is_refetched(cache, itunes):
    path = covers.cache_path("abbey road beatles")
    cache.mkdir()
    with open(path, "wb") as f:
        f.write(b"not a png")
    assert covers.load_cover("abbey road beatles") is not None
    assert len(art_urls(itunes["calls"])) == 1


def test_unwritable_cache_still_shows_the_cover(cache, itunes, monkeypatch):
    def boom(*_a, **_k):
        raise PermissionError("read-only")

    monkeypatch.setattr(covers.os, "makedirs", boom)
    assert covers.load_cover("abbey road beatles") is not None


def test_searches_are_paced_for_the_itunes_rate_limit(cache, itunes, monkeypatch):
    clock = {"t": 1000.0}
    slept = []
    monkeypatch.setattr(covers.time, "monotonic", lambda: clock["t"])
    monkeypatch.setattr(covers.time, "sleep", lambda s: (slept.append(s), clock.update(t=clock["t"] + s)))
    covers.load_cover("kida")
    covers.load_cover("kida")
    assert sum(url in (covers.SEARCH_URL, covers.LOOKUP_URL) for url, _ in itunes["calls"]) == 4
    assert slept == [pytest.approx(covers.SEARCH_GAP)] * 3


# --- transitions ----------------------------------------------------------------

@pytest.mark.parametrize("name", sorted(transitions.TRANSITIONS))
def test_transitions_start_on_old_and_end_on_new(name):
    mix = transitions.make(name, RED, BLUE, random.Random(1))
    for t, want in ((0.0, RED), (1.0, BLUE)):
        frame = mix(t)
        assert frame.size == (SIZE, SIZE)
        assert list(frame.getdata()) == list(want.getdata()), (name, t)


@pytest.mark.parametrize("name", ["slide", "dissolve"])
def test_transitions_show_both_covers_midway(name):
    colors = set(transitions.make(name, RED, BLUE, random.Random(2))(0.5).getdata())
    assert RED.getpixel((0, 0)) in colors and BLUE.getpixel((0, 0)) in colors


def test_flip_is_dark_at_the_edges_midway():
    frame = transitions.make("flip", RED, BLUE, random.Random(3))(0.45)
    assert frame.getpixel((0, 32)) == (0, 0, 0) and frame.getpixel((32, 32)) == (200, 0, 0)


def test_mix_picks_a_real_transition():
    rng = random.Random(4)
    for _ in range(10):
        assert transitions.make(transitions.MIX, RED, BLUE, rng)(1.0).getpixel((5, 5)) == (0, 0, 200)


# --- config ---------------------------------------------------------------------

def write(tmp_path, data):
    path = tmp_path / "album_art.json"
    path.write_text(data if isinstance(data, str) else json.dumps(data))
    return str(path)


def test_config_reads_every_key(tmp_path):
    cfg = aa._load_config(write(tmp_path, {
        "search_terms": ["kid a"], "display_seconds": 7, "transition": "flip",
        "transition_seconds": 2, "shuffle": False}))
    assert cfg == {"search_terms": ["kid a"], "display_seconds": 7.0, "transition": "flip",
                   "transition_seconds": 2.0, "shuffle": False}


@pytest.mark.parametrize("raw", [None, "{not json", "[1, 2]"])
def test_config_falls_back_to_defaults(tmp_path, raw):
    path = str(tmp_path / "missing.json") if raw is None else write(tmp_path, raw)
    assert aa._load_config(path) == aa.DEFAULTS


def test_config_cleans_bad_values(tmp_path):
    cfg = aa._load_config(write(tmp_path, {
        "search_terms": ["  kid a ", "", 5, None], "display_seconds": "soon",
        "transition": "spin", "transition_seconds": 99}))
    assert cfg["search_terms"] == ["kid a"]
    assert cfg["display_seconds"] == aa.DEFAULTS["display_seconds"]
    assert cfg["transition"] == transitions.MIX
    assert cfg["transition_seconds"] == 5.0


def test_config_with_no_usable_terms_uses_default_terms(tmp_path):
    assert aa._load_config(write(tmp_path, {"search_terms": []}))["search_terms"] == aa.DEFAULTS["search_terms"]


def test_shipped_config_is_valid():
    cfg = aa._load_config()
    assert cfg["search_terms"] and cfg["transition"] in set(transitions.TRANSITIONS) | {transitions.MIX}


# --- loader ---------------------------------------------------------------------

def test_loader_keeps_order_and_skips_missing_covers():
    found = {"a": RED, "c": BLUE}
    loader = aa.Loader(["a", "b", "c"], load=found.get)
    loader.start()
    loader.join(5)
    assert loader.done and loader.count() == 2
    assert loader.get(0) is RED and loader.get(1) is BLUE and loader.get(2) is None


def test_loader_stops_between_terms():
    loader = aa.Loader(["a", "b", "c"], load=lambda t: loader.stop() or RED)
    loader.start()
    loader.join(5)
    assert loader.done and loader.count() == 1


def test_loader_is_done_even_if_loading_crashes():
    def bad(_term):
        raise RuntimeError("boom")

    loader = aa.Loader(["a"], load=bad)
    with pytest.raises(RuntimeError):
        loader._run()
    assert loader.done


# --- slideshow ------------------------------------------------------------------

class FakeLoader:
    def __init__(self, items=(), done=True):
        self.items, self.done = list(items), done

    def count(self):
        return len(self.items)

    def get(self, i):
        return self.items[i] if i < len(self.items) else None


def show(loader, transition="fade"):
    return aa.Slideshow(loader, display_seconds=10.0, transition=transition,
                        transition_seconds=1.0, rng=random.Random(0))


def test_record_spins_while_loading_and_says_no_art_when_nothing_loaded():
    loading = FakeLoader(done=False)
    s = show(loading)
    a, b = s.frame(0.0), s.frame(0.3)
    assert a.size == (SIZE, SIZE) and a.tobytes() != b.tobytes()
    loading.done = True
    assert s.frame(0.3).tobytes() != b.tobytes()
    assert aa.record_frame(0.3, aa.NO_ART).tobytes() == s.frame(0.3).tobytes()


def test_first_cover_shows_as_soon_as_it_lands():
    loader = FakeLoader(done=False)
    s = show(loader)
    s.frame(0.0)
    loader.items.append(RED)
    assert s.frame(5.0) is RED


def test_holds_each_cover_then_transitions_to_the_next():
    s = show(FakeLoader([RED, BLUE]))
    assert s.frame(0.0) is RED
    assert s.frame(9.9) is RED
    mid = s.frame(10.0)
    assert mid.getpixel((0, 0)) == (200, 0, 0)
    assert s.frame(10.5).getpixel((0, 0)) not in ((200, 0, 0), (0, 0, 200))
    assert s.frame(11.0) is BLUE
    assert s.frame(20.9) is BLUE
    s.frame(21.0)
    assert s.frame(22.0) is RED


def test_waits_on_the_current_cover_until_the_next_one_loads():
    loader = FakeLoader([RED], done=False)
    s = show(loader)
    s.frame(0.0)
    assert s.frame(30.0) is RED
    loader.items.append(GREEN)
    s.frame(31.0)
    assert s.frame(32.0) is GREEN


def test_single_cover_stays_put():
    s = show(FakeLoader([RED]))
    for t in (0.0, 15.0, 45.0):
        assert s.frame(t) is RED


# --- run ------------------------------------------------------------------------

@pytest.fixture
def fast_loop(monkeypatch, tmp_path):
    """run() against a fake clock with covers that load instantly."""
    clock = {"t": 0.0}

    def tick(seconds):
        clock["t"] += seconds

    monkeypatch.setattr(aa.time, "time", lambda: clock["t"])
    monkeypatch.setattr(aa.time, "monotonic", lambda: clock["t"])
    monkeypatch.setattr(aa.time, "sleep", tick)
    monkeypatch.setattr(aa, "CONFIG_PATH", write(tmp_path, {
        "search_terms": ["a", "b"], "display_seconds": 2, "shuffle": False}))
    monkeypatch.setattr(aa.covers, "load_cover", {"a": RED, "b": BLUE}.get)
    return clock


def test_run_plays_for_its_duration_and_clears(fast_loop, monkeypatch):
    real_start = aa.Loader.start
    monkeypatch.setattr(aa.Loader, "start", lambda self: (real_start(self), self.join(5)))
    matrix = create_autospec(RGBMatrix, instance=True)
    aa.run(matrix, duration=5)
    frames = [c.args[0] for c in matrix.SetImage.call_args_list]
    assert len(frames) == pytest.approx(5 * aa.FPS, abs=2)
    shown = {f.getpixel((32, 32)) for f in frames}
    assert (200, 0, 0) in shown and (0, 0, 200) in shown
    matrix.Clear.assert_called_once()


def test_run_stops_when_asked(fast_loop, monkeypatch):
    monkeypatch.setattr(aa, "should_stop", MagicMock(side_effect=[False, False, True]))
    matrix = create_autospec(RGBMatrix, instance=True)
    aa.run(matrix, duration=60)
    assert matrix.SetImage.call_count == 2
    matrix.Clear.assert_called_once()


def test_run_survives_a_render_error(fast_loop):
    matrix = create_autospec(RGBMatrix, instance=True)
    matrix.SetImage.side_effect = RuntimeError("panel gone")
    aa.run(matrix, duration=5)
    matrix.Clear.assert_called_once()
