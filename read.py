

import logging
import time
from core.modbus_manager import ModbusManager

def read_all_registers(modbus_manager, start_address, end_address):
    """Reads holding registers from start_address to end_address."""
    registers = {}
    for address in range(start_address, end_address + 1):
        try:
            if not modbus_manager.connected:
                if not modbus_manager.connect():
                    modbus_manager.logger.error(f"Failed to connect to PLC to read address {address}")
                    break
            
            # Read one holding register at a time
            result = modbus_manager.client.read_holding_registers(address=address, count=1)
            
            if result.isError():
                modbus_manager.logger.warning(f"Error reading register {address}: {result}")
                modbus_manager.connected = False # Mark as disconnected to force reconnect
            else:
                registers[address] = result.registers[0]
                modbus_manager.logger.info(f"Register {address}: {registers[address]}")
        except Exception as e:
            modbus_manager.logger.error(f"Exception while reading register {address}: {e}", exc_info=True)
            modbus_manager.connected = False # Mark as disconnected to force reconnect
            time.sleep(0.5) # Small delay before retrying connection
    return registers

def main():
    modbus = ModbusManager(host="192.168.0.50", port=502, timeout=15)
    
    # Configure logging for this script
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s [%(levelname)s] %(name)s: %(message)s',
        handlers=[
            logging.StreamHandler()
        ]
    )

    try:
        if modbus.connect():
            logging.info("Connected to Modbus PLC. Reading all registers...")
            # Define the range of registers to read. Adjust as needed.
            # Based on existing methods, registers 0-22 are used. Let's read up to 100 for a broader view.
            all_registers = read_all_registers(modbus, 0, 100)
            
            logging.info("\n--- All Read Registers ---")
            if all_registers:
                for address, value in all_registers.items():
                    logging.info(f"Address {address}: {value}")
            else:
                logging.info("No registers were read or an error occurred.")
        else:
            logging.error("Failed to connect to Modbus PLC.")
            
    except KeyboardInterrupt:
        logging.info("Script terminated by user.")
    finally:
        modbus.cleanup()
        logging.info("Modbus connection closed.")

if __name__ == "__main__":
    main()

