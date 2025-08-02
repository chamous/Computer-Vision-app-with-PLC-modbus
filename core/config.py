import platform
import os

IS_RASPBERRY_PI = platform.system() == 'Linux' and os.path.exists('/sys/firmware/devicetree/base/model')

class Config:
    COLORS = {
        'background': '#1A1A2E',  # Dark Blue-Violet
        'header': '#2C2C40',      # Darker Blue-Violet
        'accent': '#FF6B6B',      # Vibrant Coral
        'text': '#E0E0E0',        # Light Gray
        'warning': '#FFD166',     # Sunny Yellow
        'success': '#06D6A0'      # Medium Aquamarine
    }
    STEPPER_PINS = {
        'DIR': 23,  # GPIO23 (BCM) for direction pin
        'PUL': 18,  # GPIO18 (BCM) for pulse/step pin
        'ENA': 24   # GPIO24 (BCM) for enable pin
    }
    SERVO_CONFIG = {
        'PIN': 17,  # GPIO17 (BCM) for servo PWM
        'PWM_FREQ': 50  # PWM frequency in Hz
    }
    CANVAS_SIZE = (320, 240)
    PROCESSING_SIZE = (320, 240)
    DEFAULT_SETTINGS = {
        'distance': 0.6,
        'focus': 500,
        'lower_white': [0, 0, 200],  # HSV: [H, S, V] for white
        'upper_white': [180, 50, 255],
        'lower_black': [0, 0, 0],    # HSV: [H, S, V] for black
        'upper_black': [180, 255, 50],
        'alignment_tolerance': 0,
        'max_line_distance_pixels': 100, # New constant for scaling line distance
        'servo': {
            'initial_pos': 180.0,
            'action_pos': 10.0,
            'action_duration': 2.0
        },
        'stepper': {
            'steps_per_rev': 1000,
            'initial_pos': 20,
            'action_pos': 100,
            'step_delay': 0.005,
            'kp_stepper': 1.0, # Proportional gain for stepper tracking
            'default_search_offset': 50 # Default offset for continuous search when no object is detected
        }
    }
    # Define camera indices for dual cameras
    CAMERA_PATH_1 = 0  # Camera 1 at index 0
    CAMERA_PATH_2 = 2  # Camera 2 at index 2
    CONFIG_FILE = 'references_config.json'
    FPS_TARGET = 15
    WHITE_PIXEL_THRESHOLD = 500
