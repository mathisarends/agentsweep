# AgentSweep

AgentSweep findet ungenutzte Git-Worktrees, bereits gemergte Branches, Projektabhängigkeiten, Build-Ordner, temporäre Browserprofile, Docker-Images und Caches auf Windows, macOS und Linux. Unter Windows kommen Installationsreste von Chromium-Erweiterungen hinzu.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/agentsweep-dark.png">
  <img src="docs/agentsweep.png" alt="AgentSweep mit Beispieldaten. Zwei Kategorien sind zur Bereinigung ausgewählt.">
</picture>

## Installieren

Ein vorhandenes Installationspaket lässt sich ohne eigene Python-Installation verwenden. Die Pakete entstehen im Ordner `dist`.

| System | Installation |
| --- | --- |
| Windows | Die Datei `AgentSweep-…-windows-x64.msi` öffnen. Anschließend AgentSweep im Startmenü starten. Die App verwendet WebView2. |
| macOS | Das für den Mac gebaute DMG öffnen und AgentSweep nach „Programme“ ziehen. |
| Debian / Ubuntu | Im Projektordner `sudo apt install ./dist/AgentSweep-0.2.0-linux-amd64.deb` ausführen und AgentSweep im Anwendungsmenü öffnen. |

Auf allen drei Systemen geht es auch direkt aus dem Projektordner mit [uv](https://docs.astral.sh/uv/). Der Punkt im Installationsbefehl steht für das lokale Projekt. Auf PyPI gehört der Name einem anderen Projekt.

```sh
uv tool install --python 3.13 .
agentsweep-desktop
```

Wer nur das Wheel kopiert, kann es in dessen Ordner mit `uv tool install --python 3.13 ./agentsweep-0.2.0-py3-none-any.whl` installieren. Zum Entfernen der uv-Installation dient `uv tool uninstall agentsweep`. Zum Ausprobieren im Projektordner ohne dauerhafte Installation reicht `uv run --locked agentsweep desktop`.

Für die Projektprüfung wird Git benötigt. Die übrigen Werkzeuge wie Docker, npm und pnpm sind optional. Unter Linux setzt das App-Fenster eine grafische Sitzung mit den Systembibliotheken für Qt WebEngine voraus. Die lokale Browseransicht startet mit `uv run agentsweep`.

## Aufräumen in der App

1. Beim Öffnen scannt AgentSweep automatisch. Unter **Einstellungen** lassen sich Projektordner, geschützte Pfade und das Mindestalter ändern. Speichern startet einen neuen Scan.
2. Eine Kategorie aufklappen, um Pfade, Größen und Schutzgründe zu sehen. Die Auswahl ist anfangs leer. Ein Häkchen neben einer Kategorie erfasst alle wählbaren Einträge auf allen Seiten. Mit **Scan stoppen** lässt sich eine lange Prüfung abbrechen.
3. Nach einem vollständigen Scan **Aufräumen** wählen, die Zusammenfassung prüfen und erst dann bestätigen. **Gelöschte Dateien landen nicht im Papierkorb.** Die App prüft die Auswahl unmittelbar vor dem Löschen erneut.
4. Im **Verlauf** erscheinen die letzten 100 lokalen Protokolleinträge einschließlich übersprungener Dateien und ihrer Gründe.

Die App lädt Schrift, Symbole und Oberfläche lokal. Der Server lauscht auf einem freien Port auf `127.0.0.1` und wird beim Schließen des Fensters beendet. Eine bereits bestätigte Bereinigung kann dabei noch zu Ende laufen.

## Kommandozeile

```powershell
uv sync --locked
uv run agentsweep scan
uv run agentsweep scan browser_profiles builds
uv run agentsweep scan --json
uv run agentsweep
```

Der letzte Befehl öffnet die Seite im Standardbrowser. Der Startlink enthält ein zufälliges Token und gilt bis zum Beenden mit Strg+C. Link privat halten. Große Verzeichnisbäume mit vielen kleinen Dateien können mehrere Minuten benötigen.

## Konfiguration

Ohne Konfiguration dient unter Windows das vorhandene `C:\code` als Projektwurzel, sonst der Ordner `dev` im Benutzerprofil. Die App legt die Konfigurationsdatei beim ersten Speichern an. Für weitere Optionen gibt es `config.example.toml`. Manuelle Änderungen gelten ab dem nächsten Start.

| System | Konfiguration | Protokoll |
| --- | --- | --- |
| Windows | `%APPDATA%\agentsweep\config.toml` | `%LOCALAPPDATA%\agentsweep\log.jsonl` |
| macOS | `~/Library/Application Support/agentsweep/config.toml` | `~/Library/Application Support/agentsweep/log.jsonl` |
| Linux | `~/.config/agentsweep/config.toml` | `~/.local/state/agentsweep/log.jsonl` |

Unter Linux gelten gegebenenfalls `XDG_CONFIG_HOME` und `XDG_STATE_HOME`. In der TOML-Datei vollständige absolute Pfade verwenden, zum Beispiel `roots = ["/home/anna/dev"]`.

- `roots` umfasst die Haupt-Repositories und ihre verknüpften Worktrees. Nur vertrauenswürdige Projektordner eintragen. Git kann die lokale Repository-Konfiguration verwenden.
- `protected` sperrt einen Pfad samt Unterordnern und verhindert das Löschen übergeordneter Ordner. Auf Linux und macOS sind auch Einhängepunkte und Ordner, die solche enthalten, gesperrt.
- `profile_dirs` ergänzt den temporären Ordner des Systems. Nur direkte Unterordner mit bekannten Namen und Profilmerkmalen werden angeboten. Die Standardprofile von Chrome, Edge und Firefox bleiben gesperrt.
- `max_age_days.crx` legt die Wartezeit für Installationsreste von Chromium-Erweiterungen fest. Die Vorgabe ist ein voller Tag seit Erstellung oder letzter Änderung, je nachdem, was später war.
- `cache_dirs` kann die Standardliste für uv, npm und pnpm ersetzen. Nur vom jeweiligen Tool gemeldete Pfade innerhalb dieser Bereiche werden akzeptiert. Unter Windows sind dies standardmäßig `uv/cache`, `npm-cache` und `pnpm/store` unter `%LOCALAPPDATA%`. Auf Linux und macOS gelten die benutzerspezifischen Cache- und Datenordner.
- Die Fristen sind volle Tage seit der letzten Aktivität. Für Projekte zählen der Git-Index und versionierte Dateien außerhalb der generierten Verzeichnisse. Ohne überprüfbaren Index bleibt das Projekt geschützt.

## Temporäre Chromium-Pakete unter Windows

Browserstarts können bei der Installation von Erweiterungen mehrfach dieselben Downloads und entpackten Kopien hinterlassen. Die Kategorie `crx` sucht direkt in `%TEMP%` nach Dateien mit UUID und Endung `.tmp` sowie nach Installationsordnern mit dem Muster `scoped_dir<PID>_<Zahl>`. Sie erfasst nur Pakete mit CRX3-Kennung, lesbarem ZIP-Verzeichnis und Erweiterungsmanifest. Die Prüfung identifiziert das Format und prüft keine Herausgebersignatur.

Ein Installationsordner muss genau ein solches Paket und `CRX_INSTALL` enthalten. Jeder entpackte Pfad muss zum Paket oder zur Chromium-Prüfdatei `_metadata/verified_contents.json` gehören. Zusätzliche Dateien, lokale Geheimnisdateien wie `.env`, Verknüpfungen und Hardlinks sperren den Eintrag. Der Scan kann die Herkunft nicht einem bestimmten Browserstart oder Agenten zuordnen. Auch normale Browser können diese temporären Dateien erzeugen.

Mit `uv run agentsweep scan crx` lässt sich diese Kategorie einzeln prüfen. Bei mehr als 100 Treffern fasst die CLI die Gründe zusammen. `uv run agentsweep scan crx --json` zeigt alle Pfade. Auf der lokalen Seite gilt die Kategorieauswahl für alle Seiten. Vor dem Löschen prüft das Programm jede Auswahl erneut, benennt sie um, prüft den Inhalt und den exklusiven Dateizugriff und protokolliert das Ergebnis pro Eintrag.

## Bereinigen

```powershell
uv run agentsweep clean worktrees branches deps
uv run agentsweep clean builds browser_profiles
uv run agentsweep clean docker_images docker_build_cache caches
```

Unter Windows ist zusätzlich `uv run agentsweep clean crx` verfügbar. Jeder Befehl scannt die gewählten Kategorien und fragt nach der Vorschau nach. **`uv run agentsweep clean --all --yes` entfernt alle freigegebenen Einträge ohne Rückfrage**, einschließlich ungenutzter lokaler Docker-Images. Nur verwenden, wenn diese wiederherstellbar sind. Es gibt keinen Papierkorb und keinen Zeitplan.

Vor jedem Eingriff prüft agentsweep die Kriterien und vergleicht den Scan mit dem aktuellen Zustand. Bei Ordnern umfasst der Vergleich Namen, Datei-IDs, Größen, Linkanzahl und Änderungszeiten. Er ist kein Inhaltsvergleich. Ein temporärer Name im selben Elternverzeichnis verhindert die Löschung bei fehlgeschlagenem Umbenennen. Bei Fehlern versucht agentsweep, den ursprünglichen Namen wiederherzustellen. Bereits entfernte Dateien können dabei nicht zurückgeholt werden.

Worktrees werden über Git verschoben und ohne Force entfernt. Unbekannte ignorierte Dateien, lokale Änderungen, Detached HEAD, gesperrte Worktrees und Reparse Points im Worktree verhindern die Entfernung. Verknüpfungen innerhalb normaler Ausgabeordner werden selbst entfernt, ihr Ziel bleibt erhalten. Die Prozessprüfung verwendet Programmdatei, Arbeitsverzeichnis und Befehlszeile der lesbaren Prozesse.

Die Kategorie `branches` löscht lokale Branches, deren Commits vollständig im Standardbranch von `origin` liegen, also in `origin/HEAD` oder ersatzweise `origin/main` beziehungsweise `origin/master`. Der lokale Standardbranch und in einem Worktree ausgecheckte Branches bleiben erhalten. Ist der Branch eines freigegebenen Worktrees bereits enthalten, entfernt AgentSweep ihn zusammen mit dem Worktree. Maßgeblich ist der lokal bekannte Stand, ein vorheriges `git fetch --prune` bringt ihn auf den neuesten. Per Squash oder Rebase gemergte Branches erkennt die Prüfung nicht, sie bleiben wie alle Branches mit eigenen Commits geschützt. Repositories ohne `origin` erscheinen in dieser Kategorie nicht. Remote-Branches werden nie gelöscht.

Die Größen sind Schätzungen in dezimalen Einheiten. Mehrfach verlinkte Dateien erscheinen separat. Ein ausgewählter Worktree umfasst seine Ausgabeordner. Die Kategorien dürfen daher nicht einfach addiert werden. Bei Paket-Caches ist die angezeigte Größe der Bestand vor `uv cache prune`, `npm cache clean --force` oder `pnpm store prune`. Die Werkzeuge entscheiden, wie viel sie entfernen. Das Protokoll enthält die Ergebnisse und die gemessene Änderung des freien Platzes in Bytes. Andere Schreibvorgänge können die Differenz beeinflussen.

Die Speicheranzeige bezieht sich unter Windows auf das Systemlaufwerk und unter macOS und Linux auf das Dateisystem des Benutzerordners. Das bisherige JSON-Feld `estimated_c` bezeichnet die Schätzung für diesen Datenträger. Bei npm zählt nur der Unterordner `_cacache`. Bei uv, pnpm und Docker ist der tatsächliche Gewinn vorab unbekannt und geht mit null in die Summe ein. Die Einzelgrößen bleiben sichtbar.

## Docker

Auf Linux verwendet AgentSweep den lokalen Socket `/var/run/docker.sock`. Auf macOS hat der Socket unter `~/.docker/run/docker.sock` Vorrang. Die folgenden Hinweise zur Komprimierung gelten ausschließlich für Windows.

Unter Windows zielen die Docker-Befehle auf die lokale Linux-Engine von Docker Desktop. Auch gestoppte Container schützen ihre Images. Damit abgewählte und neu hinzugekommene Images erhalten bleiben, verwendet agentsweep nach der Altersprüfung `docker image rm --no-prune` pro bestätigter ID. Mehrfach getaggte Images kann Docker ablehnen. Der Build-Cache wird über `docker buildx prune --max-used-space` begrenzt. Volumes und Container werden nie entfernt.

Die virtuelle Festplatte gibt nach einer Bereinigung möglicherweise keinen Platz an C: zurück. Für den separaten Versuch alle Arbeiten in WSL speichern und Docker Desktop laufen lassen. Der Befehl `uv run agentsweep compact-docker` fragt vor dem Beenden von Docker und **allen** WSL-Distributionen nach. Er sucht die Datenpartition, führt fstrim aus, stoppt Docker und WSL und fordert für DiskPart Administratorrechte an. Das Ziel ist `%LOCALAPPDATA%\Docker\wsl\disk\docker_data.vhdx`. Bei einem unbekannten Layout bricht er ab. Die Größe kann unverändert bleiben. Docker anschließend bei Bedarf wieder starten.

## Entwicklung

```powershell
uv run fastapi-canon check
uv run pytest -q
uv run ruff check
uv run ruff format --check
uv run smelt style sync --check --active
uv run smelt check --strict-coverage
uv build
```

Die Tests verwenden temporäre Git-Repositories, Verknüpfungen und Browserprofile. Die Oberflächentests laufen mit Microsoft Edge oder einem über `uv run playwright install chromium` installierten Chromium. Docker, Paketbereinigung und die Komprimierung werden mit simulierten Befehlen geprüft.

## Desktop-Paket bauen

Auf dem jeweiligen Zielsystem im Projektordner ausführen. Windows benötigt das .NET SDK und WiX. WiX lässt sich mit `dotnet tool install wix --tool-path dist/wix --version 5.0.2` projektlokal installieren. Unter Linux werden `binutils` und `dpkg-deb` benötigt. Auf macOS kommen `ditto` und `hdiutil` zum Einsatz.

```sh
uv run --locked --group bundle python packaging/build.py
```

Die erzeugten Pakete in `dist` enthalten Python und die Oberfläche. Dieser lokale Build signiert die Pakete nicht mit einem Herausgeberzertifikat. Für die Python-Installation erzeugt `uv build` zusätzlich ein plattformunabhängiges Wheel.
