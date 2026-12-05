# Copyright 2026 Quod Libet fork contributors
#
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from gi.repository import Gtk

from quodlibet import app, config, player
from quodlibet.library import SongFileLibrary, SongLibrarian
from quodlibet.qltk.notif import TaskController
from quodlibet.qltk.quodlibetwindow import QuodLibetWindow
from tests import destroy_fake_app, init_fake_app, run_gtk_loop
from tests.plugin import PluginTestCase


class TPanelDebugger(PluginTestCase):
    def setUp(self):
        self.mod = self.modules["PanelDebugger"]
        config.init()
        init_fake_app()
        TaskController.default_instance = TaskController()

        self.library = SongFileLibrary()
        self.library.librarian = SongLibrarian()
        self.player = player.init_player("nullbe", self.library.librarian)
        self.window = QuodLibetWindow(self.library, self.player, headless=True)
        app.window = self.window

        self.plugin = self.plugins["PanelDebugger"].cls()
        self.plugin.enabled()

    def tearDown(self):
        self.plugin.disabled()
        self.window.destroy()
        if SongFileLibrary.librarian:
            SongFileLibrary.librarian.destroy()
            SongFileLibrary.librarian = None
        QuodLibetWindow.windows.clear()
        destroy_fake_app()
        config.quit()

    def _entries(self):
        return self.mod.find_entries(self.window)

    def test_order_follows_the_ui(self):
        titles = [e.title for e in self._entries()]
        assert titles[0] == "TopBar"
        assert titles[-1] == "StatusBarBox"
        assert len(titles) == 3

    def test_entries_are_in_screen_order(self):
        self.window.show_all()
        run_gtk_loop()
        ys = [e.container.get_allocation().y for e in self._entries()]
        assert ys == sorted(ys)
        assert len(set(ys)) == len(ys)

    def test_content_block_is_a_placeholder(self):
        entries = self._entries()
        placeholder = entries[1]
        assert not placeholder.is_panel
        assert isinstance(placeholder.widget, Gtk.Paned)
        assert [e.is_panel for e in entries] == [True, False, True]

    def test_hide_and_show(self):
        top = self._entries()[0]
        assert top.container.get_visible()
        self.mod.set_shown(top, False)
        assert not top.container.get_visible()
        # A `show_all()` further up must not bring it back
        self.window.get_child().show_all()
        assert not top.container.get_visible()
        self.mod.set_shown(top, True)
        assert top.container.get_visible()
        assert not top.container.get_no_show_all()

    def test_hide_status_bar_hides_its_wrapper(self):
        status = self._entries()[-1]
        assert status.container is not status.widget  # wrapped in an Align
        self.mod.set_shown(status, False)
        assert not status.container.get_visible()

    def test_border(self):
        top = self._entries()[0]
        assert not self.mod.has_border(top)
        self.mod.set_border(top, True)
        assert self.mod.has_border(top)
        self.mod.set_border(top, False)
        assert not self.mod.has_border(top)

    def test_disable_undoes_everything(self):
        top, _content, status = self._entries()
        self.mod.set_border(top, True)
        self.mod.set_border(status, True)
        self.mod.set_shown(status, False)

        self.plugin.disabled()

        assert not self.mod.has_border(top)
        assert not self.mod.has_border(status)
        assert status.container.get_visible()
        assert not status.container.get_no_show_all()
        # and is harmless to repeat
        self.plugin.disabled()
        self.plugin.enabled()

    def test_preferences(self):
        prefs = self.plugin.PluginPreferences(None)
        grid = prefs._table
        assert isinstance(grid, Gtk.Grid)
        # header + three rows
        rows = {grid.child_get_property(c, "top-attach") for c in grid.get_children()}
        assert rows == {0, 1, 2, 3}
        # the placeholder (row 2) has no check buttons
        row2 = [
            c
            for c in grid.get_children()
            if grid.child_get_property(c, "top-attach") == 2
        ]
        assert not any(isinstance(c, Gtk.CheckButton) for c in row2)
        # but the panels (rows 1, 3) have two each
        for row in (1, 3):
            checks = [
                c
                for c in grid.get_children()
                if grid.child_get_property(c, "top-attach") == row
                and isinstance(c, Gtk.CheckButton)
            ]
            assert len(checks) == 2
        prefs.destroy()

    def test_preferences_toggles_work(self):
        prefs = self.plugin.PluginPreferences(None)
        grid = prefs._table
        top, _content, _status = self._entries()

        def checks(row):
            cells = [
                c
                for c in grid.get_children()
                if grid.child_get_property(c, "top-attach") == row
                and isinstance(c, Gtk.CheckButton)
            ]
            return sorted(
                cells, key=lambda c: grid.child_get_property(c, "left-attach")
            )

        visible, border = checks(1)
        assert visible.get_active()
        assert not border.get_active()
        border.set_active(True)
        assert self.mod.has_border(top)
        visible.set_active(False)
        assert not top.container.get_visible()
        prefs.destroy()

    def test_preferences_follow_enabled_state(self):
        prefs = self.plugin.PluginPreferences(None)
        assert prefs._body.get_sensitive()
        self.plugin.disabled()
        assert not prefs._body.get_sensitive()
        assert prefs._hint.get_visible()
        self.plugin.enabled()
        assert prefs._body.get_sensitive()
        assert not prefs._hint.get_visible()
        prefs.destroy()

    def test_preferences_without_window(self):
        app.window = None
        prefs = self.plugin.PluginPreferences(None)
        assert isinstance(prefs._table, Gtk.Label)
        prefs.destroy()
        app.window = self.window


class TPanelDebuggerHelpers(PluginTestCase):
    def setUp(self):
        self.mod = self.modules["PanelDebugger"]

    def test_box_children_are_in_screen_order(self):
        """`find_entries()` relies on this, also with a mix of pack_*()"""
        win = Gtk.Window()
        box = Gtk.VBox()
        win.add(box)
        labels = [Gtk.Label(label=x) for x in "abcd"]
        box.pack_start(labels[0], False, True, 0)
        box.pack_end(labels[1], False, True, 0)
        box.pack_start(labels[2], False, True, 0)
        box.pack_end(labels[3], False, True, 0)
        win.show_all()
        run_gtk_loop()
        ys = [w.get_allocation().y for w in box.get_children()]
        assert ys == sorted(ys)
        win.destroy()

    def test_is_panel(self):
        assert not self.mod.is_panel(Gtk.Label())
