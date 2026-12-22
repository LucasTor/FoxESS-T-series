# Captured RS485 frames

Each hexadecimal file contains one complete frame in wire order, including its checksum and footer.

## From the Home Assistant community thread

These captures come from the test fixtures of
[SibrenVasse/Foxess-T-series-ESPHome-Home-Assistant](https://github.com/SibrenVasse/Foxess-T-series-ESPHome-Home-Assistant/tree/main/tests/fixtures),
which collected them from the Home Assistant community thread
[FoxESS inverter Modbus](https://community.home-assistant.io/t/foxess-inverter-modbus/459313).
The files are unmodified copies. The descriptions below are taken from that project's fixture README.

All telemetry frames in this group use the payload version 0 layout.

- `t-series-original-165.hex` joins the UART debug lines published by the original project author. The capture declares 152 payload bytes and preserves the checksum from the screenshot. [Original UART capture](https://community.home-assistant.io/t/foxess-inverter-modbus/459313/42)
- `t10-g3-original.hex` is a 245-byte capture with a published field breakdown. [Capture](https://community.home-assistant.io/t/foxess-inverter-modbus/459313/22) [Field breakdown](https://community.home-assistant.io/t/foxess-inverter-modbus/459313/24)
- `t10-g3-mqtt-firmware.hex` and `t10-g3-mqtt-telemetry.hex` are consecutive messages forwarded to MQTT: a device attribute frame (function code 0x01) followed by a telemetry frame. [MQTT captures](https://community.home-assistant.io/t/foxess-inverter-modbus/459313?page=2)
- `t10-g3-rs485-telemetry.hex` is a 245-byte RS485 sniffer capture with separately checked daily and lifetime energy values. [RS485 capture](https://community.home-assistant.io/t/foxess-inverter-modbus/459313/79) [Energy values](https://community.home-assistant.io/t/foxess-inverter-modbus/459313/80)

## From this repository's issues

Frames posted by users in this project's issue tracker, copied unmodified.

- `f4600-v0-telemetry.hex` is a 163-byte frame from an F4600 on firmware master 1.31 / slave 1.05 / manager 2.18, in the payload version 0 layout. [Issue #2](https://github.com/LucasTor/FoxESS-T-series/issues/2#issuecomment-1954245012)
- `f4600-v1-firmware.hex` and `f4600-v1-telemetry.hex` are from the same inverter after its update to master 1.73 / slave 1.06 / manager 2.46: a device attribute frame (function code 0x01) and a 251-byte telemetry frame in the payload version 1 layout. The owner reported 18 kWh generated that day. [Firmware frame](https://github.com/LucasTor/FoxESS-T-series/issues/2#issuecomment-1997935175) [Telemetry frame](https://github.com/LucasTor/FoxESS-T-series/issues/2#issuecomment-1997970082) [Decoded values](https://github.com/LucasTor/FoxESS-T-series/issues/2#issuecomment-1997990313)
- `siw200g-v0-telemetry.hex` is a 163-byte frame from a WEG SIW200G M050 W0 (firmware 1.45/1.05/2.24) on a 60 Hz grid, in the payload version 0 layout. It is the first frame in the debug log attached to [issue #13](https://github.com/LucasTor/FoxESS-T-series/issues/13); the decoded values are in [this comment](https://github.com/LucasTor/FoxESS-T-series/issues/13#issuecomment-6960741179).
