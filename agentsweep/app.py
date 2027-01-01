from dishka import Provider, Scope
from fastapi import FastAPI
from fastapi_canon import Application, ErrorOptions
from starlette.middleware import Middleware

from .composition import services
from .config import Config
from .features.cleanup.application import CleanupBuilder
from .features.cleanup.feature import feature as cleanup_feature
from .features.history.feature import feature as history_feature
from .features.page.feature import feature as page_feature
from .features.session.domain import Session
from .features.session.feature import feature as session_feature
from .features.session.presentation import PrivateResponses, signed_in
from .features.settings.application import FolderPicker
from .features.settings.feature import feature as settings_feature

application = Application(
    "agentsweep",
    features=[
        session_feature,
        cleanup_feature,
        history_feature,
        settings_feature,
        page_feature,
    ],
    requires=signed_in,
    middleware=[Middleware(PrivateResponses)],
    errors=ErrorOptions(
        include_validation_errors=False,
        include_http_exceptions=False,
        include_unhandled_errors=False,
    ),
)


def create_app(
    session: Session,
    config: Config,
    *,
    folder_picker: FolderPicker | None = None,
    build: CleanupBuilder = services,
) -> FastAPI:
    launch = Provider(scope=Scope.APP)
    launch.provide(lambda: session, provides=Session)
    launch.provide(lambda: config, provides=Config)
    launch.provide(lambda: folder_picker or FolderPicker(), provides=FolderPicker)
    launch.provide(lambda: build, provides=CleanupBuilder)
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    return application.override(launch).build(app)
