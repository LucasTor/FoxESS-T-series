DOMAIN = "foxess_tseries"

CONF_CONNECTION_TYPE = "connection_type"
CONF_IP_ADDRESS = "ip_address"
CONF_PORT = "port"
CONF_SERIAL_PORT = "serial_port"
CONF_BAUDRATE = "baudrate"
CONF_PAYLOAD_VERSION = "payload_version"
CONF_UNAVAILABLE_WHEN_ASLEEP = "unavailable_when_asleep"

CONNECTION_TYPE_TCP = "tcp"
CONNECTION_TYPE_SERIAL = "serial"

DEFAULT_IP_ADDRESS = "192.168.0.129"
DEFAULT_PORT = 502
DEFAULT_BAUDRATE = 9600
DEFAULT_PAYLOAD_VERSION = 0
# Off: live values are set to 0 while the inverter sleeps. On: they become unavailable.
DEFAULT_UNAVAILABLE_WHEN_ASLEEP = False
