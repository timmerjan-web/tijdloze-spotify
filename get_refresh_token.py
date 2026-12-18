#!/usr/bin/env python3
"""Eenmalig op je eigen computer uitvoeren om een Spotify refresh token te krijgen.

  python3 get_refresh_token.py <CLIENT_ID> <CLIENT_SECRET>

Je browser opent Spotify; meld je aan en keur goed. Het script vangt het
antwoord op via http://127.0.0.1:8888/callback en toont het refresh token.
Zet die Redirect URI exact zo in je Spotify-app (Dashboard > Settings).
"""
import base64
import http.server
import json
import secrets
import sys
import urllib.parse
import urllib.request
import webbrowser

REDIRECT = "http://127.0.0.1:8888/callback"
SCOPES = "playlist-read-private playlist-modify-public playlist-modify-private"


def main():
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    cid, secret = sys.argv[1], sys.argv[2]
    state = secrets.token_urlsafe(16)
    url = "https://accounts.spotify.com/authorize?" + urllib.parse.urlencode({
        "client_id": cid, "response_type": "code", "redirect_uri": REDIRECT,
        "scope": SCOPES, "state": state,
    })
    result = {}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            result.update({k: v[0] for k, v in q.items()})
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write("Klaar, je mag dit venster sluiten.".encode())

        def log_message(self, *a):
            pass

    print("Open deze link als je browser niet vanzelf opent:\n" + url)
    webbrowser.open(url)
    with http.server.HTTPServer(("127.0.0.1", 8888), Handler) as srv:
        while "code" not in result and "error" not in result:
            srv.handle_request()
    if result.get("state") != state or "code" not in result:
        sys.exit(f"Mislukt: {result}")

    auth = base64.b64encode(f"{cid}:{secret}".encode()).decode()
    req = urllib.request.Request(
        "https://accounts.spotify.com/api/token",
        data=urllib.parse.urlencode({
            "grant_type": "authorization_code", "code": result["code"],
            "redirect_uri": REDIRECT}).encode(),
        headers={"Authorization": f"Basic {auth}",
                 "Content-Type": "application/x-www-form-urlencoded"})
    with urllib.request.urlopen(req) as r:
        data = json.load(r)
    print("\nSPOTIFY_REFRESH_TOKEN =\n" + data["refresh_token"])


if __name__ == "__main__":
    main()
