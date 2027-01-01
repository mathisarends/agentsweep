from dishka import Provider, Scope, provide

from agentsweep.features.history.application import HistoryService


class HistoryProvider(Provider):
    history = provide(HistoryService, scope=Scope.APP)
