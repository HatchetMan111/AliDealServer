# 🎯 AliDeals-Proxmox

**AliExpress-Dealradar & Zoll-Optimierer als One-Click-LXC für Proxmox VE.**

AliDeals findet günstigere Angebote für dasselbe Produkt, berechnet echte **Landed Cost** (Warenwert + Versand + Zoll + Bearbeitung + offene Einfuhrumsatzsteuer) und optimiert den Warenkorb für Deutschland: gleiche Warenart bündeln, EU-Lager bevorzugen, Coins/Coupons anrechnen. Dazu kommen Watchlist, Preisalarme, Cron-Jobs und eine schlanke Chrome-Erweiterung zum Erfassen von Produktseiten. Alles läuft lokal in einem unprivilegierten LXC mit SQLite; die Daten bleiben bei Updates erhalten.

| | |
|---|---|
| **Container** | Debian 13 (Fallback 12), unprivileged, 2 vCPU · 2048 MB RAM · 8 GB Disk (Default) |
| **Dienst** | FastAPI + uvicorn als systemd-Service `alideals`, Web-UI/API auf Port **8796** |
| **Frontend** | React 18 + Vite, vorgebautes `dist/` (kein Node/Chromium im Container) |
| **Erweiterung** | Chrome MV3 unter `/opt/alideals/extension`, Download über die UI |
| **Daten** | SQLite unter `/var/lib/alideals/alideals.db` (bleibt bei `--update` erhalten) |
| **Datenquellen** | Offizielle AliExpress-Affiliate/Open-Platform-API (Zugang nötig), Browser-Capture per Klick, manuelle Eingabe |
| **Modi** | Install / `--update` / `--status` / `--uninstall` / `--debug` / `--non-interactive` |

---

## Schnellstart

Auf dem Proxmox-VE-Host als root (Proxmox 8/9, x86_64 oder arm64):

```bash
bash -c "$(wget -qLO - https://raw.githubusercontent.com/HatchetMan111/AliDealServer/main/install/alideals.sh)"
```

Ohne Rückfragen:

```bash
bash -c "$(wget -qLO - https://raw.githubusercontent.com/HatchetMan111/AliDealServer/main/install/alideals.sh)" -- --non-interactive
```

Mit eigener ID, statischer IP, anderem Port und Hostname:

```bash
bash -c "$(wget -qLO - https://raw.githubusercontent.com/HatchetMan111/AliDealServer/main/install/alideals.sh)" \
  -- --id 210 --hostname alideals --ip 192.168.1.50/24 --gateway 192.168.1.1 --port 8796
```

Am Ende stehen **URL, Admin-Benutzername und Admin-Passwort** in der Summary. Beim Update bleibt das Admin-Passwort erhalten und wird erneut angezeigt.

> Der Installer lädt den Quellcode aus `HatchetMan111/AliDealServer`. Für lokale Tests kann `SOURCE_TARBALL_URL=file:///pfad/zu/alideals.tar.gz` gesetzt werden.

---

## Funktionen

- **Dealradar**: Produkte mit Bild, Preis, Versand, Coins/Coupon, Zoll, Bearbeitung, offener/enthaltener MwSt. und **Landed Cost**. Filter nach Suchbegriff, Warenart, Lager, Budget, Mindestscore und Watchlist.
- **„Gleiches Produkt günstiger“**: Alternativen-Suche über die offizielle API und den lokalen Bestand. Ähnlichkeit aus Titelbegriffen, Modellnummern, GTIN, Marke und Warenart; Sortierung nach Landed Cost mit Ersparnis und Match-Konfidenz.
- **Zoll-Optimierer / Warenkorb**:
  - Gleiche Warenart bündeln: Der Pauschalzoll je Warenart fällt nur einmal an; der Optimierer zeigt Bündel-Ersparnis und Grenzkosten eines weiteren Artikels.
  - EU-Lager bevorzugen: 0 € Einfuhrzoll/Einfuhrumsatzsteuer.
  - Coins/Coupons senken die Zollbasis, sofern sie den Warenwert reduzieren.
  - Warnung bei Überschreiten der 150-€-Grenze und bei mehreren Warenarten.
  - IOSS-Häkchen: enthaltene MwSt. wird nicht doppelt addiert.
  - **Keine Empfehlung zur künstlichen Aufteilung** einer Bestellung oder falscher Warenwertangabe.
- **Watchlist & Alarme**: Zielpreis (Landed Cost), Preissturz in %, neuer Tiefstpreis; Alarme in der Glocke sowie per ntfy, Telegram, Discord oder Webhook.
- **Cron-Jobs**: Watchlist prüfen, Deal-Suche (gespeicherte Suchregel), Capture-Preise aktualisieren, Wartung. Cron-Ausdruck mit Vorschau der nächsten Läufe, Aktiv/Pause, „Jetzt ausführen“, Lauf-Historie mit Dauer/Fehlern. Persistente `next_run_at`, Jitter, Backoff, Schutz vor parallelen Läufen.
- **Chrome-Erweiterung (MV3)**: Liest nur nach Klick auf „Seite auslesen“ die aktuelle AliExpress-Produktseite (Titel, Preis, Versand, Coins, Coupons, Lager, MwSt.-Hinweis). Editierbare Vorschau vor dem Senden; zeigt danach Landed Cost und günstigere Alternativen. Keine Cookies, kein Hintergrund-Scan, kein Passwort.
- **Zollregeln editierbar**: Warenarten, Zollsätze, Schwellen, Pauschalzoll, Bearbeitungsgebühren und MwSt. sind im UI änderbar.
- **Sicherheit**: Single-Admin-Login, HttpOnly-Session-Cookie, CSRF-Schutz, verschlüsselte API-/Kanal-Zugangsdaten, gehashte Capture-Tokens (widerrufbar), URL-Allowlist nur für AliExpress.

---

## Zolllogik (Deutschland, Stand Dezember 2026)

Die Werte sind **Schätzungen**, keine verbindliche Zoll-/Steuerauskunft. Maßgeblich sind HS-Code, Ursprungsland und die aktuellen Vorgaben der Zollbehörde. Die Regeln sind mit Gültigkeitszeitraum gespeichert und im UI editierbar:

| Zeitraum | Regel |
|---|---|
| bis 30.06.2026 | ≤ 150 €: kein Zoll, nur Einfuhrumsatzsteuer; > 150 €: prozentualer Zoll je Warenart |
| 01.07.2026 – 31.10.2026 | ≤ 150 €: 3 € Pauschalzoll je Warenart |
| ab 01.11.2026 | ≤ 150 €: 3 € Zoll + 2 € Bearbeitung je Warenart (5 €); > 150 €: prozentualer Zoll + 2 € Bearbeitung je Warenart |

Zusätzlich gilt:

- **Warenwert für die 150-€-Grenze**: bezahlter Warenwert nach Coins/Coupon; bei enthaltener MwSt. netto gerechnet, ohne Versand.
- **Einfuhrumsatzsteuer**: 19 % Standard, 7 % ermäßigt je Warenart. Ist „MwSt. enthalten“ gesetzt (IOSS im AliExpress-Checkout), wird sie nicht doppelt addiert. Über 150 € gilt IOSS nicht – die App warnt.
- **EU-Lager**: keine Einfuhrgebühren; MwSt. ist im Endkundenpreis enthalten.
- **Zollsätze über 150 €**: Richtwerte je Warenart (z. B. Elektronik 0 %, Zubehör 3,3 %, Kleidung 12 %, Spielzeug 4,7 %, Sonstiges 6 %). Bitte vor dem Kauf prüfen bzw. im UI anpassen.
- **Datumslogik**: Es gilt die Regel zum aktuellen Datum; die Engine kann für Tests/Rechner ein Datum übergeben.
- **Keine Umgehung**: Die App empfiehlt nur legale Bündelungen, Lager-/Angebotsvergleiche und Coupons. Künstliches Aufteilen einer Bestellung zur Zollvermeidung, Unterfakturierung oder falsche Warenarten werden nicht unterstützt.

---

## Datenquellen & API

### Offizielle AliExpress-API (optional, für Automatik)

- Einstellungen → **AliExpress-API**: App-Key, App-Secret, optional Access-/Refresh-Token, Tracking-ID, Region, Signaturmodus (HMAC-SHA256-Standard, Varianten, MD5) und API-Basis-URL.
- **Wo bekommt man App-Key/App-Secret?** Auf der [AliExpress Open Platform](https://open.aliexpress.com/) mit einem AliExpress-/Alibaba-Konto einloggen (Sprache oben rechts auf **English** umstellbar), im [Console/Control Center](https://open.aliexpress.com/app/index.htm) eine App anlegen und dort **App Key** und **App Secret** kopieren. Für Affiliate-Endpunkte (Produktsuche, Tracking-Links) zusätzlich im [AliExpress Affiliate Portal](https://portals.aliexpress.com/) anmelden und die **Tracking-ID** holen. API-Dokumentation: [open.aliexpress.com/doc/doc.htm](https://open.aliexpress.com/doc/doc.htm). Je nach App-Typ müssen API-Berechtigungen beantragt bzw. die App freigegeben werden.
- Der Zugang muss bei AliExpress (Affiliate-/Open-Platform-Programm) **beantragt und freigeschaltet** werden. Der Installer kann ihn nicht beschaffen.
- Ohne Zugang bleiben API-Jobs (Deal-Scan, Capture-Refresh) fehlerhaft/leer; **Capture, manuelle Erfassung, Zollrechner, Watchlist auf lokalen Daten und Alternativen aus dem lokalen Bestand funktionieren weiter**.
- Die API liefert zuverlässig Produkt-/Hot-Product-Suche, Details und Affiliate-Links – **persönliche Coins/Coupons nicht**. Deshalb die Erweiterung.
- Feldnamen können je nach API-Vertrag/Version variieren; der Adapter normalisiert flexibel und speichert Rohdaten. Der Signaturmodus ist in den Einstellungen umstellbar.

### Browser-Erweiterung (Coins/Coupons/Preise aus dem eingeloggten Tab)

1. In AliDeals einloggen → **Einstellungen → Browser-Erweiterung → extension.zip** laden und entpacken.
2. In Chrome `chrome://extensions` öffnen → Entwicklermodus aktiv → „Entpackte Erweiterung laden“ → Ordner `extension/` wählen.
3. In AliDeals einen **Capture-Token** erzeugen (nur einmal sichtbar).
4. In der Erweiterung Backend-URL (z. B. `http://192.168.1.50:8796`) und Token eintragen → „Speichern & testen“ (fragt einmalig die Host-Berechtigung für diese URL ab).
5. Auf einer AliExpress-Produktseite die Erweiterung öffnen → **Seite auslesen** → Angaben prüfen → **An AliDeals senden**. Danach erscheinen Landed Cost, Warnungen und günstigere Alternativen.

Die Erweiterung nutzt nur `activeTab`, `scripting`, `storage`; sie liest die Seite ausschließlich nach Klick, überträgt keine Cookies/Passwörter und speichert Token + Backend-URL lokal in Chrome. Die Auslese-Erkennung ist heuristisch (DOM, JSON-LD, Text) – deshalb immer die editierbare Vorschau prüfen.

### Kein serverseitiges Scraping

AliDeals nutzt weder Playwright noch Chromium im Container und scrapt keine AliExpress-Seiten serverseitig. Das vermeidet Bot-Schutz-/ToS-Probleme und hält den LXC klein. Preis-/Coin-/Coupon-Daten kommen aus der offiziellen API, aus ausdrücklich ausgelösten Captures oder manueller Eingabe.

---

## Optionen

Optionen werden direkt hinter dem schließenden Anführungszeichen des Einzeilers angehängt (`... " --id 210`).

| Option | Default | Bedeutung |
|---|---|---|
| `--id ID` | nächste freie ab 200 | Container-ID (prüft `pct` und `qm`) |
| `--hostname NAME` | `alideals` | Container-Hostname |
| `--storage NAME` | automatisch | Storage fürs rootfs (Thin-Pool zuerst) |
| `--rootfs GB` | `8` | Disk-Größe in GB (mind. 4) |
| `--cores N` | `2` | vCPUs |
| `--memory MB` | `2048` | RAM in MB |
| `--swap MB` | `1024` | Swap in MB |
| `--bridge BR` | `vmbr0` | Netzwerk-Bridge |
| `--ip CIDR` | `dhcp` | statische IP, z. B. `192.168.1.50/24` |
| `--gateway GW` | – | Gateway (Pflicht bei statischer IP) |
| `--password PW` | automatisch generiert | Root-Passwort des CTs |
| `--sshkey PFAD\|URL` | – | Public-Key für SSH-Login als root |
| `--port PORT` | `8796` | Web-UI/API-Port (≥ 1024) |
| `--tz ZONE` | `Europe/Berlin` | Zeitzone im Container |
| `--privileged` / `--unprivileged` | unprivileged | Container-Modus |
| `--force` | aus | vorhandenen Container mit gleichem Hostnamen löschen und neu anlegen |
| `--yes` / `-y` | aus | Rückfragen überspringen |
| `--non-interactive` | aus | wie `--yes` |
| `--update` | – | Code + Erweiterung aktualisieren (Daten, Port, Admin-Passwort bleiben) |
| `--uninstall` | – | Container stoppen und löschen (alle Daten weg) |
| `--status` | – | Service, Version, URL, Health, Daten anzeigen |
| `--debug` | – | vollständiges `bash -x`-Trace |

Umgebungsvariablen als Defaults: `CTID`, `CT_HOSTNAME`, `CT_STORAGE`/`STORAGE`, `CT_ROOTFS`/`DISK`, `CT_CORES`/`CPU`, `CT_MEMORY`/`RAM`, `CT_SWAP`/`SWAP`, `CT_BRIDGE`/`BRIDGE`, `CT_IP`/`STATIC_IP`, `CT_GATEWAY`/`GATEWAY`, `CT_PASSWORD`, `CT_SSHKEY`/`SSHKEY`, `APP_PORT`/`PORT`, `TZ_NAME`, `SOURCE_TARBALL_URL`.

---

## Wie der Installer arbeitet

1. **Vorprüfung**: root + `pct`, Argument-Validierung, bestehenden Container mit gleichem Hostnamen finden (Update anbieten bzw. `--force`).
2. **Container**: ID frei über `pct`/`qm`/`pvesh nextid`, Storage-Wahl (Thin-Pools `lvmthin`/`zfspool`/`btrfs` zuerst), Template-Storage getrennt über `pvesm status --content vztmpl`, arch-bewusstes Debian 13/12 (amd64/arm64), `pct create` unprivileged mit `nesting=1,keyctl=1`, Start-Prüfung, partielle CTs werden bei Fehler aufgeräumt.
3. **Netz**: IPv4-Poll, DNS-Prüfung (3 Erfolge in Folge), bei Bedarf Fallback-Nameserver + DHCP-Hook.
4. **Im Container** (idempotent):
   - Pakete: `python3`, `python3-venv`, `python3-pip`, `curl`, `ca-certificates`, `tzdata` (apt mit Sandbox-Fallback). **Kein Node, kein Chromium.**
   - Quellcode-Tarball von GitHub; vorgebautes Frontend ist in `app/backend/alideals/static/` enthalten; Erweiterung nach `/opt/alideals/extension`.
   - `/opt/alideals/.venv` + `pip install -r requirements.txt`, Import-Selbsttest.
   - Systemuser `alideals`, Daten unter `/var/lib/alideals`, Admin-Passwort in `/root/alideals-admin-pass.txt` (0600) und `.env.runtime` (root:alideals, 0640). Bei bestehender DB wird das Admin-Passwort auf die Passwortdatei synchronisiert.
   - systemd-Unit mit Härtung (`ProtectSystem=strict`, `ReadWritePaths=/var/lib/alideals`, `AF_NETLINK` erlaubt), `enable` + `restart`, Healthcheck auf `/health`.
5. **Verifikation**: Service aktiv, Frontend + Erweiterung vorhanden, HTTP 200 im Container und vom Host.

---

## Erste Schritte

1. `http://<CT-IP>:8796` öffnen, mit `admin` und dem Passwort aus der Installer-Summary anmelden.
2. Ein Produkt erfassen: **Produkt erfassen** (manuell) oder Erweiterung einrichten und auf einer AliExpress-Produktseite auslesen.
3. Im **Zoll-Optimierer** Warenkorb anlegen, Positionen hinzufügen, Warenart/Lager/MwSt. prüfen; Tipps zu Bündelung und EU-Lager lesen.
4. **Watchlist** aktivieren (Zielpreis, Preissturz, Tiefstpreis) und optional Benachrichtigungskanäle anlegen.
5. Für Automatik: API-Zugang in den Einstellungen hinterlegen, **Suchregel** anlegen (wird mit Deal-Scan-Job verknüpft) und Cron-Job aktivieren. Watchlist-Job und Capture-Refresh-Job sind vorkonfiguriert (zunächst deaktiviert).
6. Zollregeln/Warenarten in den Einstellungen an die eigene Einschätzung anpassen.

---

## Update, Status, Deinstallieren

```bash
# Update (Code + Erweiterung; SQLite, Secrets, Jobs, Watchlist, Admin-Passwort bleiben)
bash -c "$(wget -qLO - https://raw.githubusercontent.com/HatchetMan111/AliDealServer/main/install/alideals.sh)" -- --update

# Status
bash -c "$(wget -qLO - https://raw.githubusercontent.com/HatchetMan111/AliDealServer/main/install/alideals.sh)" -- --status

# Deinstallieren (Container + Daten werden gelöscht; --yes überspringt Rückfrage)
bash -c "$(wget -qLO - https://raw.githubusercontent.com/HatchetMan111/AliDealServer/main/install/alideals.sh)" -- --uninstall
```

Beim Update wird der Dienst gestoppt, Code ausgetauscht, die Venv-Abhängigkeiten aktualisiert und neu gestartet. Die Erweiterung wird mit aktualisiert.

---

## Sicherheit & Backup

- **Single-Admin**: PBKDF2-Passwort-Hash, HMAC-signiertes HttpOnly-Session-Cookie (30 Tage), CSRF-Cookie + `X-CSRF-Token`-Pflicht für alle mutierenden Admin-API-Aufrufe, Login-Bremse.
- **Secrets**: API-Zugangsdaten und Kanal-Konfigurationen sind mit Fernet (Schlüssel aus `/var/lib/alideals/secret.key`) verschlüsselt in SQLite; API-Antworten maskieren Secrets. Capture-Tokens werden nur gehasht gespeichert und sind widerrufbar.
- **Netz**: Dienst lauscht auf `0.0.0.0:8796` im LAN. Für öffentlichen Zugriff Reverse Proxy mit TLS davor; nicht direkt ins Internet stellen. Cookies sind wegen LAN-HTTP nicht `Secure`; bei HTTPS-Proxy ggf. anpassen.
- **Erweiterung**: minimale Rechte (`activeTab`, `scripting`, `storage`), Host-Berechtigung nur für die eingetragene Backend-URL, Daten nur nach Klick.
- **Backup**: Container-Backup über Proxmox oder:
  ```bash
  pct exec <ID> -- sh -c 'systemctl stop alideals && cp /var/lib/alideals/alideals.db /var/lib/alideals/alideals.db.bak && systemctl start alideals'
  ```
  `/root/alideals-admin-pass.txt` und `/var/lib/alideals/secret.key` mitsichern – ohne Schlüssel sind API-/Kanal-Secrets nicht entschlüsselbar.

---

## Tests & Verifikation

| Prüfung | Ergebnis |
|---|---|
| Backend `pytest` (Zoll-Engine, Optimierer, Scheduler/DST/Backoff, Capture/URL/Matching, API-Adapter mit Mock, Notify, Auth, API-Endpunkte) | **52 passed** |
| Installer-Mock-Harness (`bash harness/run.sh`: Hilfe/Validierung, Install, Storage/Template/Arch, Idempotenz, `--force`, Update inkl. Port-/Passworterhalt, Status, Uninstall, DNS-Fallback, Fehlerfälle, Einzeiler-`--`-Parsing, kopierbare Befehlsausgabe) | **107 passed** |
| ShellCheck Installer + extrahierter In-Container-Script | sauber |
| Frontend-Build (`npm run build`) | erfolgreich (dist unter `app/backend/alideals/static/`) |
| Playwright-UI-Smoke lokal (Login, Capture, Produktdetails, Alternativen, Warenkorb/Zoll-Optimierer, Cron-Job-Ausführung, Capture-Token, Mobile 320 px ohne horizontales Scrollen) | grün |
| Erweiterungs-Extraktor gegen synthetische Produktseite (Titel, Preis, Coins, Coupon, EU-Lager, MwSt., Warnungen) | grün |

### Live-Test auf Proxmox VE (22.12.2026)

Auf dem Host `10.120.1.11` (Proxmox VE 9.1.1, x86_64) wurde AliDeals über exakt den Schnellstart-Einzeiler von `main` installiert (GitHub-Raw-URL HTTP 200). Referenz-CT: **201** (`alideals`, Debian 13, Python 3.13, 2 vCPU / 2048 MB RAM / 8 GB Disk, `local-lvm`), erreichbar unter `http://10.120.1.187:8796`.

- **Installation:** Exit 0; Template-/Storage-Auswahl, `pct create`, In-Container-Setup, venv, systemd-Service, Healthchecks im CT und vom Host (HTTP 200) sowie Summary mit Zugangsdaten liefen durch.
- **Web-UI live per Playwright:** Admin-Login, manuelle Produkterfassung, Produktdetail, Watchlist-Zielpreis, Alternativen-Suche über den lokalen Bestand, Warenkorb aus Produkt, zwei Positionen gleicher Warenart (5 € einmal statt doppelt), manuelle Position inkl. Bearbeitung, Cron-Job „Wartung“ mit Lauf-Historie `ok`, Capture-Token erzeugen/widerrufen, `extension.zip`-Download (HTTP 200, enthält `manifest.json`, `popup.html`, `popup.js`), Mobile 390 px ohne horizontales Scrollen, keine Konsole-/Page-Fehler.
- **Capture-API live:** `POST /api/v1/capture` mit erzeugtem Token → HTTP 200 und korrekte Landed Cost; `/api/v1/capture/status` → HTTP 200; ungültiger Token → HTTP 401.
- **Installer-Kommandos live:** `--status`, `--update` über die exakten README-Einzeiler; Update Exit 0, Admin-Passwort und alle Daten (Produkte, Watchlist, Warenkorb, Job-Historie, Capture-Token) blieben erhalten. Die kopierbaren Befehle in der Installer-Summary enthalten jetzt korrekt `-- --status` / `-- --update` / `-- --uninstall`.
- **Reboot:** `pct reboot 201`; Container startet mit `onboot=1`, `alideals.service` ist `enabled` und `active`, `/api/health` liefert wieder HTTP 200, Daten unverändert.
- Die Testdaten wurden anschließend aus der Live-Datenbank entfernt; der CT steht wieder im frischen Zustand mit den drei Standard-Jobs.

**Nicht in diesem Lauf verifiziert** (ehrlich):

- Echter Call der AliExpress-API mit freigeschalteten Zugangsdaten (Adapter/Signatur nur mit Fixtures getestet; Feldnamen/Signaturmodus ggf. an den eigenen Vertrag anpassen). Auf dem Live-CT ist kein API-Key hinterlegt.
- Echtes Chrome mit entpackter Erweiterung gegen eine Live-AliExpress-Seite (DOM ändert sich regelmäßig; die Vorschau ist editierbar). Erweiterung, Token-Status, Capture-Payload und `extension.zip` wurden geprüft.

Lokal ausführen:

```bash
cd AliDeals-Proxmox
uv venv .venv --python python3.10
uv pip install --python .venv/bin/python -r app/backend/requirements-dev.txt
.venv/bin/python -m pytest -q
bash harness/run.sh
bash -n install/alideals.sh && shellcheck -S warning install/alideals.sh
```

---

## Entwicklung & lokaler Start

```bash
# Backend (Factory-Modus, Scheduler aus)
ALIDEALS_DATA_DIR=/tmp/alideals-dev ALIDEALS_ADMIN_PASSWORD=testpass ALIDEALS_SCHEDULER_ENABLED=0 \
  PYTHONPATH=app/backend .venv/bin/uvicorn alideals.main:create_app --factory --host 127.0.0.1 --port 8796

# Frontend (Dev-Server mit Proxy auf 8796)
cd app/frontend && npm install && npm run dev

# Frontend für den Container bauen (direkt nach app/backend/alideals/static)
cd app/frontend && npm ci && npm run build
```

Erweiterung lokal: `/opt/alideals/extension` durch `ALIDEALS_EXTENSION_DIR=$PWD/extension` ersetzen, damit `/api/extension.zip` lokal funktioniert.

---

## Projektstruktur

```
AliDeals-Proxmox/
  install/alideals.sh              Host-Installer + In-Container-Setup
  deploy/alideals.service          systemd-Unit
  app/backend/
    requirements.txt
    alideals/
      main.py config.py db.py auth.py scheduler.py notify.py
      duty/        rules.py engine.py optimizer.py
      sources/     urls.py capture.py aliexpress_api.py
      services/    seed.py jobs.py catalog.py deals.py watches.py matching.py
      api/         deps.py routes_auth.py routes_products.py routes_basket.py
                   routes_jobs.py routes_settings.py routes_capture.py
      static/      gebautes React-Frontend (dist)
    tests/         pytest-Suite (52 Tests)
  app/frontend/                    React 18 + Vite Quelle
  extension/                       Chrome-Erweiterung (MV3)
  harness/run.sh                   Mock-Proxmox-Harness (107 Assertions)
  README.md LICENSE VERSION pytest.ini
```

---

## Lizenz

MIT – siehe [LICENSE](LICENSE). Nutzung auf eigenes Risiko; keine Zoll-, Steuer- oder Rechtsberatung.
