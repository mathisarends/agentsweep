from typing import Annotated

from fastapi import Header, Query, Request
from fastapi_canon import Inject, gate

from agentsweep.features.session.domain import Session


@gate()
def local_request(request: Request) -> bool:
    server = request.scope.get("server")
    if server is None:
        return False
    address, port = server
    host = f"{address}:{port}"
    hosts = request.headers.getlist("host")
    origins = request.headers.getlist("origin")
    return hosts == [host] and origins in ([], [f"http://{host}"])


@gate(requires=local_request)
def signed_in(
    session: Inject[Session],
    token: Annotated[str | None, Header(alias="X-Agentsweep-Token")] = None,
) -> bool:
    return token is not None and session.accepts(token)


@gate(requires=local_request)
def page_session(
    session: Inject[Session], token: Annotated[str | None, Query()] = None
) -> bool:
    return token is not None and session.accepts(token)
