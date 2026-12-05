# Copyright 2026 Quod Libet fork contributors
#
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from unittest import mock

from gi.repository import Gtk
from senf import fsnative

from quodlibet import app, config, qltk
from quodlibet.commands import registry
from quodlibet.formats import AudioFile
from quodlibet.library import SongLibrary
from quodlibet.player.nullbe import NullPlayer
from quodlibet.qltk import panels
from quodlibet.qltk.panels.queuepanel import QueuePanel
from quodlibet.qltk.panels.songpane import SongListPaned
from quodlibet.qltk.panels.status import QueueButton
from quodlibet.qltk.queue import QueueExpander
from tests import TestCase, destroy_fake_app, init_fake_app


def find_widget(widget, cls):
    """The first widget of type `cls` in `widget` or below it"""
    if isinstance(widget, cls):
        return widget
    if isinstance(widget, Gtk.Container):
        for child in widget.get_children():
            found = find_widget(child, cls)
            if found is not None:
                return found
    return None


class TQueuePanel(TestCase):
    def setUp(self):
        config.init()
        self.panels = []

    def tearDown(self):
        for panel in self.panels:
            panel.destroy()
        config.quit()

    def _make(self, visible):
        config.set("memory", "queue", visible)
        panel = QueuePanel(SongLibrary(), NullPlayer())
        self.panels.append(panel)
        return panel

    def test_is_a_queue_expander(self):
        assert isinstance(self._make(True), QueueExpander)

    def test_exported_by_the_package(self):
        assert panels.QueuePanel is QueuePanel

    def test_visible_as_configured(self):
        assert self._make(True).get_visible()
        assert not self._make(False).get_visible()

    def test_show_all_does_not_reveal_it(self):
        panel = self._make(False)
        box = Gtk.VBox()
        box.add(panel)
        box.show_all()
        assert not panel.get_visible()
        box.destroy()

    def test_show_all_keeps_it_visible(self):
        panel = self._make(True)
        box = Gtk.VBox()
        box.add(panel)
        box.show_all()
        assert panel.get_visible()
        box.destroy()

    def test_visibility_is_saved(self):
        panel = self._make(True)
        panel.set_visible(False)
        assert not config.getboolean("memory", "queue")
        panel.set_visible(True)
        assert config.getboolean("memory", "queue")

    def test_initial_state_is_not_saved(self):
        config.set("memory", "queue", True)
        with mock.patch.object(config, "set") as set_:
            panel = QueuePanel(SongLibrary(), NullPlayer())
            self.panels.append(panel)
        assert not [c for c in set_.call_args_list if c.args[:2] == ("memory", "queue")]


class TQueuePanelInWindow(TestCase):
    """The panel as used by the real main window, and what depends on it"""

    def setUp(self):
        config.init()
        init_fake_app()

    def tearDown(self):
        destroy_fake_app()
        config.quit()

    def test_window_uses_the_panel(self):
        assert isinstance(app.window.qexpander, QueuePanel)

    def test_is_in_the_song_pane(self):
        songpane = app.window.songpane
        assert isinstance(songpane, SongListPaned)
        assert songpane.get_child1() is app.window.song_scroller
        assert songpane.get_child2() is app.window.qexpander

    def test_playlist_uses_its_model(self):
        assert app.window.playlist.q is app.window.qexpander.model

    def test_enqueue_ends_up_in_the_queue(self):
        """What the browsers rely on: `qltk.enqueue()`, `window.enqueue()`"""
        a = AudioFile({"~filename": "/dev/null/a", "title": "a"})
        b = AudioFile({"~filename": "/dev/null/b", "title": "b"})
        assert not app.window.qexpander.model.get()

        qltk.enqueue([a])
        app.window.enqueue([b], limit=10)
        assert app.window.qexpander.model.get() == [a, b]

    def test_queue_command(self):
        """Unlike `handle_line()`, `run()` doesn't hide an error"""
        panel = app.window.qexpander
        registry.run(app, "queue", fsnative("1"))
        assert panel.get_visible()
        registry.run(app, "queue", fsnative("0"))
        assert not panel.get_visible()
        registry.run(app, "queue", fsnative("t"))
        assert panel.get_visible()
        registry.run(app, "queue", fsnative("t"))
        assert not panel.get_visible()
        assert not config.getboolean("memory", "queue")

    def test_status_bar_button_follows_the_queue(self):
        button = find_widget(app.window, QueueButton)
        panel = app.window.qexpander
        button.set_active(True)
        assert panel.get_visible()
        assert config.getboolean("memory", "queue")
        button.set_active(False)
        assert not panel.get_visible()
        assert not config.getboolean("memory", "queue")

    def test_button_follows_the_queue_the_other_way(self):
        button = find_widget(app.window, QueueButton)
        app.window.qexpander.set_visible(True)
        assert button.get_active()
        app.window.qexpander.set_visible(False)
        assert not button.get_active()

    def test_refresh(self):
        """Used by the preferences after the time format has changed"""
        app.window.qexpander.refresh()
