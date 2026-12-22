"""Modbus RTU request building and response parsing for the polling mode.

EXPERIMENTAL SCAFFOLD. See docs/modbus-polling.md for what is missing.

Only the two read functions are covered: 0x03 (read holding registers) and
0x04 (read input registers). Frames are plain Modbus RTU, also over a TCP
bridge (RTU over TCP, not Modbus TCP with its MBAP header).
"""
from __future__ import annotations

import struct

from .inverter_payload import calculate_crc

READ_HOLDING_REGISTERS = 0x03
READ_INPUT_REGISTERS = 0x04
READ_FUNCTION_CODES = (READ_HOLDING_REGISTERS, READ_INPUT_REGISTERS)

# Modbus limits one read to 125 registers (a 250-byte payload).
MAX_REGISTERS_PER_REQUEST = 125
# Slave address, function code and byte count before the data; CRC after it.
RESPONSE_HEADER_LENGTH = 3
CRC_LENGTH = 2
# Slave address, function code with the high bit set, exception code, CRC.
EXCEPTION_RESPONSE_LENGTH = 5


class ModbusError(Exception):
    """A response that cannot be used."""


class ModbusExceptionResponse(ModbusError):
    """The inverter answered with a Modbus exception code."""

    def __init__(self, function_code: int, exception_code: int) -> None:
        super().__init__(
            f"Modbus exception 0x{exception_code:02x} for function 0x{function_code:02x}"
        )
        self.function_code = function_code
        self.exception_code = exception_code


def build_read_request(slave_id: int, function_code: int, start: int, count: int) -> bytes:
    """Build a read request: slave, function, start register, count, CRC (LSB first)."""
    if not 0 <= slave_id <= 247:
        raise ValueError(f"Slave id {slave_id} is outside 0-247")
    if function_code not in READ_FUNCTION_CODES:
        raise ValueError(f"Function code {function_code} is not a read function (3 or 4)")
    if not 1 <= count <= MAX_REGISTERS_PER_REQUEST:
        raise ValueError(f"Register count {count} is outside 1-{MAX_REGISTERS_PER_REQUEST}")
    if start < 0 or start + count > 0x10000:
        raise ValueError(f"Registers {start}-{start + count - 1} are outside 0-65535")
    body = struct.pack(">BBHH", slave_id, function_code, start, count)
    return body + calculate_crc(body)


def split_register_range(start: int, count: int) -> list[tuple[int, int]]:
    """Split a register range into (start, count) reads the protocol allows."""
    if count < 1:
        raise ValueError(f"Register count {count} must be at least 1")
    return [
        (offset, min(MAX_REGISTERS_PER_REQUEST, start + count - offset))
        for offset in range(start, start + count, MAX_REGISTERS_PER_REQUEST)
    ]


def response_length(count: int) -> int:
    """Length in bytes of a successful response carrying count registers."""
    return RESPONSE_HEADER_LENGTH + 2 * count + CRC_LENGTH


def parse_read_response(frame: bytes, slave_id: int, function_code: int, count: int) -> list[int]:
    """Check a read response and return its registers as unsigned 16-bit values."""
    if len(frame) < EXCEPTION_RESPONSE_LENGTH:
        raise ModbusError(f"Response of {len(frame)} bytes is too short: {frame.hex()}")
    if frame[-CRC_LENGTH:] != calculate_crc(frame[:-CRC_LENGTH]):
        raise ModbusError(f"Response checksum does not match: {frame.hex()}")
    if frame[0] != slave_id:
        raise ModbusError(f"Response from slave {frame[0]}, expected {slave_id}: {frame.hex()}")
    if frame[1] == function_code | 0x80:
        raise ModbusExceptionResponse(function_code, frame[2])
    if frame[1] != function_code:
        raise ModbusError(
            f"Response for function 0x{frame[1]:02x}, expected 0x{function_code:02x}: {frame.hex()}"
        )
    if frame[2] != 2 * count or len(frame) != response_length(count):
        raise ModbusError(
            f"Response carries {frame[2]} data bytes in {len(frame)} bytes, "
            f"expected {2 * count} for {count} registers: {frame.hex()}"
        )
    return list(struct.unpack(f">{count}H", frame[RESPONSE_HEADER_LENGTH:-CRC_LENGTH]))
