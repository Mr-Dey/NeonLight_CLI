"""Byte-for-byte checks of every frame against the Magic Lantern app (wl.smartled.rgb 6.11.13).

Each expected value is transcribed from com.easylink.colorful.service.BluetoothLEService
(Java bytes are signed: -1 = ff, -17 = ef, -125 = 83, -126 = 82, -127 = 81).
Run:  .venv/bin/python -m unittest discover -s tests -v
"""
import asyncio
import datetime as dt
import os
import signal
import sys
import time
import types
import unittest

import lightctl as L


def java(*vals: int) -> bytes:
    return bytes(v & 0xFF for v in vals)


class Frames(unittest.TestCase):
    def test_power(self):  # lightOn()
        self.assertEqual(L.cmd_power(True), java(126, 4, 4, 1, 0, 1, -1, 0, -17))
        self.assertEqual(L.cmd_power(False), java(126, 4, 4, 0, 0, 0, -1, 0, -17))

    def test_brightness(self):  # changeBrightness(); light mode 255 is the app's default extra
        self.assertEqual(L.cmd_brightness(37), java(126, 4, 1, 37, 255, -1, -1, 0, -17))
        self.assertEqual(L.cmd_brightness(80, 1), java(126, 4, 1, 80, 1, -1, -1, 0, -17))

    def test_color(self):  # changeColor()
        self.assertEqual(L.cmd_color(0x12, 0x34, 0x56), java(126, 7, 5, 3, 0x12, 0x34, 0x56, 16, -17))

    def test_color_wiring_remap(self):  # this strip: byte1 drives green, byte2 blue, byte3 red
        self.assertEqual(L.cmd_color(255, 0, 0, order="gbr")[4:7], bytes([0, 0, 255]))
        self.assertEqual(L.cmd_color(255, 255, 0, order="gbr")[4:7], bytes([255, 0, 255]))

    def test_music(self):  # music_amplitude()
        self.assertEqual(L.cmd_music(0xAA, 0xBB, 0xCC), java(126, 7, 5, 3, 0xAA, 0xBB, 0xCC, 32, -17))

    def test_temp(self):  # changeColorTemperature(); ColorChangeFragment sends (100 - p, p)
        self.assertEqual(L.cmd_temp(30), java(126, 6, 5, 2, 70, 30, -1, 8, -17))

    def test_mode_and_speed(self):  # changeMode(), changeModeSpeed()
        self.assertEqual(L.cmd_mode(0xC1), java(126, 5, 3, 0xC1, 6, -1, -1, 0, -17))
        self.assertEqual(L.cmd_speed(100), java(126, 4, 2, 100, -1, -1, -1, 0, -17))

    def test_controller_mic(self):  # changeExternalMicOnOff/EqMode/Sensitive()
        self.assertEqual(L.cmd_mic(True), java(126, 4, 7, 1, -1, -1, -1, 0, -17))
        self.assertEqual(L.cmd_mic(False), java(126, 4, 7, 0, -1, -1, -1, 0, -17))
        self.assertEqual(L.cmd_mic_style(L.MIC_STYLES["rolling"]), java(126, 7, 3, 3 + 128, 4, -1, -1, 0, -17))
        self.assertEqual(L.cmd_mic_sens(50), java(126, 4, 6, 50, -1, -1, -1, 0, -17))

    def test_wiring(self):  # changePinSequence(); app option "G R B" = "102" -> digits + 1
        self.assertEqual(L.cmd_wiring("grb"), java(126, 6, -127, 2, 1, 3, -1, 0, -17))  # the monitor strip
        self.assertEqual(L.cmd_wiring("gbr"), java(126, 6, -127, 2, 3, 1, -1, 0, -17))
        self.assertEqual(L.cmd_wiring("rgb"), java(126, 6, -127, 1, 2, 3, -1, 0, -17))  # no re-mapping
        for physical in ("rgb", "rbg", "grb", "gbr", "brg", "bgr"):
            seq = L.cmd_wiring(physical)[3:6]
            for j in range(3):  # output j (LEDs of colour physical[j]) is fed colour seq[j]
                self.assertEqual("rgb"[seq[j] - 1], physical[j])

    def test_leds(self):  # changeSymphonyPoint()
        self.assertEqual(L.cmd_leds(300), java(126, 7, 33, 300 & 255, 300 >> 8, 0, -1, 0, -17))

    def test_clock(self):  # sendSystemTime(); Android Time.weekDay 0 = Sunday
        wed = dt.datetime(2026, 11, 25, 21, 5, 9)  # a Wednesday -> 3
        self.assertEqual(L.cmd_clock(wed), java(126, 7, -125, 21, 5, 9, 3, -1, -17))
        sun = dt.datetime(2026, 11, 29, 8, 0, 0)
        self.assertEqual(L.cmd_clock(sun)[6], 0)

    def test_timer(self):  # sendTimingStatus(); TimingFragment: (weeks & 127) | on << 7, mode 0/1
        self.assertEqual(L.cmd_timer(L.TIMER_ON, 7, 30, 0x1F, True), java(126, 8, -126, 7, 30, 0, 0, 0x9F, -17))
        self.assertEqual(L.cmd_timer(L.TIMER_OFF, 23, 0, 0x7F, False), java(126, 8, -126, 23, 0, 0, 1, 0x7F, -17))
        self.assertEqual(L.cmd_timer_query(1), java(126, 8, -126, 255, 255, 255, 1, 0, -17))

    def test_days(self):
        self.assertEqual(L.parse_days("weekdays"), 0b0011111)
        self.assertEqual(L.parse_days("mon-fri"), 0b0011111)
        self.assertEqual(L.parse_days("sat,sun"), 0b1100000)
        self.assertEqual(L.parse_days("fri-mon"), 0b1110001)


class Modes(unittest.TestCase):
    def test_count_and_ids(self):
        self.assertEqual(len(L.MODES), 213)
        self.assertEqual(len({m for _, m in L.MODES.values()}), 213)  # every id distinct

    def test_spot_checks(self):  # values from res/values/arrays.xml
        self.assertEqual(L.MODES["7-color-jump"], ("Basic", 0xC1))
        self.assertEqual(L.MODES["7-color-race"], ("Basic", 0x4D))
        self.assertEqual(L.MODES["w-r-w-flow"], ("Flow", 0x8F))
        self.assertEqual(L.parse_mode("run:12"), 0x6F)
        self.assertEqual(L.parse_mode("basic:1"), 0x00)


class MusicLogic(unittest.TestCase):
    def test_palette_is_apps(self):  # Utils.musicColors = -65536, -16711936, -16776961, -256, -65281, -16711681, -1
        argb = [-65536, -16711936, -16776961, -256, -65281, -16711681, -1]
        self.assertEqual(L.MUSIC_PALETTE, [((c >> 16) & 255, (c >> 8) & 255, c & 255) for c in argb])

    def test_mic_react(self):
        r = L.MicReact()
        self.assertTrue(all(r(50.0) is None for _ in range(20)))  # learns the room for 20 frames
        self.assertIs(r(52.0), False)  # within 5 dB of background -> dark
        self.assertIs(r(60.0), True)   # 10 dB above -> next colour

    def test_auto_gate(self):
        g = L.AutoGate(fps=10)
        self.assertTrue(all(g(45.0) is None for _ in range(9)))  # ~1 s learning the room
        self.assertIs(g(45.5), False)  # room noise -> dark
        self.assertIs(g(60.0), True)   # music well above the room -> colour
        self.assertIs(g(float("-inf")), False)  # digital silence never counts as sound

    def test_level_norm(self):
        n = L.LevelNorm(fps=10)
        for _ in range(30):
            n(50.0)
        self.assertEqual(n(50.0), 0.0)        # at the quiet level
        self.assertEqual(n(80.0), 1.0)        # a new peak
        self.assertEqual(n(float("-inf")), 0.0)

    def test_resolve_effect(self):
        self.assertEqual(L.resolve_effect("7-color-running"), ("7-color-running", 0x67))
        self.assertEqual(L.resolve_effect("run:1"), ("red-running", 0x59))
        name, mid = L.resolve_effect("random")
        self.assertEqual(L.MODES[name][1], mid)

    def test_level_db(self):
        import array
        self.assertEqual(L.level_db(array.array("h", [0] * 100).tobytes()), float("-inf"))
        self.assertAlmostEqual(L.level_db(array.array("h", [1000, -1000] * 50).tobytes()), 60.0)


class Screen(unittest.TestCase):
    @staticmethod
    def frame(fill, bars=0):
        w, h = L.SCREEN_W, L.SCREEN_H
        out = bytearray()
        for y in range(h):
            px = (0, 0, 0) if y < bars or y >= h - bars else fill
            out += bytes(px) * w
        return bytes(out)

    def test_black_screen(self):
        self.assertIsNone(L.screen_color(self.frame((0, 0, 0))))

    def test_vivid_colours_full_brightness(self):
        for fill in ((255, 0, 0), (0, 255, 0), (0, 0, 255)):
            out = L.screen_color(self.frame(fill), saturation=1.0, floor=0)
            self.assertEqual(tuple(round(v) for v in out), fill)

    def test_letterbox_keeps_hue(self):
        r, g, b = L.screen_color(self.frame((0, 0, 255), bars=6), saturation=1.0, floor=0)
        self.assertGreater(b, 150)
        self.assertLess(max(r, g), 5)

    def test_brightness_gain(self):
        dim = L.screen_color(self.frame((100, 0, 0)), saturation=1.0, floor=0, gain=1.0)
        lifted = L.screen_color(self.frame((100, 0, 0)), saturation=1.0, floor=0, gain=2.5)
        self.assertAlmostEqual(dim[0], 100, delta=2)
        self.assertGreater(lifted[0], 240)

    def test_colour_boost_saturates(self):
        r, g, b = L.screen_color(self.frame((200, 150, 150)), saturation=4.0, floor=0, gain=1.0)
        self.assertLess(min(g, b), 5)  # a pale pink becomes a vivid red

    @staticmethod
    def split(top, bottom, top_rows):
        w, h = L.SCREEN_W, L.SCREEN_H
        return bytes(top) * (w * top_rows) + bytes(bottom) * (w * (h - top_rows))

    def test_main_colour_beats_small_vivid_spot(self):
        frame = self.split((255, 0, 0), (60, 90, 200), 5)   # small pure red strip, big soft blue
        r, g, b = L.screen_color(frame, saturation=1.0, floor=0, gain=1.0, mode="dominant")
        self.assertGreater(b, 2 * r)                         # the strip shows the blue
        r2, g2, b2 = L.screen_color(frame, saturation=1.0, floor=0, gain=1.0, mode="vivid")
        self.assertGreater(r2 / b2, r / b)                   # vivid lets the red pull it

    def test_mostly_white_scene_stays_white(self):
        frame = self.split((255, 0, 0), (235, 235, 235), 2)  # a little red on a white page
        r, g, b = L.screen_color(frame, saturation=1.0, floor=0, gain=1.0, mode="dominant")
        self.assertGreater(min(g, b), 0.8 * r)

    def test_led_gamma_keeps_orange_orange(self):
        frame = self.frame((255, 128, 0))
        lin = L.screen_color(frame, saturation=1.0, floor=0, gain=1.0, led_gamma=1.0)
        old = L.screen_color(frame, saturation=1.0, floor=0, gain=1.0, led_gamma=2.4)
        self.assertAlmostEqual(lin[1], 255 * 0.2158, delta=4)  # the real light share of green
        self.assertAlmostEqual(old[1], 255 * 0.2158 ** (1 / 2.4), delta=6)  # paler, yellower

    def test_main_colour_does_not_flip_on_one_frame(self):
        s = L.ScreenSampler("dominant", saturation=1.0, floor=0, gain=1.0)
        red_more = self.split((255, 0, 0), (0, 0, 255), 15)   # 15 of 27 rows red
        blue_more = self.split((255, 0, 0), (0, 0, 255), 12)
        for _ in range(6):
            s(red_more)
        r, g, b = s(blue_more)  # one frame with slightly more blue doesn't switch the light
        self.assertGreater(r, b)

    def test_dark_scene_dims_to_floor(self):
        r, g, b = L.screen_color(self.frame((20, 20, 20)), floor=5)
        self.assertLess(max(r, g, b), 40)


class FakeClient:
    def __init__(self):
        self.writes = []

    async def write_gatt_char(self, char, data, response):
        self.writes.append((bytes(data), response))


class GroupWrites(unittest.TestCase):
    def group(self, *orders):
        g = L.Group([])
        for i, order in enumerate(orders):
            d = L.Device(f"s{i}", f"AA:BB:CC:DD:EE:0{i}", order)
            g.devices.append(d)
            g.clients[d] = FakeClient()
        return g

    def run_async(self, coro):
        import asyncio
        asyncio.run(coro)

    def test_same_moment_each_strips_own_wiring(self):
        g = self.group("gbr", "rgb")
        self.run_async(g.write(lambda d: L.cmd_color(255, 0, 0, order=d.order)))
        a, b = (c.writes[0][0] for c in g.clients.values())
        self.assertEqual(a[4:7], bytes([0, 0, 255]))   # gbr strip: red is the 3rd byte
        self.assertEqual(b[4:7], bytes([255, 0, 0]))   # rgb strip: red is the 1st byte

    def test_plain_bytes_go_to_everyone(self):
        g = self.group("gbr", "gbr")
        self.run_async(g.write(L.cmd_power(True)))
        self.assertTrue(all(c.writes == [(L.cmd_power(True), True)] for c in g.clients.values()))


class TimedLink(FakeClient):
    """A fake strip whose acknowledged writes take `rtt` seconds; remembers when each frame was sent."""

    def __init__(self, rtt):
        super().__init__()
        self.rtt, self.sent = rtt, []

    async def write_gatt_char(self, char, data, response):
        import time
        self.sent.append((time.monotonic(), data[0]))
        await super().write_gatt_char(char, data, response)
        if response:
            await asyncio.sleep(self.rtt)


class Feed(unittest.TestCase):
    """Two strips with different link speeds: neither may build a backlog, each is paced by its own
    link, and with alignment both show each frame at (nearly) the same moment."""

    def run_feed(self, align, ack_every):
        import time

        async def go():
            g = L.Group([])
            fast, slow = L.Device("fast", "AA:BB:CC:DD:EE:01", "rgb"), L.Device("slow", "AA:BB:CC:DD:EE:02", "rgb")
            g.devices += [fast, slow]
            g.clients = {fast: TimedLink(0.02), slow: TimedLink(0.10)}
            born = {}
            async with L.LiveFeed(g, ack_every=ack_every, align=align) as feed:
                for i in range(150):  # a new frame every 10 ms for 1.5 s
                    born[i % 256] = time.monotonic()
                    feed.push(bytes([i % 256]))
                    await asyncio.sleep(0.01)
            # an acknowledged write reaches the strip halfway through its round trip
            late = {d.name: [t + c.rtt / 2 - born[i] for t, i in c.sent[3:]] for d, c in g.clients.items()}
            return ({k: sum(v) / len(v) for k, v in late.items()},
                    {d.name: len(c.sent) for d, c in g.clients.items()})
        return asyncio.run(go())

    def test_no_backlog_on_the_slow_link(self):
        late, counts = self.run_feed(align=False, ack_every=1)
        self.assertLess(late["slow"], 0.05 + 0.03)  # always the newest frame: half a round trip, no queue
        self.assertGreater(counts["fast"], 2 * counts["slow"])  # each link runs at its own pace

    def test_strips_change_together(self):
        unaligned, _ = self.run_feed(align=False, ack_every=1)
        aligned, _ = self.run_feed(align=True, ack_every=1)
        self.assertGreater(abs(unaligned["fast"] - unaligned["slow"]), 0.03)  # 20 ms vs 100 ms links
        self.assertLess(abs(aligned["fast"] - aligned["slow"]), 0.015)

    def test_paced_writes_follow_each_link(self):
        _, counts = self.run_feed(align=False, ack_every=8)
        # slow link: one write per 0.10 / 2 / 0.8 = 62.5 ms (plus its acknowledged ones) in 1.5 s
        self.assertTrue(15 <= counts["slow"] <= 30, counts)
        self.assertGreater(counts["fast"], 3 * counts["slow"])


class FakeScanner:
    """A Bluetooth scan that hears the given (address, name) pairs as soon as it starts, and
    (address, name, seconds) entries that long after it starts."""
    heard: list = []

    def __init__(self, detection_callback):
        self.callback, self.timers = detection_callback, []

    async def __aenter__(self):
        loop = asyncio.get_running_loop()
        for addr, name, *later in self.heard:
            hear = lambda a=addr, n=name: self.callback(types.SimpleNamespace(address=a, name=n), None)  # noqa: E731
            if later:
                self.timers.append(loop.call_later(later[0], hear))
            else:
                hear()
        return self

    async def __aexit__(self, *exc):
        for t in self.timers:
            t.cancel()
        return False


class FakeBleakClient(FakeClient):
    """Connects to scanned strips; to one given only by its address (details None, Windows) only if
    Windows already knows it; never through a BlueZ link listed in `gone` (dropped just before)."""
    known: set = set()
    made: list = []
    gone: list = []

    def __init__(self, device, timeout, disconnected_callback=None):
        super().__init__()
        self.device, self.is_connected, self.on_drop = device, False, disconnected_callback
        FakeBleakClient.made.append(device)

    async def connect(self):
        if getattr(self.device, "details", "scan record") is None and self.device.address not in self.known:
            raise RuntimeError(f"Device with address {self.device.address} was not found.")
        if any(self.device is dev for dev in self.gone):
            raise RuntimeError(f"Device with address {self.device.address} was not found.")
        self.is_connected = True

    async def disconnect(self):
        self.is_connected = False

    def drop(self):  # the strip goes away (switched off, out of range)
        self.is_connected = False
        if self.on_drop:
            self.on_drop(self)


class FindingStrips(unittest.IsolatedAsyncioTestCase):
    MON = L.Device("monitor", "BE:69:32:13:B6:00", "rgb")
    ROOM = L.Device("room", "BE:69:04:14:32:04", "rgb")
    BOTH = [(MON.addr, "MELK-OA10 22"), (ROOM.addr, "MELK-OA10 75")]

    def setUp(self):
        G = L.Group
        self.saved = (L.BleakScanner, L.BleakClient, L.log, L.IS_WINDOWS, L.bluez_links, L.other_lightctl,
                      G.SCAN_TIMEOUT, G.RECONNECT_SCAN, G.RETRY_DELAYS, G.SETTLE, G.FIND_GRACE)
        L.BleakScanner, L.BleakClient, L.IS_WINDOWS = FakeScanner, FakeBleakClient, False
        G.SCAN_TIMEOUT, G.RECONNECT_SCAN, G.RETRY_DELAYS, G.SETTLE, G.FIND_GRACE = 0.2, 0.1, (0.05,), 0.05, 0.05
        FakeBleakClient.known, FakeBleakClient.made, FakeBleakClient.gone = set(), [], []
        self.warnings: list[str] = []
        L.log = lambda msg, err=True: self.warnings.append(msg)
        # BlueZ (Linux): the strips it still has a link to, and another lightctl that is running
        self.held: dict = {}
        self.other: int | None = None

        async def bluez_links(devices):
            return {d: dev for d, dev in self.held.items() if d in devices}
        L.bluez_links, L.other_lightctl = bluez_links, lambda: self.other

    def tearDown(self):
        G = L.Group
        (L.BleakScanner, L.BleakClient, L.log, L.IS_WINDOWS, L.bluez_links, L.other_lightctl,
         G.SCAN_TIMEOUT, G.RECONNECT_SCAN, G.RETRY_DELAYS, G.SETTLE, G.FIND_GRACE) = self.saved

    def hold(self, d: L.Device) -> L.BLEDevice:
        """BlueZ still has a link to this strip, e.g. from a lightctl that was killed."""
        dev = L.BLEDevice(d.addr, d.name, {"path": "/org/bluez/hci0/dev_" + d.addr.replace(":", "_"), "props": {}})
        self.held[d] = dev
        return dev

    async def connect(self, heard: list) -> L.Group:
        FakeScanner.heard = heard
        g = L.Group([self.MON, self.ROOM])
        g.clients.update(await g._find_and_connect(g.devices))
        return g

    async def until(self, cond, seconds=3.0):
        for _ in range(int(seconds / 0.02)):
            if cond():
                return
            await asyncio.sleep(0.02)
        self.fail("timed out")

    async def test_strips_the_scan_heard_get_connected(self):
        g = await self.connect([(self.MON.addr, "MELK-OA10 22"), ("11:22:33:44:55:66", "phone")])
        self.assertEqual(g.live, [self.MON])
        self.assertEqual(g.clients[self.MON].device.name, "MELK-OA10 22")
        self.assertEqual(len(self.warnings), 1)
        self.assertIn("room: not found (switched off, out of range", self.warnings[0])

    async def test_a_scan_that_hears_nothing_points_at_the_adapter(self):
        # e.g. 'Bluetooth 5.3' USB dongles with an Actions ATS2851 chip, on Windows: no LE device at all
        g = await self.connect([])
        self.assertEqual(g.live, [])
        self.assertEqual(len(self.warnings), 2)
        for w in self.warnings:
            self.assertIn("no Bluetooth LE device was heard at all", w)
            self.assertIn("'Bluetooth adapters'", w)

    async def test_windows_connects_straight_to_a_strip_it_knows(self):
        L.IS_WINDOWS = True
        FakeBleakClient.known = {self.ROOM.addr}
        g = await self.connect([])  # the scan hears nothing at all
        self.assertEqual(g.live, [self.ROOM])
        self.assertIsNone(g.clients[self.ROOM].device.details)  # straight from the address
        self.assertEqual(len(self.warnings), 1)
        # the room strip got through, so the adapter does hear Bluetooth LE: don't blame it
        self.assertIn("monitor: not found (switched off, out of range", self.warnings[0])

    async def test_windows_strip_joins_before_the_scan_for_another_ends(self):
        L.IS_WINDOWS = True
        FakeBleakClient.known = {self.MON.addr}
        FakeScanner.heard = []
        g = L.Group([self.MON, self.ROOM])
        task = asyncio.create_task(g.connect_missing(scan_timeout=2.0))
        await self.until(lambda: self.MON in g.clients, seconds=1.0)  # while the room strip is scanned for
        self.assertFalse(task.done())
        self.assertEqual(await task, [self.MON])

    async def test_linux_needs_the_scan(self):
        FakeBleakClient.known = {self.ROOM.addr}
        g = await self.connect([])
        self.assertEqual(g.live, [])
        self.assertEqual(FakeBleakClient.made, [])  # BlueZ needs the scan record to connect

    async def test_a_dropped_strip_reconnects_with_the_last_settings(self):
        g = await self.connect(self.BOTH)
        g.keep_connected()
        await g.write(L.cmd_power(True))
        await g.write(L.cmd_mode(0xC1))
        await g.write(L.cmd_brightness(80, 0x01))
        await g.write(lambda d: L.cmd_color(255, 0, 0, order=d.order))  # the colour replaces the effect
        await g.write(L.cmd_timer_query(L.TIMER_ON))                     # never replayed
        old = g.clients[self.ROOM]
        old.drop()
        self.assertNotIn(self.ROOM, g.clients)
        self.assertIn("lightctl: room: connection lost - reconnecting", self.warnings)
        await self.until(lambda: self.ROOM in g.clients)  # published only after the replay
        new = g.clients[self.ROOM]
        self.assertIsNot(new, old)
        self.assertEqual([w for w, _ in new.writes],
                         [L.cmd_power(True), L.cmd_mode(0xC1), L.cmd_brightness(80, 0x01), L.cmd_color(255, 0, 0)])
        self.assertIn("reconnected: room", self.warnings)
        self.assertEqual(len(g.clients[self.MON].writes), 5)  # the other strip carried on untouched
        await g.stop_keeping()

    async def test_a_strip_switched_on_later_joins_in(self):
        g = await self.connect([self.BOTH[0]])  # the room strip is off at the start
        g.keep_connected()
        await g.write(L.cmd_mode(0xC1))
        await asyncio.sleep(0.3)
        FakeScanner.heard = self.BOTH  # switched on
        await self.until(lambda: self.ROOM in g.clients)
        self.assertEqual([w for w, _ in g.clients[self.ROOM].writes], [L.cmd_mode(0xC1)])
        self.assertEqual(sum("room: not reachable yet" in w for w in self.warnings), 1)  # said once, not per try
        await g.stop_keeping()

    async def test_nothing_heard_with_a_strip_connected_is_not_blamed_on_the_adapter(self):
        # 'r' in the UI: the monitor strip is connected (so it doesn't broadcast), the room strip is off
        g = await self.connect([self.BOTH[0]])
        self.warnings.clear()
        FakeScanner.heard = []
        self.assertEqual(await g.connect_missing(), [])
        self.assertEqual(len(self.warnings), 1)
        self.assertIn("room: not found (switched off, out of range", self.warnings[0])
        self.assertNotIn("adapter", self.warnings[0])

    async def test_the_search_does_not_wait_for_a_strip_that_is_off(self):
        FakeScanner.heard = [self.BOTH[0]]  # the room strip is switched off
        g = L.Group([self.MON, self.ROOM])
        t0 = asyncio.get_running_loop().time()
        self.assertEqual(await g.connect_missing(scan_timeout=5.0), [self.MON])
        self.assertLess(asyncio.get_running_loop().time() - t0, 1.0)  # not the whole 5 s scan

    async def test_a_strip_heard_a_moment_later_joins_the_same_search(self):
        L.Group.FIND_GRACE = 0.5
        FakeScanner.heard = [self.BOTH[0], (self.ROOM.addr, "MELK-OA10 75", 0.2)]
        g = L.Group([self.MON, self.ROOM])
        self.assertEqual(set(await g.connect_missing(scan_timeout=5.0)), {self.MON, self.ROOM})

    async def test_a_one_off_command_waits_for_every_strip(self):
        g = await self.connect([self.BOTH[0], (self.ROOM.addr, "MELK-OA10 75", 0.15)])  # after FIND_GRACE
        self.assertEqual(g.live, [self.MON, self.ROOM])

    async def test_a_drop_is_retried_at_once_while_another_strip_stays_away(self):
        # the room strip is off, so the keeper is backing off from it when the monitor strip drops
        L.Group.RETRY_DELAYS = (5.0,)
        g = await self.connect([self.BOTH[0]])
        g.keep_connected()
        await self.until(lambda: any("room: not reachable yet" in w for w in self.warnings))
        t0 = asyncio.get_running_loop().time()
        g.clients[self.MON].drop()
        await self.until(lambda: self.MON in g.clients, seconds=2.0)
        self.assertLess(asyncio.get_running_loop().time() - t0, 1.0)  # not after the 5 s back-off
        self.assertFalse(any("monitor: not reachable yet" in w for w in self.warnings))
        await g.stop_keeping()

    async def test_a_drop_during_a_scan_for_another_strip_cuts_the_scan_short(self):
        L.Group.RECONNECT_SCAN = 5.0
        g = await self.connect([self.BOTH[0]])  # the room strip is off
        g.keep_connected()
        await asyncio.sleep(0.3)
        self.assertTrue(g.searching)  # in the middle of a 5 s scan for the room strip
        t0 = asyncio.get_running_loop().time()
        g.clients[self.MON].drop()
        await self.until(lambda: self.MON in g.clients, seconds=2.0)
        self.assertLess(asyncio.get_running_loop().time() - t0, 1.0)  # not after that scan
        self.assertFalse(any("monitor: not reachable yet" in w for w in self.warnings))
        await g.stop_keeping()

    async def test_losing_every_strip_is_not_fatal_while_reconnecting(self):
        g = await self.connect(self.BOTH)
        g.keep_connected()
        FakeScanner.heard = []
        for c in list(g.clients.values()):
            c.drop()
        await g.write(L.cmd_power(False))  # no SystemExit: remembered for when they come back
        FakeScanner.heard = self.BOTH
        await self.until(lambda: len(g.clients) == 2)
        for c in g.clients.values():
            self.assertEqual([w for w, _ in c.writes], [L.cmd_power(False)])
        await g.stop_keeping()

    # ---- a link BlueZ still holds (Linux): e.g. from a lightctl whose terminal was closed ----

    async def test_a_link_left_open_is_taken_over(self):
        dev = self.hold(self.MON)  # so the monitor strip doesn't broadcast; the room strip is off
        g = await self.connect([])
        self.assertEqual(g.live, [self.MON])
        self.assertIs(g.clients[self.MON].device, dev)  # through BlueZ's link: no scan record needed
        self.assertEqual(len(self.warnings), 1)
        self.assertIn("room: not found (switched off, out of range", self.warnings[0])  # not the adapter

    async def test_the_ui_gets_a_left_open_link_at_once(self):
        self.hold(self.MON)
        FakeScanner.heard = []
        g = L.Group([self.MON, self.ROOM])
        task = asyncio.create_task(g.connect_missing(scan_timeout=2.0))
        await self.until(lambda: self.MON in g.clients, seconds=1.0)  # while the room strip is scanned for
        self.assertFalse(task.done())
        self.assertEqual(await task, [self.MON])

    async def test_a_link_another_running_lightctl_holds_is_left_to_it(self):
        self.hold(self.MON)
        self.other = 4242
        g = await self.connect([self.BOTH[1]])
        self.assertEqual(g.live, [self.ROOM])
        self.assertFalse(any(dev.address == self.MON.addr for dev in FakeBleakClient.made))
        self.assertEqual(self.warnings, ["lightctl: monitor: in use by another lightctl that is running "
                                         "(process 4242) - quit that one first"])

    async def test_a_held_link_gone_meanwhile_falls_back_to_the_scan(self):
        FakeBleakClient.gone = [self.hold(self.MON)]  # dropped just after BlueZ listed it...
        g = await self.connect(self.BOTH)              # ...so the strip broadcasts again
        self.assertEqual(g.live, [self.MON, self.ROOM])
        self.assertEqual(g.clients[self.MON].device.name, "MELK-OA10 22")  # the scan record
        self.assertEqual(self.warnings, [])

    async def test_the_keeper_takes_over_a_link_left_open_meanwhile(self):
        # e.g. a connect cancelled half-way ('r' pressed) left the link to BlueZ
        g = await self.connect([self.BOTH[1]])  # the monitor strip is silent from the start
        g.keep_connected()
        await asyncio.sleep(0.2)
        dev = self.hold(self.MON)
        await self.until(lambda: self.MON in g.clients)
        self.assertIs(g.clients[self.MON].device, dev)
        await g.stop_keeping()

    async def test_windows_does_not_ask_bluez(self):
        L.IS_WINDOWS = True

        async def no_bluez(devices):
            raise AssertionError("BlueZ is Linux only")
        L.bluez_links = no_bluez
        FakeBleakClient.known = {self.ROOM.addr}
        g = await self.connect([self.BOTH[0]])
        self.assertEqual(g.live, [self.MON, self.ROOM])
        self.assertIsNone(g.clients[self.ROOM].device.details)  # straight from the address, as before

    # ---- closing the terminal / kill: the strips are disconnected, not left to BlueZ ----

    async def connected_forever(self, clients: list):
        async with L.Group([self.MON, self.ROOM]) as g:  # e.g. --screen, until Ctrl-C
            clients.extend(g.clients.values())
            await asyncio.Event().wait()

    @unittest.skipUnless(L.STOP_SIGNALS, "no SIGHUP / SIGTERM on Windows")
    async def test_sigterm_ends_a_command_the_way_ctrl_c_does(self):
        FakeScanner.heard = self.BOTH
        clients: list = []
        task = asyncio.create_task(L.stoppable(self.connected_forever(clients)))
        await self.until(lambda: len(clients) == 2)
        os.kill(os.getpid(), signal.SIGTERM)
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertFalse(any(c.is_connected for c in clients))

    @unittest.skipUnless(L.STOP_SIGNALS, "no SIGHUP / SIGTERM on Windows")
    async def test_a_second_signal_does_not_cut_the_disconnecting_short(self):
        FakeScanner.heard = self.BOTH
        clients: list = []
        plain = FakeBleakClient.disconnect

        async def slow(c):
            await asyncio.sleep(0.2)
            await plain(c)
        FakeBleakClient.disconnect = slow
        try:
            task = asyncio.create_task(L.stoppable(self.connected_forever(clients)))
            await self.until(lambda: len(clients) == 2)
            os.kill(os.getpid(), signal.SIGTERM)
            await asyncio.sleep(0.05)  # disconnecting now
            os.kill(os.getpid(), signal.SIGTERM)  # the shell passes a hangup on, too
            with self.assertRaises(asyncio.CancelledError):
                await task
        finally:
            FakeBleakClient.disconnect = plain
        self.assertFalse(any(c.is_connected for c in clients))


class HeldLinks(unittest.TestCase):
    def test_bluez_objects_to_the_strips_it_has_a_link_to(self):
        def v(x):
            return types.SimpleNamespace(value=x)  # a D-Bus Variant
        mon, room = L.Device("monitor", "BE:69:32:13:B6:00", "rgb"), L.Device("room", "BE:69:04:14:32:04", "rgb")
        objects = {
            "/org/bluez/hci0": {"org.bluez.Adapter1": {"Address": v("C0:3C:59:12:0A:FB")}},
            "/org/bluez/hci0/dev_BE_69_32_13_B6_00": {"org.bluez.Device1": {
                "Address": v("BE:69:32:13:B6:00"), "Alias": v("MELK-OA10   22"), "Connected": v(True),
                "Adapter": v("/org/bluez/hci0")}},
            "/org/bluez/hci0/dev_BE_69_04_14_32_04": {"org.bluez.Device1": {  # heard, but no link
                "Address": v("BE:69:04:14:32:04"), "Connected": v(False)}},
            "/org/bluez/hci0/dev_12_34_00_CB_25_A5": {"org.bluez.Device1": {  # a keyboard
                "Address": v("12:34:00:CB:25:A5"), "Connected": v(True)}},
        }
        held = L.held_links_from(objects, [mon, room])
        self.assertEqual(list(held), [mon])
        self.assertEqual(held[mon].details["path"], "/org/bluez/hci0/dev_BE_69_32_13_B6_00")
        self.assertEqual(held[mon].details["props"]["Adapter"], "/org/bluez/hci0")  # what bleak reads
        self.assertEqual(held[mon].name, "MELK-OA10   22")

    @unittest.skipUnless(sys.platform.startswith("linux"), "reads /proc")
    def test_another_running_lightctl_is_noticed(self):
        import subprocess
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            script = os.path.join(tmp, "lightctl.py")
            with open(script, "w") as f:
                f.write("import time\ntime.sleep(30)\n")
            p = subprocess.Popen([sys.executable, script])
            try:
                for _ in range(100):
                    if L.other_lightctl() is not None:
                        break
                    time.sleep(0.02)
                self.assertIsNotNone(L.other_lightctl())
            finally:
                p.kill()
                p.wait()
        self.assertNotEqual(L.other_lightctl(), p.pid)
        self.assertNotEqual(L.other_lightctl(), os.getpid())  # this process (the tests) isn't one


class Devices(unittest.TestCase):
    def setUp(self):
        import tempfile
        self.tmp = tempfile.TemporaryDirectory()
        self.old = L.DEVICES_FILE
        L.DEVICES_FILE = f"{self.tmp.name}/devices.json"
        L.save_devices({"monitor": L.Device("monitor", "BE:69:32:13:B6:00", "gbr"),
                        "room": L.Device("room", "BE:69:04:14:32:04", "rgb")})

    def tearDown(self):
        L.DEVICES_FILE = self.old
        self.tmp.cleanup()

    def test_default_is_every_saved_strip(self):
        import os
        env = os.environ.pop("LIGHTCTL_ADDR", None)
        try:
            self.assertEqual([d.name for d in L.resolve_targets(None)], ["monitor", "room"])
        finally:
            if env is not None:
                os.environ["LIGHTCTL_ADDR"] = env

    def test_names_macs_and_override(self):
        self.assertEqual([d.name for d in L.resolve_targets("room")], ["room"])
        self.assertEqual(L.resolve_targets("be:69:32:13:b6:00")[0].name, "monitor")  # MAC of a saved strip
        self.assertEqual([d.order for d in L.resolve_targets("all", "brg")], ["brg", "brg"])
        self.assertEqual(len(L.resolve_targets("monitor,all")), 2)  # no duplicates

    def test_unknown_name(self):
        with self.assertRaises(SystemExit):
            L.resolve_targets("kitchen")

if __name__ == "__main__":
    unittest.main()
