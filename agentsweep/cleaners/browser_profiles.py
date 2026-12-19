import os
import re
from datetime import UTC, datetime

from .base import Folder, allow, linked, marker, old_enough, plain, protect

PATTERN = re.compile(
    r"HeadlessChrome[0-9]{9,16}|(?:browserrig|report|vizron)-chrome-[a-z0-9_]{8}|"
    r"(?:playwright(?:_chromiumdev|_firefoxdev|_webkitdev)?_profile-|playwright-(?:chromium|firefox|webkit)-profile-|browser-runtime-chrome-|(?:codex|agent|claude)-(?:browser|chrome)-profile-)[a-zA-Z0-9_-]{5,64}"
)


def profile_files(p):
    if marker(p, "Local State", "prefs.js", "cookies.sqlite", "places.sqlite"):
        return True
    default = p / "Default"
    try:
        plain(default)
    except FileNotFoundError:
        return False
    if marker(default, "Preferences", "History", "Cookies"):
        return True
    # Browser Runtime often leaves only cache and network data after shutdown.
    for name in ("Cache", "Network", "Shared Dictionary", "Storage"):
        folder = default / name
        try:
            plain(folder)
        except FileNotFoundError:
            continue
        if folder.is_dir():
            return True
    return False


class BrowserProfiles(Folder):
    id = "browser_profiles"

    @property
    def roots(self):
        return self.cfg.profiles

    def candidates(self):
        for root in set(self.roots):
            if not root.exists():
                continue
            plain(root)
            with os.scandir(root) as entries:
                for e in entries:
                    if (
                        PATTERN.fullmatch(e.name)
                        and e.is_dir(follow_symlinks=False)
                        and not linked(e.stat(follow_symlinks=False))
                    ):
                        yield root / e.name, None

    def criteria(self, p, repo, tree):
        if p.parent not in self.roots or not PATTERN.fullmatch(p.name):
            raise ValueError("Kein bekanntes temporäres Profil")
        date = datetime.fromtimestamp(tree.latest, UTC)
        days = self.cfg.max_age_days.browser_profiles
        if not profile_files(p):
            return date, protect("Profilmerkmale fehlen"), ""
        if self.processes.busy(p, browser=True):
            return date, protect("Profil wird von einem Prozess verwendet"), ""
        if not old_enough(date, days):
            return date, protect("Profil noch zu neu"), ""
        age = "1 Tag" if days == 1 else f"{days} Tage"
        return date, allow(f"Unbenutztes Agent-Profil, mindestens {age} alt"), ""
