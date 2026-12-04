# Copyright 2026 Quod Libet fork contributors
#
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import json
import os
import tempfile
from unittest import mock

from quodlibet import app, config
from quodlibet.formats import AudioFile
from quodlibet.util.json_data import JSONObjectDict
from tests import init_fake_app, destroy_fake_app
from tests.plugin import PluginTestCase


class TCustomCommandsBar(PluginTestCase):
    def setUp(self):
        self.mod = self.modules["CustomCommandsBar"]
        self.Command = self.mod._custom_commands().Command
        self.plugin_cls = self.plugins["CustomCommandsBar"].cls
        config.init()
        init_fake_app()
        self.tmp = tempfile.TemporaryDirectory()
        self.settings_file = os.path.join(self.tmp.name, "settings.json")

    def tearDown(self):
        destroy_fake_app()
        config.quit()
        self.tmp.cleanup()

    def _commands(self, *names):
        return JSONObjectDict.from_list([self.Command(n, "echo") for n in names])

    def test_layout_defaults_to_one_button_per_command(self):
        layout = self.mod.plan_layout(self._commands("A", "B"), {})
        assert layout == [self.mod.BarButton("A", "A"), self.mod.BarButton("B", "B")]

    def test_layout_label_is_separate_from_name(self):
        settings = {"A long descriptive name": {"label": " Go "}}
        layout = self.mod.plan_layout(
            self._commands("A long descriptive name"), settings
        )
        assert layout == [self.mod.BarButton("A long descriptive name", "Go")]

    def test_layout_blank_label_falls_back_to_name(self):
        layout = self.mod.plan_layout(self._commands("A"), {"A": {"label": "  "}})
        assert layout[0].label == "A"

    def test_layout_hidden_commands_are_skipped(self):
        layout = self.mod.plan_layout(self._commands("A", "B"), {"A": {"show": False}})
        assert [b.command for b in layout] == ["B"]

    def test_layout_playlist_only_commands_are_skipped(self):
        commands = JSONObjectDict.from_list(
            [self.Command("P", "echo", pattern="<~playlistname>")]
        )
        assert self.mod.plan_layout(commands, {}) == []

    def test_layout_folders_group_in_order_of_first_appearance(self):
        settings = {
            "A": {"folder": "Burn"},
            "C": {"folder": "Burn"},
            "D": {"folder": " Other "},
        }
        layout = self.mod.plan_layout(self._commands("A", "B", "C", "D"), settings)
        assert len(layout) == 3
        assert layout[0].name == "Burn"
        assert [b.command for b in layout[0].buttons] == ["A", "C"]
        assert layout[1] == self.mod.BarButton("B", "B")
        assert layout[2].name == "Other"

    def test_folder_with_only_hidden_commands_is_not_shown(self):
        settings = {"A": {"folder": "F", "show": False}}
        assert self.mod.plan_layout(self._commands("A"), settings) == []

    def test_settings_roundtrip(self):
        settings = {"A": {"label": "x", "folder": "y", "show": False}}
        self.mod.save_settings(settings, self.settings_file)
        assert self.mod.load_settings(self.settings_file) == settings

    def test_settings_save_creates_missing_directory(self):
        path = os.path.join(self.tmp.name, "nested", "dir", "s.json")
        self.mod.save_settings({"A": {}}, path)
        assert os.path.exists(path)

    def test_settings_missing_or_broken_file_gives_empty(self):
        assert self.mod.load_settings(self.settings_file) == {}
        with open(self.settings_file, "w", encoding="utf-8") as f:
            f.write("{not json")
        assert self.mod.load_settings(self.settings_file) == {}
        with open(self.settings_file, "w", encoding="utf-8") as f:
            json.dump({"A": "not a dict", "B": {"label": "ok"}}, f)
        assert self.mod.load_settings(self.settings_file) == {"B": {"label": "ok"}}

    def test_load_commands_falls_back_to_defaults(self):
        commands = self.mod.load_commands()
        assert commands
        assert "Compress files" in commands

    def test_bar_buttons_and_callback(self):
        called = []
        bar = self.mod.CommandsBar(called.append)
        layout = [
            self.mod.BarButton("A", "Short"),
            self.mod.BarFolder("F", [self.mod.BarButton("B", "B")]),
        ]
        bar.rebuild(layout)
        assert len(bar.buttons) == 2
        assert bar.buttons[0].get_label() == "Short"
        assert bar.buttons[0].get_tooltip_text() == "A"
        assert bar.buttons[1].get_tooltip_text() is None
        # Disabled until there is a selection
        assert not any(b.get_sensitive() for b in bar.buttons)
        bar.set_buttons_sensitive(True)
        assert all(b.get_sensitive() for b in bar.buttons)
        bar.buttons[0].clicked()
        bar.buttons[1].clicked()
        assert called == ["A", "B"]
        bar.destroy()

    def test_bar_rebuild_keeps_buttons_sensitivity_and_folder_state(self):
        bar = self.mod.CommandsBar(lambda name: None)
        layout = [self.mod.BarFolder("F", [self.mod.BarButton("B", "B")])]
        bar.rebuild(layout)
        bar.set_buttons_sensitive(True)
        bar.get_children()[0].set_expanded(True)
        bar.rebuild(layout)
        assert bar.get_children()[0].get_expanded()
        assert bar.buttons[0].get_sensitive()
        bar.destroy()

    def test_bar_empty_layout_shows_hint(self):
        bar = self.mod.CommandsBar(lambda name: None)
        bar.rebuild([])
        assert bar.buttons == []
        assert len(bar.get_children()) == 1
        bar.destroy()

    def test_prefs_widget_saves_and_notifies(self):
        changes = []
        widget = self.mod.PrefsWidget(
            lambda: changes.append(1), filename=self.settings_file
        )
        widget._set("Compress files", "label", "Zip")
        widget._set("Compress files", "folder", "Files")
        assert len(changes) == 2
        saved = self.mod.load_settings(self.settings_file)
        assert saved["Compress files"] == {"label": "Zip", "folder": "Files"}
        # A fresh widget picks the saved values up
        again = self.mod.PrefsWidget(lambda: None, filename=self.settings_file)
        assert again._settings == saved
        widget.destroy()
        again.destroy()

    def test_prefs_widget_save_failure_does_not_notify(self):
        changes = []
        widget = self.mod.PrefsWidget(
            lambda: changes.append(1), filename=self.settings_file
        )
        with mock.patch.object(self.mod, "save_settings", side_effect=OSError("no")):
            widget._set("Compress files", "label", "Zip")
        assert changes == []
        widget.destroy()

    def test_sidebar_in_real_window_follows_selection(self):
        plugin = self.plugin_cls()
        with mock.patch.object(self.mod, "load_settings", return_value={}):
            bar = plugin.create_sidebar()
        try:
            assert bar.buttons
            assert not any(b.get_sensitive() for b in bar.buttons)

            song = AudioFile({"~filename": "/dev/null", "title": "t"})
            songlist = app.window.songlist
            songlist.set_songs([song])
            songlist.get_selection().select_all()
            assert all(b.get_sensitive() for b in bar.buttons)
            songlist.get_selection().unselect_all()
            assert not any(b.get_sensitive() for b in bar.buttons)
        finally:
            plugin.disabled()
            bar.destroy()
        # Nothing left connected to the selection, and no stale instance
        assert self.plugin_cls._current is None
        app.window.songlist.get_selection().select_all()

    def test_refresh_current_rebuilds_enabled_bar(self):
        plugin = self.plugin_cls()
        with mock.patch.object(self.mod, "load_settings", return_value={}):
            bar = plugin.create_sidebar()
        try:
            count = len(bar.buttons)
            hidden = {"Compress files": {"show": False}}
            with mock.patch.object(self.mod, "load_settings", return_value=hidden):
                self.plugin_cls.refresh_current()
            assert len(bar.buttons) == count - 1
        finally:
            plugin.disabled()
            bar.destroy()

    def _plugin_with_command(self, command, songs):
        plugin = self.plugin_cls()
        plugin._commands = {command.name: command}
        window = mock.Mock()
        window.songlist.get_selected_songs.return_value = songs
        return plugin, window

    def test_run_command_runs_on_selection(self):
        command = mock.Mock(warn_threshold=50)
        command.name = "X"
        songs = [AudioFile({"~filename": "/dev/null"})]
        plugin, window = self._plugin_with_command(command, songs)
        with mock.patch.object(app, "window", window):
            plugin._run_command("X")
        command.run.assert_called_once_with(songs)

    def test_run_command_without_selection_does_nothing(self):
        command = mock.Mock(warn_threshold=50)
        command.name = "X"
        plugin, window = self._plugin_with_command(command, [])
        with mock.patch.object(app, "window", window):
            plugin._run_command("X")
        command.run.assert_not_called()

    def test_run_command_unknown_name_does_nothing(self):
        plugin = self.plugin_cls()
        plugin._commands = {}
        plugin._run_command("nope")

    def test_run_command_asks_before_running_on_many_songs(self):
        command = mock.Mock(warn_threshold=1)
        command.name = "X"
        songs = [AudioFile({"~filename": f"/dev/null/{i}"}) for i in range(3)]
        plugin, window = self._plugin_with_command(command, songs)
        with mock.patch.object(app, "window", window):
            with mock.patch.object(self.mod, "confirm_multi_song_invoke") as confirm:
                confirm.return_value = False
                plugin._run_command("X")
                command.run.assert_not_called()
                confirm.return_value = True
                plugin._run_command("X")
                command.run.assert_called_once_with(songs)
                assert confirm.call_args[0][1:] == ("X", 3)

    def test_run_command_failure_shows_error(self):
        command = mock.Mock(warn_threshold=50)
        command.name = "X"
        command.run.side_effect = RuntimeError("boom")
        songs = [AudioFile({"~filename": "/dev/null"})]
        plugin, window = self._plugin_with_command(command, songs)
        with mock.patch.object(app, "window", window):
            with mock.patch.object(self.mod, "ErrorMessage") as error:
                plugin._run_command("X")
        error.assert_called_once()
        assert "boom" in error.call_args[0][2]
        error.return_value.run.assert_called_once()
