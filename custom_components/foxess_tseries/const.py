DOMAIN = "foxess_tseries"

CONF_CONNECTION_TYPE = "connection_type"
CONF_IP_ADDRESS = "ip_address"
CONF_PORT = "port"
CONF_SERIAL_PORT = "serial_port"
CONF_BAUDRATE = "baudrate"
CONF_PAYLOAD_VERSION = "payload_version"

CONNECTION_TYPE_TCP = "tcp"
CONNECTION_TYPE_SERIAL = "serial"
# Experimental: poll the inverter with Modbus RTU instead of listening for its
# frames. See docs/modbus-polling.md.
CONNECTION_TYPE_MODBUS = "modbus"

# Modbus polling runs over either of the two transports above.
CONF_MODBUS_TRANSPORT = "modbus_transport"
CONF_SLAVE_ID = "slave_id"
CONF_FUNCTION_CODE = "function_code"
CONF_REGISTER_START = "register_start"
CONF_REGISTER_COUNT = "register_count"
CONF_POLL_INTERVAL = "poll_interval"

DEFAULT_IP_ADDRESS = "192.168.0.129"
DEFAULT_PORT = 502
DEFAULT_BAUDRATE = 9600
DEFAULT_PAYLOAD_VERSION = 0

DEFAULT_SLAVE_ID = 1
DEFAULT_FUNCTION_CODE = 3
DEFAULT_REGISTER_START = 39000
DEFAULT_REGISTER_COUNT = 160
# Seconds between polls.
DEFAULT_POLL_INTERVAL = 10
