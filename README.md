# Tijdloze Countdown → Spotify

Een GitHub Action die om de 10 minuten de playlist **De Tijdloze Countdown 2026** aanvult met de nummers die op [tijdloze.rocks](https://tijdloze.rocks/lijst/2026) als gespeeld staan.

**Hoe het werkt**
- De stand staat in de playlistbeschrijving: `[laatst toegevoegd: N]`. Je hoeft geen bestand bij te houden.
- Het script haalt de volledige lijst op via `api.tijdloze.rocks/core-data` en neemt het aaneengesloten blok N-1, N-2, … tot de eerste lege positie. Een gat wordt nooit overgeslagen.
- Per nummer neemt het de `spotifyId` van tijdloze.rocks. Ontbreekt die, dan zoekt het op Spotify en kiest het de eerste versie die geen live-, remix- of demoversie is. In de log staat er dan `::controleer` bij.
- Het voegt de nummers achteraan toe van hoog naar laag en zet daarna de nieuwe N in de beschrijving.

## Eenmalig instellen (ongeveer 15 minuten)

### 1. Spotify-ontwikkelaarsapp
1. Ga naar <https://developer.spotify.com/dashboard>, meld je aan met het Spotify-account dat eigenaar is van de playlist en kies **Create app**.
2. Vul een naam in (bijv. "Tijdloze sync"). Zet als **Redirect URI** exact `http://127.0.0.1:8888/callback`. Vink **Web API** aan.
3. Noteer de **Client ID** en de **Client secret** (die vind je onder Settings).

Let op: Spotify heeft de regels voor apps in Development Mode aangescherpt. Mogelijk is Spotify Premium nodig voor de eigenaar van de app. Voor gebruik op je eigen account volstaat Development Mode.

### 2. Refresh token aanmaken (op je eigen computer)
```
python3 get_refresh_token.py <CLIENT_ID> <CLIENT_SECRET>
```
Je browser opent Spotify. Keur de toegang goed, waarna het script het refresh token toont.

### 3. GitHub-repo
1. Maak een repo aan (publiek of privé, zie "Actions-minuten" onderaan) (bijv. `tijdloze-spotify`) en zet er deze bestanden in. Behoud het pad `.github/workflows/tijdloze.yml`.
2. Ga naar **Settings → Secrets and variables → Actions → New repository secret** en voeg toe:
   - `SPOTIFY_CLIENT_ID`
   - `SPOTIFY_CLIENT_SECRET`
   - `SPOTIFY_REFRESH_TOKEN`
3. Ga naar **Actions → Tijdloze Countdown -> Spotify → Run workflow**. Start eerst met **dry_run** aangevinkt en bekijk in de log wat er zou gebeuren. Klopt dat, draai hem dan opnieuw zonder dry_run.

Daarna draait hij vanzelf om de 10 minuten, van 18 tot en met 31 december.

## Goed om te weten
- GitHub voert geplande workflows soms een paar minuten later uit, of slaat er een over als het druk is. De volgende run haalt dat altijd in.
- Klopt de stand niet meer, bijvoorbeeld omdat je zelf nummers verwijderd hebt? Pas dan het getal in de playlistbeschrijving met de hand aan.
- Laat niet tegelijk een andere automatisering dezelfde playlist bijwerken, anders kunnen nummers dubbel terechtkomen.
- **Actions-minuten:** in een privé-repo krijg je 2000 gratis minuten per maand, en elke run telt als minstens 1 minuut. Om de 10 minuten, 14 dagen lang, kom je op ongeveer 2000 runs, net te veel. Kies daarom een **publieke** repo (onbeperkt; de secrets blijven geheim, de code bevat niets persoonlijks), of zet in de workflow `*/15` in plaats van `*/10`.
