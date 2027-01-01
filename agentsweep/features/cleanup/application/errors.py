class Busy(Exception):
    pass


class InvalidSelection(ValueError):
    def __init__(self):
        super().__init__("Ungültige oder veraltete Auswahl")


class ProtectedEntry(ValueError):
    def __init__(self):
        super().__init__("Geschützter Eintrag")
