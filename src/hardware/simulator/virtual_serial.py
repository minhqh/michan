"""In-memory (and optional pty) serial transports for the simulator.

The gateway's ``SerialLink`` only needs ``readline``/``write``/``close``.
``VirtualSerialLink`` exposes two ends of a bidirectional pipe: ``gateway`` and
``device``.  Everything is line oriented, exactly like the real UART.
"""

import errno
import os
import select
import threading
import time

try:
    import pty
    import termios
    import tty
except ImportError:  # pragma: no cover - Windows
    pty = None


class _Pipe:
    def __init__(self):
        self._condition = threading.Condition()
        self._buffer = bytearray()
        self._closed = False

    def write(self, data):
        with self._condition:
            if self._closed:
                raise OSError("pipe is closed")
            self._buffer.extend(data)
            self._condition.notify_all()

    def readline(self, timeout):
        deadline = time.monotonic() + timeout
        with self._condition:
            while True:
                index = self._buffer.find(b"\n")
                if index >= 0:
                    line = bytes(self._buffer[: index + 1])
                    del self._buffer[: index + 1]
                    return line
                if self._closed:
                    return b""
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return b""
                self._condition.wait(remaining)

    def close(self):
        with self._condition:
            self._closed = True
            self._condition.notify_all()


class MemorySerialTransport:
    def __init__(self, rx, tx, timeout=0.05, name="serial"):
        self._rx = rx
        self._tx = tx
        self.timeout = timeout
        self.name = name
        self.closed = False

    def readline(self, timeout=None):
        if self.closed:
            return b""
        return self._rx.readline(self.timeout if timeout is None else timeout)

    def write(self, data):
        if self.closed:
            raise OSError("transport is closed")
        return self._tx.write(data)

    def close(self):
        self.closed = True
        self._rx.close()
        self._tx.close()

    @property
    def in_waiting(self):
        return 0


class VirtualSerialLink:
    """Two in-memory serial ends connected back to back."""

    def __init__(self, timeout=0.05):
        self._to_device = _Pipe()
        self._to_gateway = _Pipe()
        self.gateway = MemorySerialTransport(
            self._to_gateway, self._to_device, timeout, name="gateway"
        )
        self.device = MemorySerialTransport(
            self._to_device, self._to_gateway, timeout, name="device"
        )
        self.gateway_serial = self.gateway
        self.device_serial = self.device

    @property
    def device_transport(self):
        return self.device

    def close(self):
        self.gateway.close()
        self.device.close()


class PtyTransport:
    """Thin pty wrapper usable as a ``SerialLink`` transport."""

    def __init__(self, fd, timeout=0.05):
        self.fd = fd
        self.timeout = timeout
        self.closed = False
        self._buffer = bytearray()

    def write(self, data):
        if self.closed:
            raise OSError("pty closed")
        os.write(self.fd, data)
        return len(data)

    def readline(self, timeout=None):
        if self.closed:
            return b""
        timeout = self.timeout if timeout is None else timeout
        deadline = time.monotonic() + timeout
        while b"\n" not in self._buffer:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                data = bytes(self._buffer)
                self._buffer.clear()
                return data
            ready, _, _ = select.select([self.fd], [], [], remaining)
            if not ready:
                data = bytes(self._buffer)
                self._buffer.clear()
                return data
            try:
                chunk = os.read(self.fd, 4096)
            except OSError as exc:
                if exc.errno in (errno.EIO, errno.EBADF):
                    data = bytes(self._buffer)
                    self._buffer.clear()
                    return data
                raise
            if not chunk:
                data = bytes(self._buffer)
                self._buffer.clear()
                return data
            self._buffer.extend(chunk)
        index = self._buffer.find(b"\n")
        data = bytes(self._buffer[: index + 1])
        del self._buffer[: index + 1]
        return data

    def close(self):
        self.closed = True
        try:
            os.close(self.fd)
        except OSError:
            pass


def open_pty_pair():
    """Return ``(gateway_transport, device_transport, device_path)``.

    The firmware can be launched with ``/dev/tty...`` path while the gateway
    uses ``gateway_transport``; useful when the simulator runs out of process.
    """
    if pty is None:  # pragma: no cover - Windows
        raise RuntimeError("pty is not available on this platform")
    master_fd, slave_fd = pty.openpty()
    try:
        tty.setraw(master_fd)
        tty.setraw(slave_fd)
    except termios.error:  # pragma: no cover
        pass
    device_path = os.ttyname(slave_fd)
    gateway = PtyTransport(master_fd)
    device = PtyTransport(slave_fd)
    return gateway, device, device_path


# Alias kept for callers that expect the shorter name.
VirtualSerial = VirtualSerialLink
