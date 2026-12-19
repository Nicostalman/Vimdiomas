from vimdiomas.config import Config
from vimdiomas.tui.palette import ThemedApp
from vimdiomas.tui.screens.landing import LandingMenuScreen


class VimdiomasApp(ThemedApp):
    def __init__(self, config: Config) -> None:
        super().__init__()
        self.config = config

    def on_mount(self) -> None:
        self.push_screen(LandingMenuScreen())
