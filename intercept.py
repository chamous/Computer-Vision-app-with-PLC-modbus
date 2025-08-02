import logging
import time
from pymodbus.client import ModbusTcpClient
from pymodbus.exceptions import ConnectionException

# --- Configuration ---
PLC_IP_ADDRESS = "192.168.0.50"
PLC_PORT = 502  
POLLING_INTERVAL_SECONDS = 5

# Configure basic logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(message)s',
)

def listen_to_plc():
    """
    Continuously connects to the PLC and listens for data.
    """
    logging.info(f"Starting listener for PLC at {PLC_IP_ADDRESS}:{PLC_PORT}")
    logging.info("Press Ctrl+C to stop.")

    # Create a client instance. It will be reused.
    client = ModbusTcpClient(host=PLC_IP_ADDRESS, port=PLC_PORT)

    try:
        while True:
            # Check if the client is connected
            if not client.is_socket_open():
                logging.info("Attempting to connect to PLC...")
                try:
                    if not client.connect():
                        logging.warning("Connection failed. Retrying in a moment...")
                        time.sleep(POLLING_INTERVAL_SECONDS * 2) # Wait longer on failure
                        continue
                    logging.info("Connection successful.")
                except Exception as e:
                    logging.error(f"Connection attempt generated an error: {e}")
                    time.sleep(POLLING_INTERVAL_SECONDS * 2)
                    continue

            # If connected, attempt to read the data block (16 registers)
            try:
                # Read registers 40001-40016 (address 0, count 16)
                result = client.read_holding_registers(address=0, count=16)

                if result.isError():
                    logging.error(f"Modbus read error: {result}. Closing connection to reset.")
                    client.close()
                    continue

                # --- Decode the received data ---
                registers = result.registers
                
                # Decode reference name (registers 0-9, 20 chars)
                ref_name_bytes = b''
                for i in range(10):
                    high_byte = (registers[i] >> 8) & 0xFF
                    low_byte = registers[i] & 0xFF
                    ref_name_bytes += bytes([high_byte, low_byte])
                
                ref_name = ref_name_bytes.decode('ascii', errors='ignore').strip('\x00')

                # Extract other inputs
                cam_id = registers[10]
                cycle_end = bool(registers[11])
                cycle_start = bool(registers[12])
                
                # Display the decoded data
                print("--- PLC Data Received ---")
                print(f"  Reference Name: {ref_name if ref_name else ''}")
                print(f"  Camera ID:      {cam_id}")
                print(f"  Cycle Start:    {cycle_start}")
                print(f"  Cycle End:      {cycle_end}")
                print("-" * 27)

            except ConnectionException as e:
                logging.error(f"Connection lost: {e}. Attempting to reconnect...")
                client.close()
            except Exception as e:
                logging.error(f"An error occurred during read: {e}")
                client.close()

            # Wait for the polling interval
            time.sleep(POLLING_INTERVAL_SECONDS)

    except KeyboardInterrupt:
        logging.info("Listener stopped by user.")
    finally:
        if client.is_socket_open():
            client.close()
            logging.info("Connection closed.")

if __name__ == "__main__":
    listen_to_plc()