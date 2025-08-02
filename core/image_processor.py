import cv2
import numpy as np
import math
import logging
from threading import Lock
from .config import Config

logger = logging.getLogger('ImageProcessor')

class ImageProcessor:
    def __init__(self):
        self.lower_color = np.array(Config.DEFAULT_SETTINGS['lower_white'])
        self.upper_color = np.array(Config.DEFAULT_SETTINGS['upper_white'])
        self.lower_black = np.array(Config.DEFAULT_SETTINGS['lower_black'])
        self.upper_black = np.array(Config.DEFAULT_SETTINGS['upper_black'])
        self.result = None
        self.result_lock = Lock()
        self.line1 = None
        self.line2 = None

    def set_thresholds(self, lower_color, upper_color):
        self.lower_color = np.array([max(0, min(180, int(lower_color[0]))), 
                                   max(0, min(255, int(lower_color[1]))), 
                                   max(0, min(255, int(lower_color[2])))])
        self.upper_color = np.array([max(0, min(180, int(upper_color[0]))), 
                                   max(0, min(255, int(upper_color[1]))), 
                                   max(0, min(255, int(upper_color[2])))])
        logger.debug(f"Thresholds updated: Color=[{self.lower_color}, {self.upper_color}]")

    def process(self, frame, line1, line2, distance, alignment_tolerance):
        # --- PROFILING NOTE ---
        # This method is optimized to perform calculations on a downscaled frame
        # to improve performance, especially on resource-constrained devices.
        # ----------------------

        if not all([frame is not None, line1, line2]):
            logger.debug("Skipping process: missing frame or lines")
            return frame, False

        try:
            # Store original lines for get_angle and display
            self.line1 = line1
            self.line2 = line2

            # Get original and processing dimensions
            orig_h, orig_w = frame.shape[:2]
            proc_w, proc_h = Config.PROCESSING_SIZE
            
            # Create a copy for display
            display_frame = frame.copy()

            # Resize frame for processing to reduce computational load
            proc_frame = cv2.resize(frame, (proc_w, proc_h), interpolation=cv2.INTER_AREA)

            # Calculate scaling factors to map results back to the original frame size
            scale_x = orig_w / proc_w
            scale_y = orig_h / proc_h

            # Scale reference lines to processing coordinates
            proc_line1 = (
                (int(line1[0][0] / scale_x), int(line1[0][1] / scale_y)),
                (int(line1[1][0] / scale_x), int(line1[1][1] / scale_y))
            )
            proc_line2 = (
                (int(line2[0][0] / scale_x), int(line2[0][1] / scale_y)),
                (int(line2[1][0] / scale_x), int(line2[1][1] / scale_y))
            )

            # Draw original lines on the full-size display frame
            cv2.line(display_frame, line1[0], line1[1], (0, 0, 255), 1)  # Red line
            cv2.line(display_frame, line2[0], line2[1], (0, 255, 0), 1)  # Green line

            # --- Perform all processing on the smaller 'proc_frame' ---
            hsv = cv2.cvtColor(proc_frame, cv2.COLOR_BGR2HSV)
            mask = np.zeros(hsv.shape[:2], dtype=np.uint8)
            
            # Use scaled lines for the mask
            pts = np.array([proc_line1[0], proc_line1[1], proc_line2[1], proc_line2[0]], dtype=np.int32)
            cv2.fillPoly(mask, [pts], 255)
            
            color_mask = cv2.inRange(hsv, self.lower_color, self.upper_color)
            black_mask = cv2.inRange(hsv, self.lower_black, self.upper_black)
            masked_region = cv2.bitwise_and(color_mask, color_mask, mask=mask)
            contours, _ = cv2.findContours(masked_region, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            
            if not contours:
                logger.debug("No contours found for selected color")
                return display_frame, False

            largest_contour = max(contours, key=cv2.contourArea)
            area = cv2.contourArea(largest_contour)
            
            # Scale area threshold based on processing size
            min_area = (500 / (640 * 480)) * (proc_w * proc_h)
            if area <= min_area:
                logger.debug(f"Contour area {area} too small (threshold {min_area:.2f})")
                return display_frame, False

            # Check for black borders on the proc_frame
            x, y, w, h = cv2.boundingRect(largest_contour)
            y_start_exp = max(0, y - 10)
            y_end_exp = min(proc_frame.shape[0], y + h + 10)
            x_start_exp = max(0, x - 10)
            x_end_exp = min(proc_frame.shape[1], x + w + 10)

            if x_end_exp <= x_start_exp or y_end_exp <= y_start_exp:
                logger.debug("Expanded ROI is empty or invalid")
                return display_frame, False

            expanded_black_mask = black_mask[y_start_exp:y_end_exp, x_start_exp:x_end_exp]
            black_contours, _ = cv2.findContours(expanded_black_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            black_border_count = len(black_contours)
            if black_border_count < 0:
                logger.debug(f"Insufficient black borders: {black_border_count}")
                return display_frame, False

            # Center is in proc_frame coordinates
            center_x = x + w / 2
            center_y = y + h / 2
            center = (int(center_x), int(center_y))

            # --- Scale results back to display coordinates for visualization ---
            display_x = int(x * scale_x)
            display_y = int(y * scale_y)
            display_w = int(w * scale_x)
            display_h = int(h * scale_y)
            display_center = (int(center_x * scale_x), int(center_y * scale_y))

            # Draw results on the full-size display_frame
            cv2.rectangle(display_frame, (display_x, display_y), (display_x + display_w, display_y + display_h), (0, 255, 255), 1)  # Yellow rectangle
            cv2.circle(display_frame, display_center, 3, (255, 255, 255), -1)  # White center dot

            # Calculate distances and offset using proc_frame coordinates for precision
            dist_red = self._point_to_line(center, proc_line1)
            dist_green = self._point_to_line(center, proc_line2)
            midpoint = self._calculate_midpoint(proc_line1, proc_line2)
            dist_to_midpoint = self._distance_to_midpoint(center, midpoint)
            offset = center[0] - midpoint[0] # Offset in processing pixels

            # Scale alignment tolerance for comparison with offset
            scaled_alignment_tolerance = alignment_tolerance / scale_x
            aligned = abs(offset) <= scaled_alignment_tolerance

            # Draw arrow on display_frame if not aligned
            if not aligned:
                arrow_length = 50  # Pixels in display frame
                if offset > 0:  # Object right of midpoint
                    arrow_end = (display_center[0] - arrow_length, display_center[1])
                else:  # Object left of midpoint
                    arrow_end = (display_center[0] + arrow_length, display_center[1])
                cv2.arrowedLine(display_frame, display_center, arrow_end, (255, 0, 0), 2, tipLength=0.3)
                logger.debug(f"Drew arrow from {display_center} to {arrow_end} for servo direction")

            line_distance = self._line_to_line_distance(proc_line1, proc_line2)

            # Store results, scaling pixel-based values back to original frame dimensions
            result = {
                'center': display_center,
                'rect': (display_x, display_y, display_w, display_h),
                'dist_red': dist_red * scale_y,
                'dist_green': dist_green * scale_y,
                'dist_to_midpoint': dist_to_midpoint * scale_x,
                'line_distance': line_distance * scale_x,
                'aligned': aligned,
                'offset': offset * scale_x # Scale offset for consumers
            }
            with self.result_lock:
                self.result = result
            logger.debug(f"Processed frame: center={center}, area={area}, black_borders={black_border_count}, "
                        f"dist_red={dist_red:.2f}, dist_green={dist_green:.2f}, line_distance={line_distance:.2f}, "
                        f"aligned={aligned}")
            return display_frame, aligned
        except Exception as e:
            logger.error(f"Image processing error: {e}", exc_info=True)
            return frame, False

    def get_angle(self, frame):
        try:
            if self.line1 is None or self.line2 is None:
                logger.debug("Cannot compute angle: one or both lines not set")
                return None

            # Calculate vectors for the reference lines
            vec1 = np.array(self.line1[1]) - np.array(self.line1[0])
            vec2 = np.array(self.line2[1]) - np.array(self.line2[0])

            # Compute angle using dot product
            norm1 = np.linalg.norm(vec1)
            norm2 = np.linalg.norm(vec2)
            if norm1 < 1e-6 or norm2 < 1e-6:
                logger.debug("Cannot compute angle: zero or near-zero vector length")
                return None

            cos_theta = np.dot(vec1, vec2) / (norm1 * norm2)
            cos_theta = np.clip(cos_theta, -1.0, 1.0)  # Avoid floating-point errors
            angle = np.arccos(cos_theta) * 180 / np.pi  # Convert to degrees

            logger.debug(f"Computed angle between reference lines: {angle:.2f}°")
            return angle
        except Exception as e:
            logger.error(f"Error computing angle: {e}", exc_info=True)
            return None

    def check_color_presence(self, frame, line1, line2):
        try:
            # Get original and processing dimensions
            orig_h, orig_w = frame.shape[:2]
            proc_w, proc_h = Config.PROCESSING_SIZE

            # Resize frame for processing
            proc_frame = cv2.resize(frame, (proc_w, proc_h), interpolation=cv2.INTER_AREA)

            # Calculate scaling factors
            scale_x = orig_w / proc_w
            scale_y = orig_h / proc_h

            # Scale reference lines to processing coordinates
            proc_line1 = (
                (int(line1[0][0] / scale_x), int(line1[0][1] / scale_y)),
                (int(line1[1][0] / scale_x), int(line1[1][1] / scale_y))
            )
            proc_line2 = (
                (int(line2[0][0] / scale_x), int(line2[0][1] / scale_y)),
                (int(line2[1][0] / scale_x), int(line2[1][1] / scale_y))
            )

            hsv = cv2.cvtColor(proc_frame, cv2.COLOR_BGR2HSV)
            mask = np.zeros(hsv.shape[:2], dtype=np.uint8)
            pts = np.array([proc_line1[0], proc_line1[1], proc_line2[1], proc_line2[0]], dtype=np.int32)
            cv2.fillPoly(mask, [pts], 255)
            color_mask = cv2.inRange(hsv, self.lower_color, self.upper_color)
            black_mask = cv2.inRange(hsv, self.lower_black, self.upper_black)
            masked_region = cv2.bitwise_and(color_mask, color_mask, mask=mask)
            contours, _ = cv2.findContours(masked_region, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            if not contours:
                return False
            largest_contour = max(contours, key=cv2.contourArea)
            area = cv2.contourArea(largest_contour)

            # Scale area threshold
            min_area = (500 / (640 * 480)) * (proc_w * proc_h)
            if area <= min_area:
                return False

            x, y, w, h = cv2.boundingRect(largest_contour)
            y_start_exp = max(0, y - 10)
            y_end_exp = min(proc_frame.shape[0], y + h + 10)
            x_start_exp = max(0, x - 10)
            x_end_exp = min(proc_frame.shape[1], x + w + 10)

            if x_end_exp <= x_start_exp or y_end_exp <= y_start_exp:
                return False

            expanded_black_mask = black_mask[y_start_exp:y_end_exp, x_start_exp:x_end_exp]
            black_contours, _ = cv2.findContours(expanded_black_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            black_border_count = len(black_contours)
            if black_border_count < 3:
                return False
            
            # Scale pixel threshold
            scaled_threshold = (Config.WHITE_PIXEL_THRESHOLD / (640 * 480)) * (proc_w * proc_h)
            color_pixels = cv2.countNonZero(masked_region)
            is_present = color_pixels > scaled_threshold
            logger.debug(f"Color presence check: {color_pixels} pixels, threshold={scaled_threshold:.2f}, detected={is_present}, black_borders={black_border_count}")
            return is_present
        except Exception as e:
            logger.error(f"Color presence check error: {e}", exc_info=True)
            return False

    @staticmethod
    def _point_to_line(point, line):
        (x1, y1), (x2, y2) = line
        x0, y0 = point
        numerator = abs((y2 - y1) * x0 - (x2 - x1) * y0 + x2 * y1 - y2 * x1)
        denominator = math.hypot(y2 - y1, x2 - x1)
        return numerator / denominator if denominator >= 1e-6 else float('inf')

    @staticmethod
    def _calculate_midpoint(line1, line2):
        (x1, y1), (x2, y2) = line1
        (x3, y3), (x4, y4) = line2
        mid_x = (x1 + x2 + x3 + x4) / 4
        mid_y = (y1 + y2 + y3 + y4) / 4
        return (int(mid_x), int(mid_y))

    @staticmethod
    def _distance_to_midpoint(point, midpoint):
        px, py = point
        mx, my = midpoint
        return math.hypot(px - mx, py - my)  # Use Euclidean distance for accuracy

    @staticmethod
    def _line_to_line_distance(line1, line2):
        # Calculate average distance between midpoints of the lines
        mid1 = ((line1[0][0] + line1[1][0]) / 2, (line1[0][1] + line1[1][1]) / 2)
        mid2 = ((line2[0][0] + line2[1][0]) / 2, (line2[0][1] + line2[1][1]) / 2)
        return math.hypot(mid2[0] - mid1[0], mid2[1] - mid1[1])

    @staticmethod
    def clamp_xy(v, max_v): return max(0, min(max_v, int(v)))

    @staticmethod
    def compute_parallel(line, distance, height):
        (x1, y1), (x2, y2) = line
        dx, dy = x2 - x1, y2 - y1
        length = math.hypot(dx, dy)
        if length < 1e-6:
            return line
        nx = -dy / length
        ny = dx / length
        dist_abs = distance * height
        return (
            (ImageProcessor.clamp_xy(int(x1 + nx * dist_abs), Config.CAMERA_RESOLUTION[0]), 
             ImageProcessor.clamp_xy(int(y1 + ny * dist_abs), Config.CAMERA_RESOLUTION[1])),
            (ImageProcessor.clamp_xy(int(x2 + nx * dist_abs), Config.CAMERA_RESOLUTION[0]), 
             ImageProcessor.clamp_xy(int(y2 + ny * dist_abs), Config.CAMERA_RESOLUTION[1]))
        )