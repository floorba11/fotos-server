# Fotos – Spieltagsgalerie mit Gesichtserkennung

Eigenes Projekt neben dem Liveticker ([unihockey-portal](https://github.com/floorba11/unihockey-portal)), auf demselben
Hetzner-Server. Die Galerie ist [Immich](https://immich.app) (Docker Compose). Die Originalfotos liegen auf einer
Hetzner Storage Box, Immich liest sie als externe Bibliothek und gruppiert die Gesichter nach Personen.

```
Internet → Caddy (Portal, ~/unihockey) ─┬─ liveticker-Domain → web
                                         ├─ IMMICH_DOMAIN     → immich-server:2283 (Verwaltung, nur für dich)
                                         └─ Foto-Seite        → fotos-web (eigenes Projekt, liest Immich per API)
/mnt/fotos (Storage Box, SMB, nur lesend) → Immich "externe Bibliothek" /external/fotos
```

| Datei | Zweck |
|---|---|
| `docker-compose.yml` | Immich (Server, Machine Learning, Valkey, Postgres) |
| `env.example` | Vorlage für `~/fotos/.env` |
| `storagebox-einhaengen.sh` | Storage Box dauerhaft unter `/mnt/fotos` einhängen |
| `album-sync.py` | legt pro Ordner der Bibliothek ein Album an und trägt neue Fotos nach (Dienst `album-sync`) |
| `deploy.sh` | startet Immich und trägt die Domain beim Caddy des Portals ein |
| `.github/workflows/deploy.yml` | kopiert die Dateien per SSH auf den Server und ruft `deploy.sh` auf |
| `.github/workflows/ueberwachung.yml` | prüft alle 15 Minuten von GitHub aus und meldet Probleme per Mail (`ueberwachung.py`, `server-status.sh`) |

## Auf dem gleichen Server wie der Liveticker

Immich läuft hier neben dem Portal auf einem kleinen Server (Hetzner CX23: 2 vCPU, 4 GB RAM, 40 GB Disk). Das funktioniert,
ist aber knapp:

- `docker-compose.yml` begrenzt Immich auf rund 3,5 GB RAM (Server 1,5 GB, Gesichtserkennung 1,5 GB, Datenbank 0,5 GB) und der Gesichtserkennung auf 1 CPU. Das Portal und die 2 GB Swap
  bleiben als Puffer.
- Ein grosser Foto-Scan (hunderte Bilder) dauert lange und macht den Server träge. Starte ihn nicht kurz vor oder während
  eines Spieltags mit Liveticker.
- In Immich unter *Administration → Jobs* die gleichzeitigen Jobs auf 1 stellen (Gesichtserkennung, Vorschaubilder).
- Die 40 GB Disk reichen nicht für Originale. Sie liegen deshalb auf der Storage Box.
- Wird es zu eng (Portal wird langsam, `docker stats` zeigt Swap-Nutzung), den Server in der Hetzner-Konsole vergrössern.

## Einrichten (einmalig)

Voraussetzung: Das Portal läuft schon in `~/unihockey` (es legt das Netzwerk `web` an und bedient Caddy).

1. **Storage Box** (BX11) bestellen. In der Hetzner-Konsole *Samba-Support* und *Externe Erreichbarkeit* einschalten.
2. **DNS**: A-Eintrag der Immich-Subdomain (z.B. `immich.<domain>`) auf die Server-IP. Bei Cloudflare den Eintrag auf
   *DNS only* (graue Wolke) stellen, sonst begrenzt Cloudflare Uploads über die Immich-Oberfläche oder -App auf 100 MB.
   Die Spieltagsfotos kommen per SMB auf die Storage Box und laufen nie über Cloudflare. Die öffentliche Foto-Website
   (`fotos-web`) läuft dagegen über den Proxy (orange Wolke), damit Cloudflare ihre Besuche zählt.
3. Auf dem Server `~/fotos` anlegen und einhängen:
   ```bash
   mkdir -p ~/fotos && cd ~/fotos      # Dateien kommen beim ersten Deploy, oder von Hand per scp
   bash storagebox-einhaengen.sh u123456 u123456.your-storagebox.de
   cp env.example .env && nano .env    # IMMICH_DOMAIN und DB_PASSWORD setzen
   ```
4. GitHub-Secrets `VM_HOST`, `VM_USER`, `VM_SSH_KEY` in diesem Repo setzen (dieselben Werte wie beim Portal), dann
   *Actions → Deploy → Run workflow*. Oder auf dem Server: `bash deploy.sh`.
5. `https://<IMMICH_DOMAIN>` öffnen, Admin-Konto anlegen. Dann *Administration → Externe Bibliotheken*: Bibliothek anlegen,
   Import-Pfad `/external/fotos`, **Scan-Intervall** auf z.B. stündlich stellen (siehe unten).

## Alben aus der Ordnerstruktur

Der Dienst `album-sync` macht aus jedem Ordner ein Album: `Saison_26-27/URE_D1_vs_Wizards` wird zum Album
„Saison_26-27 – URE_D1_vs_Wizards". Er läuft alle 5 Minuten (`ALBUM_SYNC_INTERVAL`) und sendet nur neue Fotos.

1. In Immich *Kontoeinstellungen → API-Schlüssel → Neuer API-Schlüssel* (alle Berechtigungen reichen), den Schlüssel
   nur in `~/fotos/.env` bei `IMMICH_API_KEY=` eintragen.
2. `cd ~/fotos && bash deploy.sh`
3. Log ansehen: `docker logs -f immich_album_sync`

Er sieht nur Fotos, die Immich schon eingelesen hat. Neue Dateien erscheinen erst nach dem Bibliotheks-Scan (stündlich oder
von Hand), danach legt der nächste Lauf das Album an. Fotos direkt im Importordner (ohne Unterordner) bekommen kein Album.
Das Löschen eines Albums in Immich ist gefahrlos: Beim nächsten Lauf wird es neu angelegt.

## Spieltags-Ablauf

1. Bearbeitete JPEGs in einen Ordner pro Spiel auf die Storage Box legen, z.B. per SFTP/SMB vom Mac
   (`/mnt/fotos/2026-10-18_Team-gegen-Team/`).
2. Immich scannt die Bibliothek, erstellt Vorschauen und erkennt Gesichter. Das dauert bei hunderten Fotos auf 4 vCPUs
   eine Weile (Machine Learning läuft auf der CPU).
3. Einmalig pro Spieler: unter *Personen* dem Gesicht den Namen geben. Neue Fotos ordnet Immich danach selbst zu.

## Mail bei Problemen

GitHub Actions prüft alle 15 Minuten von aussen (GitHub startet Zeitpläne manchmal verspätet). Auf dem Server läuft dafür
nichts, darum kommt die Mail auch bei einem Totalausfall. Gemeldet wird:

| Problem | Grenze |
|---|---|
| Server nicht erreichbar | drei Versuche per SSH, je eine Minute Pause |
| Foto-Webseite nicht erreichbar | drei Versuche; die Startseite muss mindestens ein Album zeigen |
| Speicher knapp | Server-Disk ab 85 %, Storage Box ab 90 % oder nicht eingehängt |
| Immich-Sicherung fehlt | neuster Dump in `library/backups` älter als 30 Stunden |

Pro Problem öffnet die Überwachung ein Issue in diesem Repo, und GitHub schickt es als Mail. Ist das Problem behoben,
schliesst sie das Issue, und es kommt eine zweite Mail. Dazwischen bleibt es ruhig.

- Die Mail geht an die Adresse unter *GitHub → Settings → Notifications*; dort muss bei „Participating, @mentions and
  custom" *Email* eingeschaltet sein.
- Testmail: *Actions → Überwachung → Run workflow → „Nur eine Testmail schicken"*.
- Das Repo ist öffentlich, die Issues also auch. Sie nennen darum weder Domain noch IP-Adresse.
- Grenzen anpassen: oben in `ueberwachung.py`. Tests: `python3 -m unittest`.

## Wichtig zu wissen

- **Kein Live-Erkennen von Änderungen auf der Storage Box.** Über SMB meldet das Dateisystem keine neuen Dateien. Darum
  das Scan-Intervall setzen oder den Scan von Hand starten (*Externe Bibliotheken → Scannen*).
- **Personen gehören einem Immich-Konto.** Ein Spieler mit eigenem Konto sieht die vom Admin benannten Personen *nicht*,
  sondern nur Alben, die mit ihm geteilt sind. „Spieler klickt auf sein Gesicht" geht also nicht direkt. Praktikabel:
  pro Spieler ein Album bzw. ein Freigabe-Link mit seinen Fotos (kann man über die Immich-API aus den benannten Personen
  automatisch erzeugen) – das ist noch nicht gebaut.
- **Uploads über die Weboberfläche** landen auf der lokalen Disk (`./library`), nicht auf der Storage Box. Für viele
  Fotos besser direkt auf die Storage Box laden.
- **Datenschutz:** Gesichtserkennung verarbeitet biometrische Daten. Für die Spieler (bei Minderjährigen die Eltern) braucht
  es eine Einwilligung, und die Galerie sollte nicht öffentlich erreichbar sein.
- **Backups:** Die Datenbank (Personen, Namen, Alben) liegt lokal in `./postgres`. Immich sichert sie täglich selbst nach
  `./library/backups`; diesen Ordner zusätzlich wegkopieren (z.B. auf die Storage Box). Die Originale auf der Storage Box
  haben sonst nur ein Exemplar – Hetzner-Snapshots der Box aktivieren.
- Updates: `IMMICH_VERSION` in `.env` erhöhen, vorher die [Release Notes](https://github.com/immich-app/immich/releases)
  lesen, dann `bash deploy.sh`.
