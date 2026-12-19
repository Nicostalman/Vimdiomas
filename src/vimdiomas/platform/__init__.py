"""One place OS-specific calls live, so supporting another platform means
adding a module here rather than touching every call site.

macOS (`macos.py`) and Linux (`linux.py`) are implemented, and
only macOS and Arch Linux are supported. Any other system raises
`ImportError` here, a backstop: `vimdiomas.supported_os` refuses it first, in
`__main__`, before this module is imported."""

import platform as _platform

from vimdiomas.platform.fonts import CardFonts, FontFile
from vimdiomas.platform.sources import InputSource

if _platform.system() == "Darwin":
    from vimdiomas.platform.macos import (
        CJK_FONT_NAME,
        CJK_FONT_PATH,
        CJK_FONT_URL,
        DEFAULT_SHELL_CONFIG,
        INPUT_SOURCES_SETTINGS,
        PACKAGE_MANAGER,
        card_fonts,
        cjk_font_installed,
        extend_path,
        input_switcher,
        install,
        installable,
        is_keyboard_layout,
        list_input_sources,
        open_file,
        package_manager_available,
        switch_input_source,
        user_bin_dir,
    )
elif _platform.system() == "Linux":
    from vimdiomas.platform.linux import (
        CJK_FONT_NAME,
        CJK_FONT_PATH,
        CJK_FONT_URL,
        DEFAULT_SHELL_CONFIG,
        INPUT_SOURCES_SETTINGS,
        PACKAGE_MANAGER,
        card_fonts,
        cjk_font_installed,
        extend_path,
        input_switcher,
        install,
        installable,
        is_keyboard_layout,
        list_input_sources,
        open_file,
        package_manager_available,
        switch_input_source,
        user_bin_dir,
    )
else:
    raise ImportError(
        "vimdiomas.platform supports only macOS and Arch Linux "
        f"(this is {_platform.system()})."
    )


__all__ = [
    "CJK_FONT_NAME",
    "CJK_FONT_PATH",
    "CJK_FONT_URL",
    "CardFonts",
    "DEFAULT_SHELL_CONFIG",
    "FontFile",
    "INPUT_SOURCES_SETTINGS",
    "InputSource",
    "PACKAGE_MANAGER",
    "card_fonts",
    "cjk_font_installed",
    "extend_path",
    "input_switcher",
    "install",
    "installable",
    "is_keyboard_layout",
    "list_input_sources",
    "open_file",
    "package_manager_available",
    "switch_input_source",
    "user_bin_dir",
]
