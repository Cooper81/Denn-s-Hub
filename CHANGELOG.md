# Changelog

## 0.13.2
- **Mauszeiger im Dashboard:** Nach einem Neustart stand der Zeiger wieder in der Mitte. Auch das Dashboard schiebt ihn jetzt in die rechte untere Ecke (wirkt ab dem naechsten Start des Displays).

## 0.13.1
- **Mauszeiger in Apps:** Nach dem Start einer App (Web-App, IPTV, Programm) schiebt der Hub den Zeiger in die rechte untere Ecke, statt dass er mitten im Bild steht.

## 0.13.0
- **App-Symbole auf den Kacheln:** Web-Apps zeigen das Symbol ihrer Webseite, Programme (auch Denn's IPTV) ein mitgeliefertes Logo. Vorhandene Web-Apps bekommen ihres nach dem Update automatisch.
- **Eigenes Bild:** Im Editor und beim Installieren laesst sich die URL eines Bildes angeben; es hat Vorrang, ein leeres Feld nimmt wieder das der App. Gilt auch fuer IPTV.

## 0.12.1
- **Fix:** Nach einem Update zeigte das Display weiter die alte Oberflaeche (z. B. keine Nachfrage zum Installieren von IPTV). Der Browser fragt jetzt immer nach neueren Dateien, und die Seite laedt sich neu, sobald der Hub eine neue Version meldet.

## 0.12.0
- **IPTV am Display installieren:** Ist Denn's IPTV noch nicht installiert (z. B. nach dem Flashen des Images), zeigt die Kachel „Installieren“. Antippen fragt nach und installiert die neueste Version von GitHub (mit Pruefsumme), ganz ohne PC. Die Kachel zeigt „Installiere …“, danach „Starten“.

## 0.11.4
- **Fix Ton ueber HDMI:** Das Skript fand die HDMI-Soundkarte nicht, weil der Kernel sie `vc4hdmi0` statt `vc4-hdmi-0` nennt (jetzt beides, mit Test anhand der echten Kartenliste eines Pi 4). Neu: `dennshub-audio.service` legt bei jedem Start die Tonausgabe auf den Monitor, falls noch keine `/etc/asound.conf` existiert; Installer, Image und Updater richten den Dienst ein.

## 0.11.3
- **Web-Apps nachtraeglich aendern:** Im Hub-Editor zeigt die Kachel einer installierten Web-App ihre Adresse (URL); aendern, „Uebernehmen“, gilt ab dem naechsten Start der App. Neue Schnittstelle `PUT /api/apps/<id>` (Token noetig).

## 0.11.2
- **Fix:** Beim ersten Start des Images blieb der Pi bei `dennshub-setup.service` haengen (SSH wartet auf das Netzwerk, das Netzwerk auf das Setup). Das Skript startet SSH jetzt nicht mehr blockierend, jeder Befehl darin hat ein Zeitlimit, und der Dienst hat ein Startlimit von 90 Sekunden.

## 0.11.1
- **Einrichtungsdatei fuer das Image:** Das „Anpassen“-Fenster des Raspberry Pi Imagers gibt es fuer eigene Images nicht. Statt dessen liegt `dennshub-setup.txt` auf der SD-Karte (am PC ausfuellen): Benutzer, Passwort, SSH und WLAN werden beim naechsten Start eingerichtet, danach werden die Zugangsdaten aus der Datei entfernt. Ergebnis in `dennshub-setup.log` (ohne Passwoerter).

## 0.11.0
- **Fertiges Pi-Image** (Raspberry Pi OS Lite 64-bit + Denn's Hub + Touch-Kiosk) zum Flashen mit dem Raspberry Pi Imager; wird mit pi-gen in GitHub Actions gebaut (Workflow „Image“, `pi-gen` auf einen festen Stand festgelegt). Benutzer, Passwort, WLAN und SSH setzt man im Imager.
- Jeder Pi erzeugt beim ersten Start ein eigenes Kopplungs-Token (`dennshub-firstboot.service`); im Image steckt kein Geheimnis. Das Token liegt in `dennshub-token.txt` auf der Boot-Partition.
- `install.sh --image` fuer den Image-Bau (keine Dienste starten, kein Token).

## 0.10.1
- **Update aus der IPTV-App:** `POST /api/apps/<id>/update` (am Display ohne Token, aus dem Netz mit Token): der Hub schliesst die App, installiert die neueste Version mit Pruefsumme und startet sie neu; bei einem Fehler kommt die alte Version zurueck. Die Kachel zeigt waehrenddessen „Aktualisiere …“.
- Apps bekommen die Umgebungsvariable `DENNS_HUB_URL` (z. B. `http://127.0.0.1:8080`).

## 0.10.0
- **Notausgang am Touch:** Eine Ecke des Displays 3 Sekunden gedrueckt halten beendet die laufende App (jede der vier Ecken). Noetig fuer Apps ohne eigenen Schliessen-Knopf, z. B. Web-Apps. Der Hub liest dafuer das Touch-Geraet direkt (`/dev/input`).
- **Denn's IPTV im Editor installieren/aktualisieren:** Der Pi laedt die neueste Version von GitHub, prueft sie mit `SHA256SUMS` und installiert sie nach `/var/lib/dennshub/apps/iptv`; ohne Pruefsumme wird abgebrochen. Eine Installation unter `/opt/denns-iptv` funktioniert weiter.
- Installer und Updater bringen die Pakete fuer IPTV mit (`libmpv2`, `libsecret-1-0`, `gnome-keyring`, `dbus`).

## 0.9.0
- **Apps per URL installieren** (Editor > „App installieren …“): Web-Apps (Webseite als Kachel) und Linux-arm64-Programme (Download durch den Pi mit optionaler SHA-256-Pruefsumme, Architektur-Pruefung, sicheres Entpacken, ohne Admin-Rechte im Datenordner). Installierte Apps lassen sich im Editor wieder entfernen.
- **Sicherheit:** Editor-, System- und Installations-Schnittstellen verlangen immer das Token (auch von `127.0.0.1`); Anfragen mit fremdem `Origin` an die Display-Schnittstellen werden abgewiesen, damit eine Webseite auf dem Pi den Hub nicht steuern kann.

## 0.8.1
- **Live-Vorschau im Hub-Editor:** Der Editor zeigt das Dashboard so, wie es auf dem Display aussieht, mit laufenden Werten. Kachel anklicken waehlt sie zum Bearbeiten, mit der Maus ziehen aendert die Reihenfolge, Aenderungen an Titel, Farbe oder Sichtbarkeit erscheinen sofort. Braucht die WebView2-Runtime (in Windows 11 enthalten); ohne sie arbeitet der Editor wie bisher ohne Vorschau.
- Hub: neuer Editor-Modus der Web-Oberflaeche (`/?editor=1`); die Vorschau schickt das Token nur im Header, nie in der Adresse.

## 0.8.0
- **Hub-Editor im Companion** (Tray-Menue „Kacheln bearbeiten“): Kacheln umbenennen, Farben und Warn-/Kritisch-Schwellen aendern, ausblenden, Hub neu starten, Pi neu starten oder ausschalten.
- **Neue Kacheln:** Proxmox-VM/-Container (VMID), Home-Assistant-Wert (Entity-ID, optionale Skala; neuer Abschnitt `homeassistant:` in der Konfiguration) und „Wert von diesem PC“ (Laufwerk oder Textdatei; die Quelle bleibt auf dem PC).
- Neue API `/api/config/tiles` und `/api/system/{restart-hub|reboot|poweroff}` (Token noetig) sowie der Root-Dienst `dennshub-system.path` mit festen Aktionen.
- Neu in Pi-Installer und -Updater: die Units `dennshub-system.*`.

## 0.7.5
- Denn's IPTV wird mit `DENNS_KIOSK=1` gestartet: ein IPTV-Build mit Kiosk-Modus laeuft dann im Vollbild ohne Titelleiste. Aeltere Builds ignorieren die Variable.

## 0.7.5
- Denn's IPTV wird mit `DENNS_KIOSK=1` gestartet; ein passender IPTV-Build zeigt dann keine Titelleiste und laeuft im Vollbild. Aeltere Builds ignorieren die Variable.

## 0.7.4
- Ton ueber die Monitor-Lautsprecher: Installer und Updater erkennen den belegten HDMI-Anschluss und setzen die passende Soundkarte als Standard (`/etc/asound.conf`, eine vorhandene Datei bleibt unveraendert).

## 0.7.3
- Apps (z. B. Denn's IPTV) starten mit dem durchsichtigen Cursor-Theme, damit der Mauszeiger auf dem Touch-Display nicht mehr sichtbar ist.

## 0.7.2
- Denn's IPTV startet in einer eigenen D-Bus-Sitzung mit `gnome-keyring`, damit das Speichern der Anmeldung (libsecret) nicht mehr abstürzt. Die Kachel prüft dafür alle nötigen Programme (`requires`) und nennt, was fehlt.

## 0.7.1
- Der Mauszeiger wird beim Start einmal in den Browser geschoben (`wlrctl`), damit er unsichtbar wird; `wlrctl` wird vom Installer und vom Updater nachinstalliert.
- Der Kiosk-Browser fragt nie nach einem Schlüsselbund-Passwort (`--password-store=basic`), auch wenn ein Schlüsselbund-Dienst installiert ist.

## 0.7.0
- Neue Seite **Apps**: Kacheln zum Starten von Programmen im Vollbild auf dem Display, zuerst Denn's IPTV (arm64). Tippen startet, erneutes Tippen beendet.
- Notausgang: Companion-Menü „App auf dem Pi-Display beenden“ und MQTT-Knopf „Apps beenden“ in Home Assistant.
- Der Hub-Benutzer ist jetzt auch in der Gruppe `audio` (Ton für Apps).

## 0.6.5
- Die tägliche Update-Prüfung läuft jetzt um 10:00 Uhr (vorher 04:30), damit ein Update nicht ein nachts ausgeschaltetes Display wieder einschaltet.

## 0.6.4
- Der Mauszeiger ist im Kiosk-Modus jetzt unsichtbar (transparentes Zeiger-Thema für den Kiosk).
- Die Änderungen dieser Version stehen im Update-Dialog des Companions statt eines Links.

## 0.6.3
- Test-Version für den Auto-Update-Weg mit dem korrigierten Updater (keine funktionalen Änderungen).

## 0.6.2
- Fix: Das Pi-Update scheiterte beim Installieren der Python-Pakete, weil der Update-Dienst im ersetzten Firmware-Ordner stand. Der Rollback hat den Hub dabei korrekt auf der alten Version gehalten.
- Der Updater schreibt Fehlermeldungen von Befehlen ins Protokoll (`journalctl -u dennshub-update`).

## 0.6.1
- Test-Version für den Auto-Update-Weg (keine funktionalen Änderungen).

## 0.6.0
- Auto-Update für den Hub (Pi): tägliche Prüfung gegen GitHub-Releases, Prüfsumme (SHA-256), sicheres Entpacken, automatischer Rollback.
- Auto-Update für den Windows-Companion (fragt vor jeder Installation), „Hub-Update (Pi)“ im Tray-Menü.
- Homepage (GitHub Pages) und automatische Builds/Releases (GitHub Actions).

## 0.5.0
- Home Assistant per MQTT: Display ein-/ausschalten (MQTT-Discovery, Schalter `switch.dennshub_display`).

## 0.4.0
- Proxmox-Seite mit echten Daten über einen schreibgeschützten API-Token.

## 0.3.0
- Zwei Seiten (PC, Proxmox) mit Tabs und Wischen, Auto-Wechsel bei ausgeschaltetem PC, Kacheln per Finger verschieben.

## 0.2.0
- Claude-Nutzung (Schätzung aus lokalen Claude-Code-Logs): 5-Stunden-Session und Woche.

## 0.1.0
- Kachel-Oberfläche im Denn's-IPTV-Design, Pi-Kiosk-Installer, Windows-Companion.
