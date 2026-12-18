<p align="center"><img src="docs/banner.svg" alt="Denn's Hub – Dein Dashboard für Pi, PC und Proxmox" width="100%"></p>

# Denn's Hub

<p align="center">
  <a href="https://github.com/Cooper81/Denn-s-Hub/releases/download/v0.11.4/DennsHub-v0.11.4-pi4.img.xz"><img src="docs/btn-image.svg" alt="Image zum Flashen laden"></a>
  <a href="https://github.com/Cooper81/Denn-s-Hub/releases/latest/download/DennsHubCompanion-win-x64.zip"><img src="docs/btn-companion.svg" alt="Companion für Windows"></a>
  <a href="https://github.com/Cooper81/Denn-s-Hub/releases/latest/download/dennshub-pi.tar.gz"><img src="docs/btn-software.svg" alt="Nur die Hub-Software"></a>
  <a href="https://cooper81.github.io/Denn-s-Hub/"><img src="docs/btn-homepage.svg" alt="Homepage"></a>
</p>

<p align="center">
  <a href="https://github.com/Cooper81/Denn-s-Hub/actions/workflows/ci.yml"><img src="https://github.com/Cooper81/Denn-s-Hub/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <a href="https://github.com/Cooper81/Denn-s-Hub/releases/latest"><img src="https://img.shields.io/github/v/release/Cooper81/Denn-s-Hub" alt="Release"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/Lizenz-MIT-blue.svg" alt="Lizenz: MIT"></a>
</p>

Touch-Dashboard für den Raspberry Pi: PC-Werte (CPU, RAM, Festplatten, Temperatur, GPU, Netzwerk), Claude-Nutzung, Proxmox-Server und Pi-Status als Kacheln. Tippen auf eine Kachel öffnet die Detailansicht mit Verlauf. Seiten zum Wischen, Apps, Display per Home Assistant schaltbar, Auto-Update.

> Status: **Beta** – läuft auf Raspberry Pi 4 mit Display-H 10,1".

**Die Anleitung im Aussehen der Homepage:** https://cooper81.github.io/Denn-s-Hub/anleitung.html

## So sieht es aus

<table>
  <tr>
    <td width="33%" align="center"><a href="site/screenshots/pc.jpg"><img src="site/screenshots/pc.jpg" alt="PC-Seite"></a><br><sub>PC-Seite</sub></td>
    <td width="33%" align="center"><a href="site/screenshots/proxmox.jpg"><img src="site/screenshots/proxmox.jpg" alt="Proxmox-Seite"></a><br><sub>Proxmox-Seite</sub></td>
    <td width="33%" align="center"><a href="site/screenshots/claude.jpg"><img src="site/screenshots/claude.jpg" alt="Detailansicht der Claude-Kachel"></a><br><sub>Detailansicht (Claude)</sub></td>
  </tr>
</table>

<sub>Bilder mit erfundenen Demo-Daten bei 1024 × 600 Pixeln (Größe des Pi-Displays).</sub>

## Funktionen

<table>
  <tr>
    <td width="33%" valign="top"><h3>Kacheln mit Details</h3>Wert, Statusbalken und Farbwarnung. Ein Tipp öffnet Verlauf und alle Einzelwerte.</td>
    <td width="33%" valign="top"><h3>Seiten zum Wischen</h3>„PC“, „Proxmox“ und „Apps“. Ist dein PC aus, zeigt der Hub von selbst die Proxmox-Seite.</td>
    <td width="33%" valign="top"><h3>Editor am PC</h3>Kacheln umbenennen, färben, ausblenden, neue anlegen, mit Live-Vorschau.</td>
  </tr>
  <tr>
    <td valign="top"><h3>Apps</h3>Web-Apps und arm64-Programme per URL installieren, z. B. Denn's IPTV.</td>
    <td valign="top"><h3>Windows-Companion</h3>Sendet CPU, RAM, Laufwerke, GPU, Temperaturen und Netzwerk an den Hub.</td>
    <td valign="top"><h3>Claude-Nutzung</h3>Schätzung aus den lokalen Claude-Code-Logs, ohne Zugangsdaten.</td>
  </tr>
  <tr>
    <td valign="top"><h3>Proxmox</h3>Server, VMs, Speicher, Backups über einen schreibgeschützten API-Token.</td>
    <td valign="top"><h3>Home Assistant</h3>Display per MQTT-Discovery als Schalter in Automationen.</td>
    <td valign="top"><h3>Sicheres Auto-Update</h3>Von GitHub, mit Prüfsumme und automatischem Zurückrollen. Keine Cloud, keine Tracker.</td>
  </tr>
</table>

## Download

| Was | Wofür | Datei |
| --- | --- | --- |
| **Fertiges Image** (ca. 970 MB) | Raspberry Pi 4 neu aufsetzen: flashen, [Einrichtungsdatei](#fertiges-image-flashen-statt-installieren) ausfüllen, starten | [DennsHub-v0.11.4-pi4.img.xz](https://github.com/Cooper81/Denn-s-Hub/releases/download/v0.11.4/DennsHub-v0.11.4-pi4.img.xz) · [SHA-256](https://github.com/Cooper81/Denn-s-Hub/releases/download/v0.11.4/DennsHub-v0.11.4-pi4.img.xz.sha256) |
| **Companion für Windows** | Tray-Programm, braucht die [.NET-8-Desktop-Runtime](https://dotnet.microsoft.com/download/dotnet/8.0) | [DennsHubCompanion-win-x64.zip](https://github.com/Cooper81/Denn-s-Hub/releases/latest/download/DennsHubCompanion-win-x64.zip) |
| **Nur die Hub-Software** | Pi mit vorhandenem Raspberry Pi OS Lite (64-Bit) | [dennshub-pi.tar.gz](https://github.com/Cooper81/Denn-s-Hub/releases/latest/download/dennshub-pi.tar.gz) |

Alle Versionen, Änderungen und Prüfsummen stehen unter [Releases](https://github.com/Cooper81/Denn-s-Hub/releases).

---

## Hardware

- Raspberry Pi 4 Model B, Raspberry Pi OS (64-bit, Trixie)
- 10,1" LCD „Display-H“, 1024×600, USB-Touch (Helligkeit am Drehrad des Displays)

## Fertiges Image (flashen statt installieren)

Statt von Hand zu installieren, kannst du das fertige Image mit dem **Raspberry Pi Imager** auf die SD-Karte schreiben:

1. Lade `DennsHub-<Version>-pi4.img.xz` aus den [Releases](https://github.com/Cooper81/Denn-s-Hub/releases) (nur Versionen, an denen die Datei hängt).
2. Imager: *Betriebssystem → Eigenes Image verwenden* → die Datei wählen, SD-Karte wählen und schreiben. (Das „Anpassen“-Fenster des Imagers gibt es für eigene Images nicht; das erledigt die Datei im nächsten Schritt.)
3. **Einrichtungsdatei ausfüllen:** Nach dem Schreiben erscheint die SD-Karte im Explorer (Laufwerk `bootfs`). Öffne darauf `dennshub-setup.txt` mit dem Editor und trage hinter dem `=` **Benutzer**, **Passwort** (mindestens 8 Zeichen) und, falls kein Netzwerkkabel angeschlossen wird, **WLAN-Name und -Passwort** ein. `SSH=yes` schaltet den Fernzugriff ein. Speichern. Das Image hat keinen bekannten Zugang; ohne diese Datei kommst du nicht per SSH auf den Pi.
4. SD-Karte in den Pi stecken. Beim ersten Start richtet er Benutzer, SSH und WLAN ein und **löscht die Zugangsdaten wieder aus der Datei**. Ob es geklappt hat, steht in `dennshub-setup.log` auf der SD-Karte. Danach erscheint das Dashboard.
5. Das **Kopplungs-Token** für den Windows-Companion steht danach auf der SD-Karte in `dennshub-token.txt`, oder auf dem Pi mit `sudo grep token /etc/dennshub/config.yaml`. Datei nach dem Koppeln löschen.

Jeder Pi bekommt beim ersten Start sein eigenes Token; im Image steckt kein Geheimnis. Danach aktualisiert sich der Hub wie gewohnt selbst. Proxmox, Home Assistant und MQTT trägst du anschließend in `/etc/dennshub/config.yaml` ein.

## Installation auf dem Pi

Voraussetzung: Raspberry Pi OS Lite (64-Bit), per SSH erreichbar. Dann auf dem Pi:

```bash
curl -fsSL -o dennshub-pi.tar.gz https://github.com/Cooper81/Denn-s-Hub/releases/latest/download/dennshub-pi.tar.gz
tar -xzf dennshub-pi.tar.gz && cd dennshub
sudo bash ./install.sh         # Backend + Touch-Kiosk
sudo reboot
```

Nur Backend (ohne Kiosk): `sudo bash ./install.sh --no-kiosk`. Entfernen: `sudo bash ./uninstall.sh` (`--purge` löscht auch die Konfiguration). Der Installer ist wiederholbar und behält deine Konfiguration.

## Updates

- **Pi:** Der Hub prüft alle 6 Stunden, ob auf GitHub eine neuere Version vorliegt, und zeigt dann „Update … verfügbar“ in der Fußzeile. Ein Zeitgeber (`dennshub-update.timer`, täglich um 10:00, damit ein Neustart des Kiosks nicht ein nachts ausgeschaltetes Display einschaltet) installiert sie automatisch: Download, **SHA-256-Prüfung** gegen `SHA256SUMS`, sicheres Entpacken, Sicherung der alten Version, Neustart, Gesundheitsprüfung – und bei einem Fehler **automatischer Rollback**. Das Ergebnis steht in `/var/lib/dennshub/update-status.json`.
- **Sofort installieren:** Im Companion Tray-Menü „Hub-Update (Pi) prüfen …“ oder auf dem Pi `sudo systemctl start dennshub-update`.
- **Einstellungen** in `/etc/dennshub/config.yaml`: `updates: {enabled: true, channel: stable, auto_install: true}` (`channel: beta` für Vorabversionen, `auto_install: false` = nur Hinweis, Installation auf Anfrage).
- **Windows-Companion:** Prüft beim Start und täglich auf GitHub und **fragt vor jeder Installation**. Tray-Menü „Nach Updates suchen“.

Releases erscheinen unter [Releases](https://github.com/Cooper81/Denn-s-Hub/releases) mit Pi-Archiv, Companion-ZIP und `SHA256SUMS`.

## Entwicklung und Release

Tests: `cd firmware && python -m pytest`. Ein Release entsteht, wenn ein Tag `vX.Y.Z` gepusht wird (die Version in `firmware/dennshub/__init__.py` und in der `.csproj` muss zum Tag passen); GitHub Actions baut dann Pi-Archiv und Companion und veröffentlicht sie samt Prüfsummen. Die Homepage liegt in `site/` und wird per GitHub Pages veröffentlicht.

Getestet auf: Raspberry Pi 4 Model B, Raspberry Pi OS Lite 64-bit, Display-H 10,1" (1024×600, USB-Touch).

Der Installer legt `/etc/dennshub/config.yaml` an und zeigt einmalig das Kopplungs-Token für den Windows-Companion.
Bildschirm drehen: `DENNSHUB_ROTATION` in `/etc/dennshub/kiosk.env` (`normal`, `90`, `180`, `270`).

Logs: `journalctl -u dennshub -f` und `journalctl -u dennshub-kiosk -f`.

## Windows-Companion

Tray-Programm, das CPU, RAM, Festplatten, Temperatur, GPU und Netzwerk des PCs an den Hub schickt (`companion-windows/`, .NET 8, Sensoren über LibreHardwareMonitor).

1. ZIP entpacken, `DennsHubCompanion.exe` starten (benötigt die .NET-8-Desktop-Runtime).
2. Im Einstellungsfenster Adresse des Hubs (z. B. `http://DennsHub.local:8080`) und das Kopplungs-Token vom Pi eintragen, **Verbindung testen**, **Speichern**.
3. Das Token wird per Windows-DPAPI verschlüsselt in `%APPDATA%\DennsHub\companion.json` gespeichert.
4. CPU-Temperatur und -Takt liefert Windows nur mit Admin-Rechten: Tray-Menü → „Mit Admin-Rechten neu starten“.

Bauen: `dotnet publish companion-windows/DennsHub.Companion -c Release -r win-x64 --self-contained false -p:PublishSingleFile=true`
Schnelltest ohne Fenster: `DennsHubCompanion.exe --once --url http://DennsHub.local:8080 --token <TOKEN>`

## Seiten, Wischen und Kacheln verschieben

- **Zwei Seiten:** „PC“ und „Proxmox“. Wechseln per Tipp auf den Tab oben oder durch **Wischen** nach links/rechts.
- **Auto-Wechsel:** Ist der Windows-PC mehr als 20 s nicht erreichbar, zeigt der Hub automatisch die Proxmox-Seite (Seiten ohne `requires: pc`). Kommt der PC zurück, geht es zur PC-Seite zurück. Wechselst du selbst die Seite, bleibt sie stehen.
- **Kacheln verschieben:** Kachel **lange drücken** (ca. 0,7 s), bis alle wackeln, dann mit dem Finger an die neue Stelle ziehen. **Fertig** oben beendet den Modus (sonst nach 60 s). Die Reihenfolge bleibt auch nach einem Neustart erhalten (`/var/lib/dennshub/layout.json`).
- Verschieben geht nur direkt am Display; aus dem Netzwerk nur mit dem Token (`POST /api/layout`).
- Die Proxmox-Kacheln zeigen Demo-Daten, bis die Proxmox-Anbindung (unten) eingerichtet ist.

## Proxmox-Anbindung

Der Hub liest die Proxmox-API mit einem **schreibgeschützten Token** (nur Ansehen, nichts ändern):

1. In Proxmox: *Datacenter → Permissions → API Tokens → Add*, Benutzer z. B. `DennsHUB@pam`, Token-ID `dennshub`, „Privilege Separation“ an. Das **Secret wird nur einmal angezeigt**.
2. *Datacenter → Permissions → Add*: Rolle **PVEAuditor** auf Pfad `/` (Propagate an) für den **Benutzer** und für den **API-Token**.
3. Auf dem Pi in `/etc/dennshub/config.yaml` ergänzen (Secret nur dort eintragen, nie in Git oder Chat):

```yaml
proxmox:
  enabled: true
  url: "https://192.168.1.10:8006"
  token_id: "DennsHUB@pam!dennshub"
  token_secret: "HIER-DAS-SECRET"
  verify_tls: false      # false = selbstsigniertes Proxmox-Zertifikat akzeptieren
```

4. `sudo systemctl restart dennshub`, dann prüfen: `curl -s http://127.0.0.1:8080/api/health` – bei `"proxmox":{"ok":true...}` läuft es; sonst steht in `error` eine verständliche Meldung (z. B. „Token abgelehnt“, „Keine Berechtigung“, „nicht erreichbar“).

Kacheln: Server-CPU, -RAM, VMs & Container (mit Liste), Speicher (je Pool), Last, Netzwerk, Backup (letzter `vzdump`-Lauf, bei Fehler rot) und Laufzeit/Version. Alle 10 s aktualisiert; ist Proxmox nicht erreichbar, zeigen die Kacheln „Offline“ und der Hub läuft normal weiter.

## Hub-Editor (am PC)

Im Tray-Menü des Companions: **Kacheln bearbeiten (Hub-Editor) …**. Dort kannst du

- Kacheln **umbenennen**, die **Farben** (Verlauf) und die **Warn-/Kritisch-Schwellen** ändern,
- Kacheln **ausblenden** und wieder einblenden (eingebaute Kacheln lassen sich nur ausblenden),
- **neue Kacheln** anlegen: eine **Proxmox-VM/-Container** (per VMID), einen **Home-Assistant-Wert** (Entity-ID, optional mit Skala für den Balken) oder einen **Wert von diesem PC** (Laufwerk belegt in % oder die erste Zeile einer Textdatei),
- den **Hub-Dienst neu starten**, den **Pi neu starten** oder **ausschalten**.

Oben im Editor siehst du eine **Live-Vorschau** des Dashboards: Kachel anklicken wählt sie aus, mit der Maus ziehen ändert die Reihenfolge (braucht die WebView2-Runtime von Windows). Änderungen gelten sofort auf dem Display. Die Einstellungen liegen auf dem Pi in `/var/lib/dennshub/tiles.json`, die Reihenfolge wie bisher in `layout.json`. Für Home-Assistant-Kacheln trägst du in `/etc/dennshub/config.yaml` unter `homeassistant:` Adresse und einen *Long-Lived Access Token* selbst ein (Profil → Sicherheit). Die Quellen der PC-Wert-Kacheln bleiben auf dem PC (`%APPDATA%\DennsHub\companion.json`); der Hub kann dem Companion keine Dateien zum Lesen vorgeben. Neustart und Ausschalten laufen über einen kleinen Root-Dienst (`dennshub-system.path`), der nur diese drei festen Aktionen kennt.

## Apps per URL installieren

Im Editor: **App installieren …**. Zwei Arten:

- **Web-App:** Eine Webseite (z. B. Home Assistant, Wetter, YouTube) wird als Kachel auf der Seite „Apps“ angelegt. Es wird nichts installiert; die Seite öffnet sich im eigenen Chromium-Fenster. Zum Beenden **eine Ecke des Displays 3 Sekunden gedrückt halten** (siehe Notausgang unten).
- **Linux-Programm (arm64):** Der Pi lädt die Datei von der URL (`.tar.gz`, `.tar.xz`, `.zip` oder ein einzelnes arm64-Programm wie ein AppImage), prüft sie und legt eine Kachel an. Gib wenn möglich die **SHA-256-Prüfsumme** an; der Pi verwirft die Datei, wenn sie nicht stimmt. Enthält ein Archiv mehrere Programme, nennst du die Startdatei.

Sicherheit: Installierte Programme liegen im Datenordner des Hub-Benutzers (`/var/lib/dennshub/apps`) und laufen **ohne Admin-Rechte**. Der Pi prüft die Architektur (nur aarch64), entpackt Archive mit Pfad- und Linkprüfung und begrenzt die Größe (700 MB). Die Startzeile baut der Hub selbst; über die Schnittstelle kann man keine eigenen Befehle einschleusen. Installieren und Entfernen geht nur mit dem Token (nicht am Display), und Anfragen fremder Webseiten werden abgewiesen. Installiere nur Programme aus Quellen, denen du vertraust. Fehlende Programme (z. B. Bibliotheken) siehst du im Protokoll `/var/lib/dennshub/app-<id>.log`. Entfernen: Kachel im Editor wählen → „Entfernen“ (löscht auch die Dateien).

## Apps (z. B. Denn's IPTV)

Neben „PC“ und „Proxmox“ gibt es die Seite **Apps** mit einer Kachel pro Programm. Ein Tipp startet die App im Vollbild über dem Dashboard; beendest du sie, ist das Dashboard wieder da. Tippst du die Kachel einer laufenden App noch einmal an, wird sie beendet.

**Notausgang**, falls eine App den Bildschirm verdeckt und sich nicht schließen lässt: **eine Ecke des Touch-Displays 3 Sekunden gedrückt halten** (jede der vier Ecken, die App wird beendet und das Dashboard ist wieder da), im Windows-Companion Tray-Menü „App auf dem Pi-Display beenden“, in Home Assistant der Knopf **„Apps beenden“** (kommt per MQTT-Discovery) oder `POST /api/apps/stop` (mit Token).

Welche Programme es gibt, steht in `/etc/dennshub/config.yaml`. Über die Schnittstelle kann nur gestartet werden, was dort steht (nach Kennung), nie ein beliebiger Befehl:

```yaml
apps:
  - id: iptv
    title: "Denn's IPTV"
    description: "Live-TV, Filme und Serien"
    command: ["/opt/denns-iptv/denns_iptv"]
    requires: ["/opt/denns-iptv/denns_iptv"]   # optional: was vorhanden sein muss (Standard: der Befehl selbst)
    # env: {MEIN_WERT: "1"}                    # optionale Umgebungsvariablen
```

**Denn's IPTV auf dem Pi (arm64), automatisch:** Ist die App noch nicht installiert, zeigt die Kachel „Installieren“: antippen, bestätigen, fertig. Oder im Editor **IPTV installieren / aktualisieren**. Der Pi lädt die neueste Version von GitHub (`Cooper81/Denn-s-IPTV`), prüft sie mit der Prüfsumme der Version (`SHA256SUMS`) und installiert sie nach `/var/lib/dennshub/apps/iptv`. Die Systempakete (`libmpv2`, `libsecret-1-0`, `gnome-keyring`, `dbus`) bringen Installer und Updater mit. Eine Installation nach `/opt/denns-iptv` funktioniert weiter, die neuere im Datenordner hat Vorrang.

**Update aus der IPTV-App:** Die App meldet selbst, wenn es eine neuere Version gibt. Zeigt sie „Jetzt aktualisieren“, ruft sie dafür den Hub auf (`POST $DENNS_HUB_URL/api/apps/iptv/update`). Der Hub schließt die App, installiert die neueste Version (mit Prüfsumme) und startet sie wieder.

**Von Hand:** Paket `denns-iptv-<Version>-linux-arm64.tar.gz` nach `/opt` entpacken und `libmpv2` installieren:

```bash
sudo apt install -y libmpv2 libsecret-1-0 gnome-keyring dbus
sudo tar -xzf denns-iptv-<Version>-linux-arm64.tar.gz -C /opt
ldd /opt/denns-iptv/denns_iptv | grep "not found"    # leer = alle Bibliotheken da
```

Die App speichert Zugangsdaten über *libsecret*, das einen Schlüsselbund-Dienst braucht. Ohne Desktop gibt es keinen, deshalb startet die Kachel sie in einer eigenen kurzen D-Bus-Sitzung mit `gnome-keyring`; die Daten liegen im Benutzerordner des Hubs (`/var/lib/dennshub`), Anmeldungen bleiben also erhalten. Fehlt eines der Pakete, zeigt die Kachel „Nicht installiert – Fehlt: …“.

Hinweise: Auf dem Display gibt es keine Bildschirmtastatur; Zugangsdaten einer App also einmal mit angeschlossener USB-Tastatur eingeben. Läuft ein Hub-Neustart (z. B. durch ein Update), wird die App beendet. Das Protokoll einer App steht in `/var/lib/dennshub/app-<id>.log`.

## Home Assistant: Display ein-/ausschalten (MQTT)

Der Hub meldet sich per **MQTT-Discovery** bei Home Assistant an und erscheint als Gerät „Denn's Hub“ mit dem Schalter **`switch.dennshub_display`**.

1. Home Assistant braucht die **MQTT-Integration** mit demselben Broker (Einstellungen → Geräte & Dienste → MQTT; Discovery ist standardmäßig an).
2. Auf dem Pi in `/etc/dennshub/config.yaml` ergänzen (Zugangsdaten nur dort, nie in Git oder Chat):

```yaml
mqtt:
  enabled: true
  host: "192.168.1.20"
  port: 1883
  username: ""      # nur ausfüllen, wenn der Broker eine Anmeldung verlangt
  password: ""
```

3. `sudo systemctl restart dennshub`, dann `curl -s http://127.0.0.1:8080/api/health`: bei `"mqtt":{"connected":true...}` läuft es, sonst steht in `error` der Grund.

Themen: Befehl `dennshub/display/set` (`ON`/`OFF`), Zustand `dennshub/display/state`, Verfügbarkeit `dennshub/status`.

**Was „aus“ bedeutet** (`screen.off_mode`): `power` (Standard) = schwarzes Bild und HDMI-Ausgang aus, Aufwecken nur per Home Assistant oder API; `blank` = nur schwarzes Bild, ein Tipp weckt auf. Die Hintergrundbeleuchtung des Panels lässt sich nicht per Software schalten (Drehrad am Display). Zeigt das Panel bei abgeschaltetem HDMI-Signal „Kein Signal“ mit Licht, nimm `off_mode: blank`.

API (aus dem Netzwerk mit Token): `POST /api/display` mit `{"on": false}`.

## Claude-Nutzung (Schätzung)

Der Companion liest die lokalen Claude-Code-Logs (`~/.claude/projects/**/*.jsonl`, auch `CLAUDE_CONFIG_DIR`) und zeigt auf der Claude-Kachel:

- **Session (5 h):** Fenster nach der Regel von `ccusage` (Start mit der ersten Nachricht, abgerundet auf die volle Stunde, Dauer 5 h) inkl. Reset-Zeit.
- **Woche:** die letzten 7 Tage, dazu Heute, Monat und Aufteilung nach Opus/Sonnet/Haiku.
- **Prozent** beziehen sich auf dein Limit: im Einstellungsfenster eintragen (Mio Tokens) oder `0` = automatisch (dein bisher höchster Verbrauch; bei weniger als 14 Tagen Verlauf noch ungenau).

Gezählt werden Input + Output + Cache-Aufbau; gelesener Cache wird separat ausgewiesen. **Das ist eine Schätzung:** Anthropic bietet keine öffentliche Schnittstelle für Abo-Limits, und Chats in der Claude-App oder im Browser stehen nicht in diesen Logs. Es werden keine Zugangsdaten und keine inoffiziellen Endpunkte benutzt.

## Hub auf dem Pi aktualisieren

Archiv auf den Pi kopieren, entpacken und den Installer erneut ausführen (er behält deine Konfiguration):

```bash
tar -xzf dennshub-0.2.0-pi.tar.gz && cd dennshub && sudo bash ./install.sh && sudo reboot
```

## Entwicklung am PC (Demo-Daten)

```powershell
cd firmware
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt pytest httpx
.venv\Scripts\python -m dennshub --mock
.venv\Scripts\python -m pytest
```

Dann `http://127.0.0.1:8080` öffnen. Mit `?kiosk=1` wird der Mauszeiger ausgeblendet (wie auf dem Pi).

## Logo

Das Logo liegt an genau einer Stelle: `firmware/web/assets/logo.webp`.

## Lizenz

MIT – © 2026 Cooper81
