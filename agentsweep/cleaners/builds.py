from .base import Folder


class Builds(Folder):
    id = "builds"
    names = frozenset({".next", "dist", "target"})
