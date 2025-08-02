
import time
import logging
from core.modbus_manager import ModbusManager

# --- Configuration ---
PLC_IP_ADDRESS = "192.168.0.50"
PLC_PORT = 502
POLLING_INTERVAL_SECONDS = 1 
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(message)s',
)

def intercept_plc_data():
    """
    Connects to the PLC and continuously reads and prints the input data block.
    """
    logging.info(f"Attempting to connect to PLC at {PLC_IP_ADDRESS}:{PLC_PORT}")
    
    modbus_client = ModbusManager(host=PLC_IP_ADDRESS, port=PLC_PORT)

    if not modbus_client.connect():
        logging.error("Initial connection failed. The script will keep retrying.")
    
    try:
        logging.info("Starting to read data from PLC. Press Ctrl+C to stop.")
        while True:
            inputs = modbus_client.read_inputs()

            if inputs:
                logging.info("--- Data Received ---")
                print(f"  Reference Name: {inputs.get('reference', 'N/A')}")
                print(f"  Camera ID:      {inputs.get('cam_id', 'N/A')}")
                print(f"  Cycle Start:    {inputs.get('cycle_start', 'N/A')}")
                print(f"  Cycle End:      {inputs.get('cycle_end', 'N/A')}")
                print("-" * 23)
            else:
                logging.warning("Failed to read inputs. Check connection and PLC status.")

            time.sleep(POLLING_INTERVAL_SECONDS)

    except KeyboardInterrupt:
        logging.info("Script terminated by user.")
    except Exception as e:
        logging.error(f"An unexpected error occurred: {e}", exc_info=True)
    finally:
        logging.info("Disconnecting from PLC.")
        modbus_client.disconnect()

if __name__ == "__main__":
    intercept_plc_data()
