# agentsweep

Lokales Aufräumwerkzeug für Windows mit Python 3.13, uv und Git. Aus dem Projektordner starten. Auf PyPI gehört der Name einem anderen Projekt.

```powershell
uv sync --locked
uv run agentsweep scan
uv run agentsweep scan crx browser_profiles
uv run agentsweep scan browser_profiles builds
uv run agentsweep scan --json
uv run agentsweep
```

Der letzte Befehl öffnet die lokale Seite. Der Server bindet einen freien Port auf 127.0.0.1. Der Startlink enthält ein zufälliges Token und gilt bis zum Beenden mit Strg+C. Link privat halten. Die Seite startet mit leerer Auswahl und zeigt die Ergebnisse je Kategorie. Große Verzeichnisbäume mit vielen kleinen Dateien können mehrere Minuten benötigen.

## Konfiguration

Optional die Vorlage nach `%APPDATA%\agentsweep\config.toml` kopieren. Änderungen gelten beim nächsten Start. Ohne Datei dient das vorhandene `C:\code` als Projektwurzel, sonst der Ordner `dev` im Benutzerprofil.

- `roots` umfasst die Haupt-Repositories und ihre verknüpften Worktrees. Nur vertrauenswürdige Projektordner eintragen. Git kann die lokale Repository-Konfiguration verwenden.
- `protected` sperrt einen Pfad samt Unterordnern und verhindert das Löschen übergeordneter Ordner.
- `profile_dirs` ergänzt den Windows-Temp-Ordner. Nur direkte Unterordner mit bekannten Namen und Profilmerkmalen werden angeboten. Die Standardprofile von Chrome, Edge und Firefox bleiben gesperrt.
- `max_age_days.crx` legt die Wartezeit für Installationsreste von Chromium-Erweiterungen fest. Die Vorgabe ist ein voller Tag seit Erstellung oder letzter Änderung, je nachdem, was später war.
- `cache_dirs` kann die Standardliste unter `%LOCALAPPDATA%` ersetzen. Die Vorgaben sind `uv/cache`, `npm-cache` und `pnpm/store`. Nur vom jeweiligen Tool gemeldete Pfade innerhalb dieser Bereiche werden akzeptiert.
- Alle Pfade als absolute lokale Windows-Pfade eintragen. Die Fristen sind volle Tage seit der letzten Aktivität. Für Projekte zählen der Git-Index und versionierte Dateien außerhalb der generierten Verzeichnisse. Ohne überprüfbaren Index bleibt das Projekt geschützt.

## Temporäre Chromium-Pakete

Browserstarts können bei der Installation von Erweiterungen mehrfach dieselben Downloads und entpackten Kopien hinterlassen. Die Kategorie `crx` sucht direkt in `%TEMP%` nach Dateien mit UUID und Endung `.tmp` sowie nach Installationsordnern mit dem Muster `scoped_dir<PID>_<Zahl>`. Sie erfasst nur Pakete mit CRX3-Kennung, lesbarem ZIP-Verzeichnis und Erweiterungsmanifest. Die Prüfung identifiziert das Format und prüft keine Herausgebersignatur.

Ein Installationsordner muss genau ein solches Paket und `CRX_INSTALL` enthalten. Jeder entpackte Pfad muss zum Paket oder zur Chromium-Prüfdatei `_metadata/verified_contents.json` gehören. Zusätzliche Dateien, lokale Geheimnisdateien wie `.env`, Verknüpfungen und Hardlinks sperren den Eintrag. Der Scan kann die Herkunft nicht einem bestimmten Browserstart oder Agenten zuordnen. Auch normale Browser können diese temporären Dateien erzeugen.

Mit `uv run agentsweep scan crx` lässt sich diese Kategorie einzeln prüfen. Bei mehr als 100 Treffern fasst die CLI die Gründe zusammen. `uv run agentsweep scan crx --json` zeigt alle Pfade. Auf der lokalen Seite gilt die Kategorieauswahl für alle Seiten. Vor dem Löschen prüft das Programm jede Auswahl erneut, benennt sie um, prüft den Inhalt und den exklusiven Dateizugriff und protokolliert das Ergebnis pro Eintrag.

## Bereinigen

```powershell
uv run agentsweep clean worktrees deps
uv run agentsweep clean builds browser_profiles
uv run agentsweep clean crx
uv run agentsweep clean docker_images docker_build_cache caches
```

Jeder Befehl scannt die gewählten Kategorien und fragt nach der Vorschau nach. **`uv run agentsweep clean --all --yes` entfernt alle freigegebenen Einträge ohne Rückfrage**, einschließlich ungenutzter lokaler Docker-Images. Nur verwenden, wenn diese wiederherstellbar sind. Einzelne Einträge lassen sich in der Weboberfläche auswählen. Es gibt keinen Papierkorb und keinen Zeitplan.

Vor jedem Eingriff prüft agentsweep die Kriterien und vergleicht den Scan mit dem aktuellen Zustand. Bei Ordnern umfasst der Vergleich Namen, Datei-IDs, Größen, Linkanzahl und Änderungszeiten. Er ist kein Inhaltsvergleich. Ein temporärer Name im selben Elternverzeichnis verhindert die Löschung bei fehlgeschlagenem Umbenennen. Bei Fehlern versucht agentsweep, den ursprünglichen Namen wiederherzustellen. Bereits entfernte Dateien können dabei nicht zurückgeholt werden.

Worktrees werden über Git verschoben und ohne Force entfernt. Unbekannte ignorierte Dateien, lokale Änderungen, Detached HEAD, gesperrte Worktrees und Reparse Points im Worktree verhindern die Entfernung. Verknüpfungen innerhalb normaler Ausgabeordner werden selbst entfernt, ihr Ziel bleibt erhalten. Die Prozessprüfung verwendet Programmdatei, Arbeitsverzeichnis und Befehlszeile der lesbaren Prozesse.

Die Größen sind Schätzungen in dezimalen Einheiten. Mehrfach verlinkte Dateien erscheinen separat. Ein ausgewählter Worktree umfasst seine Ausgabeordner. Die Kategorien dürfen daher nicht einfach addiert werden. Bei Paket-Caches ist die angezeigte Größe der Bestand vor `uv cache prune`, `npm cache clean --force` oder `pnpm store prune`. Die Werkzeuge entscheiden, wie viel sie entfernen. Das Protokoll unter `%LOCALAPPDATA%\agentsweep\log.jsonl` enthält die Ergebnisse und die gemessene Änderung des freien Platzes auf C: in Bytes. Andere Schreibvorgänge können die Differenz beeinflussen.

Die Schätzung für C: in der Fußzeile, der CLI und dem JSON-Feld `estimated_c` berücksichtigt bei npm nur den Unterordner `_cacache`. Bei uv, pnpm und Docker ist der tatsächliche Gewinn auf C: vorab unbekannt und geht mit null in die Summe ein. Die Einzelgrößen bleiben sichtbar.

## Docker Desktop

Die Docker-Befehle zielen auf die lokale Linux-Engine von Docker Desktop. Auch gestoppte Container schützen ihre Images. Damit abgewählte und neu hinzugekommene Images erhalten bleiben, verwendet agentsweep nach der Altersprüfung `docker image rm --no-prune` pro bestätigter ID. Mehrfach getaggte Images kann Docker ablehnen. Der Build-Cache wird über `docker buildx prune --max-used-space` begrenzt. Volumes und Container werden nie entfernt.

Die virtuelle Festplatte gibt nach einer Bereinigung möglicherweise keinen Platz an C: zurück. Für den separaten Versuch alle Arbeiten in WSL speichern und Docker Desktop laufen lassen. Der Befehl `uv run agentsweep compact-docker` fragt vor dem Beenden von Docker und **allen** WSL-Distributionen nach. Er sucht die Datenpartition, führt fstrim aus, stoppt Docker und WSL und fordert für DiskPart Administratorrechte an. Das Ziel ist `%LOCALAPPDATA%\Docker\wsl\disk\docker_data.vhdx`. Bei einem unbekannten Layout bricht er ab. Die Größe kann unverändert bleiben. Docker anschließend bei Bedarf wieder starten.

## Entwicklung

```powershell
uv run fastapi-canon check composition
uv run fastapi-canon check errors
uv run fastapi-canon check structure --require-complete
uv run pytest -q
uv run ruff check
uv run ruff format --check
uv build
```

Die Windows-Tests erzeugen temporäre Git-Repositories und NTFS-Verknüpfungen. Bei installiertem Microsoft Edge startet ein Test zusätzlich eine isolierte Browserinstanz mit einem temporären Profil. Docker, Paketbereinigung und die Komprimierung werden mit simulierten Befehlen geprüft. Ein echter Komprimierungslauf erfordert die separate Bestätigung am Gerät.
