class Busy(Exception):
    pass


class InvalidSelection(ValueError):
    def __init__(self):
        super().__init__("Invalid or expired selection")


class ProtectedEntry(ValueError):
    def __init__(self):
        super().__init__("Protected item")
