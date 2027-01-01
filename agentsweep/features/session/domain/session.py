import secrets
from dataclasses import dataclass, field
from typing import Self


@dataclass(frozen=True, slots=True)
class Session:
    token: str = field(repr=False)

    @classmethod
    def start(cls) -> Self:
        return cls(token=secrets.token_urlsafe(32))

    def accepts(self, token: str) -> bool:
        return secrets.compare_digest(token.encode(), self.token.encode())

    def url(self, address: str) -> str:
        return f"{address}/?token={self.token}"
