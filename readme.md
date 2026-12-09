# Vimdiomas

Store vocabulary efficiently into markdown files, tastefully compiled to PDF.

Runs in the terminal with vim-style keybindings

## Tutorial and overview

![Adding an entry to a category](docs/images/overview-1.png)

![Inspect tree in PDF mode, with the compiled PDF beside it](docs/images/overview-2.png)


## Moving around

Navigate menus with hjkl.

Press esc to switch panels. Re-enter the panel with enter/return.

Use tab to cycle through buttons.

Create a file or directory in "Inspect tree". Add vocabulary in "Enter vocabulary".

## Vocabulary and grammar

A file is split into categories, and each category is either vocabulary or grammar. You choose the type when you create the category in "Enter vocabulary".

- **Vocabulary** categories print as a table: word, reading, translation.
- **Grammar** categories hold explanations and entries, in the order you add them. An explanation prints as a paragraph; an entry prints with the reading over the word and the translation below it.

One file can hold both. The PDF prints the vocabulary first and the grammar after it, with a horizontal line between them.

In "Enter vocabulary", a grammar category has an explanation box above the word, reading and translation fields. Create adds whatever you filled in to the end of the category: the explanation, the entry, or both, explanation first. A blank line in the box starts a new paragraph.

In the markdown, a grammar category is marked with `[grammar]` at the end of its heading (the marker doesn't appear in the PDF). Inside it, a line of plain text is an explanation, and a row with tabs is an entry:

```markdown
# Unit 6

## Seasons

夏天	xia4tian1	summer

## Expressing distance [grammar]

To ask how far one place is from another, use A 离 B 远不远.

你家离公园远不远？	ni3jia1li2gong1yuan2yuan3bu4yuan3？	Is your house far from the park?
```

## Installing

Vimdiomas runs on **macOS** and **Arch Linux**. Before you start, have the tools listed under [Dependencies](#dependencies) below, at least Python 3.14+ and git. The first-run wizard checks the rest.

```sh
# Download
git clone https://github.com/Nicostalman/Vimdiomas.git ~/.local/share/vimdiomas

# Setup
cd ~/.local/share/vimdiomas
python3 -m venv .venv
.venv/bin/pip install .

# Run once
~/.local/share/vimdiomas/.venv/bin/vimdiomas
```

From now on the app can be called by its name

```sh
vimdiomas
```

### The wizard

The first time you start Vimdiomas, it walks you through setting up. It runs **once** — once it has written your settings, starting Vimdiomas goes straight to your notebook.

Your settings are saved to `~/.config/vimdiomas/config.toml`.

**If the wizard says `~/.local/bin` isn't on your PATH**, open a new terminal after finishing the wizard — that's what picks up the line it just added — and `vimdiomas` will work. If it still doesn't, the line to add by hand is:

```sh
export PATH="$HOME/.local/bin:$PATH"
```


### Updating

Pull the latest code and install it again. The installed copy doesn't follow the clone, so the second command is needed. Your settings and notebook stay as they are:

```sh
cd ~/.local/share/vimdiomas
git pull
.venv/bin/pip install .
```

### Uninstalling

Delete the clone and the command. Your notebook and your settings are separate, and survive:

```sh
rm -rf ~/.local/share/vimdiomas
rm ~/.local/bin/vimdiomas
```

Your notes live wherever you pointed the wizard (`~/Documents/Vimdiomas` by default) and your settings in `~/.config/vimdiomas/`.

To remove the settings:

```sh
rm -rf ~/.config/vimdiomas
```
