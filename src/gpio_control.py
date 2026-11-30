"""GPIO relay control for Pico W: single-pin timed + multi-pin async sequences."""

try:
    import machine
    from machine import Pin
    MACHINE_AVAILABLE = True
except ImportError:
    machine = None
    MACHINE_AVAILABLE = False
    print("[GPIO] machine module not available - mock mode")

try:
    import asyncio
except ImportError:
    import uasyncio as asyncio

from .config import DEFAULT_RELAY_PIN


class RelayController:
    def __init__(self, pin_num=DEFAULT_RELAY_PIN):
        self._pin_num = pin_num
        self._active_pin = pin_num
        self._active = False
        self._off_task = None
        self._pins = {}
        self._held = set()
        self._sequence_running = False
        self._sequence_task = None
        self._ensure_pin(pin_num)
        print("[GPIO] Initialized pin", pin_num if MACHINE_AVAILABLE else "(mock)")

    @property
    def is_active(self):
        return self._active or bool(self._held)

    @property
    def is_sequence_running(self):
        return self._sequence_running

    def _ensure_pin(self, pin_num):
        if pin_num in self._pins:
            return
        if MACHINE_AVAILABLE:
            self._pins[pin_num] = Pin(pin_num, Pin.OUT, value=0)
        else:
            self._pins[pin_num] = None

    def _set_pin(self, pin_num, high):
        self._ensure_pin(pin_num)
        pin = self._pins.get(pin_num)
        if pin is not None:
            pin.value(1 if high else 0)

    def activate(self, duration_seconds=0, pin=None):
        """Turn a relay pin on. If duration > 0, auto-off after it via an async
        task (no hardware Timer): turn on, await sleep(duration), turn off. The
        off is scheduled on the running asyncio loop, so it also works in the
        host/ws dev harness (mock pins), unlike the old machine.Timer path.
        """
        self._cancel_off_task()
        target = self._pin_num if pin is None else int(pin)
        self._active_pin = target
        self._set_pin(target, True)
        self._active = True
        print("[GPIO] Relay ON", target)
        if duration_seconds > 0:
            self._off_task = asyncio.create_task(
                self._auto_off(target, duration_seconds)
            )

    async def _auto_off(self, pin, delay):
        """Hold `pin` for `delay` seconds, then drive it low. Cancelled by any
        new activate()/deactivate() so a superseded pulse never fights the new
        one."""
        try:
            await asyncio.sleep(delay)
        except asyncio.CancelledError:
            return
        self._off_task = None
        self._set_pin(pin, False)
        if self._active_pin == pin:
            self._active = False
        print("[GPIO] Relay OFF", pin)

    def deactivate(self, _timer=None):
        self._cancel_off_task()
        self._set_pin(self._active_pin, False)
        self._active = False
        print("[GPIO] Relay OFF")

    def hold(self, pin):
        """Turn a pin on and keep it on with no auto-off timer.

        Used by the press-and-hold device-test flow: the pin stays on until a
        matching release() (touch-up) or safety_off() (BLE disconnect). Several
        pins may be held at once (multi-touch on the test grid).
        """
        gpio = int(pin)
        self._set_pin(gpio, True)
        self._held.add(gpio)
        print("[GPIO] Hold ON", gpio)

    def release(self, pin):
        """Turn a single held pin off (touch-up)."""
        gpio = int(pin)
        self._set_pin(gpio, False)
        self._held.discard(gpio)
        print("[GPIO] Hold OFF", gpio)

    def safety_off(self):
        """Turn everything off: the timed/active pin and every held pin.

        Called by the transport on disconnect so no pin is left energized.
        """
        if self._active:
            self.deactivate()
        for gpio in list(self._held):
            self.release(gpio)

    def run_sequence(self, signals):
        if self._sequence_running:
            return False
        self._sequence_running = True
        self._sequence_task = asyncio.create_task(self._run_sequence(list(signals)))
        return True

    async def _run_sequence(self, signals):
        touched = []
        try:
            for sig in signals:
                pin_num = int(sig["pinNumber"])
                duration = float(sig["duration"])
                if pin_num not in touched:
                    touched.append(pin_num)
                self._set_pin(pin_num, True)
                await asyncio.sleep(duration)
                self._set_pin(pin_num, False)
        finally:
            for pin_num in touched:
                self._set_pin(pin_num, False)
            self._sequence_running = False
            print("[GPIO] Sequence complete")

    def _cancel_off_task(self):
        task = self._off_task
        self._off_task = None
        if task is not None:
            try:
                task.cancel()
            except Exception:
                pass

    def cleanup(self):
        self.deactivate()
        self._held.clear()
        for pin_num in self._pins:
            self._set_pin(pin_num, False)
