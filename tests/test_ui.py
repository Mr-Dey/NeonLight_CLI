"""Headless tests of the terminal UI with fake strips (no Bluetooth needed).

Run:  .venv/bin/python -m unittest discover -s tests -v
Set LIGHTUI_SCREENSHOT=/some/dir to also save SVG screenshots of the tabs.
"""
import asyncio
import os
import signal
import tempfile
import unittest

import lightctl as L
import lightui as U


class FakeClient:
    is_connected = True

    def __init__(self):
        self.writes = []

    async def write_gatt_char(self, char, data, response):
        self.writes.append(bytes(data))

    async def disconnect(self):
        self.is_connected = False


class FakeGroup(L.Group):
    away: set = set()  # names of strips that are switched off

    async def connect_missing(self, scan_timeout=None, quiet=False, interrupt=None):
        new = [d for d in self.devices if d not in self.clients and d.name not in self.away]
        for d in new:
            self.clients[d] = FakeClient()
        return new

    async def __aexit__(self, *exc):
        await self.stop_keeping()
        for c in self.clients.values():
            await c.disconnect()


DEVICES = [L.Device("monitor", "AA:BB:CC:DD:EE:01", "gbr"), L.Device("room", "AA:BB:CC:DD:EE:02", "rgb")]


class UITest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        asyncio.get_running_loop().slow_callback_duration = 2  # Textual start-up
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = (U.SETTINGS_FILE, L.Group, L.music_effects, L.music, L.screen_sync, L.animate, L.tour)
        U.SETTINGS_FILE = os.path.join(self.tmp.name, "ui.json")
        L.Group = FakeGroup
        FakeGroup.away = set()
        self.started: list[str] = []

        def fake(name):
            async def run(*args, **kw):
                self.started.append(name)
                await asyncio.Event().wait()  # runs until the UI stops it
            return run

        L.music_effects, L.music = fake("music_effects"), fake("music")
        L.screen_sync, L.animate, L.tour = fake("screen"), fake("animate"), fake("tour")

    async def asyncTearDown(self):
        (U.SETTINGS_FILE, L.Group, L.music_effects, L.music, L.screen_sync, L.animate, L.tour) = self.saved
        L.log = lambda msg, err=True: None
        self.tmp.cleanup()

    def writes(self, app):
        return {d.name: c.writes for d, c in app.group.clients.items()}

    async def test_everything(self):
        app = U.LightUI(list(DEVICES))
        shots = os.environ.get("LIGHTUI_SCREENSHOT")
        async with app.run_test(size=(110, 42)) as pilot:
            await pilot.pause(0.3)
            self.assertEqual(len(app.group.clients), 2)  # both strips connected
            if shots:
                app.save_screenshot("tab1-light.svg", shots)

            # colour button -> both strips, each in its own wiring
            await pilot.click("#col-red")
            await pilot.pause(0.2)
            w = self.writes(app)
            self.assertIn(L.cmd_color(255, 0, 0, order="gbr"), w["monitor"])
            self.assertIn(L.cmd_color(255, 0, 0, order="rgb"), w["room"])

            # brightness slider: right arrow -> one coalesced brightness frame
            app.query_one("#brightness").focus()
            await pilot.press("left", "left")
            await pilot.pause(0.3)
            self.assertIn(L.cmd_brightness(90, 0x01), self.writes(app)["room"])
            self.assertEqual(app.s["brightness"], 90)

            # effects tab: search + pick
            await pilot.press("2")
            await pilot.pause(0.1)
            app.query_one("#effect-search").value = "7-color-jump"
            await pilot.pause(0.2)
            ol = app.query_one("#effect-list")
            self.assertEqual(ol.option_count, 1)
            ol.focus()
            ol.highlighted = 0
            await pilot.press("enter")
            await pilot.pause(0.2)
            self.assertIn(L.cmd_mode(0xC1), self.writes(app)["monitor"])
            if shots:
                app.save_screenshot("tab2-effects.svg", shots)

            # music on, then screen on -> music switches off; x stops everything
            await pilot.press("3")
            await pilot.pause(0.1)
            if shots:
                app.save_screenshot("tab3-music.svg", shots)
            await pilot.click("#music-on")
            await pilot.pause(0.2)
            self.assertEqual(app.mode_name, "music")
            self.assertEqual(self.started[-1], "music_effects")  # default style: animated
            await pilot.press("4")
            await pilot.pause(0.1)
            await pilot.click("#screen-on")
            await pilot.pause(0.2)
            self.assertEqual(app.mode_name, "screen")
            self.assertFalse(app.query_one("#music-on").value)
            if shots:
                app.save_screenshot("tab4-screen.svg", shots)
            await pilot.press("x")
            await pilot.pause(0.2)
            self.assertIsNone(app.mode_name)
            self.assertFalse(app.query_one("#screen-on").value)

            # strips tab: leave 'room' out -> it gets nothing
            await pilot.press("7")
            await pilot.pause(0.1)
            await pilot.click("#strip-1")
            await pilot.pause(0.1)
            before = len(self.writes(app)["room"])
            await pilot.press("1")
            await pilot.pause(0.1)
            await pilot.click("#col-blue")
            await pilot.pause(0.2)
            self.assertEqual(len(self.writes(app)["room"]), before)
            self.assertIn(L.cmd_color(0, 0, 255, order="gbr"), self.writes(app)["monitor"])
            if shots:
                await pilot.press("7")
                await pilot.pause(0.1)
                app.save_screenshot("tab7-strips.svg", shots)
            await pilot.press("q")
            await pilot.pause(0.2)

        # settings survive a restart
        s = U.load_settings()
        self.assertEqual(s["brightness"], 90)
        self.assertEqual(s["muted"], ["room"])
        self.assertEqual(s["color"], "blue")

    async def test_a_press_with_nothing_to_send_to_says_why(self):
        # the monitor strip is left out (tab 7) and the room strip is switched off: a colour press
        # used to change nothing, silently
        U.save_settings({**U.load_settings(), "muted": ["monitor"]})
        FakeGroup.away = {"room"}
        app = U.LightUI(list(DEVICES))
        said: list[str] = []
        async with app.run_test(size=(110, 42)) as pilot:
            await pilot.pause(0.3)
            show = app.log_line
            app.log_line = lambda msg, err=True: (said.append(msg), show(msg, err))
            self.assertEqual([d.name for d in app.group.live], ["monitor"])
            await pilot.click("#col-red")
            await pilot.pause(0.2)
            self.assertEqual(self.writes(app)["monitor"], [])
            self.assertTrue(any("nothing to send to - monitor is left out (tab 7, Strips)" in m for m in said), said)
            self.assertIn("monitor (left out)", str(app.query_one("#status").content))
            await pilot.press("q")
            await pilot.pause(0.2)

    @unittest.skipUnless(L.STOP_SIGNALS, "no SIGHUP / SIGTERM on Windows")
    async def test_kill_quits_the_ui_and_disconnects_the_strips(self):
        app = U.LightUI(list(DEVICES))
        async with app.run_test(size=(110, 42)) as pilot:
            await pilot.pause(0.3)
            clients = list(app.group.clients.values())
            self.assertEqual(len(clients), 2)
            os.kill(os.getpid(), signal.SIGTERM)  # as closing the terminal does (SIGHUP), the same way
            for _ in range(50):
                await asyncio.sleep(0.05)
                if not app.is_running:
                    break
            self.assertFalse(app.is_running)
        self.assertFalse(any(c.is_connected for c in clients))


if __name__ == "__main__":
    unittest.main()
