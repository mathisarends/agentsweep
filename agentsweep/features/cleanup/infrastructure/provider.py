from dishka import Provider, Scope, provide

from agentsweep.composition import services
from agentsweep.config import Config
from agentsweep.features.cleanup.application import Cleanup, CleanupBuilder


class CleanupProvider(Provider):
    scope = Scope.APP

    cleanup = provide(Cleanup)

    @provide
    def config(self) -> Config:
        return Config.load()

    @provide
    def builder(self) -> CleanupBuilder:
        return services
