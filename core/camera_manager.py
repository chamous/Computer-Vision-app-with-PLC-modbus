import cv2
import logging
import time
from threading import Thread, Lock
from core.config import Config, IS_RASPBERRY_PI

class CameraManager:
    def __init__(self, device_index, focus=Config.DEFAULT_SETTINGS['focus']):
        self.device_index = device_index  # Use index (0 or 2) instead of device_path
        self.focus = focus
        self.cap = None
        self.running = False
        self.frame = None
        self.frame_lock = Lock()
        self.init_lock = Lock()
        self.capture_thread = None
        self.logger = logging.getLogger(__name__)
        # Camera properties
        self.frame_width = 640
        self.frame_height = 480
        self.fps = 30
        self.fourcc = cv2.VideoWriter_fourcc(*'MJPG')
        self._initialize_camera()

    def _initialize_camera(self):
        with self.init_lock:
            try:
                if self.cap is not None:
                    self.logger.debug(f"Releasing existing camera instance for index {self.device_index}")
                    self.cap.release()
                    self.cap = None
                    time.sleep(0.3)

                # Initialize camera at specified index
                self.logger.debug(f"Attempting to open camera at index {self.device_index}")
                if IS_RASPBERRY_PI:
                    self.cap = cv2.VideoCapture(self.device_index, cv2.CAP_V4L2)
                else:
                    self.cap = cv2.VideoCapture(self.device_index)

                if self.cap is None:
                    self.logger.error(f"cv2.VideoCapture returned None for index {self.device_index}")
                    self.running = False
                    return

                if not self.cap.isOpened():
                    self.logger.error(f"Failed to open camera at index {self.device_index}")
                    self.running = False
                    self.cap = None
                    return

                # Set camera properties
                self.cap.set(cv2.CAP_PROP_FOURCC, self.fourcc)
                self.cap.set(cv2.CAP_PROP_FRAME_WIDTH, self.frame_width)
                self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self.frame_height)
                self.cap.set(cv2.CAP_PROP_FPS, self.fps)

                # Verify properties
                width = int(self.cap.get(cv2.CAP_PROP_FRAME_WIDTH))
                height = int(self.cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
                fps = self.cap.get(cv2.CAP_PROP_FPS)
                self.logger.debug(f"Camera settings: width={width}, height={height}, fps={fps}")
                if width == 0 or height == 0:
                    self.logger.warning(f"Invalid resolution for index {self.device_index}, reinitializing")
                    self.cap.release()
                    self.cap = None
                    self.running = False
                    return

                # Update frame size based on actual settings
                self.frame_width = width
                self.frame_height = height
                if IS_RASPBERRY_PI:
                    self.set_focus(self.focus)

                self.running = True
                self.logger.info(f"Camera initialized at index {self.device_index} with resolution {width}x{height}")
                self.capture_thread = Thread(target=self._update_loop, daemon=True)
                self.capture_thread.start()

            except Exception as e:
                self.logger.error(f"Camera initialization failed for index {self.device_index}: {e}", exc_info=True)
                if self.cap is not None:
                    self.cap.release()
                    self.cap = None
                self.running = False

    def reinitialize(self):
        self.logger.info(f"Reinitializing camera at index {self.device_index}")
        self.release()
        time.sleep(0.5)
        self._initialize_camera()
        return self.running

    def _update_loop(self):
        self.logger.debug("Starting capture loop")
        while self.running:
            try:
                if self.cap is None or not self.cap.isOpened():
                    self.logger.warning("Camera not opened, stopping capture loop")
                    self.running = False
                    break
                ret, frame = self.cap.read()
                if not ret or frame is None or frame.size == 0:
                    self.logger.warning("Failed to capture frame")
                    time.sleep(0.01)
                    continue
                with self.frame_lock:
                    self.frame = frame.copy()
                time.sleep(0.01)
            except cv2.error as e:
                self.logger.error(f"OpenCV error in capture loop: {e}", exc_info=True)
                self.running = False
                break
            except Exception as e:
                self.logger.error(f"Error while capturing: {e}", exc_info=True)
                self.running = False
                break
        self.logger.debug("Camera loop stopped")
                
    def get_frame(self):
        with self.frame_lock:
            return self.frame.copy() if self.frame is not None and self.frame.size > 0 else None

    def set_focus(self, focus_value):
        try:
            # Apply focus setting regardless of platform
            if self.cap is not None and self.cap.isOpened():
                # Only attempt to disable autofocus if on Raspberry Pi, as it might not be supported elsewhere.
                if IS_RASPBERRY_PI:
                    self.cap.set(cv2.CAP_PROP_AUTOFOCUS, 0) # Disable autofocus
                
                self.cap.set(cv2.CAP_PROP_FOCUS, focus_value)
                self.logger.debug(f"Set focus to {focus_value}")
            self.focus = focus_value
        except Exception as e:
            self.logger.warning(f"Failed to set focus: {e}")

    def set_resolution(self, width, height):
        try:
            if self.cap is not None and self.cap.isOpened():
                self.cap.set(cv2.CAP_PROP_FRAME_WIDTH, width)
                self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
                actual_width = int(self.cap.get(cv2.CAP_PROP_FRAME_WIDTH))
                actual_height = int(self.cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
                if actual_width == width and actual_height == height:
                    self.frame_width = actual_width
                    self.frame_height = actual_height
                    self.logger.debug(f"Set resolution to {width}x{height}")
                else:
                    self.logger.warning(f"Could not set resolution {width}x{height}, using {actual_width}x{actual_height}")
            else:
                self.logger.warning("Camera not initialized, cannot set resolution")
                self.frame_width = width
                self.frame_height = height
        except Exception as e:
            self.logger.error(f"Could not set resolution: {e}", exc_info=True)

    def set_fps(self, fps):
        try:
            if self.cap is not None and self.cap.isOpened():
                self.cap.set(cv2.CAP_PROP_FPS, fps)
                self.fps = fps
                self.logger.debug(f"Set FPS to {fps}")
        except Exception as e:
            self.logger.error(f"Could not set FPS: {e}", exc_info=True)

    def set_fourcc(self, fourcc):
        try:
            if self.cap is not None and self.cap.isOpened():
                self.cap.set(cv2.CAP_PROP_FOURCC, fourcc)
                self.fourcc = fourcc
                self.logger.debug(f"Set FOURCC to {fourcc}")
        except Exception as e:
            self.logger.error(f"Failed to set FOURCC: {e}", exc_info=True)

    def release(self):
        with self.init_lock:
            self.running = False
            if self.capture_thread is not None:
                self.capture_thread.join(timeout=1.0)
                self.capture_thread = None
            if self.cap is not None:
                try:
                    self.cap.release()
                    self.logger.info(f"Camera at index {self.device_index} released")
                except Exception as e:
                    self.logger.error(f"Could not release camera: {e}", exc_info=True)
                self.cap = None
            with self.frame_lock:
                self.frame = None
            self.logger.debug("Camera resources released")