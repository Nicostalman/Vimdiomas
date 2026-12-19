from threading import Thread

from vimdiomas.config import Config
from vimdiomas.languages import get_language
from vimdiomas.tui.palette import ThemedApp
from vimdiomas.tui.screens.landing import LandingMenuScreen


class VimdiomasApp(ThemedApp):
    def __init__(self, config: Config) -> None:
        super().__init__()
        self.config = config

    async def on_mount(self) -> None:
        await self.push_screen(LandingMenuScreen())
        # Once the menu is drawn, so that it never waits for this.
        self.screen.call_after_refresh(self._preload_languages)

    def _preload_languages(self) -> None:
        languages = [get_language(language.name) for language in self.config.languages]
        for preload in {language.kind.preload for language in languages if language}:
            if preload is not None:
                # A daemon thread, not a worker: quitting doesn't wait for it.
                Thread(target=preload, daemon=True).start()
