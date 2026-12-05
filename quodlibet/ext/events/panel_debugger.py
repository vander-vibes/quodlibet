# Copyright 2026 Quod Libet fork contributors
#
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

"""Debugging aid for the panels in `quodlibet.qltk.panels`.

Lists the panels of the main window, top to bottom, with switches to hide a
panel, draw a border around it, or move it up and down.

Panels are discovered by walking the main window's widget tree, so a new panel
shows up here as soon as its class is defined in `quodlibet.qltk.panels`.
Nothing is saved: everything is undone when the plugin is disabled.
"""

import weakref
from dataclasses import dataclass

from gi.repository import Gdk, Gtk

from quodlibet import _, app, util
from quodlibet.plugins.events import EventPlugin
from quodlibet.qltk import Icons

PANELS_PACKAGE = "quodlibet.qltk.panels"

# The state is kept as style classes on the widgets themselves, so there is
# nothing to keep in sync, nor to leak, on the Python side.
BORDER_CLASS = "ql-panel-debug-border"
HIDDEN_CLASS = "ql-panel-debug-hidden"
BORDER_CSS = b".ql-panel-debug-border { border: 2px solid #e5484d; }"


@dataclass
class Entry:
    """One row of the list"""

    title: str
    widget: Gtk.Widget
    """The panel itself (for the placeholder: the content block)"""
    container: Gtk.Widget
    """What gets hidden: the panel, or whatever wraps it in the main box"""
    is_panel: bool

    @property
    def tooltip(self) -> str:
        cls = type(self.widget)
        return f"{cls.__module__}.{cls.__name__}"


def is_panel(widget: Gtk.Widget) -> bool:
    module = type(widget).__module__
    return module == PANELS_PACKAGE or module.startswith(PANELS_PACKAGE + ".")


def _find_panel(widget: Gtk.Widget) -> Gtk.Widget | None:
    """The first panel in `widget`, or in its descendants.

    Looks at the widget before its children, so the innermost parts of a
    panel (such as its buttons) are never mistaken for panels."""
    if is_panel(widget):
        return widget
    if isinstance(widget, Gtk.Container):
        for child in widget.get_children():
            found = _find_panel(child)
            if found is not None:
                return found
    return None


def find_entries(window: Gtk.Window) -> list[Entry]:
    """The panels of the main window in UI order (top to bottom), with a
    placeholder for the main content block.

    The children of a Gtk.Box are listed in the order they appear on screen,
    also when `pack_start()` and `pack_end()` are mixed."""
    root = window.get_child()
    if not isinstance(root, Gtk.Box):
        return []

    entries = []
    for child in root.get_children():
        if isinstance(child, Gtk.Paned):
            # The browsers and the plugin sidebar. Not a panel (yet), so only
            # listed to show where it is; don't look inside.
            title = _("Main content (browsers and plugin sidebar)")
            entries.append(Entry(title, child, child, is_panel=False))
        else:
            panel = _find_panel(child)
            if panel is not None:
                title = type(panel).__name__
                entries.append(Entry(title, panel, child, is_panel=True))
    return entries


def _has_class(widget: Gtk.Widget, name: str) -> bool:
    return widget.get_style_context().has_class(name)


def has_border(entry: Entry) -> bool:
    return _has_class(entry.widget, BORDER_CLASS)


def set_border(entry: Entry, on: bool):
    context = entry.widget.get_style_context()
    if on:
        context.add_class(BORDER_CLASS)
    else:
        context.remove_class(BORDER_CLASS)
    entry.widget.queue_draw()


def set_shown(entry: Entry, shown: bool):
    container = entry.container
    context = container.get_style_context()
    if shown:
        if context.has_class(HIDDEN_CLASS):
            context.remove_class(HIDDEN_CLASS)
            container.set_no_show_all(False)
        # Not show_all(): that would also reveal what is hidden inside
        container.show()
    else:
        context.add_class(HIDDEN_CLASS)
        # Stop a `show_all()` further up from bringing it back
        container.set_no_show_all(True)
        container.hide()


_original_order: list[Gtk.Widget] = []
"""The children of the main box before the first move, to be able to undo it"""


def can_move(window: Gtk.Window, entry: Entry, offset: int) -> bool:
    """If `entry` has a neighbour to swap places with (-1: above, 1: below)"""
    entries = find_entries(window)
    containers = [e.container for e in entries]
    if entry.container not in containers:
        return False
    return 0 <= containers.index(entry.container) + offset < len(entries)


def move(window: Gtk.Window, entry: Entry, offset: int) -> bool:
    """Swap `entry` with the entry above (offset -1) or below it (offset 1).

    The neighbour can also be the main content block, so that a panel can be
    moved past it. Panels never go above the menu bar, as that isn't listed.
    Returns whether anything moved."""
    if not can_move(window, entry, offset):
        return False

    root = window.get_child()
    containers = [e.container for e in find_entries(window)]
    neighbour = containers[containers.index(entry.container) + offset]

    if not _original_order:
        _original_order.extend(root.get_children())
    root.reorder_child(entry.container, root.get_children().index(neighbour))
    return True


def has_moved() -> bool:
    return bool(_original_order)


def restore_order(window: Gtk.Window):
    """Put the children of the main box back where they were"""
    root = window.get_child()
    # Whatever was removed from the box in the meantime is skipped
    remaining = [w for w in _original_order if w.get_parent() is root]
    for position, widget in enumerate(remaining):
        root.reorder_child(widget, position)
    _original_order.clear()


def reset(window: Gtk.Window):
    """Undo everything this plugin did to the panels of `window`"""
    for entry in find_entries(window):
        if entry.is_panel:
            set_border(entry, False)
        if _has_class(entry.container, HIDDEN_CLASS):
            set_shown(entry, True)
    restore_order(window)


class PanelList(Gtk.Box):
    """The preferences: a table of the panels, in the order of the UI"""

    def __init__(self, plugin_cls):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self._plugin_cls = plugin_cls
        self._table = None

        self._hint = Gtk.Label(
            label=_("Enable this plugin to change these settings."), xalign=0
        )
        self._hint.set_no_show_all(True)
        self.pack_start(self._hint, False, True, 0)

        self._body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.pack_start(self._body, False, True, 0)

        buttons = Gtk.Box(spacing=6)
        buttons.set_halign(Gtk.Align.START)
        refresh = Gtk.Button.new_from_icon_name(Icons.VIEW_REFRESH, Gtk.IconSize.BUTTON)
        refresh.set_tooltip_text(_("Reload the list of panels"))
        refresh.connect("clicked", lambda *args: self.refresh())
        buttons.pack_start(refresh, False, True, 0)
        self._restore = Gtk.Button.new_from_icon_name(
            Icons.EDIT_UNDO, Gtk.IconSize.BUTTON
        )
        self._restore.set_tooltip_text(_("Restore the original order"))
        self._restore.connect("clicked", self._on_restore_clicked)
        buttons.pack_start(self._restore, False, True, 0)
        self._body.pack_end(buttons, False, True, 0)

        plugin_cls._views.add(self)
        self.connect("destroy", lambda *args: plugin_cls._views.discard(self))
        self.refresh()
        self.show_all()

    def refresh(self):
        """Rebuild the table from the current state of the window"""
        self._body.set_sensitive(self._plugin_cls._active)
        self._hint.set_visible(not self._plugin_cls._active)

        if self._table is not None:
            self._table.destroy()
            self._table = None

        window = app.window
        self._restore.set_sensitive(window is not None and has_moved())
        entries = find_entries(window) if window is not None else []
        if not entries:
            table = Gtk.Label(label=_("No panels found."), xalign=0)
        else:
            table = self._build_table(entries)
        self._table = table
        self._body.pack_start(table, False, True, 0)
        table.show_all()

    def _build_table(self, entries: list[Entry]) -> Gtk.Grid:
        grid = Gtk.Grid(column_spacing=12, row_spacing=6)

        headers = [_("#"), _("Panel"), _("Visible"), _("Border"), _("Move")]
        for column, text in enumerate(headers):
            header = Gtk.Label(xalign=0)
            header.set_markup(f"<b>{util.escape(text)}</b>")
            grid.attach(header, column, 0, 1, 1)

        for row, entry in enumerate(entries, start=1):
            number = Gtk.Label(label=str(row), xalign=1)
            title = Gtk.Label(xalign=0, hexpand=True)
            title.set_tooltip_text(entry.tooltip)
            grid.attach(number, 0, row, 1, 1)
            grid.attach(title, 1, row, 1, 1)

            if not entry.is_panel:
                # A placeholder: no settings, until it becomes a panel
                title.set_markup(f"<i>{util.escape(entry.title)}</i>")
                note = Gtk.Label(xalign=0)
                note.set_markup(f"<i>{util.escape(_('Not a panel yet'))}</i>")
                note.get_style_context().add_class("dim-label")
                grid.attach(note, 2, row, 3, 1)
                continue

            title.set_text(entry.title)

            visible = Gtk.CheckButton(active=entry.container.get_visible())
            visible.connect("toggled", self._on_visible_toggled, entry)
            grid.attach(visible, 2, row, 1, 1)

            border = Gtk.CheckButton(active=has_border(entry))
            border.connect("toggled", self._on_border_toggled, entry)
            grid.attach(border, 3, row, 1, 1)

            grid.attach(self._build_move_buttons(entry), 4, row, 1, 1)

        return grid

    def _build_move_buttons(self, entry: Entry) -> Gtk.Box:
        box = Gtk.Box()
        box.get_style_context().add_class("linked")
        for icon, tooltip, offset in [
            ("go-up-symbolic", _("Move up"), -1),
            ("go-down-symbolic", _("Move down"), 1),
        ]:
            button = Gtk.Button.new_from_icon_name(icon, Gtk.IconSize.BUTTON)
            button.set_tooltip_text(tooltip)
            button.set_sensitive(can_move(app.window, entry, offset))
            button.connect("clicked", self._on_move_clicked, entry, offset)
            box.pack_start(button, False, True, 0)
        return box

    def _on_move_clicked(self, button, entry, offset):
        move(app.window, entry, offset)
        # The order changed, so the rows and which buttons work do as well
        self.refresh()

    def _on_restore_clicked(self, button):
        restore_order(app.window)
        self.refresh()

    def _on_visible_toggled(self, button, entry):
        set_shown(entry, button.get_active())

    def _on_border_toggled(self, button, entry):
        set_border(entry, button.get_active())


class PanelDebugger(EventPlugin):
    PLUGIN_ID = "PanelDebugger"
    PLUGIN_NAME = _("Panel Debugger")
    PLUGIN_DESC = _(
        "Lists the panels of the main window, top to bottom. Each panel can be "
        "hidden, have a border drawn around it, or be moved up and down. For "
        "debugging and testing. Nothing is saved, and everything is undone when "
        "the plugin is disabled."
    )
    PLUGIN_ICON = Icons.APPLICATION_UTILITIES

    _active = False
    _provider = None
    _views = weakref.WeakSet()
    """The open preference lists, so that they can follow enabling/disabling"""

    def enabled(self):
        cls = type(self)
        if cls._provider is None:
            provider = Gtk.CssProvider()
            provider.load_from_data(BORDER_CSS)
            Gtk.StyleContext.add_provider_for_screen(
                Gdk.Screen.get_default(),
                provider,
                Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
            )
            cls._provider = provider
        cls._active = True
        self._refresh_views()

    def disabled(self):
        cls = type(self)
        if app.window is not None:
            reset(app.window)
        _original_order.clear()
        if cls._provider is not None:
            Gtk.StyleContext.remove_provider_for_screen(
                Gdk.Screen.get_default(), cls._provider
            )
            cls._provider = None
        cls._active = False
        self._refresh_views()

    @classmethod
    def _refresh_views(cls):
        for view in list(cls._views):
            view.refresh()

    @classmethod
    def PluginPreferences(cls, parent):  # noqa
        return PanelList(cls)
