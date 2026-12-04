# Copyright 2026 Quod Libet fork contributors
#
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

"""Shows the commands of the Custom Commands plugin as sidebar buttons.

The commands themselves are still defined and edited in the Custom Commands
plugin (and stored in its ``customcommands.json``). This plugin only adds
presentation settings per command, stored separately in
``customcommandsbar.json``:

* ``show``:   whether the command gets a button (default: yes)
* ``label``:  the button text (default: the command's name)
* ``folder``: a folder to group the button in (default: none)

Keeping these settings in their own file means the Custom Commands data
format is untouched, so both plugins keep working on their own.
"""

import importlib
import json
import os
from dataclasses import dataclass, field

from gi.repository import Gtk, Pango

import quodlibet
from quodlibet import _, app, util
from quodlibet.plugins.events import EventPlugin
from quodlibet.plugins.gui import UserInterfacePlugin
from quodlibet.qltk import ErrorMessage, Icons
from quodlibet.qltk.songsmenu import confirm_multi_song_invoke
from quodlibet.util.dprint import print_d, print_e, print_w
from quodlibet.util.json_data import JSONObjectDict


def settings_path():
    return os.path.join(quodlibet.get_user_dir(), "lists", "customcommandsbar.json")


def _custom_commands():
    """The Custom Commands plugin module.

    Imported lazily, so that this plugin still loads (and can explain what is
    wrong) if that module is unavailable."""
    return importlib.import_module("quodlibet.ext.songsmenu.custom_commands")


def load_commands():
    """Returns a dict of command name -> `Command`, in the order they are
    defined in the Custom Commands plugin (falling back to its defaults)."""
    module = _custom_commands()
    commands = None
    try:
        with open(module.CustomCommands.COMS_FILE, encoding="utf-8") as f:
            commands = JSONObjectDict.from_json(module.Command, f.read())
    except (OSError, ValueError) as e:
        print_d(f"Couldn't read custom commands ({e}), using defaults")
    if not commands:
        commands = {c.name: c for c in module.CustomCommands.DEFAULT_COMS}
    return commands


def load_settings(filename=None):
    """Returns a dict of command name -> dict of presentation settings"""
    filename = filename or settings_path()
    try:
        with open(filename, encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as e:
        print_w(f"Couldn't read custom commands bar settings ({e})")
        return {}
    if not isinstance(data, dict):
        return {}
    return {str(k): v for k, v in data.items() if isinstance(v, dict)}


def save_settings(settings, filename=None):
    filename = filename or settings_path()
    os.makedirs(os.path.dirname(filename), exist_ok=True)
    temp = filename + ".tmp"
    with open(temp, "w", encoding="utf-8") as f:
        json.dump(settings, f, indent=4, ensure_ascii=False)
    os.replace(temp, filename)


@dataclass
class BarButton:
    command: str
    """Name of the command this button runs"""
    label: str
    """Text shown on the button"""


@dataclass
class BarFolder:
    name: str
    buttons: list[BarButton] = field(default_factory=list)


def plan_layout(commands, settings):
    """Decides what the bar shows, without touching any widgets.

    Returns a list of `BarButton` and `BarFolder`, in the order the commands
    are defined (a folder sits where its first command is).
    Commands that only make sense for playlists, and hidden ones, are skipped.
    """
    layout = []
    folders = {}
    for name, command in commands.items():
        if command.playlists_only:
            continue
        conf = settings.get(name, {})
        if not conf.get("show", True):
            continue
        label = str(conf.get("label") or "").strip() or name
        button = BarButton(name, label)
        folder = str(conf.get("folder") or "").strip()
        if not folder:
            layout.append(button)
            continue
        if folder not in folders:
            folders[folder] = BarFolder(folder)
            layout.append(folders[folder])
        folders[folder].buttons.append(button)
    return layout


class CommandsBar(Gtk.Box):
    """The sidebar contents: buttons, and expanders for folders"""

    def __init__(self, run_callback):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=3, margin=6)
        self._run_callback = run_callback
        self._expanded = {}
        self.buttons = []
        self._sensitive = False

    def rebuild(self, layout):
        for child in self.get_children():
            child.destroy()
        self.buttons = []

        if not layout:
            hint = Gtk.Label(
                label=_(
                    "No commands to show. Add some in the Custom Commands "
                    "plugin, or check this plugin's preferences."
                ),
                xalign=0,
            )
            hint.set_line_wrap(True)
            self.pack_start(hint, False, False, 0)

        for item in layout:
            if isinstance(item, BarFolder):
                self.pack_start(self._make_folder(item), False, False, 0)
            else:
                self.pack_start(self._make_button(item), False, False, 0)

        self.show_all()

    def set_buttons_sensitive(self, sensitive):
        self._sensitive = sensitive
        for button in self.buttons:
            button.set_sensitive(sensitive)

    def _make_button(self, item):
        button = Gtk.Button(label=item.label)
        if item.label != item.command:
            # The full name is the useful thing to know when the text is short
            button.set_tooltip_text(item.command)
        button.set_sensitive(self._sensitive)
        button.connect("clicked", lambda *args: self._run_callback(item.command))
        self.buttons.append(button)
        return button

    def _make_folder(self, folder):
        expander = Gtk.Expander(label=folder.name)
        expander.set_expanded(self._expanded.get(folder.name, False))
        expander.connect("notify::expanded", self._on_expanded, folder.name)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
        box.set_margin_start(12)
        box.set_margin_top(3)
        for item in folder.buttons:
            box.pack_start(self._make_button(item), False, False, 0)
        expander.add(box)
        return expander

    def _on_expanded(self, expander, _pspec, name):
        self._expanded[name] = expander.get_expanded()


class PrefsWidget(Gtk.Box):
    """Per-command settings: whether to show it, its button text and folder"""

    def __init__(self, on_change, filename=None):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self._on_change = on_change
        self._filename = filename
        self._settings = {}

        self._scroller = Gtk.ScrolledWindow()
        self._scroller.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        self._scroller.set_shadow_type(Gtk.ShadowType.IN)
        self._scroller.set_min_content_height(220)
        self.pack_start(self._scroller, True, True, 0)

        reload_button = Gtk.Button(label=_("Reload commands"))
        reload_button.set_halign(Gtk.Align.START)
        reload_button.set_tooltip_text(
            _("Use after changing commands in the Custom Commands plugin")
        )
        reload_button.connect("clicked", lambda *args: self.rebuild())
        self.pack_start(reload_button, False, False, 0)

        self.rebuild()
        self.show_all()

    def rebuild(self):
        self._settings = load_settings(self._filename)
        commands = load_commands()

        old = self._scroller.get_child()
        if old is not None:
            old.destroy()

        grid = Gtk.Grid(column_spacing=12, row_spacing=6, margin=6)
        headers = [_("Show"), _("Command"), _("Button text"), _("Folder")]
        for column, text in enumerate(headers):
            grid.attach(Gtk.Label(label=text, xalign=0), column, 0, 1, 1)

        row = 1
        for name, command in commands.items():
            if command.playlists_only:
                continue
            conf = self._settings.get(name, {})

            show = Gtk.CheckButton(active=bool(conf.get("show", True)))
            show.connect(
                "toggled", lambda w, n=name: self._set(n, "show", w.get_active())
            )

            title = Gtk.Label(label=name, xalign=0, hexpand=True)
            title.set_ellipsize(Pango.EllipsizeMode.END)
            title.set_max_width_chars(32)

            label = Gtk.Entry(text=str(conf.get("label") or ""), placeholder_text=name)
            label.connect(
                "changed", lambda w, n=name: self._set(n, "label", w.get_text())
            )

            folder = Gtk.Entry(
                text=str(conf.get("folder") or ""), placeholder_text=_("(none)")
            )
            folder.connect(
                "changed", lambda w, n=name: self._set(n, "folder", w.get_text())
            )

            for column, widget in enumerate([show, title, label, folder]):
                grid.attach(widget, column, row, 1, 1)
            row += 1

        self._scroller.add(grid)
        grid.show_all()

    def _set(self, name, key, value):
        self._settings.setdefault(name, {})[key] = value
        try:
            save_settings(self._settings, self._filename)
        except OSError as e:
            print_e(f"Couldn't save custom commands bar settings ({e})")
            return
        self._on_change()


class CustomCommandsBar(EventPlugin, UserInterfacePlugin):
    PLUGIN_ID = "CustomCommandsBar"
    PLUGIN_NAME = _("Custom Commands Bar")
    PLUGIN_DESC = _(
        "Shows your Custom Commands as buttons in a sidebar, with optional "
        "button text and folders. The commands are edited in the Custom "
        "Commands plugin."
    )
    PLUGIN_ICON = Icons.APPLICATION_UTILITIES

    _current = None
    """The enabled instance, so that preferences can refresh it"""

    _bar = None
    _commands = None
    _selection = None
    _selection_sig = None

    def create_sidebar(self):
        self._commands = {}
        self._bar = CommandsBar(self._run_command)
        self._selection = app.window.songlist.get_selection()
        self._selection_sig = self._selection.connect(
            "changed", self._on_selection_changed
        )
        type(self)._current = self
        self.refresh()
        return self._bar

    def disabled(self):
        if self._selection is not None and self._selection_sig is not None:
            self._selection.disconnect(self._selection_sig)
        self._selection = self._selection_sig = self._bar = None
        if type(self)._current is self:
            type(self)._current = None

    @classmethod
    def refresh_current(cls):
        if cls._current is not None:
            cls._current.refresh()

    @classmethod
    def PluginPreferences(cls, parent):  # noqa
        return PrefsWidget(cls.refresh_current)

    def refresh(self):
        if self._bar is None:
            return
        self._commands = load_commands()
        self._bar.rebuild(plan_layout(self._commands, load_settings()))
        self._on_selection_changed()

    def _on_selection_changed(self, *args):
        if self._bar is not None and self._selection is not None:
            self._bar.set_buttons_sensitive(self._selection.count_selected_rows() > 0)

    def _run_command(self, name):
        command = (self._commands or {}).get(name)
        if command is None:
            print_w(f"Unknown custom command {name!r}")
            return
        window = app.window
        songs = window.songlist.get_selected_songs()
        if not songs:
            return
        if len(songs) > command.warn_threshold and not confirm_multi_song_invoke(
            window, command.name, len(songs)
        ):
            print_d(f"User decided not to run {name!r} on {len(songs)} songs")
            return
        print_d(f"Running {name!r} on {len(songs)} song(s)")
        try:
            command.run(songs)
        except Exception as err:
            print_e(f"Couldn't run command {name}: {type(err)} {err} at:")
            util.print_exc()
            ErrorMessage(
                window,
                _("Unable to run custom command %s") % util.escape(name),
                util.escape(str(err)),
            ).run()
