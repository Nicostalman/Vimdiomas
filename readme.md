# Vimdiomas

Store vocabulary efficiently into markdown files, tastefully compiled to PDF.

Runs in the terminal with vim-style keybindings

## Tutorial and overview

![Adding an entry to a category](docs/images/overview-1.png)

![The PDF mode, with the compiled PDF beside it](docs/images/overview-2.png)


## Moving around

Navigate menus with hjkl.

Press esc to switch panels. Re-enter the panel with enter/return.

Use tab to cycle through the fields and buttons of a form.

In a tree, gg goes to the first line and G to the last.

The whole list is in Settings, under "Navigation".

## The tree

"Tree" shows your notebook in four modes. Change between them with their number:

| Key | Mode | Shows | What you can do |
| --- | --- | --- | --- |
| 1 | Vocabulary | files and their categories | add words and grammar; delete (d), rename (r) and move (o) categories |
| 2 | PDF | files, with the compiled PDF beside them | open the PDF (enter); delete (d), rename (r) and create (m) files, create directories (n) |
| 3 | MD | files, with their markdown beside them | the same, but enter opens the file in Neovim |
| 4 | Flashcards | files, with how many cards each one makes | study a file's vocabulary (enter) |

`u` takes back the last change of the mode you are in: a category deleted or renamed in mode 1, a file or directory deleted in modes 2 and 3. It works until you leave the tree.

The PDF is compiled in the background every time you change a file, so it is ready in a second or two.

### Flashcards

In mode 4, enter on a file makes a card of each word in it, in random order. Grammar categories are left out. First choose which side to see: the word, or the translation.

Enter turns the card over; the answer includes the word's note, if it has one. Then say whether you knew it:

- `j` (✗): you didn't, and it goes to the bottom of the pile.
- `k` (✓): you knew it, and the card leaves the pile.

In a terminal that shows images (Ghostty, Kitty, WezTerm) the cards are drawn in larger letters, and the hanzi larger still.

The cards come round until you know them all, or until you leave with `q`. Nothing is saved: the next time, the pile is whole again.

## Vocabulary and grammar

A file is split into categories, and each category is either vocabulary or grammar. You choose the type when you create the category in mode 1.

- **Vocabulary** categories print as a table: word, reading, translation.
- **Grammar** categories hold explanations and entries, in the order you add them. An explanation prints as a paragraph, with the pinyin of its characters after them in parentheses; an entry prints indented, with the reading under each character and the translation, in smaller type, below. They take no notes.

One file can hold both. The PDF prints the vocabulary first and the grammar after it, with a horizontal line between them.

In mode 1, a grammar category has an explanation box above the word, reading and translation fields. Create adds whatever you filled in to the end of the category: the explanation, the entry, or both, explanation first. A blank line in the box starts a new paragraph.

To divide a category into parts, start a line of the explanation with `*`, as in `* 象形字 - pictographs`. It prints as a subtitle: behind a bullet, larger and in bold. The line after it starts a new paragraph, with no blank line needed.

The explanation box has vim's two basic modes. You start in insert mode; Esc goes to normal mode, and Esc again leaves the box. Normal mode has:

- moving: `h j k l`, `w b e`, `0 ^ $`, `gg G`
- inserting: `i a I A o O`
- editing: `x X s r J`, and `d c y` with a movement, doubled (`dd`) or with `iw`/`aw`
- `D C S Y`, `p P`, `u` and Ctrl+R, and counts (`3w`, `2dd`)

### Pinyin in grammar

In a grammar category the pinyin field copies what you write and only turns the characters into pinyin: 從 + A + 到 gives `cong2 + A + dao4`. When you edit it, letters, spaces and symbols are kept as you type them; the only check is that there is one syllable per character. The PDF prints the pinyin under its characters and nothing under the rest.

In an explanation you don't write any pinyin: "Se usa 要 para..." prints as "Se usa 要 (yào) para...". If the app picks the wrong reading for a character, write the right one after it, as in `行 (hang2)`, and that one is printed.

### Structures

To show a pattern rather than an example, such as 從 + lugar A + 到 + lugar B, click **Structure** above the word. The translation field goes away, and Tab takes you to the pinyin. The PDF prints it centered, at the size of the explanations. The switch turns itself off after Create.

In the markdown, a grammar category is marked with `[grammar]` at the end of its heading (the marker doesn't appear in the PDF). Inside it, a line of plain text is an explanation, and a row with tabs is an entry. A structure's row ends in a tab, where its translation would go; if your editor deletes it, the row is still read. A line the app can't read gets a warning and isn't printed, but it stays in the file where you wrote it:

```markdown
# Unit 6

## Seasons

夏天	xia4tian1	summer

## Expressing distance [grammar]

To ask how far one place is from another:

A 离 B 远不远	A li2 B yuan3bu4yuan3	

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
