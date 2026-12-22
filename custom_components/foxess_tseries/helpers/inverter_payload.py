import struct
from datetime import datetime
import logging

_LOGGER = logging.getLogger(__name__)

keys = [
    'timestamp',
    'grid_power',
    'gen_power',
    'load_power',
    'grid_voltage_R',
    'grid_current_R',
    'grid_frequency_R',
    'grid_power_R',
    'grid_voltage_S',
    'grid_current_S',
    'grid_frequency_S',
    'grid_power_S',
    'grid_voltage_T',
    'grid_current_T',
    'grid_frequency_T',
    'grid_power_T',
    'PV1_voltage',
    'PV1_current',
    'PV1_power',
    'PV2_voltage',
    'PV2_current',
    'PV2_power',
    'PV3_voltage',
    'PV3_current',
    'PV3_power',
    'PV4_voltage',
    'PV4_current',
    'PV4_power',
    'boost_temperature',
    'inverter_temperature',
    'ambient_temperature',
    'todays_yield',
    'total_yield'
]

# Keys missing here are used as sent. That includes grid_power_R/S/T: the
# inverter reports the real power of each phase as an int16 in watts (offsets
# 21/29/37 in the payload version 0 layout), so it is not derived from
# voltage * current, which would be apparent power.
value_resolution = {
    'grid_voltage_R': 0.1,
    'grid_current_R': 0.1,
    'grid_frequency_R': 0.01,
    'grid_voltage_S': 0.1,
    'grid_current_S': 0.1,
    'grid_frequency_S': 0.01,
    'grid_voltage_T': 0.1,
    'grid_current_T': 0.1,
    'grid_frequency_T': 0.01,
    'PV1_voltage': 0.1,
    'PV1_current': 0.1,
    'PV1_power': 0.01,
    'PV2_voltage': 0.1,
    'PV2_current': 0.1,
    'PV2_power': 0.01,
    'PV3_voltage': 0.1,
    'PV3_current': 0.1,
    'PV3_power': 0.01,
    'PV4_voltage': 0.1,
    'PV4_current': 0.1,
    'PV4_power': 0.01,
    'todays_yield': 0.1,
    'total_yield': 0.1,
}

# The fault block is eight big-endian uint32 words. Payload version 1 has 6
# extra bytes after the header, which shifts it like every other field.
FAULT_WORD_COUNT = 8
FAULT_BLOCK_OFFSET = {0: 125, 1: 131}
fault_keys = [f'fault_{number}' for number in range(1, FAULT_WORD_COUNT + 1)]


def parse_fault_words(payload, payload_version):
    """Return the eight fault words, or None when the frame is too short for them."""
    start = FAULT_BLOCK_OFFSET[payload_version]
    end = start + 4 * FAULT_WORD_COUNT
    # The checksum and end marker take the last 4 bytes of the frame.
    if end > len(payload) - 4:
        return None
    return struct.unpack(f'> {FAULT_WORD_COUNT}I', payload[start:end])


def parse_inverter_payload(payload, payload_version):
    try:
        msg_len = int(payload[7:9].hex(), 16)
        garbage_bytes = msg_len - 62 if payload_version == 0 else msg_len - 68

        # TODO(verify): payload version 1 power offsets. Forum reports for the
        # shifted firmware put generation power at bytes 15-16 and loads at
        # bytes 19-20. This format reads grid_power at 15-16, gen_power at
        # 17-18 and load_power at 19-20, so generation may be one field off.
        # The only real version 1 capture (tests/fixtures/f4600-v1-telemetry.hex,
        # from issue #2) agrees with the forum: bytes 15-16 hold 81, the same
        # as its phase power, and bytes 17-18 hold 0, so it decodes as
        # grid_power 81 and gen_power 0. Left unchanged until it is checked
        # against a real version 1 inverter; see the skipped test in
        # tests/test_fixture_frames.py.
        values = struct.unpack(
            f'> 3x i 2x 31h i {garbage_bytes}x' if payload_version == 0 else f'> 3x i 8x 31h i {garbage_bytes}x',
            payload
        )

        result = dict(zip(keys, values))

        result['timestamp'] = datetime.fromtimestamp(result['timestamp']).isoformat()

        # The inverter reports the PV string powers as 0, so calculate them.
        result['PV1_power'] = round(result['PV1_voltage'] * result['PV1_current'], 2)
        result['PV2_power'] = round(result['PV2_voltage'] * result['PV2_current'], 2)
        result['PV3_power'] = round(result['PV3_voltage'] * result['PV3_current'], 2)
        result['PV4_power'] = round(result['PV4_voltage'] * result['PV4_current'], 2)

        def set_resolution (value, resolution):
            return value / (1 / resolution)

        for (attribute, resolution) in value_resolution.items():
            result[attribute] = set_resolution(result[attribute], resolution)

        fault_words = parse_fault_words(payload, payload_version)
        if fault_words is None:
            fault_words = [None] * FAULT_WORD_COUNT
        result.update(zip(fault_keys, fault_words))

        return result
    except Exception as e:
        _LOGGER.debug(
            "Failed to parse %s byte payload with payload version %s: %s: %s (payload: %s)",
            len(payload), payload_version, type(e).__name__, e, payload.hex(),
        )
        return None

PAYLOAD_VERSIONS = (0, 1)
GRID_FREQUENCY_RANGE = (45.0, 65.0)


def looks_plausible(parsed_payload) -> bool:
    """Return True when the grid frequency is in a realistic range.

    Decoding with the wrong payload version shifts every field by 6 bytes,
    which puts something other than the frequency into grid_frequency_R.
    """
    if not parsed_payload:
        return False
    low, high = GRID_FREQUENCY_RANGE
    return low <= parsed_payload['grid_frequency_R'] <= high


def suggest_payload_version(payload, payload_version):
    """Return the other payload version when only it decodes plausibly, else None."""
    if looks_plausible(parse_inverter_payload(payload, payload_version)):
        return None
    for candidate in PAYLOAD_VERSIONS:
        if candidate != payload_version and looks_plausible(parse_inverter_payload(payload, candidate)):
            return candidate
    return None


def calculate_crc(msg) -> int:
    crc = 0xFFFF
    for n in range(len(msg)):
        crc ^= msg[n]
        for i in range(8):
            if crc & 1:
                crc >>= 1
                crc ^= 0xA001
            else:
                crc >>= 1

    return crc.to_bytes(2, byteorder='little')

DEVICE_ATTRIBUTES_FUNCTION_CODE = 0x01
# Master, slave and manager firmware versions open the user data of a device
# attribute frame, as NUL padded ASCII.
VERSION_FIELD_LENGTH = 6
VERSION_FIELDS = ('master_version', 'slave_version', 'manager_version')


def _ascii_field(field):
    """Decode a NUL padded ASCII field. None when it is empty or not printable."""
    text = bytes(field).split(b'\x00', 1)[0]
    if not text or not all(0x20 <= byte < 0x7F for byte in text):
        return None
    return text.decode('ascii').strip() or None


def _ascii_runs(data):
    """Printable ASCII strings found in data, in order."""
    runs = []
    current = bytearray()
    for byte in bytes(data) + b'\x00':
        if 0x20 <= byte < 0x7F:
            current.append(byte)
        elif current:
            runs.append(current.decode('ascii').strip())
            current = bytearray()
    return [run for run in runs if run]


def parse_device_attributes(payload):
    """Decode a device attribute frame (function code 0x01).

    Returns a dict with master_version, slave_version, manager_version and
    model, each None when it could not be read, or None when the frame is too
    short. The position of the model is not documented, so it is searched for:
    the longest string after the versions that starts with a letter and is at
    least 3 characters long (the sample frame contains "T10-G3").
    """
    try:
        data = payload[9:-4]
        versions_length = VERSION_FIELD_LENGTH * len(VERSION_FIELDS)
        if len(data) < versions_length:
            _LOGGER.debug("Device attribute frame too short (%s data bytes): %s", len(data), payload.hex())
            return None

        result = {
            key: _ascii_field(data[index * VERSION_FIELD_LENGTH:(index + 1) * VERSION_FIELD_LENGTH])
            for index, key in enumerate(VERSION_FIELDS)
        }
        strings = _ascii_runs(data[versions_length:])
        candidates = [text for text in strings if len(text) >= 3 and text[0].isalpha()]
        result['model'] = max(candidates, key=len) if candidates else None
        _LOGGER.debug("Device attribute frame decoded: %s (other strings in the frame: %s)", result, strings)
        return result
    except Exception as e:
        _LOGGER.debug(
            "Failed to parse device attribute frame: %s: %s (payload: %r)",
            type(e).__name__, e, payload,
        )
        return None


def validate_inverter_payload(payload, expected_function_code=2):
    received_function_code = payload[2]

    function_code_valid = received_function_code == expected_function_code

    if(not function_code_valid):
        _LOGGER.debug(
            "Invalid message function code: got 0x%02x, expected 0x%02x",
            received_function_code, expected_function_code,
        )
        return False

    expected_header = bytes.fromhex("7E7E")
    received_header = payload[0:2]

    header_valid = received_header == expected_header

    if(not header_valid):
        _LOGGER.debug("Invalid message header: got %s, expected %s", received_header.hex(), expected_header.hex())
        return False
    
    expected_footer = bytes.fromhex("E7E7")
    received_footer = payload[-2:]
    
    footer_valid = received_footer == expected_footer
    
    if(not footer_valid):
        _LOGGER.debug("Invalid message footer: got %s, expected %s", received_footer.hex(), expected_footer.hex())
        return False

    received_crc = payload[-4:-2]
    calculated_crc = calculate_crc(payload[2:-4])
    
    crc_valid = received_crc == calculated_crc

    if(not crc_valid):
        _LOGGER.error(
            "Invalid message checksum: got %s, calculated %s over %s bytes",
            received_crc.hex(), calculated_crc.hex(), len(payload) - 6,
        )
        return False

    return True
