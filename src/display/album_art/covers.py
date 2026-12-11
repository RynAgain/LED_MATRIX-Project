"""Album covers from the iTunes Search API, cached on disk as 64x64 PNGs."""

import hashlib
import io
import logging
import os
import re
import time
import unicodedata

import requests
from PIL import Image, ImageEnhance

logger = logging.getLogger(__name__)

SIZE = 64
SEARCH_URL = "https://itunes.apple.com/search"
LOOKUP_URL = "https://itunes.apple.com/lookup"
SEARCH_LIMIT = 10
# Album search ranks covers, tributes and singles above the real album, so
# the albums of any artist named in the term are looked up and ranked too.
ARTIST_LOOKUPS = 2
ARTIST_ALBUMS = 200
# iTunes serves any square size by rewriting the 100x100 in the artwork URL.
SOURCE_SIZE = 600
SEARCH_TIMEOUT = 10
# Apple asks for roughly 20 requests a minute at most.
SEARCH_GAP = 3.0
_last_search = 0.0
ART_TIMEOUT = 15

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))
CACHE_DIR = os.path.join(PROJECT_ROOT, "logs", "album_art_cache")

# LED panels wash colours out; a little extra saturation keeps covers punchy.
SATURATION = 1.15
CONTRAST = 1.05


def tokens(text):
    """Lowercase ASCII words, with accents folded (DeBí -> debi)."""
    folded = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.findall(r"[a-z0-9]+", folded.lower())


def _is_full_album(result):
    name = result.get("collectionName", "")
    return result.get("trackCount", 0) >= 4 and not name.endswith((" - Single", " - EP"))


def best_match(term, results):
    """The result that best fits ``term``; None if none shares a word with it.

    Ranked by words shared with the album name + artist, then full albums over
    singles and EPs (a cover single of "Dark Side of the Moon" is not the
    album), then fewest extra words, then iTunes' own order.
    """
    wanted = set(tokens(term))
    best, best_key = None, None
    for result in results:
        if not result.get("artworkUrl100"):
            continue
        have = set(tokens(f"{result.get('collectionName', '')} {result.get('artistName', '')}"))
        shared = len(wanted & have)
        key = (shared, _is_full_album(result), -len(have - wanted))
        if shared and (best_key is None or key > best_key):
            best, best_key = result, key
    return best


def cache_path(term):
    slug = "-".join(tokens(term))[:48] or "album"
    digest = hashlib.sha1(term.encode("utf-8")).hexdigest()[:8]
    return os.path.join(CACHE_DIR, f"{slug}-{digest}.png")


def _read_cache(path):
    try:
        with Image.open(path) as img:
            return img.convert("RGB").resize((SIZE, SIZE), Image.LANCZOS)
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as e:
        logger.warning("album_art: unreadable cache %s (%s); refetching", path, e)
        return None


def _write_cache(path, img):
    tmp = f"{path}.tmp"
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        img.save(tmp, "PNG")
        os.replace(tmp, path)
    except OSError as e:
        logger.warning("album_art: could not cache %s: %s", path, e)


def _pace_search():
    global _last_search
    wait = _last_search + SEARCH_GAP - time.monotonic()
    if wait > 0:
        time.sleep(wait)
    _last_search = time.monotonic()


def _itunes(url, **params):
    _pace_search()
    resp = requests.get(url, params=params, timeout=SEARCH_TIMEOUT)
    resp.raise_for_status()
    return resp.json().get("results", [])


def names_artist(term, artist_name):
    """Whether every word of the artist's name (bar "the") appears in ``term``."""
    words = set(tokens(artist_name)) - {"the"}
    return bool(words) and words <= set(tokens(term))


def named_artists(term, *result_lists):
    ids = []
    for results in result_lists:
        for r in results:
            artist_id = r.get("artistId")
            if artist_id and artist_id not in ids and names_artist(term, r.get("artistName", "")):
                ids.append(artist_id)
    return ids[:ARTIST_LOOKUPS]


def _find_artists(term, albums):
    """Artists named in ``term``. iTunes' artist search wants the name alone,
    so after the whole term it tries the term's last 3, 2 and 1 words."""
    words = term.split()
    queries = [term] + [" ".join(words[-n:]) for n in (3, 2, 1) if n < len(words)]
    for query in queries:
        found = named_artists(term, albums, _itunes(SEARCH_URL, term=query, entity="musicArtist", limit=5))
        if found:
            return found
    return []


def _candidates(term):
    albums = _itunes(SEARCH_URL, term=term, entity="album", limit=SEARCH_LIMIT)
    for artist_id in _find_artists(term, albums):
        albums += [r for r in _itunes(LOOKUP_URL, id=artist_id, entity="album", limit=ARTIST_ALBUMS)
                   if r.get("wrapperType") == "collection"]
    return albums


def _download(term):
    match = best_match(term, _candidates(term))
    if match is None:
        logger.warning("album_art: no album found for %r", term)
        return None
    url = match["artworkUrl100"].replace("100x100", f"{SOURCE_SIZE}x{SOURCE_SIZE}")
    art = requests.get(url, timeout=ART_TIMEOUT)
    art.raise_for_status()
    with Image.open(io.BytesIO(art.content)) as img:
        return img.convert("RGB").resize((SIZE, SIZE), Image.LANCZOS)


def _punch(img):
    return ImageEnhance.Contrast(ImageEnhance.Color(img).enhance(SATURATION)).enhance(CONTRAST)


def load_cover(term):
    """The cover for ``term`` ready for the panel, or None if it can't be had."""
    path = cache_path(term)
    img = _read_cache(path)
    if img is None:
        try:
            img = _download(term)
        except (requests.RequestException, OSError, ValueError) as e:
            logger.warning("album_art: fetch failed for %r: %s", term, e)
            return None
        if img is None:
            return None
        _write_cache(path, img)
    return _punch(img)
