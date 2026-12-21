from typing import Literal

from textual.actions import SkipAction
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Center, Container, Vertical
from textual.events import Blur, DescendantFocus, Focus, Key, Resize
from textual.message import Message
from textual.screen import Screen
from textual.widget import Widget
from textual.widgets import Input, OptionList, Static, TextArea
from textual.widgets.option_list import Option, OptionDoesNotExist
from textual.widgets.text_area import Selection

from vimdiomas.tui.screens.banner import BANNER_HEIGHT, BANNER_WIDTH, Banner
from vimdiomas.tui.screens.base import MenuLegend, VimOptionList, literal
from vimdiomas.tui.vim import SPECIAL_KEYS, NormalMode, Step

Direction = Literal["left", "right", "up", "down"]


def _focus_first_content(container: Widget) -> None:
    """Focus `container`'s first focusable, enabled, displayed descendant in
    the screen's focus chain, or `container` itself if it has none.

    Shared by `Panel.focus_content()` and `Backpanel.focus_content()` (the
    latter only when the backpanel has no `Panel` children — a flat menu,
    where the backpanel's direct content plays the role a panel's content
    plays elsewhere).
    """
    for widget in container.screen.focus_chain:
        if widget is not container and container in widget.ancestors:
            widget.focus()
            return
    container.focus()


def sanitise_field_text(value: str) -> str:
    """`value` with every control character replaced by a single space.

    A tab pasted into a field would be written straight into a triad row and
    silently shift its columns — `苹果<TAB>apple` pasted from a spreadsheet
    became a five-column row. A newline or any other C0
    control character (and DEL) would corrupt the file in its own way.

    A space, not a deletion: the report's own case is a spreadsheet row, and
    deleting the tab would glue two cells into `苹果apple`, whereas a space
    keeps the boundary visible for the user to fix. One character for one, so
    the cursor never moves under the typist. Leading and trailing whitespace is
    left alone — trimming as the user types would fight them mid-word, and both
    parser and writer already handle edge spaces.
    """
    return "".join(" " if ch < " " or ch == "\x7f" else ch for ch in value)


class TextField(Input):
    """The app's text field for screens built on `PanelScreen`.

    Sanitises its own value as it changes (see `sanitise_field_text`), so the
    user *sees* the cleaned text before pressing Create rather than having it
    silently altered at save time — `mission.md`'s "never silently discard".
    Done here rather than per-screen so every field in the app is covered,
    including ones added later.

    No `escape` binding of its own: it bubbles past this widget to the
    `Panel` it sits in (see `Panel`). shift+left/shift+right are bound to a
    no-op, overriding `Input`'s own default (extend the text selection):
    shift-arrows should mimic the letter panel-move
    keys (H/L/J/K) exactly, including doing nothing on content, rather than
    keep a widget-specific default alive underneath them. A class of its
    own anyway, so every field's look and any future shared behaviour live
    in one place.
    """

    BINDINGS = [
        Binding("shift+left", "nothing", "Nothing", show=False),
        Binding("shift+right", "nothing", "Nothing", show=False),
    ]

    def action_nothing(self) -> None:
        pass

    def validate_value(self, value: str) -> str:
        # The reactive's own validation hook, which runs before `Changed` is
        # posted — so every listener (Entry's word -> reading auto-fill among
        # them) sees the cleaned value, and a programmatic assignment is
        # covered as well as a keystroke or a paste.
        return sanitise_field_text(value)


class ExplanationField(TextArea):
    """A multi-line text box, soft-wrapped so a long paragraph stays in view
    while it is written: Entry's explanation field on a grammar category.

    It has vim's two basic modes. It is in insert mode whenever it gains
    focus, where it is an ordinary text box: `enter` inserts a line break.
    `escape` goes to normal mode (the keys are `vim.NormalMode`'s), and from
    there it bubbles to the `Panel`, as from a `TextField`; with a command
    half typed it only drops that. While it has focus, the bottom border says
    which mode it is in.

    `tab` is not taken in either mode (`tab_behavior="focus"`), so it reaches
    the screen's own field cycling. The shift-arrows do nothing, overriding
    `TextArea`'s selection, for the reason `TextField` gives. `value` stands
    for the text, so a screen clears and reads it like any other field.
    """

    BINDINGS = [
        Binding("escape", "normal_mode", "Normal mode", show=False),
        Binding("shift+left", "nothing", "Nothing", show=False),
        Binding("shift+right", "nothing", "Nothing", show=False),
        Binding("shift+up", "nothing", "Nothing", show=False),
        Binding("shift+down", "nothing", "Nothing", show=False),
    ]

    # `TextArea`'s own key bindings that normal mode turns off. The key then
    # arrives at `_on_key`, where it means what it means in vim, or nothing.
    _INSERT_ONLY_ACTIONS = {
        "cursor_left",
        "cursor_right",
        "cursor_up",
        "cursor_down",
        "cursor_line_start",
        "cursor_line_end",
        "delete_left",
        "delete_right",
        "delete_word_left",
        "delete_word_right",
        "delete_to_start_of_line",
        "delete_to_end_of_line_or_delete_line",
        "delete_line",
        "cut",
    }

    # Read while `TextArea.__init__` runs, so it has to exist before it.
    _in_normal_mode = False

    def __init__(self, placeholder: str = "", **kwargs) -> None:
        super().__init__(
            soft_wrap=True, tab_behavior="focus", placeholder=placeholder, **kwargs
        )
        self._vim = NormalMode()

    def action_nothing(self) -> None:
        pass

    @property
    def value(self) -> str:
        return self.text

    @value.setter
    def value(self, new_value: str) -> None:
        self.text = new_value

    # -- modes --------------------------------------------------------------

    @property
    def in_normal_mode(self) -> bool:
        return self._in_normal_mode

    def _set_mode(self, normal: bool) -> None:
        self._vim.reset()
        self._in_normal_mode = normal
        self.set_class(normal, "normal-mode")
        self._show_mode()

    def _show_mode(self) -> None:
        if not self._in_normal_mode:
            self.border_subtitle = "INSERT"
        elif self._vim.pending:
            self.border_subtitle = f"NORMAL {self._vim.pending}"
        else:
            self.border_subtitle = "NORMAL"

    def _on_focus(self, event: Focus) -> None:
        # The terminal window regaining focus is not the user coming back to
        # the field (see `WordInput`): the mode stays.
        if event.from_app_focus:
            self._show_mode()
        else:
            self._set_mode(normal=False)

    def _on_blur(self, event: Blur) -> None:
        self._vim.reset()
        self.border_subtitle = ""

    def action_normal_mode(self) -> None:
        if not self._in_normal_mode:
            row, column = self.cursor_location
            self._set_mode(normal=True)
            self.move_cursor((row, max(0, column - 1)))
        elif self._vim.pending:
            self._vim.reset()
            self._show_mode()
        else:
            raise SkipAction()

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        if self._in_normal_mode and action in self._INSERT_ONLY_ACTIONS:
            return False
        return super().check_action(action, parameters)

    def _validate_selection(self, selection: Selection) -> Selection:
        """In normal mode the cursor stays on a character, however it got
        there: a click past the end of a line and an undo included."""
        selection = super()._validate_selection(selection)
        if not self._in_normal_mode or not selection.is_empty:
            return selection
        row, column = selection.end
        return Selection.cursor((row, min(column, max(0, len(self.document[row]) - 1))))

    async def _on_key(self, event: Key) -> None:
        # In insert mode the key goes on to `TextArea`'s own handler.
        if not self._in_normal_mode:
            return
        if event.is_printable and event.character:
            key = event.character
        elif event.key in SPECIAL_KEYS:
            key = event.key
        else:
            return
        event.stop()
        event.prevent_default()
        self._restart_blink()
        cursor = self.document.get_index_from_location(self.cursor_location)
        self._carry_out(self._vim.press(key, self.text, cursor))

    def _carry_out(self, step: Step) -> None:
        if step.command in ("up", "down"):
            self._move_rows(step.count if step.command == "down" else -step.count)
        elif step.command is not None:
            for _ in range(step.count):
                self.undo() if step.command == "undo" else self.redo()
            self.move_cursor(self.selection.end)
        else:
            if step.insert:
                # First, so the cursor can go past the end of the line.
                self._set_mode(normal=False)
            if step.edit is not None:
                start, end, replacement = step.edit
                locate = self.document.get_location_from_index
                # One command is one undo.
                self.history.checkpoint()
                self.replace(
                    replacement, locate(start), locate(end), maintain_selection_offset=False
                )
            target = self.document.get_location_from_index(step.cursor)
            if target != self.cursor_location or not self.selection.is_empty:
                self.move_cursor(target)
        self._show_mode()

    def _move_rows(self, rows: int) -> None:
        """Down `rows` lines as they are on screen, or up if negative: a
        paragraph wrapped over several is moved through one at a time."""
        navigator, wrapped = self.navigator, self.wrapped_document
        for _ in range(abs(rows)):
            here = self.cursor_location
            there = (
                navigator.get_location_below(here) if rows > 0 else navigator.get_location_above(here)
            )
            if wrapped.location_to_offset(there).y == wrapped.location_to_offset(here).y:
                # Already on the last or first line.
                break
            self.move_cursor(there, record_width=False)


class ClickToggle(Static):
    """An on/off switch worked with the mouse only. `tab` never lands on it
    and a click on it leaves the focus where it was: it is a setting beside
    the fields, not one of them."""

    can_focus = True  # so a click isn't taken as one on the panel behind it
    FOCUS_ON_CLICK = False

    class Changed(Message):
        def __init__(self, toggle: "ClickToggle", value: bool) -> None:
            super().__init__()
            self.toggle = toggle
            self.value = value

        @property
        def control(self) -> "ClickToggle":
            return self.toggle

    def __init__(self, label: str, **kwargs) -> None:
        super().__init__(**kwargs)
        self.label = label
        self._value = False
        self._render_label()

    @property
    def value(self) -> bool:
        return self._value

    @value.setter
    def value(self, new_value: bool) -> None:
        """Set without announcing it, as a screen does to put it back."""
        self._value = new_value
        self.set_class(new_value, "on")
        self._render_label()

    def _render_label(self) -> None:
        self.update(literal(f"{'●' if self._value else '○'} {self.label}"))

    def on_click(self) -> None:
        self.value = not self._value
        self.post_message(self.Changed(self, self._value))


class _SelectList(VimOptionList):
    """The list a `SelectField` deploys.

    `escape` collapses back to the field and is **not** allowed to bubble any
    further: this is the content → field rung of the nesting ladder,
    and only the field's own `escape` — inherited, unbound,
    falling through to the `Panel` — climbs past it.
    """

    BINDINGS = [
        Binding("escape", "collapse", "Collapse", show=False),
    ]

    def action_collapse(self) -> None:
        self.select_field.collapse()

    def _on_blur(self, event: Blur) -> None:
        super()._on_blur(event)
        # Focus can leave an open list directly — `tab` from here, or
        # another widget being focused outright — without ever passing
        # through the field, so the field's own blur handler would never
        # fire. Same deferred check, for the same reason.
        self.select_field.collapse_if_focus_left()

    @property
    def select_field(self) -> "SelectField":
        return self.ancestors_with_self[1]  # type: ignore[return-value]


class SelectField(Vertical):
    """A field whose value is chosen from a list that deploys below it.

    Inside it, a list deploys with every available choice and the user picks
    one. It is a field rather than a menu because it has a value the screen
    reads back, and it deploys rather than sitting open because a screen asks
    two of these at once and two permanently open lists would bury the button
    underneath them.

    It nests like every other field, adding one rung:
    **list → field → panel → backpanel**. `enter` on the focused field
    deploys the list and focuses it; `enter` on an option takes it; `escape`
    on the list collapses without changing anything; `escape` on the
    collapsed field falls through to the `Panel`, unbound here, like
    `TextField`'s.

    Guarded on `self.has_focus` with `SkipAction` on failure, same as
    `Panel`'s own bindings and for the same reason: a screen with its own
    `enter`/`tab` handling must still see the key when this field isn't the
    thing focused.
    """

    can_focus = True
    DEFAULT_CLASSES = "select-field"

    BINDINGS = [
        Binding("enter", "expand", "Open", show=False),
        Binding("shift+left", "nothing", "Nothing", show=False),
        Binding("shift+right", "nothing", "Nothing", show=False),
    ]

    def __init__(
        self,
        label: str,
        choices: list[tuple[str, str]],
        value: str = "",
        empty_text: str = "(none available)",
        short_labels: dict[str, str] | None = None,
        **kwargs,
    ) -> None:
        super().__init__(**kwargs)
        self.label = label
        self.choices = choices
        self.empty_text = empty_text
        # The collapsed line has the field's label in front of it and a
        # panel's width around it, so it can want a shorter form than the
        # list does — input methods show their raw ID while choosing and
        # only their name once chosen. Defaults to the list's own label.
        self.short_labels = short_labels or {}
        self._value = value

    @property
    def value(self) -> str:
        return self._value

    @value.setter
    def value(self, new_value: str) -> None:
        self._value = new_value
        if self.is_mounted:
            self._render_display()

    def _label_for(self, value: str) -> str:
        if value in self.short_labels:
            return self.short_labels[value]
        for choice_value, choice_label in self.choices:
            if choice_value == value:
                return choice_label
        return self.empty_text if not value else value

    def compose(self) -> ComposeResult:
        yield Static(id=self._display_id, classes="select-display")
        yield _SelectList(
            *(Option(literal(label), id=value) for value, label in self.choices),
            id=self._list_id,
            classes="select-list",
        )

    @property
    def _display_id(self) -> str:
        return f"{self.id}-display" if self.id else "select-display"

    @property
    def _list_id(self) -> str:
        return f"{self.id}-list" if self.id else "select-list"

    def on_mount(self) -> None:
        self.query_one(_SelectList).display = False
        self._render_display()

    def _render_display(self) -> None:
        # Choices can be user text.
        self.query_one(f"#{self._display_id}", Static).update(
            literal(f"{self.label}: {self._label_for(self._value)}")
        )

    @property
    def expanded(self) -> bool:
        return self.query_one(_SelectList).display

    def expand(self) -> None:
        if not self.choices:
            return
        option_list = self.query_one(_SelectList)
        option_list.display = True
        if self._value:
            for index, (choice_value, _) in enumerate(self.choices):
                if choice_value == self._value:
                    option_list.highlighted = index
                    break
        option_list.focus()

    def collapse(self) -> None:
        self.query_one(_SelectList).display = False
        self.focus()

    def action_expand(self) -> None:
        if not self.has_focus:
            raise SkipAction()
        self.expand()

    def action_nothing(self) -> None:
        pass

    def _on_blur(self, event: Blur) -> None:
        super()._on_blur(event)
        # Tabbing away from a field whose list is open would otherwise leave
        # it deployed over the widgets below it. Deferred, because focusing
        # the list itself also blurs this container: where focus actually
        # landed isn't settled until after the refresh.
        self.collapse_if_focus_left()

    def collapse_if_focus_left(self) -> None:
        self.call_after_refresh(self._collapse_if_focus_left)

    def _collapse_if_focus_left(self) -> None:
        # Not `is_mounted`, which stays true once the field is gone: its
        # screen may have closed while this waited.
        if not self.is_attached:
            return
        focused = self.screen.focused
        if focused is not None and (focused is self or self in focused.ancestors):
            return
        self.query_one(_SelectList).display = False

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        event.stop()
        if event.option.id is not None:
            self.value = event.option.id
        self.collapse()


class _ScrollsFocusIntoView:
    """Mixin for a scrollable container that keeps whatever gains focus
    inside it visible (M1, screen real estate).

    `DescendantFocus` bubbles to every ancestor of a widget that gains
    focus, so handling it once here — on `Panel` and `Backpanel` — covers
    every way focus can land inside one (tab-cycling, shift+hjkl panel
    moves, `enter`/`focus_content()`, a screen's own landing focus) without
    a hook at each call site. `scroll_visible()` is a no-op when the widget
    is already visible, and walks up through every scrollable ancestor
    (including this container's own `overflow-y: auto`), so it's safe to
    call unconditionally.
    """

    def _on_descendant_focus(self, event: DescendantFocus) -> None:
        event.widget.scroll_visible()


class Panel(_ScrollsFocusIntoView, Vertical):
    """A bordered region of a screen, holding the content composed inside it.

    `can_focus = True`: a panel with no enabled content (Entry's form with
    no target selected) still needs somewhere to rest focus. The `panel`
    CSS class carries the green/dim border in `app.tcss` — green while
    the panel or anything inside it has focus (`:focus, :focus-within`),
    dim otherwise.

    Bindings here bubble up from whatever content has focus (Textual
    bubbles from the focused widget through its ancestors), which is how
    `escape`, `enter` and `tab` reach the panel without content having to
    bind them itself. Guarding on `self.has_focus` — and raising
    `SkipAction` rather than silently returning when it's false — is what
    keeps this safe: they must act only when the panel *itself* is
    focused, not when its content is, and `SkipAction` tells Textual's
    bubbling to keep looking rather than treating the key as handled. That
    matters for `tab`: a screen with its own field-cycling `tab` binding
    (Entry does) needs to still see the key when content, not the panel,
    has focus.

    `escape` on an already-focused panel only reaches the backpanel when
    `Backpanel.reachable()` says so: a screen with
    only one panel has nothing to gain by climbing
    further, the same reasoning that keeps a flat menu's `escape` from
    reaching the backpanel at all. See `Backpanel.reachable`.
    """

    can_focus = True
    DEFAULT_CLASSES = "panel"

    BINDINGS = [
        Binding("escape", "defocus", "Defocus", show=False),
        Binding("enter,tab", "focus_content", "Focus content", show=False),
        Binding("H,shift+left", "move('left')", "Panel left", show=False),
        Binding("L,shift+right", "move('right')", "Panel right", show=False),
        Binding("K,shift+up", "move('up')", "Panel up", show=False),
        Binding("J,shift+down", "move('down')", "Panel down", show=False),
    ]

    @property
    def backpanel(self) -> "Backpanel":
        return self.screen.query_one(Backpanel)

    def focus_content(self) -> None:
        """Focus this panel's first focusable, enabled, displayed content
        widget, or the panel itself if it has none."""
        _focus_first_content(self)

    def action_focus_content(self) -> None:
        if not self.has_focus:
            raise SkipAction()
        self.focus_content()

    def action_defocus(self) -> None:
        if self.has_focus:
            if self.backpanel.reachable():
                self.backpanel.focus()
        else:
            self.focus()

    def action_move(self, direction: Direction) -> None:
        if not self.has_focus:
            raise SkipAction()
        self.move(direction)

    def move(self, direction: Direction) -> None:
        """Go to the content of the panel on that side, if there is one."""
        neighbour = self.backpanel.neighbour(self, direction)
        if neighbour is not None:
            neighbour.focus_content()


class Backpanel(_ScrollsFocusIntoView, Container):
    """The screen's outermost container, holding every panel.

    `can_focus = True` so it's a real resting place — one level above every
    panel, reached by `esc` from a panel and nowhere further up: `esc` on the
    backpanel itself is a no-op, deliberately swallowing the key rather than
    letting it bubble to the screen. Bordered (`.backpanel` in `app.tcss`)
    with a border that's **always green, regardless of focus**:
    unlike `Panel`, the backpanel is the
    one place where a focus change produced no visible change of its own,
    since every panel going dim already shows that focus left them. `H`/
    `L`/`J`/`K` and their shift-arrow equivalents jump straight to
    the edge-most panel in that direction: `enter`
    already reached the first panel from here, and not being able to reach
    the *last* one directly, or move vertically, felt like a gap once there
    was a border making the backpanel a real place to be.

    A screen with no `Panel` children at all — a flat menu —
    puts its content directly inside the backpanel instead. There being no
    panels already makes `focus_edge`/`neighbour` no-ops, with no
    special-casing needed.

    **The backpanel is only reachable via `escape` when the screen has more
    than one panel** (`reachable()`): with zero
    panels (a menu) or exactly one, there's nothing
    to gain by climbing there — no second panel to jump to, nothing else to
    see — so `escape` from the lone panel, or from a menu's content
    directly, does nothing instead. `Panel.action_defocus` and this class's
    own `action_defocus` both check `reachable()` before focusing the
    backpanel. Only a screen with two or more panels (Tree, Browse) ever
    actually reaches it this way.

    `enter`/`tab` and the edge-jump actions guard on `self.has_focus` the
    same way `Panel`'s do, raising `SkipAction` rather than returning when
    it's false — otherwise `tab` bubbling up from a screen's content (a form
    cycling its own fields) would be silently swallowed here instead of
    reaching that binding.

    Panels that aren't displayed don't count: the Tree screen holds those of
    all its modes and shows one mode's at a time.
    """

    can_focus = True
    DEFAULT_CLASSES = "backpanel"

    BINDINGS = [
        Binding("escape", "defocus", "Defocus", show=False),
        Binding("enter,tab", "focus_content", "Focus content", show=False),
        Binding("H,shift+left", "focus_edge('left')", "Leftmost panel", show=False),
        Binding("L,shift+right", "focus_edge('right')", "Rightmost panel", show=False),
        Binding("K,shift+up", "focus_edge('up')", "Topmost panel", show=False),
        Binding("J,shift+down", "focus_edge('down')", "Bottommost panel", show=False),
    ]

    def panels(self) -> list[Panel]:
        return [
            panel
            for panel in self.query(Panel)
            if all(node.display for node in panel.ancestors_with_self)
        ]

    def reachable(self) -> bool:
        """Whether `escape` should ever be able to focus this backpanel.

        Only true with more than one panel — with zero (a flat menu) or
        exactly one, there's no second panel to
        jump to and nothing else to see here.
        """
        return len(self.panels()) > 1

    def first_panel(self) -> Panel | None:
        """The leftmost, then topmost, panel by on-screen region."""
        return self.edge_panel("left")

    def edge_panel(self, direction: Direction) -> Panel | None:
        """The extreme panel in `direction`, by on-screen region.

        Ties are broken by the other axis: leftmost for a vertical
        direction, topmost for a horizontal one — the same secondary
        criterion "leftmost, then topmost" already uses for `first_panel`.
        """
        panels = self.panels()
        if not panels:
            return None
        key = {
            "left": lambda p: (p.region.x, p.region.y),
            "right": lambda p: (-p.region.right, p.region.y),
            "up": lambda p: (p.region.y, p.region.x),
            "down": lambda p: (-p.region.bottom, p.region.x),
        }[direction]
        return min(panels, key=key)

    def neighbour(self, panel: Panel, direction: Direction) -> Panel | None:
        """The nearest panel strictly on `direction`'s side of `panel`.

        "Strictly on that side" means the candidate's region doesn't
        overlap `panel`'s along the axis of movement. Ties (equal edge
        distance) are broken by how close the two panels' centres are on
        the other axis. No wraparound: with no candidate, `None`.
        """
        region = panel.region
        candidates: list[tuple[int, float, Panel]] = []
        for other in self.panels():
            if other is panel:
                continue
            other_region = other.region
            if direction == "left" and other_region.right <= region.x:
                distance = region.x - other_region.right
                tie = abs(other_region.center[1] - region.center[1])
            elif direction == "right" and other_region.x >= region.right:
                distance = other_region.x - region.right
                tie = abs(other_region.center[1] - region.center[1])
            elif direction == "up" and other_region.bottom <= region.y:
                distance = region.y - other_region.bottom
                tie = abs(other_region.center[0] - region.center[0])
            elif direction == "down" and other_region.y >= region.bottom:
                distance = other_region.y - region.bottom
                tie = abs(other_region.center[0] - region.center[0])
            else:
                continue
            candidates.append((distance, tie, other))
        if not candidates:
            return None
        candidates.sort(key=lambda candidate: (candidate[0], candidate[1]))
        return candidates[0][2]

    def focus_content(self) -> None:
        """Focus the first panel's content — or, with no panels at all (a
        flat menu), this backpanel's own first focusable content directly."""
        first = self.first_panel()
        if first is not None:
            first.focus_content()
        else:
            _focus_first_content(self)

    def action_defocus(self) -> None:
        if not self.reachable():
            return
        if not self.has_focus:
            self.focus()

    def action_focus_content(self) -> None:
        if not self.has_focus:
            raise SkipAction()
        self.focus_content()

    def action_focus_edge(self, direction: Direction) -> None:
        if not self.has_focus:
            raise SkipAction()
        panel = self.edge_panel(direction)
        if panel is not None:
            panel.focus_content()


class PanelScreen(Screen):
    """The screen base for the backpanel/panel/content model.

    `AUTO_FOCUS = ""` turns off Textual's own "focus the first focusable
    widget" behaviour. `App.AUTO_FOCUS` defaults to `"*"`, and a *screen's*
    `AUTO_FOCUS` only overrides that default when it's falsy but not `None`
    — `None` means "unset", which falls back to the app-level default rather
    than disabling it (verified against Textual 8.2.8's
    `Screen._update_auto_focus`). So `on_mount`'s own landing logic, not
    Textual's default, is what sets initial focus. Regions aren't known
    until the first layout pass, so landing in the first panel's content is
    deferred with `call_after_refresh` rather than done inline here.

    A subclass with its own `on_mount` (to build a tree, say) must call
    `super().on_mount()` to still get this.
    """

    AUTO_FOCUS = ""

    BINDINGS = [
        Binding("q", "back_or_quit", "Back", show=False),
    ]

    def action_back_or_quit(self) -> None:
        if isinstance(self.focused, Input):
            return
        self.app.pop_screen()

    def on_mount(self) -> None:
        self.call_after_refresh(self._focus_first_panel_content)

    def _focus_first_panel_content(self) -> None:
        self.query_one(Backpanel).focus_content()


class FormScreen(PanelScreen):
    """A `PanelScreen` whose panel holds several focusable widgets in a
    known order, cycled by `tab`.

    Left to Textual's default focus-chain cycling, `tab` would visit the
    `Panel` and the `Backpanel` themselves as extra stops, both being
    `can_focus=True` — the same bug class `MenuScreen` guards against with
    its `tab` no-op, and `BrowseScreen`/`EntryView` with their own
    field-cycling overrides. A subclass lists its content in tab order via
    `content_ids()`; nothing else is cycled.

    Extracted from the wizard's `_WizardStep` when Settings'
    input-method screen needed exactly the same thing.
    """

    BINDINGS = [
        Binding("tab", "next_field", "Next field", show=False),
    ]

    def content_ids(self) -> list[str]:
        raise NotImplementedError

    def action_next_field(self) -> None:
        ids = self.content_ids()
        focused = self.focused
        focused_id = focused.id if focused is not None else None
        if focused_id not in ids:
            return
        next_index = (ids.index(focused_id) + 1) % len(ids)
        self.query_one(f"#{ids[next_index]}").focus()


class MenuOption(Option):
    """A menu row that carries the sentence the menu's legend shows while the
    row is highlighted. The description is required: a menu
    cannot be built from a plain `Option`, so a new menu can't leave its
    options undescribed (`MenuScreen.compose`)."""

    def __init__(self, prompt, description: str, id: str | None = None) -> None:
        super().__init__(prompt, id=id)
        self.description = description


class MenuScreen(PanelScreen):
    """A screen whose whole content is one centered `OptionList`, directly
    inside the backpanel with no `Panel` in between — the flat model
    `Backpanel` supports for a screen with no panels at all (see its
    docstring). Shared by every menu (landing, main menu, settings) so their
    look moves together from one place, the same rationale as `VimTree` for
    tree styling — the `backpanel-flat` CSS class carries this screen's
    layout (`app.tcss`); the border itself is just `Backpanel`'s own
    always-green one, nothing extra needed for a flat menu. The list
    itself has no border of its own (the backpanel's own
    border is enough, unlike Browse's results list, which keeps one).

    `tab` is bound to a no-op — otherwise, with
    the `OptionList` as the only focusable content, Textual's default
    focus-chain cycling for `tab` moved focus off it and onto the
    `Backpanel` itself (also `can_focus=True`, and part of that chain),
    visibly defocusing the list for no reason — the same class of bug
    `BrowseScreen`/`EntryView`/the wizard's `_WizardStep` already guard
    against with their own `action_next_field` overrides, here with
    nothing to cycle *to* since there's only ever the one widget.

    Every option is a `MenuOption`, and the list is followed by a
    `MenuLegend` showing the highlighted option's description. The legend
    is always two lines tall, so moving the cursor never shifts the menu.

    A subclass implements `menu_options()` instead of `compose()`. One that
    sets `SHOW_BANNER` gets the app's name in large letters over the menu,
    for as long as the window has room for both. It says in
    `tallest_menu()` how many options the longest of those menus has, and
    the banner stays at that menu's height on all of them.
    """

    SHOW_BANNER = False

    BINDINGS = [
        Binding("tab", "nothing", "Nothing", show=False),
    ]

    def action_nothing(self) -> None:
        pass

    def menu_options(self) -> list[MenuOption]:
        raise NotImplementedError

    def tallest_menu(self) -> int:
        raise NotImplementedError

    def compose(self) -> ComposeResult:
        # `classes=` on a widget replaces `DEFAULT_CLASSES` rather than
        # adding to it, so "backpanel" (Backpanel.DEFAULT_CLASSES) has to be
        # named again alongside "backpanel-flat".
        with Backpanel(classes="backpanel backpanel-flat"):
            options = self.menu_options()
            for option in options:
                if not isinstance(option, MenuOption):
                    raise TypeError(
                        f"{type(self).__name__}.menu_options() must return "
                        f"MenuOptions (with a description), got {option!r}"
                    )
            # Each in its own row: the backpanel centers its children as one
            # block, which would line the menu up with the banner's left edge.
            if self.SHOW_BANNER:
                with Center():
                    yield Banner()
            with Center():
                yield VimOptionList(*options)
            with Center():
                yield MenuLegend(id="menu-legend")

    def on_resize(self, event: Resize) -> None:
        self._fit_banner()

    def _fit_banner(self) -> None:
        """Show the banner only if the tallest menu still fits under it, and
        leave a shorter one the rows it lacks, below the legend: the whole
        is centered, so the banner would move with the menu's length."""
        if not self.SHOW_BANNER:
            return
        tallest = self.tallest_menu()
        border = 2
        # Around the content: the banner's margin (2), the list's padding
        # (2), and the legend with its margin (3).
        menu_height = tallest + 7
        shown = (
            self.size.width >= BANNER_WIDTH + border
            and self.size.height >= BANNER_HEIGHT + menu_height + border
        )
        self.query_one(Banner).display = shown
        missing = tallest - self.query_one(VimOptionList).option_count
        self.query_one(MenuLegend).styles.margin = (1, 0, missing if shown else 0, 0)

    def on_mount(self) -> None:
        super().on_mount()
        option_list = self.query_one(VimOptionList)
        if option_list.option_count:
            index = option_list.highlighted or 0
            self._show_description(option_list.get_option_at_index(index))

    def on_screen_resume(self) -> None:
        """Rebuild the list from `menu_options()` when the screen is shown
        again, so a menu built from the running config follows a change made
        on a screen above it — a language added in Settings reaches the
        landing menu without a relaunch. Nothing happens, and
        nothing flickers, when the options are what they were."""
        option_list = self.query_one(VimOptionList)
        options = self.menu_options()

        def shape(items) -> list[tuple]:
            return [(item.id, str(item.prompt), item.description) for item in items]

        if shape(options) == shape(option_list.options):
            return
        highlighted = option_list.highlighted_option
        option_list.clear_options()
        option_list.add_options(options)
        self._fit_banner()
        if not options:
            self.query_one(MenuLegend).update("")
            return
        index = 0
        if highlighted is not None and highlighted.id is not None:
            try:
                index = option_list.get_option_index(highlighted.id)
            except OptionDoesNotExist:
                index = 0
        option_list.highlighted = index
        self._show_description(option_list.get_option_at_index(index))

    def on_option_list_option_highlighted(
        self, event: OptionList.OptionHighlighted
    ) -> None:
        self._show_description(event.option)

    def _show_description(self, option: Option) -> None:
        # Literal: a landing description carries a language name from the config.
        self.query_one(MenuLegend).update(literal(option.description))
