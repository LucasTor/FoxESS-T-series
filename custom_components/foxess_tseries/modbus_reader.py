"""Polling reader for inverters that answer Modbus RTU instead of broadcasting.

EXPERIMENTAL SCAFFOLD. It reads a register range on an interval and hands the
raw registers on. Nothing maps them to sensors yet; see docs/modbus-polling.md.
"""
from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable

import serialx

from . import reader as reader_module
from .helpers.modbus import (
    EXCEPTION_RESPONSE_LENGTH,
    RESPONSE_HEADER_LENGTH,
    ModbusError,
    build_read_request,
    parse_read_response,
    response_length,
    split_register_range,
)
from .reader import InverterReader

_LOGGER = logging.getLogger(__name__)

# Seconds to wait for the answer to one request.
RESPONSE_TIMEOUT = 3
# Seconds of silence that mark the end of leftover bytes after a bad response.
DRAIN_TIMEOUT = 0.1
# Failed polls in a row before a TCP connection is closed and reopened. A
# bridge that restarted without closing the socket would otherwise swallow
# requests until the operating system gives up on the connection.
TCP_CYCLE_AFTER_FAILED_POLLS = 30


class ModbusPollingReader(InverterReader):
    """Polls a register range over the same transports as the passive reader."""

    def __init__(
        self,
        *,
        host: str | None,
        port: int | None,
        serial_port: str | None,
        baudrate: int,
        slave_id: int,
        function_code: int,
        register_start: int,
        register_count: int,
        poll_interval: float,
        on_registers: Callable[[int, list[int]], None] | None = None,
        on_lost: Callable[[], None] | None = None,
    ) -> None:
        self._slave_id = slave_id
        self._function_code = function_code
        self._register_start = register_start
        self._register_count = register_count
        self._poll_interval = poll_interval
        # Fails early on a range or function code the protocol does not allow.
        self._requests = [
            (start, count, build_read_request(slave_id, function_code, start, count))
            for start, count in split_register_range(register_start, register_count)
        ]
        # Set by the sensor platform once the entities exist.
        self.on_registers: Callable[[int, list[int]], None] = on_registers or (
            lambda start, values: None
        )
        self._polls_ok = 0
        self._polls_failed = 0
        self._failed_in_a_row = 0
        super().__init__(
            host=host,
            port=port,
            serial_port=serial_port,
            baudrate=baudrate,
            # Unused: there are no broadcast frames to decode in this mode.
            payload_version=0,
            on_lost=on_lost,
        )

    def describe(self) -> str:
        last = self._register_start + self._register_count - 1
        return (
            f"Modbus polling (slave {self._slave_id}, function {self._function_code}, "
            f"registers {self._register_start}-{last} every {self._poll_interval}s) "
            f"over {super().describe()}"
        )

    async def _run(self) -> None:
        while True:
            if not self.connected:
                try:
                    await self.async_connect()
                except Exception as error:  # noqa: BLE001
                    _LOGGER.debug(
                        "%s unreachable (%s: %s), retrying in %ss",
                        self.describe(), type(error).__name__, error, reader_module.RECONNECT_DELAY,
                    )
                    self._check_lost()
                    await asyncio.sleep(reader_module.RECONNECT_DELAY)
                    continue

            try:
                values = await self._poll_once()
            except (asyncio.TimeoutError, ModbusError) as error:
                # No answer (the inverter sleeps at night) or an unusable one.
                self._polls_failed += 1
                _LOGGER.debug(
                    "Poll of %s failed (%s: %s; total failed=%s)",
                    self.describe(), type(error).__name__, error, self._polls_failed,
                )
                self._failed_in_a_row += 1
                await self._drain_input()
                self._check_lost()
                if not self.uses_serial and self._failed_in_a_row >= TCP_CYCLE_AFTER_FAILED_POLLS:
                    _LOGGER.debug(
                        "Cycling the TCP connection to %s:%s after %s failed polls",
                        self._host, self._port, self._failed_in_a_row,
                    )
                    self._failed_in_a_row = 0
                    await self.async_disconnect()
            except (asyncio.IncompleteReadError, ConnectionError, OSError, serialx.SerialException) as error:
                self._polls_failed += 1
                _LOGGER.debug(
                    "Connection to %s lost (%s: %s); reconnecting in %ss",
                    self.describe(), type(error).__name__, error, reader_module.RECONNECT_DELAY,
                )
                await self.async_disconnect()
                self._check_lost()
                await asyncio.sleep(reader_module.RECONNECT_DELAY)
                continue
            else:
                self._polls_ok += 1
                _LOGGER.debug(
                    "Poll #%s of %s read %s registers: %s",
                    self._polls_ok, self.describe(), len(values),
                    " ".join(f"{value:04x}" for value in values),
                )
                self._failed_in_a_row = 0
                self._last_message = time.monotonic()
                self._values_zeroed = False
                try:
                    self.on_registers(self._register_start, values)
                except Exception:  # noqa: BLE001 - a failing callback must not stop the loop
                    _LOGGER.exception("Unexpected error while handling registers from %s", self.describe())

            await asyncio.sleep(self._poll_interval)

    async def _poll_once(self) -> list[int]:
        """Read the whole configured range, one request per allowed block."""
        values: list[int] = []
        for _start, count, request in self._requests:
            values.extend(await self._request(request, count))
        return values

    async def _request(self, request: bytes, count: int) -> list[int]:
        reader, writer = self._reader, self._writer
        if reader is None or writer is None:
            raise ConnectionError("Not connected")

        _LOGGER.debug("Sending Modbus request: %s", request.hex())
        writer.write(request)
        await writer.drain()
        frame = await asyncio.wait_for(self._read_response(reader, count), RESPONSE_TIMEOUT)
        _LOGGER.debug("Received Modbus response: %s", frame.hex())
        return parse_read_response(frame, self._slave_id, self._function_code, count)

    @staticmethod
    async def _read_response(reader: asyncio.StreamReader, count: int) -> bytes:
        """Read one response, which is shorter when it is an exception."""
        header = await reader.readexactly(RESPONSE_HEADER_LENGTH)
        if header[1] & 0x80:
            remaining = EXCEPTION_RESPONSE_LENGTH - RESPONSE_HEADER_LENGTH
        else:
            remaining = response_length(count) - RESPONSE_HEADER_LENGTH
        return header + await reader.readexactly(remaining)

    async def _drain_input(self) -> None:
        """Drop bytes left over from a late or broken response."""
        reader = self._reader
        if reader is None:
            return
        try:
            while await asyncio.wait_for(reader.read(reader_module.READ_CHUNK), DRAIN_TIMEOUT):
                pass
        except asyncio.TimeoutError:
            pass
        except (ConnectionError, OSError, serialx.SerialException):
            await self.async_disconnect()
