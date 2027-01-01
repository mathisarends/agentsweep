# AgentSweep

**Disk cleanup for Git worktrees and local development tools.**

A coding agent opens a worktree, installs dependencies and runs a build.
Days later, the branch is merged and another copy of `node_modules` is still
on disk. AgentSweep shows how much space each worktree uses and why it might
need to stay. You can remove the build output and keep the checkout.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/agentsweep-dark.png">
  <img src="docs/agentsweep.png" alt="AgentSweep scan results with sample data and two categories selected for cleanup">
</picture>

## Get started

On Windows, macOS or Linux, run a read-only scan from the repository root
with [uv](https://docs.astral.sh/uv/). This one looks for temporary browser
profiles left behind by test runs.

```sh
uv run --locked agentsweep scan browser_profiles
```

Open the desktop app to review all categories. You'll need Git for project
scans.

```sh
uv run --locked agentsweep desktop
```

For a permanent install, run `uv tool install --python 3.13 .` here and launch
`agentsweep-desktop`. Keep the trailing dot. The name `agentsweep` on PyPI
belongs to a different project.

## Clean up a checkout

Under **Settings**, choose your project folders and protect
any paths you want to keep. Saving starts a new scan.

Expand a category to review paths, sizes and reasons for skipping a folder.
For example, AgentSweep skips worktrees with local changes, a detached HEAD
or a Git lock. You can select individual folders or check a whole category
across all pages. Removing a worktree also deletes its local branch if
the default branch on `origin` already contains all its commits. AgentSweep
uses your local Git refs, so run `git fetch --prune` first to update them.

Choose **Clean up** and review the selection before confirming.
AgentSweep checks each item again. **Deletion is permanent.** Open **History**
to see what was removed or skipped.

## Scan from the terminal

Check which worktrees and dependency folders are taking up space, or export
the build directories as JSON.

```sh
uv run agentsweep scan worktrees branches deps
uv run agentsweep scan builds --json
```

To remove old build output and temporary browser profiles, preview both
categories in one command. Press Enter to cancel or type `y` to confirm.

```sh
uv run agentsweep clean builds browser_profiles
```

AgentSweep also checks unused Docker images, Docker build cache and the
package caches for uv, npm and pnpm. On Windows it can find temporary
Chromium extension packages.

<details>
<summary>Configuration, cleanup rules and desktop builds</summary>

### Run the app

AgentSweep uses Python 3.13. The desktop window requires WebView2 on Windows
and a graphical session with Qt WebEngine libraries on Linux. To use your
default browser instead, run `uv run agentsweep`. Keep the launch URL private.
It contains a token valid until you stop the server with Ctrl+C.

The app serves its assets locally on `127.0.0.1`. Closing the desktop window
stops the server. A cleanup you already confirmed may still finish.

### Configure scans

Saving settings creates the configuration file. Restart after editing it by
hand. On Windows the default project root is `C:\code` if it exists. Otherwise
AgentSweep uses the `dev` folder in your home directory.

| System | Configuration | Cleanup log |
| --- | --- | --- |
| Windows | `%APPDATA%\agentsweep\config.toml` | `%LOCALAPPDATA%\agentsweep\log.jsonl` |
| macOS | `~/Library/Application Support/agentsweep/config.toml` | `~/Library/Application Support/agentsweep/log.jsonl` |
| Linux | `~/.config/agentsweep/config.toml` | `~/.local/state/agentsweep/log.jsonl` |

Linux respects `XDG_CONFIG_HOME` and `XDG_STATE_HOME`. Use absolute paths in
[config.toml](config.example.toml). On Windows, to keep one checkout
and give build output two weeks before cleanup, set these values.

```toml
roots = ["C:/code"]
protected = ["C:/code/release"]

[max_age_days]
builds = 14
```

Include both main repositories and linked worktrees under trusted roots.
Git can read local repository settings. Protecting a path also prevents
deletion of its contents and any parent folder containing it.

Age thresholds count full days. Project activity includes the Git index and
tracked files outside generated directories. If AgentSweep cannot verify
the index, it skips the project. Locked worktrees, detached HEADs, local
changes and unrecognized ignored files also prevent worktree removal.
AgentSweep asks Git to remove worktrees without forcing removal.

The `branches` category checks local branches against `origin/HEAD`, falling
back to `origin/main` or `origin/master`. It skips the default branch and
checked-out branches. Squash merges and rebases can leave commits outside
the default branch, so those branches may stay protected. AgentSweep never
deletes remote branches.

Use `profile_dirs` to search additional folders for temporary browser profiles.
AgentSweep checks direct children for known names and profile markers.
Default Chrome, Edge and Firefox profiles stay protected.

### Interpret the disk estimate

A worktree already includes its build output. Adding category totals can
count the same files twice. The estimate covers the Windows system drive or
the filesystem containing your home directory on macOS and Linux. The JSON
field for this estimate is `estimated_c`.

Cache sizes show current usage. The underlying tools decide how much to
remove with `uv cache prune`, `npm cache clean --force` and `pnpm store prune`.
Only npm's `_cacache` counts toward the estimate. Docker, uv, pnpm and hard
links contribute zero. The log records the measured change in free space,
which can include unrelated disk activity.

### Inspect Chromium extension files on Windows

```sh
uv run agentsweep scan crx --json
```

The JSON report lists every path even when the text report groups more than
100 results. The default minimum age is one day since creation or the last
change, whichever came later.

AgentSweep checks temporary CRX3 packages in `%TEMP%` for a readable ZIP
directory and extension manifest. It does not verify publisher signatures.
An installation folder must contain exactly one package and a
`CRX_INSTALL` directory. Extracted paths must match the package or Chromium's
`_metadata/verified_contents.json`. Extra files, local secrets such as `.env`,
links and hard links block removal.

### Clean up Docker

```sh
uv run agentsweep clean docker_images docker_build_cache
```

AgentSweep uses the local Docker engine. Even stopped containers protect
their images. AgentSweep runs `docker image rm --no-prune` for each confirmed
image ID and leaves containers and volumes alone. Docker may refuse to
remove an image with multiple tags.

The `docker.build_cache_limit_gb` setting defaults to 20 GB. Only reclaimable
cache entries that images do not share count toward potential savings. AgentSweep uses
`docker buildx prune --max-used-space` to enforce the limit.

On Windows, Docker Desktop's virtual disk may stay the same size after cleanup.
Save work in **all WSL distributions** and leave Docker Desktop running before
starting `uv run agentsweep compact-docker`. After confirmation, the command
trims the data partition, stops Docker and all WSL distributions, then requests
administrator privileges for DiskPart. It targets
`%LOCALAPPDATA%\Docker\wsl\disk\docker_data.vhdx` and stops on unfamiliar
layouts. Compaction may reclaim no space. Restart Docker afterward if needed.

### Build a desktop installer

Build on the target operating system. Windows requires the .NET SDK and WiX
(`dotnet tool install wix --tool-path dist/wix --version 5.0.2`). Linux needs
`binutils` and `dpkg-deb`. macOS uses `ditto` and `hdiutil`.

```sh
uv run --locked --group bundle python packaging/build.py
```

The unsigned MSI, DMG or Debian package in `dist` includes Python and the UI.

</details>
