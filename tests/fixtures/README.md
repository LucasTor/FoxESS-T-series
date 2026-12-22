# Captured RS485 frames

These captures come from the test fixtures of
[SibrenVasse/Foxess-T-series-ESPHome-Home-Assistant](https://github.com/SibrenVasse/Foxess-T-series-ESPHome-Home-Assistant/tree/main/tests/fixtures),
which collected them from the Home Assistant community thread
[FoxESS inverter Modbus](https://community.home-assistant.io/t/foxess-inverter-modbus/459313).
The files are unmodified copies. The descriptions below are taken from that project's fixture README.

Each hexadecimal file contains one complete frame in wire order, including its checksum and footer.
All telemetry frames use the payload version 0 layout.

- `t-series-original-165.hex` joins the UART debug lines published by the original project author. The capture declares 152 payload bytes and preserves the checksum from the screenshot. [Original UART capture](https://community.home-assistant.io/t/foxess-inverter-modbus/459313/42)
- `t10-g3-original.hex` is a 245-byte capture with a published field breakdown. [Capture](https://community.home-assistant.io/t/foxess-inverter-modbus/459313/22) [Field breakdown](https://community.home-assistant.io/t/foxess-inverter-modbus/459313/24)
- `t10-g3-mqtt-firmware.hex` and `t10-g3-mqtt-telemetry.hex` are consecutive messages forwarded to MQTT: a device attribute frame (function code 0x01) followed by a telemetry frame. [MQTT captures](https://community.home-assistant.io/t/foxess-inverter-modbus/459313?page=2)
- `t10-g3-rs485-telemetry.hex` is a 245-byte RS485 sniffer capture with separately checked daily and lifetime energy values. [RS485 capture](https://community.home-assistant.io/t/foxess-inverter-modbus/459313/79) [Energy values](https://community.home-assistant.io/t/foxess-inverter-modbus/459313/80)
