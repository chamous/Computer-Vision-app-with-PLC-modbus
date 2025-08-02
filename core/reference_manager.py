import json
import os
import logging
from threading import Lock

logger = logging.getLogger('ReferenceManager')

class ReferenceManager:
    def __init__(self, file_path="references_config.json"):
        self.file_path = os.path.join(os.path.dirname(__file__), file_path)
        self.references = {"cam1": {}, "cam2": {}}  # Default structure
        self.lock = Lock()
        self._initialize_references()
        logger.info(f"ReferenceManager initialized with file: {self.file_path}")

    def _initialize_references(self):
        """Initialize or load references from JSON file."""
        with self.lock:
            if os.path.exists(self.file_path) and os.stat(self.file_path).st_size > 0:
                try:
                    with open(self.file_path, 'r') as f:
                        data = json.load(f)
                        if not isinstance(data, dict):
                            raise ValueError("Invalid JSON format: expected dictionary")
                        # Ensure cam1 and cam2 keys exist
                        for cam_id in ['cam1', 'cam2']:
                            if cam_id not in data:
                                data[cam_id] = {}
                            elif not isinstance(data[cam_id], dict):
                                logger.warning(f"Invalid data for {cam_id}, resetting to empty")
                                data[cam_id] = {}
                        self.references = data
                        logger.info(f"Loaded {len(self.references['cam1'])} references for cam1, "
                                   f"{len(self.references['cam2'])} for cam2")
                except (json.JSONDecodeError, ValueError) as e:
                    logger.error(f"Failed to load or parse JSON file, reinitializing: {e}")
                    self._write_default_references()
                except Exception as e:
                    logger.error(f"Error loading references, reinitializing: {e}", exc_info=True)
                    self._write_default_references()
            else:
                logger.warning(f"References file {self.file_path} not found or empty, creating with default structure")
                self._write_default_references()

    def _write_default_references(self):
        """Write default references to the JSON file."""
        try:
            with open(self.file_path, 'w') as f:
                json.dump({"cam1": {}, "cam2": {}}, f, indent=4)
            self.references = {"cam1": {}, "cam2": {}}
            logger.info(f"Default references written to {self.file_path}")
        except Exception as e:
            logger.error(f"Failed to write default references: {e}", exc_info=True)

    def _save_references(self):
        """Save references to JSON file, preserving existing structure."""
        logger.debug(f"Attempting to save references to {self.file_path}")
        try:
            # Read existing file to avoid overwriting unrelated keys
            existing_data = {}
            if os.path.exists(self.file_path):
                try:
                    with open(self.file_path, 'r') as f:
                        existing_data = json.load(f)
                        if not isinstance(existing_data, dict):
                            logger.warning("Existing JSON is not a dictionary, overwriting")
                            existing_data = {"cam1": {}, "cam2": {}}
                except json.JSONDecodeError:
                    logger.warning("Existing JSON is corrupted, overwriting")
                    existing_data = {"cam1": {}, "cam2": {}}
            logger.debug(f"Existing data before update: {existing_data}")

            # Update only cam1 and cam2 references
            existing_data['cam1'] = self.references.get('cam1', {})
            existing_data['cam2'] = self.references.get('cam2', {})
            logger.debug(f"Data to be written: {existing_data}")

            with open(self.file_path, 'w') as f:
                json.dump(existing_data, f, indent=4)
            logger.debug(f"Successfully wrote references to {self.file_path}")
        except Exception as e:
            logger.error(f"Failed to save references: {e}", exc_info=True)
            return False
        return True

    def save_reference(self, name, cam_id, ref_data):
        """Save a reference for a specific camera."""
        try:
            if cam_id not in self.references:
                self.references[cam_id] = {}
            with self.lock:
                self.references[cam_id][name] = ref_data
                success = self._save_references()
                if success:
                    logger.info(f"Saved reference '{name}' for {cam_id}")
                else:
                    logger.error(f"Failed to save reference '{name}' for {cam_id}")
                return success
        except Exception as e:
            logger.error(f"Error saving reference '{name}': {e}", exc_info=True)
            return False

    def get_all_references(self):
        """Return all references."""
        with self.lock:
            return self.references

    def delete_reference(self, name, cam_id):
        """Delete a reference by name."""
        try:
            if cam_id not in self.references or name not in self.references[cam_id]:
                logger.warning(f"Reference '{name}' not found in {cam_id}")
                return False

            with self.lock:
                del self.references[cam_id][name]
                success = self._save_references()
                if success:
                    logger.info(f"Deleted reference '{name}' from {cam_id}")
                else:
                    logger.error(f"Failed to delete reference '{name}' from {cam_id}")
                return success
        except Exception as e:
            logger.error(f"Error deleting reference '{name}': {e}", exc_info=True)
            return False