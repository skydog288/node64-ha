<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/logo_dark.png">
  <img alt="Node64" src="docs/logo_light.png" height="64">
</picture>
# Node64 für Home Assistant

Inoffizielle Integration für [Node64](https://node64.de), den Homelab-Container von
[Dennis Schröder](https://ipv64.net) (ipv64.net). Spricht lokal mit der Node64-JSON-API (`/api/…`)
und `/api/metrics`. Keine Cloud.

> Nicht von ipv64.net entwickelt oder unterstützt. Fehler und Wünsche zur Integration bitte als
> [Issue in diesem Repository](https://github.com/skydog288/node64-ha/issues).

**Projektseite:** Überblick, Dashboard-Karten und Installation auf einen Blick unter
[itbutsmart.de/node64](https://itbutsmart.de/node64/).

### Das kann die Integration

* **Alle Module:** Sensoren, Binärsensoren und Schalter für **Healthchecks**, **Monitor64**, **DNS64**,
  **DynDNS64**, **PROXY64**, **Honeypot64**, **IPAM64**, **VPN64** und **Zertifikate**.
* **Monitor64-Hosts und -Gäste:** eigene Geräte für Hosts, Netzwerk-Schnittstellen von Proxmox, Speicher,
  Backup-Jobs, VMs, LXC- und Docker-Container.
* **VPN64 (ab Node64 1.7.25):** jeder WireGuard-Server, jedes VPN-Gerät und jede Site-to-Site-Verbindung wird
  ein Gerät – mit Schaltern zum Freigeben/Sperren und einer Auswahl für den Zugriff.
* **Aktionen:** DNS64-Filter pausieren/fortsetzen (`node64.dns64_pause`, `node64.dns64_resume`) und eigene
  API-Aufrufe (`node64.api_call`).
* **Sicherer Datenabruf:** geprüfte API-Antworten, keine falsche Entwarnung bei API-Ausfällen,
  gehashte Healthcheck-IDs und geschwärzte Healthcheck-Tokens in Attributen und Diagnose-Downloads.
* **OpenAPI Capability Manager (optional):** ermittelt dokumentierte GET-Endpunkte lokal, mit
  Cache und Legacy-Fallback.
* **Adaptives Polling:** gemeinsames Request-Limit, HTTP 429 mit Retry-After und exponentieller Backoff.
* **Automatische Erkennung:** Netzsuche auf Port `8080` und Zeroconf (`_node64._tcp.local.`).
* **VPN-Karte** (`custom:node64-vpn-card`), **Host-Karte** (`custom:node64-host-card`) und **WARgames-Karte**
  (`custom:node64-wargames`) für das Dashboard – ohne Ressourcen-Einrichtung, ohne Downloads aus dem Internet.

## Installation über HACS

Node64 steht im HACS-Standardkatalog.

1. HACS öffnen, nach „Node64“ suchen, *Herunterladen*, Home Assistant **neu starten**.
2. Weiter mit Schritt 3 unten.

Voraussetzung: Home Assistant 2026.10 oder neuer.

### Umstieg von einer früheren Installation

**Nichts deinstallieren.** Bereiche, Labels, Namen, Optionen und alle entity_ids hängen am Eintrag
unter *Einstellungen → Geräte & Dienste → Node64*, nicht an den Dateien.

* **Bisher als benutzerdefiniertes Repository in HACS:** Es ist dasselbe Repository, HACS kennt die
  Integration also schon. Updates kommen wie gewohnt, der Eintrag unter *HACS → ⋮ → Benutzerdefinierte
  Repositories* kann einfach stehen bleiben.
* **Bisher von Hand kopiert:** In HACS „Node64“ *Herunterladen* – das überschreibt nur die Dateien in
  `config/custom_components/node64`. Danach Home Assistant neu starten.

Nur wer die Integration unter *Geräte & Dienste* **löscht**, verliert Geräte, Bereiche und Einstellungen
und muss sie neu vergeben.

**Healthcheck-Sicherheitsmigration:** Beim ersten Start mit Version 1.4.3 oder neuer werden vorhandene
Healthcheck-Unique-IDs in der Entity Registry automatisch von Klartext auf SHA-256 umgestellt
(Config-Entry-Migration 1.3 → 1.4). Normalerweise bleiben die Entity-IDs, benutzerdefinierten Namen,
Bereiche und Automationen erhalten. Bereits vorhandene doppelte Registry-Einträge werden bereinigt;
alte Ausführungsbuttons von Push-Checks entfallen. Siehe [Healthchecks](#healthchecks).

Vor einem Update empfiehlt sich ein Home-Assistant-Backup. Die Umstellung lässt sich nicht durch
ein bloßes Zurückkopieren der alten Integrationsdateien rückgängig machen.

## Installation (manuell)

1. Ordner `custom_components/node64` in deinen Home-Assistant-Konfigurationsordner kopieren
   (dort, wo `configuration.yaml` liegt → `config/custom_components/node64`).
2. Home Assistant **neu starten**.
3. *Einstellungen → Geräte & Dienste → Integration hinzufügen → „Node64“*.
4. **Im Netz suchen** wählen: HA prüft das eigene Netz (höchstens das /24 um die eigene Adresse) auf
   Port 8080 und listet gefundene Nodes – danach nur noch den API-Key eingeben. Alternativ
   **Manuell eingeben** (Host, Port, Key).

## API-Key anlegen

In Node64: Menü **API** (`/api/docs`) → *API-Keys* → Namen `homeassistant` eingeben → *Erzeugen*
→ Key (`node64_…`) sofort kopieren, er wird nur einmal angezeigt.

> Ein Key hat die Rechte seines Benutzers. Nur zum Anschauen: Key eines **Nur-lesen-Benutzers**
> verwenden (ab Node64 1.7.0). Dann funktionieren Schalter/Buttons allerdings nicht.

Im Dialog: Host/IP, Port (8080), Key. „HTTPS“ nur anhaken, wenn du die Node über https
ansprichst. Bei neuen Installationen ist „Zertifikat prüfen“ standardmäßig aktiv (auch nach
Netzsuche und Zeroconf). Nutze einen zum Zertifikat passenden Hostnamen und eine vertrauenswürdige
CA. Nur wenn du das Risiko kennst, deaktiviere die Prüfung für selbstsignierte Zertifikate ausdrücklich.
Bestehende TLS-Einstellungen bleiben unverändert; die Integration fällt bei einem TLS-Fehler nicht auf HTTP zurück.

Die Integration ist an die **Kennung der Node** gebunden, nicht an ihre Adresse. Neue IP, anderer
Port oder neuer API-Key: *Einstellungen → Geräte & Dienste → Node64 → ⋮ → Neu konfigurieren*.
Antwortet unter der neuen Adresse eine andere Node, wird das abgelehnt.

Unter *Konfigurieren*:
- **Abfrageintervall** (Standard 60 s, 15–900 s). Bei Überlast wird das effektive Intervall
  automatisch verlängert und anschließend schrittweise wieder verkürzt.
- **OpenAPI Capability Manager** (siehe unten). Bestandsinstallationen bleiben standardmäßig
  deaktiviert, neue Installationen starten im automatischen Modus.
- **Schreibende API-Aufrufe erlauben** (Standard aus) – siehe `node64.api_call`.
- **Nur-Lesen-Modus** (Standard aus): sperrt alle schreibenden Aktionen dieser Node, auch Schalter,
  VPN-Zugriffsoptionen, Check-/Zertifikatsbuttons und DNS64-Pause. Der Modus hat Vorrang vor
  „Schreibende API-Aufrufe erlauben“. Sensoren und der Aktualisierungsbutton bleiben nutzbar.
  Auch generische GET-Aufrufe sind hier auf bekannte Leseendpunkte beschränkt, da z. B. Push-GETs
  einen Zustand verändern können. Für echte Least-Privilege-Sicherheit zusätzlich einen Nur-Lesen-Key der Node verwenden.
- **VPN- und WARgames-Karten nur für Admins** (bei neuen Installationen an, bei bestehenden aus):
  schützt die beiden WebSocket-Befehle vor nicht administrativen HA-Benutzern. Für Wandtablets
  bei Bedarf bewusst deaktivieren; dann sind die Kartendaten für angemeldete Benutzer sichtbar.
- **Erweiterte Diagnose mit geschwärzten Rohdaten** (Standard aus): nur für gezielte Fehlersuche
  einschalten und vor Veröffentlichung prüfen.
- **Monitor64: VMs und LXC-Container als Geräte** (Standard an) – siehe unten.
- **Monitor64: Docker-Container als Geräte** (Standard aus) – ein Docker-Host kann viele Geräte ergeben.
- **Monitor64: Speicher, Laufwerke, Backup-Jobs und Systemwerte je Host** (Standard an) – siehe unten.
- **Neue Geräte übernehmen Bereich und Labels** (Standard aus) – ein neu angelegter Host bekommt Bereich
  und Labels der Node, eine neue VM, ein LXC oder Container die seines Hosts (sonst die der Node). Gilt nur
  beim Anlegen und nur, wo am neuen Gerät noch nichts eingetragen ist; Änderungen von Hand bleiben.
  Labels am Gerät reichen für Automationen: Eine Aktion mit einem Label als Ziel erreicht auch die
  Entitäten der Geräte mit diesem Label.

## OpenAPI Capability Manager und adaptives Polling

Der Capability Manager fragt ausschließlich die konfigurierte Node unter `/api/openapi.json` ab
([offizielle Node64-API](https://github.com/ipv64net/node64#lokale-api)). Er wertet nur die
dokumentierten GET-Pfade aus, einschließlich parametrisierter Monitor64-Hostdetails. Es werden
keine unbekannten Routen automatisch ausgeführt, keine externen Referenzen aufgelöst und keine
Server-URLs aus der Spezifikation benutzt.

| Modus | Verhalten |
|---|---|
| Deaktiviert (Legacy) | Feste Liste bekannter Endpunkte, keine OpenAPI-Anfrage; Standard für bestehende Installationen. |
| Automatisch (mit Legacy-Fallback) | Nur dokumentierte Polling-Endpunkte; falls keine gültige Spezifikation verfügbar ist, Legacy-Verhalten. Standard bei Neuinstallationen. |
| Strikt (nur OpenAPI) | Nur dokumentierte Polling-Endpunkte; ohne gültige Spezifikation keine optionalen Abfragen. |

`/api/status` wird in jedem Modus zuerst abgefragt und bleibt Pflicht. Bei einer gültigen
Spezifikation fehlende Endpunkte werden von HTTP-404-Fehlern unterschieden; ihre Entitäten
werden nicht allein deshalb gelöscht. Die Spezifikation wird pro Integrationseintrag im
Arbeitsspeicher (keine zusätzliche Datei) für sechs Stunden zwischengespeichert, bei erkanntem
Firmwarewechsel neu geladen, und bei einem Fehler nach fünf Minuten erneut versucht.
Bei einem Fehler bleibt die letzte gültige Spezifikation derselben Firmware nutzbar.
Ein HA-Neustart oder Wechsel der Optionen leert den Cache. Umschalten ist über
*Einstellungen → Geräte & Dienste → Node64 → Konfigurieren* jederzeit möglich, ohne
Neuinstallation oder Änderung der Entity-IDs. OpenAPI entscheidet nur über Polling,
nicht über Schreibrechte oder manuelle API-Aufrufe.

**Unabhängig vom OpenAPI-Modus:** Der HTTP-Client begrenzt alle Requests derselben
Integration (auch Aktionen) auf vier gleichzeitig laufende Requests und mindestens 100 ms
zwischen Requeststarts. Nach HTTP 429 werden weitere Requests während einer gemeinsamen
Wartezeit lokal abgewiesen, ohne sie zur Node zu senden oder Schreibaktionen automatisch zu
wiederholen. `Retry-After` (Sekunden oder HTTP-Datum) wird berücksichtigt; ohne gültigen
Header beginnt die Wartezeit bei 30 Sekunden. Wiederholte Drosselung erhöht sie exponentiell.
Extreme Header-Werte werden auf sieben Tage begrenzt. Bei 429, Verbindungsfehlern oder
HTTP 5xx verlängert der Coordinator das Polling-Intervall bis 900 Sekunden (ein längerer
Retry-After kann darüber liegen). Nach erfolgreichen Polls sinkt es schrittweise bis zum
eingestellten Intervall. HTTP 404 und nicht dokumentierte Endpunkte lösen keinen Backoff aus.
Der datensparsame Diagnose-Download zeigt Capability-Modus, Cache-Zustand, nicht unterstützte Quellen
und das effektive Polling-Intervall; keine vollständige Spezifikation und keine API-Keys.

## Was du bekommst

Eine **feste Liste** von Sensoren (`custom_components/node64/descriptions.py`) mit passenden
Einheiten, Gerätetypen und Zeitstempeln – keine automatisch erzeugten Entitäten mehr.

| Gerät | Entitäten |
|---|---|
| Node64 (Haupt) | Version, API erreichbar, Laufzeit, Startzeit, freier Speicher, Abgleich mit dem ipv64-Hub, je Modul „läuft“/„Fehler“ + **Schalter**, Button „Daten aktualisieren“ |
| Healthchecks | je Check ein Binärsensor (up/down, pausiert = unbekannt) + Antwortzeit + Button „jetzt prüfen“ (nicht für Push-Checks); Zähler gesamt/gestört/ok, „irgendein Check gestört“, offene Störungen |
| Monitor64 | je Host ein eigenes Gerät (erkannt über die uid) mit Zustand, Problem, CPU/RAM/Festplatte in %, Dienste, Probleme; Übersicht (Dienste je Zustand, offene/unquittierte Probleme) |
| Monitor64-Proxmox-Hosts und NAS | zusätzlich am Host-Gerät je Netzwerk-Schnittstelle (z. B. `nic0`, `vmbr0`, `eth0`) eingehend/ausgehend in Mbit/s; deaktiviert: Auslastung in % |
| Monitor64-Kachelwerte | je Dienst, den du in Monitor64 auf die Kachel eines Hosts gelegt hast (z. B. Toner), ein Sensor am Host-Gerät |
| Monitor64-Speicher und -Jobs | am Host-Gerät je Datastore, Proxmox-Storage, ZFS-Pool, Volume und Dateisystem: belegt in %, frei, gesamt, Problem; RAM gesamt, Systemtemperatur (z. B. NAS), verfügbare Updates (Proxmox VE/PBS), Laufzeit und Hardware-Zustand (NAS); je Laufwerk: Temperatur, Verschleiß, Problem; je PBS-Job (Garbage Collection, Prune, Verify, Sync): Problem, letzter Lauf vor; je in Monitor64 übernommenem VM-/LXC-Backup: Problem, letztes Backup vor, Snapshots; je USV (NUT): Ladung, Restlaufzeit, Last, Eingangsspannung, Batteriebetrieb, Problem; deaktiviert: Trend „voll in“, Fragmentierung, SMART-Zähler, Fehlschläge |
| Monitor64-Gäste | je VM, LXC und (optional) Docker-Container ein eigenes Gerät unter seinem Host: Zustand, läuft, CPU und RAM in %, RAM gesamt, Netzwerk ein/aus, bei LXCs Datenträger in % und gesamt; deaktiviert: RAM belegt, Lesen/Schreiben, Neustarts |
| DNS64 | Anfragen, blockiert, Cache, Clients, Upstream-Antwortzeit, Domains in Blocklisten, „Filter pausiert“, Router |
| DynDNS64 | IPv4/IPv6-Adresse, letzte Änderung, Updates (24 h), „ohne Route“ |
| PROXY64 | Proxy-Hosts (Zahl + Erreichbarkeit je Host), Köder, Honeypot-Sperren, CDN-Kontingent |
| Honeypot64 | Angreifer-IPs (24 h), Zugriffe/Sperren über PROXY64, Meldungen an ipv64 |
| IPAM64 | Präfixe, Konflikte, Hinweise, unbekannte Geräte, letzter Netz-Scan |
| VPN64 (ab Node64 1.7.25) | Übersicht: verbundene VPN-Geräte, Zahl der Geräte, „VPN-Problem“, Voraussetzungen erfüllt, Cloud-Verbindung zum CloudRouter64 (falls eingerichtet); je VPN-Server ein Gerät mit „läuft“, verbundene Geräte und **Schalter**; je VPN-Gerät (Handy, Laptop …) ein Gerät unter seinem Server mit „verbunden“, letzter Handshake, empfangen/gesendet, Verbindungsweg, Ablaufdatum, **Schalter** „Zugang erlaubt“ und **Auswahl** „Zugriff“ (Heimnetz, VPN-Netz und Internet ohne Heimnetz ab 1.7.30, nur Internet für Gäste …); je Client-Verbindung (Site-to-Site) „verbunden“, Handshake, Verkehr, **Schalter** |
| Zertifikate | je Zertifikat Restlaufzeit, Ablaufdatum, „läuft bald ab“ (< 14 Tage), Button „erneuern“ |

Selten gebrauchte Werte sind anfangs deaktiviert und unter *Entitäten* einschaltbar.
Ausgeschaltete Module (die Node antwortet mit 404) werden übersprungen und regelmäßig neu geprüft.
Neue Checks/Hosts/Zertifikate erscheinen automatisch.

### Healthchecks

Healthchecks erscheinen jeweils mit einem Verbindungsstatus und, sofern von der Node geliefert,
einem Antwortzeit-Sensor. Ein pausierter Check hat den Zustand „unbekannt“.

* **Pull-Checks** lassen sich mit dem Button „jetzt prüfen“ manuell ausführen.
* **Push-Checks** warten auf einen eingehenden Ping. Für sie gibt es keinen Ausführungsbutton;
  ein solcher manueller Aufruf würde von Node64 abgelehnt. Bereits vorhandene Buttons werden
  entfernt, sobald ein gültiger Abruf den Push-Typ bestätigt.
* **Token-Schutz:** Die internen Unique-IDs enthalten einen SHA-256-Hash statt des Tokens.
  Bekannte Tokens werden auch in Check-Namen, Attributen, Freitext, URLs und Diagnose-Downloads
  geschwärzt. Bei namenlosen Checks wird kein Token als Anzeigename verwendet.
* **Wichtig beim Upgrade:** Historische Backups, Logs, Recorder-Daten oder früher erzeugte
  Entity-IDs können weiterhin Klartext-Tokens enthalten. Diese Daten werden nicht rückwirkend
  bereinigt. Bei einer tatsächlichen Offenlegung den betroffenen Token in Node64 erneuern und
  die vertraulichen Altbestände prüfen.

Der administrative Dienst `node64.api_call` gibt bewusst direkte API-Antworten zurück. Ergebnisse
von Endpunkten mit Geheimnissen dürfen daher nicht ungeschützt weitergegeben oder protokolliert werden.

### VPN64

Ab Node64 1.7.25 liest die Integration `/api/vpn64/status`, `/api/vpn64/clients` und `/api/vpn64/uplink`,
wo vorhanden auch `/api/vpn64/routing` (Heimnetz und Netze hinter VPN-Geräten, für die VPN-Karte).
Ist das Modul aus, antwortet die Node mit 404 und es entstehen keine VPN-Entitäten. VPN-Geräte heißen in
Home Assistant „VPN64 <Name>“, damit sie nicht mit dem echten Handy aus der Companion-App verwechselt werden.

* **Schlüssel und Adressen bleiben draußen:** öffentliche Schlüssel, Gegenstellen-IPs und die
  Geräte-Konfiguration (mit privatem Schlüssel) stehen in keinem Attribut; im Diagnose-Download sind sie geschwärzt.
* **Datenverkehr** zählt nur den direkten Weg und beginnt nach einem Neustart des VPN-Servers bei 0
  (Home Assistant kommt damit zurecht, die Sensoren sind „total increasing“).
* **Steuern:** „Zugang erlaubt“ schaltet ein Gerät ab, ohne es zu löschen (z. B. Gästezugang per Automation);
  „Zugriff“ ändert, was das Gerät erreichen darf. Beides schickt nur das geänderte Feld an die Node.
  Der API-Key braucht dafür Schreibrechte.
* Den CloudRouter64 selbst (`/api/vpn64/cloud`) fragt die Integration nicht ab: jeder Abruf ginge zu ipv64.net.

### Monitor64-Gäste

VMs, LXCs und Docker-Container liefert die Node nicht in der Host-Liste, sondern als Dienste mit
`guest: true` in `/api/monitor64/hosts/{uid}`. Die Integration fragt diesen Endpunkt bei jedem Abruf
für Proxmox- und Docker-Hosts ab sowie für alle Hosts, bei denen sie schon Gäste gefunden hat. Alle
30 Abrufe (und beim Start) prüft sie alle Hosts einmal. Fällt die Abfrage eines Hosts aus, bleibt der
letzte Stand stehen.

Aus demselben Endpunkt kommen die Netzwerk-Schnittstellen von Proxmox-Hosts (PVE und PBS) und NAS.
Bei Proxmox VE werden sie immer abgefragt, auch wenn die Gäste ausgeschaltet sind; PBS und NAS laufen
über ihre Speicher-Sensoren mit. Switches und Router bekommen keine
Schnittstellen-Sensoren, weil sie oft Dutzende Ports haben.

### Speicher, Laufwerke, Backup-Jobs und Systemwerte

Ebenfalls aus den Host-Details: Datastores eines Proxmox Backup Servers, Storages und ZFS-Pools eines
Proxmox-Hosts, Volumes eines NAS und die Dateisysteme eines Hosts werden je ein Satz Sensoren am
Host-Gerät (belegt in %, frei, gesamt), Laufwerke liefern Temperatur und Verschleiß, die Jobs eines PBS
(Garbage Collection, Prune, Verify, Sync) die Zeit seit dem letzten Lauf. Backups einzelner VMs und
LXCs, die du in Monitor64 übernommen hast, liefern die Zeit seit dem letzten Backup und die Zahl der
Snapshots. Dazu kommen RAM gesamt, Systemtemperaturen (z. B. eines NAS), die Zahl verfügbarer Updates
(Proxmox VE und PBS), die Laufzeit und der Hardware-Zustand eines NAS (System, Netzteil, Lüfter als
Attribute am Problem-Sensor), soweit Monitor64 sie für den Host liefert. Eine USV, die Monitor64 per NUT
abfragt, liefert Ladung, Restlaufzeit, Last und Eingangsspannung sowie den Binärsensor „Batteriebetrieb“;
die Status-Teile von NUT (z. B. `online`, `charging`) und das Modell stehen als Attribute am
Problem-Sensor. Jeder dieser Dienste außer RAM und Laufzeit hat
dazu einen Problem-Sensor, der dem Zustand folgt, den Monitor64 selbst vergibt (Schwellen, SMART,
ZFS-Zustand, fehlgeschlagener Job, bei der USV Batteriebetrieb, Akku schwach oder tauschen, Überlast,
Alarm und Restlaufzeit) – gut für Automationen wie „Backup-Speicher läuft voll“, „Verify-Job
fehlgeschlagen“ oder „Strom weg“. Hosts mit solchen Diensten werden wie Gast-Hosts bei jedem Abruf
abgefragt, alle anderen nur im Prüflauf.

Ab Node64 1.7.21 bleibt ein verschwundener Dienst in der Liste: eine gezogene oder ausgefallene
Platte als kritisch, alles andere als Warnung. Der Problem-Sensor schaltet dann an, die Messwerte
werden unbekannt, und das Attribut `vanished` ist `true`. So lässt sich „Platte fehlt“ von „Platte
voll oder zu heiß“ unterscheiden. Dasselbe Attribut trägt der Zustand jedes Gasts.

### Kachelwerte (ab Node64 1.7.16)

In Monitor64 lassen sich Dienste eines Hosts auf seine Kachel legen (z. B. Toner, Füllstand). Für
solche Hosts liefert die Host-Liste nur noch diese Werte und keinen Datenträger-Balken mehr. Die
Integration fragt deren Details deshalb bei jedem Abruf ab: Jeder Kachelwert wird ein Sensor am
Host-Gerät (mit dem Messwert, den die Node für die Kachel wählt), und die Festplatte in % bildet sie
wie die Node aus dem vollsten Datenträger.

## Aktionen

| Aktion | Zweck |
|---|---|
| `node64.api_call` | Beliebigen Endpunkt der Node aufrufen und die Antwort zurückgeben (`response_variable`). **Nur für Admins und Automationen.** Pfad muss mit `/api/` beginnen, `..` und vollständige URLs werden abgelehnt. `GET` geht im normalen Modus; `POST`, `PUT`, `DELETE` erst nach Freischaltung. Der Nur-Lesen-Modus beschränkt den Dienst auf bekannte Leseendpunkte. |
| `node64.dns64_pause` | DNS-Filter für 1–1440 Minuten pausieren |
| `node64.dns64_resume` | Pause aufheben |

Bei mehreren Nodes wählst du die Node über das Feld *Node* (`config_entry_id`). Das alte Textfeld
`node` (Host oder Titel) gibt es seit 1.0.0 nicht mehr.

## WARgames-Karte

Die Integration bringt eine Dashboard-Karte mit, die die Angriffe auf den Honeypot64 als Weltkarte
zeigt: Herkunft, Ziel, Art (Scan, Research, Exploit, böser User-Agent), bekannte Scanner, eine
Lagestufe und die letzten 24 Stunden. Eine Ressource musst du nicht anlegen – die Karte steht nach
der Installation (und einem Neuladen des Browsers) im Karten-Dialog als **Node64 WARgames** bereit.
Schrift und Weltkarte liegen bei, die Karte lädt nichts aus dem Internet.

```yaml
type: custom:node64-wargames
```

Am besten in einer Ansicht vom Typ *Panel* (eine Karte, volle Breite). Optionen:

| Option | Standard | Bedeutung |
|---|---|---|
| `title` | `NODE64 · GLOBAL THREAT MONITOR` | Überschrift |
| `home_label` | `HQ` | Beschriftung des eigenen Standorts (aus den HA-Einstellungen) |
| `style` | `crt` | `crt` (grünes 80er-Terminal) oder `butsmart` (ruhiges Dunkelblau) |
| `boot` | `true` (bei `butsmart`: `false`) | Boot-Sequenz beim ersten Öffnen je Browser-Sitzung; `false` schaltet sie ab |
| `boot_text` | Filmzitat | Eigener Text für die Boot-Sequenz |
| `strip_domain` | – | Domain, die bei Zielen abgeschnitten wird, z. B. `.example.org` |
| `limit` | `400` | Ereignisse je Abruf (1–1000) |
| `refresh` | `60` | Abruf alle n Sekunden (mindestens 20) |
| `loop` | `75` | Dauer der Wiederholung der letzten Angriffe in Sekunden |
| `height` | `560` | Höchste Kartenhöhe in Pixeln |
| `night`, `night_start`, `night_end` | `true`, `22`, `6` | Nachtmodus: gedimmt, keine Animation, kein Ton |
| `start_view` | zuletzt gewählt | `welt`, `europa` oder `hq` |
| `config_entry_id` | – | Nur bei mehreren Nodes: welche Node |

Die Daten kommen über den WebSocket-Befehl `node64/honeypot`. Er liefert nur die von der Karte
benötigten Felder, ohne Query-Parameter in Ereignispfaden. Bei deaktivierter Admin-Beschränkung
funktioniert er auch für Benutzer ohne Admin-Rechte, etwa auf einem Wandtablet. Das Honeypot64-Modul muss auf der Node
eingeschaltet sein.

## Host-Karte

Eine zweite mitgelieferte Karte zeigt ein Gerät auf einen Blick: farbiger Rand links für den Zustand,
Name, Typ und IP-Adresse, Balken für CPU, RAM und Disk und darunter der Verlauf der letzten Stunden.
Sie steht im Karten-Dialog als **Node64 Host** bereit, die Entitäten wählst du im visuellen Editor aus.
Sie müssen nicht von Node64 stammen; jeder Sensor mit Einheit `%` passt.

```yaml
type: custom:node64-host-card
name: WS-PVE01
subtitle: Proxmox VE
state_entity: sensor.monitor64_ws_pve01_zustand   # färbt den Rand
ip_entity: sensor.monitor64_ws_pve01_ip           # oder von Hand: ip: 192.0.2.250
cpu_entity: sensor.monitor64_ws_pve01_cpu
ram_entity: sensor.monitor64_ws_pve01_ram
disk_entity: sensor.monitor64_ws_pve01_disk
# optional: graph_entity (Standard: CPU), hours (24), warn (70), crit (90), icon (mdi:server)
```

* **Rand:** grün bei `ok`, `on`, `running` …, orange bei `warn`, rot bei `crit`, `off`, `problem` …, grau,
  wenn die Entität fehlt. Bei Problem-Sensoren (`device_class: problem`) ist es umgekehrt.
* **Balken:** grün, ab `warn` % orange, ab `crit` % rot. Sensoren ohne `%` brauchen ein Attribut `max`.
* **Verlauf:** kommt aus dem Recorder von Home Assistant und wird alle 5 Minuten neu geladen.
* Antippen öffnet die Details der jeweiligen Entität.

## VPN-Karte

Die dritte mitgelieferte Karte zeigt die VPN64-Verbindungen so wie die Node selbst: links die VPN-Geräte,
in der Mitte die VPN-Server dieser Node, rechts, was erreichbar ist (Heimnetz, Internet, Site-to-Site-Standorte
und der CloudRouter64). Der **Datenverkehr fließt als Punkte** über die Linien – grün zum Gerät, blau vom Gerät,
je mehr Daten, desto mehr und schnellere Punkte. Die aktuelle Rate steht zusätzlich in der Karte des Geräts.

```yaml
type: custom:node64-vpn-card
```

Mehr braucht es nicht: Neue VPN-Geräte, Server und Standorte erscheinen von selbst. Im Karten-Dialog heißt
sie **Node64 VPN**. Optionen (auch im visuellen Editor):

| Option | Standard | Bedeutung |
|---|---|---|
| `title` | `Verbindungen` | Überschrift |
| `animate` | `true` | Datenverkehr als fließende Punkte; `false` zeigt nur die Linien |
| `show_internet` | `true` | Internet auch zeigen, wenn es für kein Gerät freigegeben ist |
| `config_entry_id` | – | Nur bei mehreren Nodes: welche Node |

* **Farben:** grün = verbunden, dunkelgrün gestrichelt = bereit (darf sich verbinden, ist gerade nicht da),
  grau = gesperrt, abgelaufen oder aus.
* **Erreichbar:** Heimnetz und Internet leuchten, wenn mindestens ein verbundenes Gerät dorthin darf
  (Einstellung „Zugriff“ am Gerät). Netze hinter einem Gerät (z. B. das LAN am Zweitstandort) stehen unter dem Gerät.
* **Antippen** öffnet die Details – dort liegen auch „Zugang erlaubt“ und „Zugriff“.
* **Rate:** kommt aus der Differenz zweier Abrufe der Integration (Abrufintervall, Standard 60 s), ist also
  ein Durchschnitt der letzten Minute. Wer „Bewegung reduzieren“ im Betriebssystem eingestellt hat, sieht keine Punkte.
* Die Daten kommen über den WebSocket-Befehl `node64/vpn` aus dem letzten Abruf der Integration.
  Bei aktivierter Admin-Beschränkung sind sie nur für Admins verfügbar, sonst auch für Benutzer ohne
  Admin-Rechte (Wandtablet). Der Befehl gibt keine Schlüssel oder Gegenstellen-Adressen heraus. Netze hinter Geräten liefert die Node ab der Version mit `/api/vpn64/routing`.

## Honeypot-Zusammenfassung

`sensor.…_honeypot64_ereignisse_24_h` zählt die Honeypot-Ereignisse der letzten 24 Stunden
(aus `/api/honeypot/stats`, alle 5 Minuten aktualisiert). Attribute: `verschiedene_ips`,
`exploit_versuche`, `anmeldeversuche`, `top_laender` und `top_quellen` (je die 5 häufigsten), `seit`;
ab Node64 1.7.19 auch `top_luecken` (die 5 am häufigsten angegriffenen Lücken mit CVE-Nummer).
Dazu `…_exploit_versuche_24_h` als eigener Sensor.

### Umstieg von 0.1.0

Beim ersten Start von 0.2.0 werden bestehende Entitäten übernommen – **die entity_ids bleiben gleich**:

- Sensoren der festen Liste, die 0.1.0 automatisch angelegt und deaktiviert hatte, werden eingeschaltet
  (was du selbst deaktiviert hast, bleibt aus).
- Monitor64-Hosts werden von Name auf uid umgestellt. Haben zwei Hosts denselben Namen, behält der
  erste seine Entitäten, der zweite kommt als eigenes Gerät „Name (Art)“ hinzu.
- Ab 0.3.0: Automatisch erzeugte Einträge aus 0.1.0, die es in der festen Liste nicht gibt, werden
  einmalig entfernt, ebenso Geräte, die dadurch leer werden (z. B. „Prometheus-Metriken“).

### Aufräumen im laufenden Betrieb

Löschst du auf der Node einen Check, Monitor64-Host, -Gast, -Dienst oder eine Schnittstelle, ein Zertifikat oder einen Proxy-Host,
verschwinden die zugehörigen Entitäten (und bei Host und Gast das Gerät) automatisch – aber erst, wenn der Eintrag in **drei
Abrufen hintereinander** fehlt. Liefert die Node eine leere Liste, einen Fehler oder ist sie nicht
erreichbar, wird nichts gelöscht. Schaltest du die Gäste in den Optionen aus, verschwinden ihre Geräte
auf dieselbe Weise. Monitor64-Hosts und -Gäste, die es nicht mehr gibt, lassen sich außerdem direkt
über *Gerät löschen* entfernen.

### Wenn ein Modul oder Endpunkt ausfällt

Schaltest du ein Modul auf der Node aus, zeigen seine Entitäten **„nicht verfügbar“** – nicht 0 oder „aus“.
Die Integration prüft bekannte Antwortstrukturen und Datentypen der JSON-Endpunkte sowie die
Prometheus-Metriken. Zusätzliche Felder neuer Node64-Versionen bleiben zulässig.
HTTP-Weiterleitungen werden nicht automatisch verfolgt: Die konfigurierte Adresse muss direkt
auf die Node64-API zeigen.

| Antwort der Node | Verhalten in Home Assistant |
|---|---|
| Gültiger Status (`/api/status`) | „API erreichbar“ ist an; die Modulabfragen werden ausgewertet. |
| Status fehlt, ist ungültig oder schlägt fehl | Abruf fehlgeschlagen; „API erreichbar“ ist aus, abhängige Werte sind nicht verfügbar. |
| Modul antwortet mit HTTP 404 | Betroffene Entitäten sofort nicht verfügbar; das Modul wird regelmäßig erneut geprüft. |
| Einzelner Modulabruf scheitert, z. B. HTTP 500, Timeout, HTML oder ungültiges JSON | Letzter gültiger Messwert bleibt zunächst erhalten. |
| Drei aufeinanderfolgende Fehlschläge desselben Moduls | Betroffene Entitäten nicht verfügbar, bis ein gültiger Abruf gelingt. |
| Gültige Modulantwort nach einem Fehler | Messwerte und Verfügbarkeit werden wieder aktualisiert. |
| HTTP 401 | Home Assistant fordert eine erneute Authentifizierung an. |

So wird eine kaputte oder falsch konfigurierte API nicht mit „keine Störung“ verwechselt.
Ein Modulfehler löst außerdem keine automatische Löschung seiner Entitäten aus.

**Fehlersuche:** Erreichbarkeit, Port, HTTPS-Einstellung, Zertifikat und API-Key prüfen. Hinter einem
Reverse Proxy muss die Node64-API ohne Weiterleitung auf eine HTML-Anmeldeseite erreichbar sein.
Diagnosen können in Home Assistant unter *Einstellungen → Geräte & Dienste → Node64* heruntergeladen werden.
Standardmäßig enthält die Diagnose nur technische Metadaten, keine Rohantworten oder Metrik-Auszüge.
Bei Bedarf die erweiterte Diagnose in den Optionen einschalten: sensible Feldnamen und bekannte
Tokens werden auch dort geschwärzt. Interne Namen und fachliche Daten können dennoch enthalten sein –
vor dem Anhängen an öffentliche Issues ausdrücklich prüfen.

## Datenaktualität der VPN-Karte

Bei Verbindungsfehlern, einem fehlgeschlagenen VPN-Teilabruf oder einem zu alten Datenstand
zeigt die Karte den letzten bekannten Stand mit einer deutlichen Warnung und Zeitstempel.
Verbindungen werden dann grau dargestellt, Live-Pulse und Verkehrsanimationen stoppen.
Der Backend-Zeitstempel basiert auf dem ältesten noch verwendeten erfolgreichen VPN-Teilabruf,
nicht einfach dem letzten allgemeinen Node-Abruf. Die Altersgrenze ist mindestens 90 Sekunden,
ansonsten das doppelte konfigurierte Abfrageintervall plus 30 Sekunden. Auch bei gestopptem
Polling oder fehlerhaftem WebSocket bleibt alter Stand nicht als Live-Anzeige stehen.
Nach Wiederherstellung beginnt die Datenratenberechnung neu, ohne Sprung aus alten Zählerständen.
Wenn noch kein verlässlicher Stand existiert, erscheint ein entsprechender Hinweis statt einer
scheinbar leeren VPN-Topologie.

## Automatische Erkennung (Zeroconf)

Die Integration lauscht auf den mDNS-Dienst **`_node64._tcp.local.`**. Kündigt eine Node sich so an,
erscheint sie in HA unter *Entdeckt*, ganz ohne Suche. Für bestehende Einträge werden Host, Port
und HTTPS-Einstellungen nicht mehr automatisch aus unbeglaubigten mDNS-Meldungen geändert.
Bei IP- oder Portwechsel die Integration über **Neu konfigurieren** aktualisieren (bevorzugt einen
stabilen DNS-Namen verwenden); vorhandene API-Keys werden nicht an eine neu angekündigte IP gesendet.

Erwartet wird (Vorschlag an die Node64-Entwickler):

| Feld | Inhalt |
|---|---|
| Dienst | `_node64._tcp.local.`, Port = Port der Weboberfläche (8080) |
| TXT `id` | Kennung der Node (wie `node.id` in `/api/status`) – damit erkennt HA eine Node auch unter neuer IP |
| TXT `name` | Anzeigename der Node (wie `node.name`) |
| TXT `version` | Node64-Version |
| TXT `https` | `1`, wenn die Oberfläche HTTPS spricht, sonst `0` |

## Sprachen

Alle Anzeigenamen (Entitäten, Geräte, Aktionen, Fehlermeldungen, Dialoge) stehen in
`custom_components/node64/strings.json` (Englisch, Grundlage) und `translations/de.json`.
Home Assistant zeigt sie in der eingestellten Sprache. Weitere Sprache: `strings.json` nach
`translations/<sprache>.json` kopieren und übersetzen – `tests/test_translations.py` prüft, dass
Schlüssel und Platzhalter vollständig sind.

## Icon und Logo

**Logo: [Dennis Schröder](https://ipv64.net), ipv64.net** – nicht Teil der MIT-Lizenz.

Liegen in `custom_components/node64/brand/` (ab Home Assistant 2026.3 liest HA sie direkt von dort,
im HACS-Katalog zeigt Home Assistant sie über `brands.home-assistant.io/marketplace/node64/` aus dem
neuesten Release):
`icon.png` (256 px, quadratisch, der „64“-Kasten), `logo.png` für das helle und `dark_logo.png` für das dunkle
Design (128 px hoch), jeweils mit `@2x`-Variante. Quelle ist `docs/node64_dark.svg`.

## Entwicklung

Voraussetzung: [uv](https://docs.astral.sh/uv/) (holt Python 3.14 selbst).

```bash
uv venv --python 3.14 .venv
uv pip install --python .venv -r requirements_test.txt
.venv/bin/ruff check .        # Code-Prüfung
.venv/bin/pytest              # Tests
```

Die Tests laufen ohne echte Node: `tests/conftest.py` ersetzt die API durch
`FakeNode64Api`, die aus `tests/fixtures/api.json` und `metrics.txt` antwortet
(erfundene Daten, gleiche Struktur wie Node64 1.7.16).

Die Regressionstests decken auch ungültige API-Antworten, HTTP-Fehler, Ausfälle, die Migration
bestehender Healthcheck-Unique-IDs, Push-Checks sowie die Token-Schwärzung ab.

Bei Pushes auf `main` und bei Pull Requests prüft GitHub Actions automatisch: Ruff, Tests,
[Hassfest](https://developers.home-assistant.io/blog/2020/04/16/hassfest/) und die HACS-Validierung.

## Links

* Projektseite der Integration: [itbutsmart.de/node64](https://itbutsmart.de/node64/)
* Node64: [node64.de](https://node64.de), Dokumentation unter [node64.de/docs](https://node64.de/docs/)
* ipv64.net von Dennis Schröder: [ipv64.net](https://ipv64.net)
* Fehler und Wünsche: [Issues](https://github.com/skydog288/node64-ha/issues)

## Lizenz

Code: [MIT](LICENSE). Das Node64-Logo (Urheber: [Dennis Schröder](https://ipv64.net)) ist davon ausgenommen, siehe [NOTICE](NOTICE).
