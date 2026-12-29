#!/usr/bin/env python3
"""Vult de Spotify-playlist "De Tijdloze Countdown 2026" aan met de nummers
die sinds de vorige run gespeeld zijn, op basis van tijdloze.rocks.

De voortgang staat in de playlistbeschrijving: "... [laatst toegevoegd: N]".
Alleen het aaneengesloten blok N-1, N-2, ... wordt toegevoegd; bij een gat
stopt het script en vult de volgende run het aan.

Nodige omgevingsvariabelen (GitHub-secrets):
  SPOTIFY_CLIENT_ID, SPOTIFY_CLIENT_SECRET, SPOTIFY_REFRESH_TOKEN
Optioneel:
  PLAYLIST_ID (standaard 6OVen0jQ6PF9UEBro4XPYU), YEAR (standaard 2026),
  DRY_RUN=1 (niets wijzigen, alleen tonen wat er zou gebeuren)
"""
import base64
import datetime as dt
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

PLAYLIST_ID = os.environ.get("PLAYLIST_ID", "6OVen0jQ6PF9UEBro4XPYU")
YEAR = int(os.environ.get("YEAR", "2026"))
DRY_RUN = os.environ.get("DRY_RUN") == "1"
FULL_CHECK = os.environ.get("FULL_CHECK") == "1"
TIJDLOZE_API = "https://api.tijdloze.rocks"
SPOTIFY_API = "https://api.spotify.com/v1"
DESCRIPTION = (
    "Alle nummers van De Tijdloze Countdown {year} + De Tijdloze 100, "
    "in volgorde van uitzending. Bron: tijdloze.rocks. [laatst toegevoegd: {m}]"
)
MARKER = re.compile(r"laatst toegevoegd:\s*(\d+)")


def log(msg):
    print(msg, flush=True)


class RateLimited(Exception):
    def __init__(self, seconds):
        super().__init__(f"Spotify-limiet bereikt; opnieuw proberen over {seconds} s")
        self.seconds = seconds


def http(method, url, headers=None, data=None, form=None, retries=4):
    body = None
    headers = dict(headers or {})
    if form is not None:
        body = urllib.parse.urlencode(form).encode()
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    elif data is not None:
        body = json.dumps(data).encode()
        headers["Content-Type"] = "application/json"
    headers.setdefault("User-Agent", "tijdloze-spotify-sync/1.0")
    for attempt in range(retries):
        req = urllib.request.Request(url, data=body, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                raw = r.read()
                return r.status, (json.loads(raw) if raw else None)
        except urllib.error.HTTPError as e:
            raw = e.read()
            if e.code == 429 or e.code >= 500:
                wait = int(e.headers.get("Retry-After", 2 ** attempt))
                if e.code == 429 and wait > 60:
                    # Lange blokkade: meteen stoppen. Blijven proberen verlengt
                    # de blokkade alleen maar.
                    raise RateLimited(wait)
                log(f"  {e.code} op {url}, opnieuw over {wait}s")
                time.sleep(min(wait, 60))
                continue
            try:
                payload = json.loads(raw)
            except Exception:
                payload = raw.decode(errors="replace")
            return e.code, payload
        except urllib.error.URLError as e:
            log(f"  netwerkfout op {url}: {e}; opnieuw")
            time.sleep(2 ** attempt)
    raise RuntimeError(f"{method} {url} mislukt na {retries} pogingen")


# ---------------------------------------------------------------- Spotify
def spotify_token():
    cid = os.environ["SPOTIFY_CLIENT_ID"]
    secret = os.environ["SPOTIFY_CLIENT_SECRET"]
    refresh = os.environ["SPOTIFY_REFRESH_TOKEN"]
    auth = base64.b64encode(f"{cid}:{secret}".encode()).decode()
    status, data = http(
        "POST",
        "https://accounts.spotify.com/api/token",
        headers={"Authorization": f"Basic {auth}"},
        form={"grant_type": "refresh_token", "refresh_token": refresh},
    )
    if status != 200:
        raise RuntimeError(f"Spotify-token ophalen mislukt ({status}): {data}")
    if data.get("refresh_token") and data["refresh_token"] != refresh:
        log("::warning::Spotify gaf een nieuw refresh token terug. Werkt de "
            "volgende run niet meer, maak dan een nieuw token met get_refresh_token.py.")
    return data["access_token"]


class Spotify:
    def __init__(self, token):
        self.h = {"Authorization": f"Bearer {token}"}

    def call(self, method, path, **kw):
        return http(method, SPOTIFY_API + path, headers=self.h, **kw)

    def playlist(self):
        status, data = self.call("GET", f"/playlists/{PLAYLIST_ID}?fields=name,description")
        if status != 200:
            raise RuntimeError(f"Playlist lezen mislukt ({status}): {data}")
        return data

    def _write(self, method, chunk):
        # Spotify hernoemde /tracks naar /items; probeer eerst /items.
        # retries=1: een schrijfopdracht nooit blind herhalen. Spotify voert
        # ze soms toch uit terwijl het antwoord een fout of time-out is, en
        # een herhaling gaf zo dubbels. De volgende run ziet wat er al staat.
        for sub in ("items", "tracks"):
            status, data = self.call(
                method, f"/playlists/{PLAYLIST_ID}/{sub}", data={"uris": chunk}, retries=1)
            if status in (200, 201) or status not in (404, 405, 410):
                return status, data
        return status, data

    def _post(self, chunk):
        return self._write("POST", chunk)

    def all_uris(self):
        """Alle items van de playlist in volgorde (ook nummers die Spotify
        in je land verbergt). Een item zonder uri wordt None."""
        for sub in ("items", "tracks"):
            path = f"/playlists/{PLAYLIST_ID}/{sub}?limit=100"
            status, data = self.call("GET", path)
            if status == 200:
                break
            if status not in (404, 405, 410):
                raise RuntimeError(f"Playlist-items lezen mislukt ({status}): {data}")
        else:
            raise RuntimeError(f"Playlist-items lezen mislukt ({status}): {data}")
        uris = []
        while True:
            for it in data.get("items") or []:
                t = it.get("track") or it.get("item") or {}
                uris.append(t.get("uri"))
            nxt = data.get("next")
            if not nxt:
                return uris
            status, data = http("GET", nxt, headers=self.h)
            if status != 200:
                raise RuntimeError(f"Playlist-items lezen mislukt ({status}): {data}")

    def recent_uris(self, count=200):
        """Alleen de laatste `count` items: genoeg om dubbels bij het
        toevoegen te vermijden, met 2-3 verzoeken in plaats van ~20."""
        path = f"/playlists/{PLAYLIST_ID}/items?limit=1&fields=total"
        status, data = self.call("GET", path)
        if status != 200:
            raise RuntimeError(f"Playlist-items lezen mislukt ({status}): {data}")
        total = data.get("total") or 0
        uris, offset = [], max(0, total - count)
        while offset < total:
            status, data = self.call(
                "GET", f"/playlists/{PLAYLIST_ID}/items?limit=100&offset={offset}")
            if status != 200:
                raise RuntimeError(f"Playlist-items lezen mislukt ({status}): {data}")
            items = data.get("items") or []
            if not items:
                break
            for it in items:
                t = it.get("track") or it.get("item") or {}
                uris.append(t.get("uri"))
            offset += len(items)
        return uris

    def remove_duplicates(self):
        """Haalt latere exemplaren van dubbele nummers weg en houdt de eerste,
        zodat de volgorde van uitzending blijft. Spotify kan geen enkel
        exemplaar verwijderen, dus de playlist wordt in volgorde herschreven.
        Geeft de (opgeschoonde) lijst uris terug."""
        uris = self.all_uris()
        seen, target = set(), []
        for u in uris:
            if u in seen:
                continue
            seen.add(u)
            target.append(u)
        dupes = len(uris) - len(target)
        if not dupes:
            return uris
        if None in seen or any(u.startswith("spotify:local:") for u in seen if u):
            log(f"::warning::{dupes} dubbels gevonden, maar de playlist bevat items "
                "zonder geldige uri; niet opgeschoond.")
            return uris
        log(f"::warning::{dupes} dubbele items gevonden ({len(uris)} -> {len(target)}).")
        if DRY_RUN:
            log("DRY_RUN: zou de playlist herschrijven zonder dubbels.")
            return target
        # PUT vervangt de hele playlist door de eerste 100; daarna de rest erbij.
        status, data = self._write("PUT", target[:100])
        if status not in (200, 201):
            raise RuntimeError(f"Playlist herschrijven mislukt ({status}): {data}")
        for i in range(100, len(target), 100):
            status, data = self._post(target[i:i + 100])
            if status not in (200, 201):
                raise RuntimeError(
                    f"Playlist herschrijven mislukt bij item {i} ({status}): {data}. "
                    "Controleer de playlist met de hand.")
        after = self.all_uris()
        if after != target:
            raise RuntimeError(
                f"Na het herschrijven klopt de playlist niet ({len(after)} i.p.v. "
                f"{len(target)} items). Controleer de playlist met de hand.")
        log(f"Playlist herschreven zonder dubbels: {len(target)} items.")
        return target

    def add_tracks(self, uris):
        """Voegt toe in volgorde. Weigert Spotify een blok met 400 (bv. een
        ongeldige id), dan gaat dat blok nummer per nummer en wordt alleen
        het foute nummer overgeslagen. Geeft de lijst overgeslagen uris terug."""
        skipped = []
        for i in range(0, len(uris), 100):
            chunk = uris[i:i + 100]
            status, data = self._post(chunk)
            if status in (200, 201):
                continue
            if status != 400:
                raise RuntimeError(f"Toevoegen mislukt ({status}): {data}")
            log(f"::warning::Blok geweigerd ({status}: {data}); nu nummer per nummer.")
            for uri in chunk:
                st, d = self._post([uri])
                if st in (200, 201):
                    continue
                if st != 400:
                    raise RuntimeError(f"Toevoegen mislukt ({st}): {d}")
                log(f"::warning::Spotify weigert {uri} ({d}); overgeslagen.")
                skipped.append(uri)
        return skipped

    def set_description(self, text):
        status, data = self.call("PUT", f"/playlists/{PLAYLIST_ID}", data={"description": text})
        if status not in (200, 201, 204):
            raise RuntimeError(f"Beschrijving bijwerken mislukt ({status}): {data}")

    def search_track(self, artist, title):
        q = f'track:"{title}" artist:"{artist}"'
        url = "/search?" + urllib.parse.urlencode({"q": q, "type": "track", "limit": 10})
        status, data = self.call("GET", url)
        if status != 200:
            return None
        items = (data.get("tracks") or {}).get("items") or []
        if not items:
            return None
        # Voorkeur: geen live-, remix-, demo- of karaokeversie.
        bad = re.compile(r"\b(live|remix|demo|karaoke|instrumental|acoustic|cover)\b", re.I)
        clean = [t for t in items if not bad.search(t["name"]) and not bad.search(t["album"]["name"])]
        best = (clean or items)[0]
        return best["id"], f'{best["artists"][0]["name"]} - {best["name"]}'


SPOTIFY_ID = re.compile(r"^[0-9A-Za-z]{22}$")
SPOTIFY_ID_IN = re.compile(r"(?:track[:/])([0-9A-Za-z]{22})")


def clean_spotify_id(raw):
    """Geeft een geldige 22-tekens Spotify-id terug, of None.
    Herstelt ook vormen als 'spotify:track:ID', een open.spotify.com-link
    (met ?si=...) of spaties rond de id."""
    if not raw:
        return None
    raw = str(raw).strip()
    if SPOTIFY_ID.match(raw):
        return raw
    m = SPOTIFY_ID_IN.search(raw)
    return m.group(1) if m else None


# ------------------------------------------------------------ tijdloze.rocks
def tijdloze_list():
    status, cd = http("GET", f"{TIJDLOZE_API}/core-data")
    if status != 200:
        raise RuntimeError(f"core-data ophalen mislukt ({status})")
    lst = next((l for l in cd["lists"] if l.get("year") == YEAR), None)
    if lst is None:
        raise RuntimeError(f"Geen lijst voor {YEAR} in core-data")
    songs = {s["id"]: s for s in cd.get("songs", [])}
    artists = {a["id"]: a["name"] for a in cd.get("artists", [])}
    # songIds[i] is het nummer op positie i+1 (None = nog niet gespeeld)
    positions = {i + 1: sid for i, sid in enumerate(lst["songIds"]) if sid}
    return positions, songs, artists


def song_details(song_id, songs):
    s = songs.get(song_id) or {}
    if "spotifyId" in s and "title" in s:
        return s
    status, data = http("GET", f"{TIJDLOZE_API}/song/{song_id}")
    if status != 200:
        raise RuntimeError(f"song/{song_id} ophalen mislukt ({status})")
    return {**s, **data}


# ------------------------------------------------------------------- main
def main():
    today = dt.date.today()
    if today.year != YEAR:
        log(f"Het is geen {YEAR}; niets te doen.")
        return

    sp = Spotify(spotify_token())
    pl = sp.playlist()
    m = MARKER.search(pl.get("description") or "")
    if not m:
        raise RuntimeError(
            "Geen '[laatst toegevoegd: N]' in de playlistbeschrijving gevonden: "
            f"{pl.get('description')!r}. Zet het juiste getal er met de hand in.")
    n = int(m.group(1))
    log(f"Playlist '{pl['name']}': laatst toegevoegd = {n}")
    if n <= 1:
        log("Positie 1 is al toegevoegd; klaar.")
        return

    # De hele playlist (~1800 items, ~20 verzoeken) lezen en opschonen
    # gebeurt alleen nog op vraag (FULL_CHECK=1); elke 5 minuten was dat
    # te veel voor Spotify.
    if FULL_CHECK:
        present = set(sp.remove_duplicates())
    else:
        present = set(sp.recent_uris())

    positions, songs, artists = tijdloze_list()
    block = []
    pos = n - 1
    while pos >= 1 and pos in positions:
        block.append(pos)
        pos -= 1
    if not block:
        log(f"Niets nieuws (positie {n - 1} nog niet gespeeld).")
        return
    if pos >= 1 and any(p < pos for p in positions):
        log(f"Positie {pos} is nog leeg (gat); stop daar, de volgende run vult het aan.")

    uris, skipped = [], []
    for p in block:
        s = song_details(positions[p], songs)
        artist = artists.get(s.get("artistId"), "?")
        label = f"{p}: {artist} - {s.get('title')}"
        raw_sid = s.get("spotifyId")
        sid = clean_spotify_id(raw_sid)
        if raw_sid and not sid:
            log(f"::warning::Ongeldige spotifyId {raw_sid!r} bij {label}; ik zoek op Spotify.")
        if sid:
            log(f"  {label}  -> {sid}")
        else:
            found = sp.search_track(artist, s.get("title", ""))
            if found:
                sid = found[0]
                log(f"  {label}  -> {sid} (gezocht: {found[1]}) ::controleer")
            else:
                log(f"::warning::Niet gevonden op Spotify, overgeslagen: {label}")
                skipped.append(label)
                continue
        uri = f"spotify:track:{sid}"
        if uri in present or uri in uris:
            log(f"  {label}  staat al in de playlist; niet opnieuw toegevoegd.")
            continue
        uris.append(uri)

    new_m = block[-1]
    if DRY_RUN:
        log(f"DRY_RUN: zou {len(uris)} nummers toevoegen en M={new_m} zetten.")
        return
    refused = sp.add_tracks(uris) if uris else []
    sp.set_description(DESCRIPTION.format(year=YEAR, m=new_m))
    log(f"Toegevoegd: {len(uris) - len(refused)} nummers (posities {block[0]}..{new_m}); "
        f"overgeslagen: {len(skipped) + len(refused)}. Nieuwe stand: {new_m}.")


if __name__ == "__main__":
    try:
        main()
    except RateLimited as e:
        # Geen rode run: er is niets stuk, Spotify vraagt gewoon te wachten.
        log(f"::warning::{e} (ca. {e.seconds // 60} min). Deze run doet niets.")
    except Exception as e:
        log(f"::error::{e}")
        sys.exit(1)
