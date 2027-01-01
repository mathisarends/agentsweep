from dishka import Provider, Scope, provide

from agentsweep.features.settings.application import FolderPicker, SettingsService


class SettingsProvider(Provider):
    scope = Scope.APP

    settings = provide(SettingsService)

    @provide
    def folder_picker(self) -> FolderPicker:
        return FolderPicker()
