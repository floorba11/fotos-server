#!/usr/bin/env python3
"""Prüft von GitHub aus Website, Server, Speicher und Immich-Sicherung und meldet Probleme per Mail.

Die Mails verschickt GitHub: Pro Problem öffnet das Skript ein Issue und erwähnt den Besitzer des Repos. Solange das
Problem besteht, kommt nichts Neues; ist es behoben, schliesst es das Issue mit einem Kommentar (zweite Mail).
Läuft über .github/workflows/ueberwachung.yml. Nur Standardbibliothek, dazu ssh, curl und gh.

Das Repo ist öffentlich, Issues und Logs also auch: nie Domain, IP-Adresse oder Fehlertexte von ssh/curl ausgeben.
"""
import json
import os
import subprocess
import sys
import time

REPO = os.environ.get("GITHUB_REPOSITORY", "")
OWNER = REPO.split("/")[0]
BOT = "github-actions[bot]"

DISK_MAX = 85  # Prozent; auf der 40-GB-Disk sind dann noch rund 6 GB frei
BOX_MAX = 90
BACKUP_MAX_H = 30  # Immich sichert um 2 Uhr; fehlt eine Nacht, kommt die Mail am Morgen
VERSUCHE = 3
PAUSE = 60  # Sekunden; ein Deploy oder kurzer Aussetzer soll keine Mail auslösen

SERVER = "Server nicht erreichbar"
WEBSITE = "Foto-Webseite nicht erreichbar"
DISK = "Speicher auf dem Server wird knapp"
BOX = "Speicher auf der Storage Box wird knapp"
SICHERUNG = "Nächtliche Immich-Sicherung fehlt"


def run(cmd, stdin=None, timeout=120):
    """(ok, Ausgabe); Fehlertexte bleiben draussen, sie können Adressen enthalten."""
    try:
        r = subprocess.run(cmd, stdin=stdin, capture_output=True, text=True, errors="replace", timeout=timeout)
    except subprocess.TimeoutExpired:
        return False, ""
    return r.returncode == 0, r.stdout


def mehrmals(probe):
    """Wiederholt eine Prüfung, bis sie ein Ergebnis liefert, höchstens VERSUCHE Mal."""
    for i in range(VERSUCHE):
        if i:
            time.sleep(PAUSE)
        result = probe()
        if result:
            return result
    return None


def server_status():
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "server-status.sh")) as f:
        ok, out = run(["ssh", "vm", "bash -s"], stdin=f)
    return dict(line.split("=", 1) for line in out.splitlines() if "=" in line) if ok else None


def website_ok(domain, host):
    """Startseite mit mindestens einem Album. Der Status 200 allein genügt nicht: Next.js schickt ihn schon mit dem
    Ladebild, auch wenn Immich danach nicht antwortet."""
    base = ["curl", "-sSL", "--max-time", "30", "-w", "\n%{http_code} %header{cf-mitigated}", f"https://{domain}/"]
    ok, out = run(base)
    if ok and out.rstrip().endswith("challenge"):
        # Cloudflare hält GitHub für einen Bot: direkt beim Server fragen
        ok, out = run(base + ["--connect-to", f"{domain}:443:{host}:443"])
    body, _, status = out.rpartition("\n")
    return ok and status.startswith("200") and 'href="/album/' in body


def zahl(status, key):
    try:
        return int(status.get(key, ""))
    except ValueError:
        return None


def bewerten(status, website):
    """{Titel: Problemtext oder None (in Ordnung)}. Was sich nicht prüfen liess, fehlt: sein Issue bleibt, wie es ist."""
    if status is None:
        return {SERVER: "Der Server antwortet nicht auf SSH. Wahrscheinlich sind auch die Foto-Webseite, Immich und der "
                        "Liveticker weg. Schau in der Hetzner-Konsole nach, ob er läuft, und starte ihn sonst neu."}
    result = {SERVER: None}
    result[WEBSITE] = None if website else (
        "Der Server läuft, aber die Startseite lädt nicht oder zeigt keine Alben. Auf dem Server nachsehen: "
        "`docker ps`, `docker logs --tail 50 fotos_web` und `docker logs --tail 50 immich_server`.")

    disk = zahl(status, "disk")
    if disk is None:
        result[DISK] = "Die Belegung der Server-Disk liess sich nicht messen."
    else:
        result[DISK] = None if disk < DISK_MAX else (
            f"Die Server-Disk ist zu {disk} % voll (Grenze {DISK_MAX} %). Oft hilft `docker image prune -a` "
            "(löscht nur unbenutzte Images).")

    box = zahl(status, "storagebox")
    if box is None:
        result[BOX] = "Die Storage Box ist unter `/mnt/fotos` nicht eingehängt oder antwortet nicht."
    else:
        result[BOX] = None if box < BOX_MAX else f"Die Storage Box ist zu {box} % voll (Grenze {BOX_MAX} %)."

    alter = zahl(status, "sicherung")
    if alter is None:
        result[SICHERUNG] = ("Es wurde keine Sicherung gefunden, oder der Container `immich_server` läuft nicht. In Immich "
                             "unter *Administration → Einstellungen* prüfen, ob die Datenbank-Sicherung eingeschaltet ist.")
    else:
        result[SICHERUNG] = None if alter <= BACKUP_MAX_H else (
            f"Die neuste Sicherung der Immich-Datenbank ist {alter} Stunden alt. Nachsehen: "
            "`docker logs --tail 200 immich_server`.")
    return result


def gh(method, path, **felder):
    r = subprocess.run(["gh", "api", "-X", method, f"repos/{REPO}/{path}", "--input", "-"] if felder else
                       ["gh", "api", f"repos/{REPO}/{path}"],
                       input=json.dumps(felder) if felder else None, capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError(f"GitHub {method} {path}: {r.stderr.strip()}")
    return json.loads(r.stdout)


def offene_issues():
    """{Titel: Nummer}. Nur eigene: im öffentlichen Repo kann jeder Issues mit gleichem Titel eröffnen."""
    issues = gh("GET", "issues?state=open&per_page=100&creator=github-actions%5Bbot%5D")
    return {i["title"]: i["number"] for i in issues if i["user"]["login"] == BOT}


def oeffnen(titel, text):
    return gh("POST", "issues", title=titel, assignees=[OWNER],
              body=f"@{OWNER} {text}\n\nDieses Issue schliesst sich von selbst, sobald alles wieder in Ordnung ist.")["number"]


def schliessen(nummer):
    gh("POST", f"issues/{nummer}/comments", body=f"@{OWNER} Wieder in Ordnung.")
    gh("PATCH", f"issues/{nummer}", state="closed")


def melden(result):
    offen = offene_issues()
    for titel, problem in result.items():
        print(f"{'PROBLEM' if problem else 'ok':8} {titel}", flush=True)
        if problem and titel not in offen:
            oeffnen(titel, problem)
        elif not problem and titel in offen:
            schliessen(offen[titel])


def main():
    if "--testmail" in sys.argv:
        schliessen(oeffnen("Test der Überwachung", "Das ist nur ein Test: So sieht eine Meldung aus."))
        return
    status = mehrmals(server_status)
    domain = (status or {}).get("domain", "")
    if domain:
        print(f"::add-mask::{domain}", flush=True)
    website = bool(domain) and bool(mehrmals(lambda: website_ok(domain, os.environ["VM_HOST"])))
    melden(bewerten(status, website))


if __name__ == "__main__":
    main()
