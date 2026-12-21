# Vimdiomas

![Vimdiomas](docs/images/cover.webp)

Store vocabulary efficiently into markdown files, tastefully compiled to PDF.

Runs in the terminal with vim-style keybindings.

## Tutorial and overview

Enter words in hanzi, pinyin and translation, and Vimdiomas formats the files for you.

![Adding a word to a category](docs/images/vocabulary.webp)

Everything is written to markdown files, compiled to PDF with LaTeX. You can edit them by hand, as long as you keep their format.

![A file with its compiled PDF beside it](docs/images/pdf.webp)

The notebook has four modes: vocabulary, PDF, MD and flashcards.

![Studying a flashcard](docs/images/flashcards.webp)

The keybindings are vim's. See them in Settings › Navigation.

## Installing

Run these commands, on macOS or Arch Linux:

```sh
# Download
git clone https://github.com/Nicostalman/Vimdiomas.git ~/.local/share/vimdiomas

# Setup (needs Python 3.14+)
cd ~/.local/share/vimdiomas
python3 -m venv .venv
.venv/bin/pip install .

# Run once
~/.local/share/vimdiomas/.venv/bin/vimdiomas

# From now on, in a new terminal
vimdiomas
```

### Updating

```sh
# Download the latest version
cd ~/.local/share/vimdiomas
git pull

# Install it
.venv/bin/pip install .
```

### Uninstalling

```sh
# Remove the app (your notes are kept)
rm -rf ~/.local/share/vimdiomas
rm ~/.local/bin/vimdiomas

# Remove the settings
rm -rf ~/.config/vimdiomas
```
