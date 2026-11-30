import asyncio

import pytest

from src.gpio_control import RelayController


def test_starts_inactive():
    r = RelayController()
    assert not r.is_active
    assert not r.is_sequence_running


def test_activate_deactivate():
    r = RelayController()
    r.activate()
    assert r.is_active
    r.deactivate()
    assert not r.is_active


def test_run_sequence_drives_pins_in_order(monkeypatch):
    r = RelayController()
    calls = []
    monkeypatch.setattr(r, "_set_pin", lambda pin, high: calls.append((pin, high)))

    async def fake_sleep(_s):
        return None

    monkeypatch.setattr("src.gpio_control.asyncio.sleep", fake_sleep)

    async def drive():
        started = r.run_sequence([{"pinNumber": 23, "duration": 5}, {"pinNumber": 24, "duration": 30}])
        assert started is True
        await r._sequence_task

    asyncio.run(drive())

    assert [pin for pin, high in calls if high] == [23, 24]
    last = {}
    for pin, high in calls:
        last[pin] = high
    assert last == {23: False, 24: False}
    assert not r.is_sequence_running


def test_run_sequence_rejects_when_busy():
    r = RelayController()
    r._sequence_running = True
    assert r.run_sequence([{"pinNumber": 23, "duration": 1}]) is False


def test_activate_with_duration_auto_offs(monkeypatch):
    r = RelayController()
    calls = []
    monkeypatch.setattr(r, "_set_pin", lambda pin, high: calls.append((pin, high)))

    async def fake_sleep(_s):
        return None

    monkeypatch.setattr("src.gpio_control.asyncio.sleep", fake_sleep)

    async def drive():
        r.activate(duration_seconds=1, pin=15)
        assert r.is_active  # on immediately; off is scheduled
        await r._off_task

    asyncio.run(drive())

    assert r._off_task is None
    assert not r.is_active
    assert calls[0] == (15, True)
    assert (15, False) in calls


def test_hold_and_release(monkeypatch):
    r = RelayController()
    calls = []
    monkeypatch.setattr(r, "_set_pin", lambda pin, high: calls.append((pin, high)))
    r.hold(23)
    assert r.is_active
    r.hold(24)
    assert r.is_active
    r.release(23)
    assert r.is_active  # 24 still held
    r.release(24)
    assert not r.is_active
    assert calls == [(23, True), (24, True), (23, False), (24, False)]


def test_safety_off_clears_held_and_active(monkeypatch):
    r = RelayController()
    off = []
    monkeypatch.setattr(r, "_set_pin", lambda pin, high: None if high else off.append(pin))
    r.activate()
    r.hold(23)
    r.hold(24)
    assert r.is_active
    r.safety_off()
    assert not r.is_active
    # the active/default pin and both held pins were driven low
    assert set(off) >= {23, 24}
