from dishka import Provider, Scope, provide

from agentsweep.features.session.domain import Session


class SessionProvider(Provider):
    @provide(scope=Scope.APP)
    def session(self) -> Session:
        return Session.start()
