# Sicherheit

Denn's Hub läuft in deinem lokalen Netzwerk und sollte nicht ins Internet freigegeben werden.

- Der Hub nimmt PC-Daten nur mit dem **Kopplungs-Token** an; Änderungen aus dem Netzwerk (Kachel-Reihenfolge, Display, Update) ebenfalls. Direkt am Display (localhost) ist kein Token nötig.
- Zugangsdaten (Hub-Token, Proxmox-Secret, MQTT-Passwort) stehen nur in `/etc/dennshub/config.yaml` (nur für root und den Hub lesbar) – nie im Repository. Der Windows-Companion speichert sein Token per Windows-DPAPI verschlüsselt.
- Updates stammen nur aus dem eingetragenen GitHub-Repository und werden vor der Installation per SHA-256 geprüft; fehlgeschlagene Updates werden zurückgerollt.
- Proxmox: nur einen **schreibgeschützten** Token (Rolle `PVEAuditor`) verwenden.

**Sicherheitslücke gefunden?** Bitte nicht öffentlich als Issue melden, sondern über [GitHub Security Advisories](https://github.com/Cooper81/Denn-s-Hub/security/advisories/new).
