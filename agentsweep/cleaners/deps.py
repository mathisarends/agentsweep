from .base import Folder


class Dependencies(Folder):
    id = "deps"
    names = frozenset({"node_modules", ".venv"})
