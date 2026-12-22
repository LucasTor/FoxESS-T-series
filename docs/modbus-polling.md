# Modbus polling mode (experimental scaffold)

**Status: unfinished.** This mode connects, polls registers and shows that the inverter answers. It does not create the usual sensors, because the register map is not known yet. Do not use it on an inverter that works with the normal modes.

## Why it exists

The integration normally listens: the inverter broadcasts a status frame on RS485 by itself and the integration decodes it. Newer T10-G3 firmware (master version 1.58) is reported to stop broadcasting. It answers standard Modbus RTU requests instead:

| Setting | Reported value |
|---|---|
| Slave address | 1 |
| Serial settings | 9600 baud, 8 data bits, no parity, 1 stop bit |
| Read functions | 03 (holding registers) / 04 (input registers) |
| Live data | registers 39000–39159 |

These values come from user reports. None of them has been checked against an inverter by this project.

## What is implemented

- **Config flow**: a third connection type, "Modbus polling (experimental, newer firmware)". It asks for the transport (RS485 to TCP bridge, or serial port / ESPHome serial proxy) and then for the slave address, read function (3 or 4), first register, number of registers and poll interval. The defaults are slave 1, function 3, registers 39000–39159, every 10 seconds.
- **Request builder and response parser** in `helpers/modbus.py`. Requests get their CRC from the existing `calculate_crc`. Responses are checked for CRC, slave address, function code and length, and Modbus exception responses are recognised.
- **Polling reader** in `modbus_reader.py`. It reuses the connection handling of the passive reader, splits the range into requests of at most 125 registers (the protocol limit, so the default range takes two requests per poll), reconnects when the connection drops, and reopens a TCP connection after 30 failed polls in a row.
- **Register map module** in `modbus_registers.py`, with a decoder for 16-bit and 32-bit, signed and scaled values. **Every entry in the map is a placeholder** with a made-up key.
- **One placeholder sensor**, "Modbus Registers Read" (diagnostic): the number of registers the last poll returned. It drops to 0 after 5 minutes without an answer. Its attributes show the placeholder map entries, which mean nothing yet.
- The raw registers of every poll are written to the debug log in hexadecimal.

## What is missing

1. **The register map.** Nothing is known about which register holds which value, its scale or its sign. This is the blocker for everything below.
2. **Sensor mapping.** A Modbus entry gets none of the normal sensors (power, voltage, yield, …). Once the map exists, decoded registers should feed the same sensor keys as the broadcast frames so both modes share entities.
3. **Confirmation of the protocol details**: which of function 03 and 04 the inverter answers for the live block, whether one request may span the whole block, whether there are gaps in the range that return an exception, and how fast it may be polled.
4. **Testing against a real inverter.** Everything was tested with a simulated device only.
5. **A connection check in the config flow.** The flow checks that the bridge or serial port can be opened. It does not send a Modbus request, so a wrong slave address or a broadcast-only inverter is only visible afterwards (the placeholder sensor stays at unknown or 0).
6. **Options for a Modbus entry.** The options dialog still only offers the payload version, which this mode ignores. Changing the register range or interval means removing and re-adding the entry.
7. **Model and firmware detection**, to tell users which mode their inverter needs.
8. **Night behaviour.** An inverter that sleeps simply stops answering. Polls time out and are retried at the normal interval; whether the newer firmware keeps answering at night is not known.
9. Writing registers is out of scope. The reader only sends read requests.

## Notes for bridges

The requests are plain Modbus RTU frames, also over a TCP bridge (RTU over TCP). This is not Modbus TCP, which wraps requests in an MBAP header and drops the CRC. On an Elfin EW11, keep the serial protocol at `None` as for the passive mode, so the bytes pass through unchanged. Setting it to `Modbus` makes the EW11 translate between Modbus TCP and RTU, which this reader does not speak.

Only one program can poll the RS485 line through a bridge at a time. The flow refuses a second entry on a connection that is already configured.

## How to help

If you have firmware that no longer broadcasts:

1. Add the integration with the Modbus polling connection type.
2. Enable debug logging for the integration and wait for a few polls in daylight.
3. Open an issue with the "read … registers" log lines, your model and firmware versions, and the values the inverter's display or app showed at the same time. Readings taken at a few different power levels make it possible to match registers to values.

## Unconfirmed: power factor and reactive power in the broadcast frame

This concerns the passive mode and is recorded here so it is not lost. **It is not implemented.**

One fork of this integration reads power factor and reactive power from bytes 171–174 of the long (245-byte) broadcast frames, with a scale of 0.001. This has not been confirmed.

The public 245-byte captures (all in the payload version 0 layout) are at least consistent with such fields existing, 6 bytes earlier than the fork's offsets, which would match the 6-byte shift of payload version 1:

| Capture | Generation power (bytes 11–12) | Bytes 165–166 | Bytes 167–168 (signed) | Bytes 169–170 |
|---|---|---|---|---|
| T10-G3, forum post 22 | 6120 | 999 | −156 | 6122 |
| T10-G3, MQTT telemetry | 4361 | 999 | −132 | 4363 |
| T10-G3, RS485 sniffer | 1097 | 875 | 605 | 1253 |

Read as power factor × 1000, reactive power and apparent power, the three rows agree with each other (for example 1097 / 1253 = 0.875, and √(1097² + 605²) = 1253). That is an observation on three frames from one model, not a verification: the units, the sign convention and the offsets on other models and on payload version 1 are unknown.
