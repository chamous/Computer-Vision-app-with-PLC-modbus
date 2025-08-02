import os # Ensure os is imported for path manipulation
import logging
import sys
from core.config import Config

# Configure logging
logging.basicConfig(
    level=logging.DEBUG,
    format='%(asctime)s [%(levelname)s] %(name)s: %(message)s',
    handlers=[
        logging.FileHandler(os.path.join(os.getcwd(), "app_dual_tkinter.log")),
        logging.StreamHandler(sys.stdout)
    ]
)
logger = logging.getLogger('ParallelLinesTkinterApp')

import tkinter as tk
from tkinter import ttk, simpledialog, colorchooser
import ttkbootstrap as tb
from ttkbootstrap.constants import *
from PIL import Image, ImageTk
import cv2
import numpy as np
import time
import threading
from threading import Lock, Thread
import uuid
import json
import queue


from core.camera_manager import CameraManager
from core.config import Config
from core.image_processor import ImageProcessor
from core.reference_manager import ReferenceManager
from core.modbus_manager import ModbusManager

class ScreenManager(tb.Frame):
    def __init__(self, master, *args, **kwargs):
        super().__init__(master, *args, **kwargs)
        self.master = master
        self.screens = {}
        self.current_screen = None
        self.grid_rowconfigure(0, weight=1)
        self.grid_columnconfigure(0, weight=1)

    def add_screen(self, name, screen_instance):
        self.screens[name] = screen_instance
        screen_instance.grid(row=0, column=0, sticky="nsew")
        screen_instance.grid_remove() # Hide initially

    def show_screen(self, name):
        if self.current_screen:
            self.current_screen.grid_remove()
        self.current_screen = self.screens[name]
        self.current_screen.grid()
        self.master.title(f"Dual Camera Parallel Lines Control - {name.replace('_', ' ').title()}")

class CameraView(tk.Canvas):
    def __init__(self, master, app_instance, cam_id, *args, **kwargs):
        super().__init__(master, *args, **kwargs, bg="black", highlightthickness=0)
        self.app = app_instance
        self.cam_id = cam_id
        self.image_on_canvas = None
        self.line1_id = None
        self.line2_id = None
        self.temp_line_id = None
        self.selection_box_id = None
        # self.current_photo = None # No longer needed here, stored in app.cameras
        self.bind("<Configure>", self.on_resize)
        self.bind("<Button-1>", lambda event: self.app.on_canvas_touch_down(self.cam_id, event))
        self.bind("<B1-Motion>", lambda event: self.app.on_canvas_touch_move(self.cam_id, event))
        self.bind("<ButtonRelease-1>", lambda event: self.app.on_canvas_touch_up(self.cam_id, event))

    def on_resize(self, event):
        # self.app.logger.debug(f"CameraView {self.cam_id} on_resize: size={self.winfo_width()}x{self.winfo_height()}")
        # Ensure last_valid_frame exists before trying to update image
        if self.cam_id in self.app.cameras and self.app.cameras[self.cam_id]['last_valid_frame'] is not None:
            self.update_image(self.app.cameras[self.cam_id]['last_valid_frame'])
        self.app._redraw_lines(self.cam_id)

    def update_image(self, frame):
        canvas_width = self.winfo_width()
        canvas_height = self.winfo_height()

        # self.app.logger.debug(f"CameraView {self.cam_id} update_image: Canvas dimensions: {canvas_width}x{canvas_height}")

        if frame is None or frame.size == 0 or canvas_width <= 0 or canvas_height <= 0:
            # self.app.logger.debug(f"CameraView {self.cam_id}: Skipping image update due to invalid frame or canvas dimensions ({canvas_width}x{canvas_height}).")
            return # Widget not yet rendered or has zero size

        # Calculate aspect ratios
        frame_aspect = frame.shape[1] / frame.shape[0] # width / height
        canvas_aspect = canvas_width / canvas_height

        if frame_aspect > canvas_aspect:
            # Frame is wider than canvas, fit by width
            new_width = canvas_width
            new_height = int(canvas_width / frame_aspect)
        else:
            # Frame is taller than canvas, fit by height
            new_height = canvas_height
            new_width = int(canvas_height * frame_aspect)

        # self.app.logger.debug(f"CameraView {self.cam_id} update_image: Calculated new dimensions: {new_width}x{new_height}")

        # Ensure new_width and new_height are positive before resizing
        if new_width <= 0 or new_height <= 0:
            # This can happen during rapid resizing, not necessarily an error
            self.app.logger.warning(f"CameraView {self.cam_id}: Calculated new dimensions are zero or negative ({new_width}x{new_height}). Skipping cv2.resize.")
            return

        # Resize frame to fit within canvas, maintaining aspect ratio
        resized_frame = cv2.resize(frame, (new_width, new_height), interpolation=cv2.INTER_AREA)
        # self.app.logger.debug(f"CameraView {self.cam_id} update_image: Resized frame shape: {resized_frame.shape}, mean pixel value: {resized_frame.mean():.2f}")

        # Convert to PhotoImage
        photo_image = self.app._frame_to_photoimage(resized_frame, self.cam_id) # Pass cam_id to store PhotoImage
        
        if photo_image is None:
            self.app.logger.warning(f"CameraView {self.cam_id}: _frame_to_photoimage returned None. Skipping image display.")
            return

        # Clear previous image and draw new one centered
        if self.image_on_canvas:
            self.delete(self.image_on_canvas)
        
        x_center = (canvas_width - new_width) / 2
        y_center = (canvas_height - new_height) / 2
        self.image_on_canvas = self.create_image(x_center, y_center, anchor="nw", image=photo_image)
        self.tag_lower(self.image_on_canvas) # Ensure image is behind lines
        # self.app.logger.debug(f"CameraView {self.cam_id}: Image created on canvas at ({x_center}, {y_center}) with size {new_width}x{new_height}.")

    def _canvas_to_frame_coords(self, canvas_coords):
        # Get current canvas dimensions
        canvas_width = self.winfo_width()
        canvas_height = self.winfo_height()

        if canvas_width <= 0 or canvas_height <= 0 or self.app.cameras[self.cam_id]['last_valid_frame'] is None:
            return None

        frame = self.app.cameras[self.cam_id]['last_valid_frame']
        frame_w, frame_h = frame.shape[1], frame.shape[0]

        frame_aspect = frame_w / frame_h
        canvas_aspect = canvas_width / canvas_height

        if frame_aspect > canvas_aspect:
            # Image fitted by width
            image_w = canvas_width
            image_h = int(canvas_width / frame_aspect)
        else:
            # Image taller than canvas, fit by height
            image_h = canvas_height
            image_w = int(canvas_height * frame_aspect)

        offset_x = (canvas_width - image_w) / 2
        offset_y = (canvas_height - image_h) / 2

        # Convert canvas coordinates to image coordinates (relative to the displayed image)
        img_x = canvas_coords[0] - offset_x
        img_y = canvas_coords[1] - offset_y

        # Check if click is within the image area
        if not (0 <= img_x <= image_w and 0 <= img_y <= image_h):
            return None

        # Scale image coordinates to original frame coordinates
        frame_x = int(img_x * (frame_w / image_w))
        frame_y = int(img_y * (frame_h / image_h))

        # self.app.logger.debug(f"{self.cam_id}: Canvas {canvas_coords} -> Frame ({frame_x}, {frame_y})")
        return frame_x, frame_y

    def _frame_to_canvas_coords(self, frame_coords):
        # Get current canvas dimensions
        canvas_width = self.winfo_width()
        canvas_height = self.winfo_height()

        if canvas_width <= 0 or canvas_height <= 0 or self.app.cameras[self.cam_id]['last_valid_frame'] is None:
            return 0, 0

        frame = self.app.cameras[self.cam_id]['last_valid_frame']
        frame_w, frame_h = frame.shape[1], frame.shape[0]

        frame_aspect = frame_w / frame_h
        canvas_aspect = canvas_width / canvas_height

        if frame_aspect > canvas_aspect:
            # Image fitted by width
            image_w = canvas_width
            image_h = int(canvas_width / frame_aspect)
        else:
            # Image fitted by height
            image_h = canvas_height
            image_w = int(canvas_height * frame_aspect)

        offset_x = (canvas_width - image_w) / 2
        offset_y = (canvas_height - image_h) / 2

        # Scale frame coordinates to image coordinates
        img_x = frame_coords[0] * (image_w / frame_w)
        img_y = frame_coords[1] * (image_h / frame_h)

        # Convert image coordinates to canvas coordinates
        canvas_x = offset_x + img_x
        canvas_y = offset_y + img_y

        # self.app.logger.debug(f"{self.cam_id}: Frame {frame_coords} -> Canvas ({canvas_x}, {canvas_y})")
        return canvas_x, canvas_y

    def draw_lines(self, line1_data, line2_data):
        self.delete("temp_line") # Still delete temp line as it's transient

        if self.image_on_canvas:
            self.tag_lower(self.image_on_canvas) # Ensure image is behind lines

        if line1_data:
            start_canvas = self._frame_to_canvas_coords(line1_data[0])
            end_canvas = self._frame_to_canvas_coords(line1_data[1])
            if self.line1_id:
                self.coords(self.line1_id, *start_canvas, *end_canvas)
            else:
                self.line1_id = self.create_line(*start_canvas, *end_canvas, fill="red", width=2, tags="line1")
        else:
            if self.line1_id:
                self.delete(self.line1_id)
                self.line1_id = None

        if line2_data:
            start_canvas = self._frame_to_canvas_coords(line2_data[0])
            end_canvas = self._frame_to_canvas_coords(line2_data[1])
            if self.line2_id:
                self.coords(self.line2_id, *start_canvas, *end_canvas)
            else:
                self.line2_id = self.create_line(*start_canvas, *end_canvas, fill="green", width=2, tags="line2")
        else:
            if self.line2_id:
                self.delete(self.line2_id)
                self.line2_id = None

class MainScreen(tb.Frame):
    def __init__(self, master, app_instance, *args, **kwargs):
        super().__init__(master, *args, **kwargs)
        self.app = app_instance
        self.configure(bootstyle="secondary")
        self.grid_rowconfigure(1, weight=1) # Main content area expands
        self.grid_columnconfigure(0, weight=1) # Main content area expands

        # Header
        header_frame = ttk.Frame(self, bootstyle="dark")
        header_frame.grid(row=0, column=0, columnspan=2, sticky="ew", pady=5, padx=5)
        header_frame.grid_columnconfigure(1, weight=1) # Label expands

        logo_image = Image.open("Hutchinson.png")
        logo_image.thumbnail((500, 500), Image.Resampling.LANCZOS)
        self.hutchinson_logo = ImageTk.PhotoImage(logo_image)
        ttk.Label(header_frame, image=self.hutchinson_logo).grid(row=0, column=0, padx=5, pady=5)
        ttk.Label(header_frame, text="HUTCHINSON - Controle de Marquage", font=("Helvetica", 24, "bold")).grid(row=0, column=1, padx=10)
        
        # Settings Button
        settings_button = ttk.Button(header_frame, text="⚙ Settings", command=self.app.show_settings_popup, bootstyle="info")
        settings_button.grid(row=0, column=2, padx=5, pady=5)

        # Theme Menu Button
        theme_button = ttk.Menubutton(header_frame, text="Themes", bootstyle="info")
        theme_button.grid(row=0, column=3, padx=5, pady=5)

        # Create the theme menu
        theme_menu = tk.Menu(theme_button, tearoff=0)
        theme_button["menu"] = theme_menu

        # Light Themes
        theme_menu.add_command(label="Light Themes", state="disabled")
        light_themes = ["cosmo", "flatly", "journal", "litera", "lumen", "minty", "pulse", "sandstone", "simplex", "yeti"]
        for theme in light_themes:
            theme_menu.add_command(label=theme.title(), command=lambda t=theme: self.app.change_theme(t))
        
        theme_menu.add_separator()

        # Dark Themes
        theme_menu.add_command(label="Dark Themes", state="disabled")
        dark_themes = ["cerulean", "cyborg", "darkly", "solar", "superhero", "vapor"]
        for theme in dark_themes:
            theme_menu.add_command(label=theme.title(), command=lambda t=theme: self.app.change_theme(t))

        # Main Content - Paned-like view using grid
        main_content_frame = ttk.Frame(self)
        main_content_frame.grid(row=1, column=0, sticky="nsew", padx=5, pady=5)
        main_content_frame.grid_columnconfigure(0, weight=1)
        main_content_frame.grid_columnconfigure(1, weight=1)
        main_content_frame.grid_rowconfigure(0, weight=1)

        # Camera 1 Area
        cam1_frame = ttk.Frame(main_content_frame, bootstyle="primary")
        cam1_frame.grid(row=0, column=0, sticky="nsew", padx=5, pady=5)
        cam1_frame.grid_rowconfigure(0, weight=1) # CameraView expands
        cam1_frame.grid_columnconfigure(0, weight=1)

        self.cam1_camera_view = CameraView(cam1_frame, self.app, "cam1")
        self.cam1_camera_view.grid(row=0, column=0, sticky="nsew", padx=5, pady=5)

        self.cam1_status_label = ttk.Label(cam1_frame, text="", bootstyle="light") # Initial text will be set by app
        self.cam1_status_label.grid(row=1, column=0, sticky="ew", pady=2)

        cam1_controls_frame = ttk.Frame(cam1_frame)
        cam1_controls_frame.grid(row=2, column=0, sticky="ew", pady=5, padx=5)
        cam1_controls_frame.grid_columnconfigure(0, weight=1)
        cam1_controls_frame.grid_columnconfigure(1, weight=1)
        cam1_controls_frame.grid_columnconfigure(2, weight=1)

        self.cam1_ref_menu_var = tk.StringVar(value="Select Reference")
        self.cam1_ref_menu = ttk.OptionMenu(cam1_controls_frame, self.cam1_ref_menu_var, "Select Reference", command=lambda value: self.app._load_ref('cam1', value))
        self.cam1_ref_menu.grid(row=0, column=0, sticky="ew", padx=2)

        self.cam1_start_button = ttk.Button(cam1_controls_frame, text="Start", command=lambda: self.app._toggle_cycle('cam1'), bootstyle="success", state=DISABLED)
        self.cam1_start_button.grid(row=0, column=1, sticky="ew", padx=2)

        self.cam1_cycle_label = ttk.Label(cam1_controls_frame, text="Cycles: 0", bootstyle="info") # Initial text will be set by app
        self.cam1_cycle_label.grid(row=0, column=2, sticky="ew", padx=2)

        # Camera 2 Area
        cam2_frame = ttk.Frame(main_content_frame, bootstyle="primary")
        cam2_frame.grid(row=0, column=1, sticky="nsew", padx=5, pady=5)
        cam2_frame.grid_rowconfigure(0, weight=1) # CameraView expands
        cam2_frame.grid_columnconfigure(0, weight=1)

        self.cam2_camera_view = CameraView(cam2_frame, self.app, "cam2")
        self.cam2_camera_view.grid(row=0, column=0, sticky="nsew", padx=5, pady=5)

        self.cam2_status_label = ttk.Label(cam2_frame, text="", bootstyle="light") # Initial text will be set by app
        self.cam2_status_label.grid(row=1, column=0, sticky="ew", pady=2)

        cam2_controls_frame = ttk.Frame(cam2_frame)
        cam2_controls_frame.grid(row=2, column=0, sticky="ew", pady=5, padx=5)
        cam2_controls_frame.grid_columnconfigure(0, weight=1)
        cam2_controls_frame.grid_columnconfigure(1, weight=1)
        cam2_controls_frame.grid_columnconfigure(2, weight=1)

        self.cam2_ref_menu_var = tk.StringVar(value="Select Reference")
        self.cam2_ref_menu = ttk.OptionMenu(cam2_controls_frame, self.cam2_ref_menu_var, "Select Reference", command=lambda value: self.app._load_ref('cam2', value))
        self.cam2_ref_menu.grid(row=0, column=0, sticky="ew", padx=2)

        self.cam2_start_button = ttk.Button(cam2_controls_frame, text="Start", command=lambda: self.app._toggle_cycle('cam2'), bootstyle="success", state=DISABLED)
        self.cam2_start_button.grid(row=0, column=1, sticky="ew", padx=2)

        self.cam2_cycle_label = ttk.Label(cam2_controls_frame, text="Cycles: 0", bootstyle="info") # Initial text will be set by app
        self.cam2_cycle_label.grid(row=0, column=2, sticky="ew", padx=2)

class DrawingScreen(tb.Frame):
    def __init__(self, master, app_instance, *args, **kwargs):
        super().__init__(master, *args, **kwargs)
        self.app = app_instance
        self.configure(bootstyle="primary")
        self.grid_rowconfigure(1, weight=1) # Drawing canvas expands
        self.grid_columnconfigure(1, weight=1) # Drawing canvas expands

        self.blinking_job = None # To store the after() job for blinking

        # Header
        header_frame = ttk.Frame(self, bootstyle="dark")
        header_frame.grid(row=0, column=0, columnspan=2, sticky="ew", pady=5, padx=5)
        header_frame.grid_columnconfigure(0, weight=1) # Title label expands

        self.drawing_title_label = ttk.Label(header_frame, text="CONFIGURING CAM: REFERENCE", font=("Helvetica", 20, "bold"))
        self.drawing_title_label.grid(row=0, column=0, sticky="w", padx=10)
        
        back_button = ttk.Button(header_frame, text="Back to Main", command=self.app.go_to_main_screen, bootstyle="info")
        back_button.grid(row=0, column=1, padx=5, pady=5)

        # Main Content
        self.main_content_frame = ttk.Frame(self) # Store this for CameraView recreation
        self.main_content_frame.grid(row=1, column=0, columnspan=2, sticky="nsew", padx=5, pady=5)
        self.main_content_frame.grid_columnconfigure(0, weight=0) # Controls column fixed width
        self.main_content_frame.grid_columnconfigure(1, weight=1) # Drawing canvas expands
        self.main_content_frame.grid_rowconfigure(0, weight=1)

        # Controls
        controls_frame = ttk.Frame(self.main_content_frame, bootstyle="secondary")
        controls_frame.grid(row=0, column=0, sticky="nsew", padx=5, pady=5)
        controls_frame.grid_columnconfigure(0, weight=1)

        self.drawing_status_label = ttk.Label(controls_frame, text="Click 'Select Color' then click on the video", wraplength=200)
        self.drawing_status_label.grid(row=0, column=0, pady=5, padx=5)

        self.select_color_button = ttk.Button(controls_frame, text="Select Color", command=lambda: self._set_camera_data('selecting_color', True))
        self.select_color_button.grid(row=1, column=0, pady=5, padx=5)
        self.select_color_button.grid(row=1, column=0, pady=5, padx=5)

        self.start_draw_button = ttk.Button(controls_frame, text="Start Draw Line", command=lambda: self._set_camera_data('drawing', True))
        self.start_draw_button.grid(row=2, column=0, pady=5, padx=5)

        ttk.Label(controls_frame, text='Line Distance').grid(row=3, column=0, pady=5, padx=5)
        self.distance_slider = ttk.Scale(controls_frame, from_=0.01, to=10.0, orient="horizontal", command=lambda val: self.app.on_distance(val, self.app.drawing_cam_id))
        self.distance_slider.grid(row=4, column=0, sticky="ew", padx=5)

        ttk.Label(controls_frame, text='Focus').grid(row=5, column=0, pady=5, padx=5)
        self.focus_slider = ttk.Scale(controls_frame, from_=0, to=1000, orient="horizontal", command=lambda val: self.app.on_focus(val, self.app.drawing_cam_id))
        self.focus_slider.grid(row=6, column=0, sticky="ew", padx=5)

        ttk.Label(controls_frame, text='Alignment Tolerance').grid(row=7, column=0, pady=5, padx=5)
        self.tolerance_slider = ttk.Scale(controls_frame, from_=5, to=50, orient="horizontal", command=lambda val: self.app.on_tolerance(val, self.app.drawing_cam_id))
        self.tolerance_slider.grid(row=8, column=0, sticky="ew", padx=5)

        # Action Buttons Grid
        action_buttons_frame = ttk.Frame(controls_frame)
        action_buttons_frame.grid(row=9, column=0, sticky="ew", pady=10, padx=5)
        action_buttons_frame.grid_columnconfigure(0, weight=1)
        action_buttons_frame.grid_columnconfigure(1, weight=1)

        ttk.Button(action_buttons_frame, text="Undo", command=lambda: self.app.undo_line(self.app.drawing_cam_id)).grid(row=0, column=0, sticky="ew", padx=2, pady=2)
        ttk.Button(action_buttons_frame, text="Redo", command=lambda: self.app.redo_line(self.app.drawing_cam_id)).grid(row=0, column=1, sticky="ew", padx=2, pady=2)
        self.save_reference_button = ttk.Button(action_buttons_frame, text="Save Reference", command=self.app.save_current_reference) # Changed to instance variable
        self.save_reference_button.grid(row=1, column=1, sticky="ew", padx=2, pady=2)
        ttk.Button(action_buttons_frame, text="Reset", command=lambda: self.app.reset_setup(self.app.drawing_cam_id)).grid(row=1, column=0, sticky="ew", padx=2, pady=2)

        # Drawing Canvas - Initialized with a placeholder cam_id, will be updated dynamically
        self.drawing_canvas = CameraView(self.main_content_frame, self.app, "placeholder_cam_id") 
        self.drawing_canvas.grid(row=0, column=1, sticky="nsew", padx=5, pady=5)

    def _set_camera_data(self, key, value):
        # Helper to set data in the dynamically selected camera's dictionary
        if self.app.drawing_cam_id and self.app.drawing_cam_id in self.app.cameras:
            self.app.cameras[self.app.drawing_cam_id][key] = value
            # Update drawing mode based on state change
            if key == 'selecting_color' and value == True:
                self.app.drawing_state = 'selecting_color'
                self._update_button_states()
            elif key == 'drawing' and value == True:
                self.app.drawing_state = 'drawing_lines'
                self._update_button_states()

    def update_title(self, title):
        self.drawing_title_label.config(text=title)

    def update_sliders(self, cam_data):
        self.distance_slider.set(cam_data['distance'])
        self.focus_slider.set(cam_data['focus'])
        self.tolerance_slider.set(cam_data['alignment_tolerance'])

    def _start_blinking(self, widget, style1, style2, interval=500):
        def toggle_style():
            current_style = widget.cget("state")
            if current_style == style1:
                widget.config(state=style2)
            else:
                widget.config(state=style1)
            self.blinking_job = self.app.after(interval, toggle_style)
        
        widget.config(state=style1) # Set initial style
        self.blinking_job = self.app.after(interval, toggle_style)

    def _stop_blinking(self, widget, final_style):
        if self.blinking_job:
            self.app.after_cancel(self.blinking_job)
            self.blinking_job = None
        widget.config(state=final_style)

    def _update_button_states(self):
        # Stop any ongoing blinking first
        self._stop_blinking(self.select_color_button, "secondary")
        self._stop_blinking(self.start_draw_button, "secondary")
        self._stop_blinking(self.save_reference_button, "secondary")

        # Disable all buttons by default
        self.select_color_button.config(state=DISABLED)
        self.start_draw_button.config(state=DISABLED)
        self.save_reference_button.config(state=DISABLED)

        if self.app.drawing_state == 'select_color':
            self.select_color_button.config(state=NORMAL)
            self._start_blinking(self.select_color_button, "primary", "info")
            self.drawing_status_label.config(text="Click 'Select Color' then click on the video")
        elif self.app.drawing_state == 'drawing_lines':
            self.start_draw_button.config(state=NORMAL)
            self._start_blinking(self.start_draw_button, "primary", "info")
            self.drawing_status_label.config(text="Draw the first line, then the second.")
        elif self.app.drawing_state == 'lines_drawn':
            self.save_reference_button.config(state=NORMAL, bootstyle="success")
            self.drawing_status_label.config(text="Lines drawn. Click 'Save Reference' to save.")
        else: # 'initial' state or other
            self.drawing_status_label.config(text="Start configuring a new reference.")

class NewRefPopup(tb.Toplevel):
    def __init__(self, master, app_instance, cam_id, *args, **kwargs):
        super().__init__(master, *args, **kwargs)
        self.app = app_instance
        self.cam_id = cam_id
        self.title('New Reference')
        self.geometry("400x150")
        self.transient(master) # Make it appear on top of the main window
        self.grab_set() # Make it modal

        main_frame = tb.Frame(self, padding=10)
        main_frame.pack(fill="both", expand=True)

        tb.Label(main_frame, text=f"Enter name for new {self.cam_id.upper()} reference:").pack(pady=5)
        self.new_ref_name_entry = tb.Entry(main_frame)
        self.new_ref_name_entry.pack(pady=5, fill="x", padx=10)

        button_frame = tb.Frame(main_frame)
        button_frame.pack(pady=10)
        tb.Button(button_frame, text="Create", bootstyle="success", command=self.create_ref).pack(side="left", padx=5)
        tb.Button(button_frame, text="Cancel", bootstyle="danger", command=self.destroy).pack(side="left", padx=5)

    def create_ref(self):
        ref_name = self.new_ref_name_entry.get()
        self.app.create_new_ref(self.cam_id, ref_name, self)

class SettingsPopup(tb.Toplevel):
    def __init__(self, master, app_instance, *args, **kwargs):
        super().__init__(master, *args, **kwargs)
        self.app = app_instance
        self.title('Settings')
        self.geometry("800x600")
        self.transient(master) # Make it appear on top of the main window
        self.grab_set() # Make it modal

        self.notebook = ttk.Notebook(self)
        self.notebook.pack(pady=10, padx=10, fill="both", expand=True)

        # Reference Management Tab
        ref_manage_frame = tb.Frame(self.notebook, padding=10)
        self.notebook.add(ref_manage_frame, text='Reference Management')
        ref_manage_frame.grid_columnconfigure(0, weight=1)
        ref_manage_frame.grid_columnconfigure(1, weight=1)

        # CAM 1 References
        cam1_ref_frame = tb.Frame(ref_manage_frame, bootstyle="primary")
        cam1_ref_frame.grid(row=0, column=0, sticky="nsew", padx=5, pady=5)
        cam1_ref_frame.grid_rowconfigure(1, weight=1)
        cam1_ref_frame.grid_columnconfigure(0, weight=1)

        ttk.Label(cam1_ref_frame, text='CAM 1 References', font=("Helvetica", 12, "bold")).grid(row=0, column=0, pady=5)
        
        self.ref_list_cam1 = tk.Listbox(cam1_ref_frame, height=10, selectmode=tk.SINGLE, exportselection=False)
        self.ref_list_cam1.grid(row=1, column=0, sticky="nsew", padx=5, pady=5)
        self.ref_list_cam1.bind('<<ListboxSelect>>', lambda event: self.app.select_reference('cam1', self.ref_list_cam1.get(self.ref_list_cam1.curselection())))

        cam1_ref_buttons = tb.Frame(cam1_ref_frame)
        cam1_ref_buttons.grid(row=2, column=0, sticky="ew", pady=5, padx=5)
        cam1_ref_buttons.grid_columnconfigure(0, weight=1)
        cam1_ref_buttons.grid_columnconfigure(1, weight=1)
        cam1_ref_buttons.grid_columnconfigure(2, weight=1)

        tb.Button(cam1_ref_buttons, text='New', command=lambda: self.app.create_new_ref_popup('cam1')).grid(row=0, column=0, sticky="ew", padx=2)
        tb.Button(cam1_ref_buttons, text='Edit', command=lambda: self.app.edit_ref('cam1', self)).grid(row=0, column=1, sticky="ew", padx=2)
        tb.Button(cam1_ref_buttons, text='Delete', command=lambda: self.app.delete_ref('cam1', self)).grid(row=0, column=2, sticky="ew", padx=2)

        self.after(100, self.populate_reference_lists)

    def populate_reference_lists(self):
        self.ref_list_cam1.delete(0, tk.END)
        for ref_name in sorted(list(self.app.references['cam1'].keys())):
            self.ref_list_cam1.insert(tk.END, ref_name)
        
        self.ref_list_cam2.delete(0, tk.END)
        for ref_name in sorted(list(self.app.references['cam2'].keys())):
            self.ref_list_cam2.insert(tk.END, ref_name)

        # Pre-select if a reference is already selected in the app
        if self.app.selected_ref_cam1:
            try:
                idx = list(sorted(self.app.references['cam1'].keys())).index(self.app.selected_ref_cam1)
                self.ref_list_cam1.selection_set(idx)
                self.ref_list_cam1.see(idx)
                # No need to change background color here, as select_reference will handle it
            except ValueError: pass
        if self.app.selected_ref_cam2:
            try:
                idx = list(sorted(self.app.references['cam2'].keys())).index(self.app.selected_ref_cam2)
                self.ref_list_cam2.selection_set(idx)
                self.ref_list_cam2.see(idx)
                # No need to change background color here, as select_reference will handle it
            except ValueError: pass

class ParallelLinesTkinterApp(tb.Window):
    def __init__(self):
        logger.info("Application starting up.") # Added early log
        try:
            with open('theme_config.json', 'r') as f:
                config = json.load(f)
                theme = config.get('theme', 'darkly')
        except (FileNotFoundError, json.JSONDecodeError):
            theme = 'darkly'

        super().__init__(themename=theme)
        self.title("HUTCHINSON - INDUS")
        self.attributes('-fullscreen', True)
        self.geometry("1200x800")
        self.logger = logger
        self.reference_manager = ReferenceManager()
        self.references = self.reference_manager.get_all_references()
        
        self.state_lock = Lock()

        # Queues for processed frames
        self.processed_frame_queue_cam1 = queue.Queue(maxsize=1)
        self.processed_frame_queue_cam2 = queue.Queue(maxsize=1)

        self._initialize_app_state()
        self._initialize_hardware()
        self._start_threads()

        self.screen_manager = ScreenManager(self)
        self.screen_manager.pack(fill="both", expand=True)

        # Initialize screens
        self.main_screen = MainScreen(self.screen_manager, self)
        self.drawing_screen = DrawingScreen(self.screen_manager, self)

        self.screen_manager.add_screen("main_screen", self.main_screen)
        self.screen_manager.add_screen("drawing_screen", self.drawing_screen)
        
        self.screen_manager.show_screen("main_screen")

        self.protocol("WM_DELETE_WINDOW", self.on_closing)
        self.after(100, self._post_build_init) # Schedule post-build init
        self.video_loop_id = self.after(50, self._video_loop) # ~20 FPS

    def change_theme(self, theme_name):
        self.style.theme_use(theme_name)
        with open('theme_config.json', 'w') as f:
            json.dump({'theme': theme_name}, f)

    def _initialize_app_state(self):
        self.stop_event = threading.Event()
        for cam_id in ['cam1', 'cam2']:
            if cam_id not in self.references:
                self.references[cam_id] = {}

        self.cameras = {
            'cam1': self._create_cam_data_dict('cam1'),
            'cam2': self._create_cam_data_dict('cam2')
        }
        
        self.drawing_ref_name = ""
        self.drawing_cam_id = ""
        self.selected_ref_cam1 = ""
        self.selected_ref_cam2 = ""
        self.drawing_state = 'initial' # New state variable for guided drawing
        self.current_popup = None # To hold reference to the currently open popup

        # Current PLC-driven state
        self.current_plc_cam_id = None
        self.current_plc_ref_name = None

        # PLC States
        self.PLC_STATE_WAIT_FOR_REF_CAM_ID = "WAIT_FOR_REF_CAM_ID"
        self.PLC_STATE_WAIT_FOR_START_CYCLE = "WAIT_FOR_START_CYCLE"
        self.PLC_STATE_DETECTING = "DETECTING"
        self.plc_state = self.PLC_STATE_WAIT_FOR_REF_CAM_ID # Initial PLC state

    def _create_cam_data_dict(self, cam_id):
        return {
            'current_ref': None, 'line1': None, 'line2': None,
            'distance': Config.DEFAULT_SETTINGS['distance'],
            'focus': Config.DEFAULT_SETTINGS['focus'],
            'lower_color': Config.DEFAULT_SETTINGS['lower_white'],
            'upper_color': Config.DEFAULT_SETTINGS['upper_white'],
            'alignment_tolerance': max(5, Config.DEFAULT_SETTINGS.get('alignment_tolerance', 5)),
            'drawing': False, 'selecting_color': False, 'selecting_region': False, 'selection_box': None,
            'color_selected': False,
            'line_start': None, 'temp_line': None,
            'undo_stack': [], 'redo_stack': [],
            'last_valid_frame': None, 'video_running': False,
            'detecting': False, 'cycle_count': 0,
            'invalid_frame_count': 0,
            'photo_image': None # To hold the PhotoImage object
        }

    def _initialize_hardware(self):
        try:
            self.camera_1 = CameraManager(Config.CAMERA_PATH_1, self.cameras['cam1']['focus'])
        except Exception as e:
            self.logger.error(f"cam1 initialization failed: {e}", exc_info=True)
            self.camera_1 = None

        try:
            self.camera_2 = CameraManager(Config.CAMERA_PATH_2, self.cameras['cam2']['focus'])
        except Exception as e:
            self.logger.error(f"cam2 initialization failed: {e}", exc_info=True)
            self.camera_2 = None
            
        self.processor_1 = ImageProcessor()
        self.processor_2 = ImageProcessor()
        self.modbus = ModbusManager()
        if not self.modbus.connect():
            self.logger.warning("Modbus connection failed, running in standalone mode")
            # self.show_popup("Warning", "Failed to connect to PLC via Modbus") # Popups will be implemented later

    def _start_threads(self):
        Thread(target=self._monitor_cameras, daemon=True).start()
        Thread(target=self._poll_modbus, daemon=True).start()
        # New threads for image processing
        Thread(target=self._process_camera_frames, args=('cam1', self.camera_1, self.processor_1, self.processed_frame_queue_cam1), daemon=True).start()
        Thread(target=self._process_camera_frames, args=('cam2', self.camera_2, self.processor_2, self.processed_frame_queue_cam2), daemon=True).start()

    def _release_hardware(self):
        if hasattr(self, 'camera_1') and self.camera_1: self.camera_1.release()
        if hasattr(self, 'camera_2') and self.camera_2: self.camera_2.release()
        if hasattr(self, 'modbus'): self.modbus.disconnect()

    def _post_build_init(self):
        # Populate reference menus after app is built and references are loaded
        self.main_screen.cam1_ref_menu["menu"].delete(0, "end")
        self.main_screen.cam1_ref_menu["menu"].add_command(label="Select Reference", command=lambda: self.main_screen.cam1_ref_menu_var.set("Select Reference"))
        for ref_name in sorted(list(self.references['cam1'].keys())):
            self.main_screen.cam1_ref_menu["menu"].add_command(label=ref_name, command=lambda name=ref_name: self.main_screen.cam1_ref_menu_var.set(name) or self._load_ref('cam1', name))
        self.main_screen.cam1_ref_menu_var.set("Select Reference")

        self.main_screen.cam2_ref_menu["menu"].delete(0, "end")
        self.main_screen.cam2_ref_menu["menu"].add_command(label="Select Reference", command=lambda: self.main_screen.cam2_ref_menu_var.set("Select Reference"))
        for ref_name in sorted(list(self.references['cam2'].keys())):
            self.main_screen.cam2_ref_menu["menu"].add_command(label=ref_name, command=lambda name=ref_name: self.main_screen.cam2_ref_menu_var.set(name) or self._load_ref('cam2', name))
        self.main_screen.cam2_ref_menu_var.set("Select Reference")

        # Set initial status texts and button texts
        self.main_screen.cam1_status_label.config(text="SELECT A REFERENCE FOR CAMERA 1")
        self.main_screen.cam2_status_label.config(text="SELECT A REFERENCE FOR CAMERA 2")
        self.main_screen.cam1_start_button.config(text="Start", state=DISABLED)
        self.main_screen.cam2_start_button.config(text="Start", state=DISABLED)
        self.main_screen.cam1_cycle_label.config(text=f"Cycles: {self.cameras['cam1']['cycle_count']}")
        self.main_screen.cam2_cycle_label.config(text=f"Cycles: {self.cameras['cam2']['cycle_count']}")

    def _process_camera_frames(self, cam_id, camera, processor, output_queue):
        logger.debug(f"Entering _process_camera_frames for {cam_id}") # Added
        last_applied_lower_color = None
        last_applied_upper_color = None

        while not self.stop_event.is_set():
            if camera is None or not camera.running:
                logger.debug(f"{cam_id}: Camera not running, waiting.") # Added
                time.sleep(0.1) # Wait a bit before retrying
                continue

            frame_acquisition_start = time.time() # Added
            frame = camera.get_frame()
            frame_acquisition_end = time.time() # Added
            if frame is None or frame.size == 0:
                logger.debug(f"{cam_id}: No valid frame from camera. Acquisition time: {frame_acquisition_end - frame_acquisition_start:.4f}s") # Added
                time.sleep(0.01) # Small delay if no frame
                continue
            logger.debug(f"{cam_id}: Frame acquired. Acquisition time: {frame_acquisition_end - frame_acquisition_start:.4f}s") # Added

            cam_data = self.cameras[cam_id]
            
            # Get a snapshot of relevant processing parameters
            current_line1 = cam_data['line1']
            current_line2 = cam_data['line2']
            current_distance = cam_data['distance']
            current_tolerance = cam_data['alignment_tolerance']
            current_lower_color = cam_data['lower_color']
            current_upper_color = cam_data['upper_color']
            
            # Only set thresholds if they have changed
            if current_lower_color != last_applied_lower_color or current_upper_color != last_applied_upper_color:
                processor.set_thresholds(current_lower_color, current_upper_color)
                last_applied_lower_color = current_lower_color
                last_applied_upper_color = current_upper_color
                logger.debug(f"{cam_id}: ImageProcessor thresholds updated to lower={current_lower_color}, upper={current_upper_color}")
            
            processed_frame = frame.copy()
            aligned = False
            processor_result = None

            try:
                # Only process if lines are defined
                if current_line1 and current_line2:
                    processing_start = time.time() # Added
                    processed_frame, aligned = processor.process(frame, current_line1, current_line2, current_distance, current_tolerance)
                    processing_end = time.time() # Added
                    processor_result = processor.result # Get the result dictionary from the processor
                    logger.debug(f"{cam_id}: Image processing time: {processing_end - processing_start:.4f}s") # Added
                
                # Put the raw frame, processed frame, aligned status, and processor result into the queue
                try:
                    output_queue.put_nowait((frame.copy(), processed_frame, aligned, processor_result))
                    logger.debug(f"{cam_id}: Frame put into output queue.") # Added
                except queue.Full:
                    logger.warning(f"{cam_id}: Output queue full, dropping oldest frame.") # Added
                    # If queue is full, it means the UI is not consuming frames fast enough.
                    # Just drop the oldest frame and put the new one.
                    try:
                        output_queue.get_nowait()
                    except queue.Empty:
                        pass # Should not happen if put_nowait failed
                    output_queue.put_nowait((frame.copy(), processed_frame, aligned, processor_result))
                    
            except Exception as e:
                logger.error(f"Error in _process_camera_frames for {cam_id}: {e}", exc_info=True)
            time.sleep(0.001) # Small delay to prevent 100% CPU usage
        logger.debug(f"Exiting _process_camera_frames for {cam_id}") # Added

    def _video_loop(self):
        logger.debug("Entering _video_loop") # Added
        main_screen = self.main_screen
        drawing_screen = self.drawing_screen

        for i, cam_id in enumerate(['cam1', 'cam2']):
            logger.debug(f"Processing cam_id: {cam_id}") # Added
            cam_data = self.cameras[cam_id]
            
            raw_frame_from_queue = None
            processed_frame = None
            aligned = False
            processor_result = None
            
            try:
                if cam_id == 'cam1':
                    raw_frame_from_queue, processed_frame, aligned, processor_result = self.processed_frame_queue_cam1.get_nowait()
                else:
                    raw_frame_from_queue, processed_frame, aligned, processor_result = self.processed_frame_queue_cam2.get_nowait()
                logger.debug(f"Got frame from queue for {cam_id}") # Added
                
                # Update last_valid_frame for coordinate conversions in CameraView
                cam_data['last_valid_frame'] = raw_frame_from_queue
                
            except queue.Empty:
                logger.debug(f"Queue empty for {cam_id}") # Added
                # No new processed frame, use the last valid raw frame if available
                if cam_data['last_valid_frame'] is not None:
                    processed_frame = cam_data['last_valid_frame'].copy()
                else:
                    logger.debug(f"{cam_id}: No frame available and no last valid frame. Skipping video update.") # Added
                    continue # No frame to display

            # Apply detection logic if active
            if self.screen_manager.current_screen == main_screen and cam_data['detecting']:
                logger.debug(f"Detection active for {cam_id}") # Added
                if aligned:
                    logger.debug(f"{cam_id}: Aligned, queuing Modbus signal") # Added
                    self.modbus.queue_write_outputs(1, 0.0) # int_value=1 for aligned, real_value=0.0
                    # Disable detection for this camera
                    cam_data['detecting'] = False
                    self.after(0, self._update_cycle_status, cam_id, False)
                elif processor_result and 'offset' in processor_result:
                    offset = processor_result['offset']
                    logger.debug(f"{cam_id}: Not aligned, offset={offset}, queuing Modbus commands")
                    
                    # Determine direction and pixel offset for Modbus
                    direction = 0
                    # Add a small deadzone to prevent jittering around 0
                    if offset > 2:
                        direction = -1 # Move left
                    elif offset < -2:
                        direction = 1  # Move right
                    
                    pixel_offset_val = abs(offset)
                    
                    self.modbus.queue_write_outputs(direction, pixel_offset_val)
                else: # Object not aligned, and no valid processor_result (e.g., pure white/black)
                    logger.debug(f"{cam_id}: No object detected or invalid result, continuing search with default offset.")
                    self.modbus.queue_write_outputs(0, 0.0) # Still send 0 to Modbus for movement

            # Update UI with the processed frame
            if self.screen_manager.current_screen == main_screen:
                logger.debug(f"Updating main screen UI for {cam_id}") # Added
                if cam_id == 'cam1':
                    main_screen.cam1_camera_view.update_image(processed_frame)
                    main_screen.cam1_camera_view.draw_lines(cam_data['line1'], cam_data['line2'])
                else:
                    main_screen.cam2_camera_view.update_image(processed_frame)
                    main_screen.cam2_camera_view.draw_lines(cam_data['line1'], cam_data['line2'])
            elif self.screen_manager.current_screen == drawing_screen and self.drawing_cam_id == cam_id:
                logger.debug(f"Updating drawing screen UI for {cam_id}") # Added
                drawing_screen.drawing_canvas.update_image(processed_frame)
                drawing_screen.drawing_canvas.draw_lines(cam_data['line1'], cam_data['line2'])

        logger.debug("Exiting _video_loop, rescheduling") # Added
        self.video_loop_id = self.after(50, self._video_loop) # Reschedule
        # Removed time.sleep(0.01) as it can block the Tkinter mainloop

    def _frame_to_photoimage(self, frame, cam_id):
        if frame is None or frame.size == 0:
            return None
        try:
            frame_rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            img = Image.fromarray(frame_rgb)
            # Store the PhotoImage directly in the cameras dictionary
            self.cameras[cam_id]['photo_image'] = ImageTk.PhotoImage(image=img)
            return self.cameras[cam_id]['photo_image']
        except Exception as e:
            self.logger.error(f"Could not convert frame to PhotoImage for {cam_id}: {e}")
            return None

    def on_closing(self):
        self.stop_event.set()
        self._release_hardware()
        self.logger.info("Application closed")
        self.destroy()

    def force_cycle_start(self, cam_id):
        """
        Forces a cycle start for the specified camera, simulating a PLC command or manual trigger.
        Requires a reference to be loaded for the camera.
        """
        if cam_id not in self.cameras:
            self.logger.error(f"Invalid camera ID: {cam_id}")
            return

        cam_data = self.cameras[cam_id]
        if not cam_data['current_ref']:
            self.logger.warning(f"Cannot force cycle start for {cam_id.upper()}: No reference selected.")
            self.show_popup("Warning", f"Cannot force cycle start for {cam_id.upper()}: No reference selected.")
            return

        if cam_data['detecting']:
            self.logger.info(f"Cycle for {cam_id.upper()} is already running.")
            return

        self.logger.info(f"Forcing cycle start for {cam_id.upper()}.")
        self._toggle_cycle(cam_id)

    def show_popup(self, title, message):
        # Destroy any existing popup before creating a new one
        if self.current_popup and self.current_popup.winfo_exists():
            self.current_popup.destroy()

        self.current_popup = tb.Toplevel(self)
        self.current_popup.title(title)
        self.current_popup.geometry("400x200")
        tb.Label(self.current_popup, text=message, bootstyle="info").pack(pady=20)
        
        def close_current_popup():
            # self.logger.debug(f"DEBUG: close_current_popup function called for {title}")
            if self.current_popup and self.current_popup.winfo_exists(): # Check if it still exists before destroying
                self.current_popup.destroy()
                self.current_popup = None # Clear reference

        tb.Button(self.current_popup, text="OK", command=close_current_popup).pack(pady=10)
        self.current_popup.transient(self)
        self.current_popup.grab_set()

    def show_settings_popup(self):
        password = simpledialog.askstring("Password", "Enter password:", show='*')
        if password == "admin":
            # Reload references from the JSON file every time settings is opened
            self.references = self.reference_manager.reload_references()
            self.logger.info("References have been reloaded from the configuration file.")

            self.settings_popup = SettingsPopup(self, self)
            # The populate_reference_lists is now called via self.after in the SettingsPopup init
            self.settings_popup.wait_window()
        else:
            self.show_popup("Error", "Incorrect password")

    def go_to_drawing_screen(self, name, cam_id, is_new):
        self.drawing_ref_name = name
        self.drawing_cam_id = cam_id # Set the drawing_cam_id here
        
        self._reset_reference_settings(cam_id)
        if not is_new:
            self._load_ref(cam_id, name)
            self.drawing_state = 'lines_drawn' # If editing existing, lines are already there
        else:
            self.drawing_state = 'select_color' # New reference, start with color selection

        # Re-initialize drawing_screen.drawing_canvas with the correct cam_id
        # This is a bit of a hack, ideally the CameraView would update its cam_id
        # but for now, recreating it ensures the correct cam_id is used for bindings
        self.drawing_screen.drawing_canvas.destroy()
        self.drawing_screen.drawing_canvas = CameraView(self.drawing_screen.main_content_frame, self, self.drawing_cam_id)
        self.drawing_screen.drawing_canvas.grid(row=0, column=1, sticky="nsew", padx=5, pady=5)

        self.screen_manager.show_screen("drawing_screen")
        self.drawing_screen.update_title(f"CONFIGURING {cam_id.upper()}: {name}")
        
        cam_data = self.cameras[cam_id]
        self.drawing_screen.update_sliders(cam_data)
        self.drawing_screen._update_button_states() # Update button states based on new mode
        
    def go_to_main_screen(self):
        self.screen_manager.show_screen("main_screen")
        self.drawing_cam_id = ""

    def _load_ref(self, cam_id, name):
        logger.debug(f"Attempting to load reference '{name}' for {cam_id}. Current references: {self.references[cam_id].keys()}")
        if name == "Select Reference" or name not in self.references[cam_id]:
            logger.warning(f"Invalid or 'Select Reference' name '{name}' for {cam_id}. Resetting settings.")
            self._reset_reference_settings(cam_id)
            return

        try:
            ref = self.references[cam_id][name]
            cam_data = self.cameras[cam_id]
            cam_data['line1'] = (tuple(map(int, ref['line1']['start'])), tuple(map(int, ref['line1']['end'])))
            if 'distance' in ref and ref['distance'] is not None:
                try:
                    cam_data['distance'] = float(ref['distance'])
                except (ValueError, TypeError):
                    self.logger.warning(f"Invalid 'distance' value in reference '{name}'. Using default.")
                    cam_data['distance'] = Config.DEFAULT_SETTINGS['distance']
            else:
                cam_data['distance'] = Config.DEFAULT_SETTINGS['distance']
            # Dynamically calculate line2 based on line1 and distance
            self._draw_second_line_at_distance(cam_id)
            cam_data['focus'] = int(float(ref.get('focus', Config.DEFAULT_SETTINGS['focus'])))
            camera = self.camera_1 if cam_id == 'cam1' else self.camera_2
            if camera:
                camera.set_focus(cam_data['focus'])
            cam_data['lower_color'] = list(map(int, ref.get('lower_color', Config.DEFAULT_SETTINGS['lower_white'])))
            cam_data['upper_color'] = list(map(int, ref.get('upper_color', Config.DEFAULT_SETTINGS['upper_white'])))
            processor = self.processor_1 if cam_id == 'cam1' else self.processor_2
            processor.set_thresholds(cam_data['lower_color'], cam_data['upper_color'])
            cam_data['alignment_tolerance'] = max(5, int(float(ref.get('alignment_tolerance', Config.DEFAULT_SETTINGS.get('alignment_tolerance', 5)))))
            cam_data['current_ref'] = name # Set the current reference name
            self.logger.info(f"{cam_id}: Loaded reference '{name}'")
            self._redraw_lines(cam_id) # Ensure lines are redrawn after loading
            # Enable the start button for this camera
            if cam_id == 'cam1':
                self.main_screen.cam1_start_button.config(state=NORMAL)
            else:
                self.main_screen.cam2_start_button.config(state=NORMAL)
        except Exception as e:
            self.logger.error(f"Error loading reference '{name}': {e}", exc_info=True)

    def _reset_reference_settings(self, cam_id):
        cam_data = self.cameras[cam_id]
        cam_data['current_ref'] = None # Explicitly clear the current reference
        cam_data['line1'] = None
        cam_data['line2'] = None
        cam_data['distance'] = Config.DEFAULT_SETTINGS['distance']
        cam_data['focus'] = Config.DEFAULT_SETTINGS['focus']
        cam_data['lower_color'] = Config.DEFAULT_SETTINGS['lower_white']
        cam_data['upper_color'] = Config.DEFAULT_SETTINGS['upper_white']
        cam_data['alignment_tolerance'] = max(5, Config.DEFAULT_SETTINGS.get('alignment_tolerance', 5))
        processor = self.processor_1 if cam_id == 'cam1' else self.processor_2
        processor.set_thresholds(cam_data['lower_color'], cam_data['upper_color'])
        self.logger.info(f"{cam_id}: Reference settings reset. Disabling start button.")
        if cam_id == 'cam1':
            self.main_screen.cam1_start_button.config(state=DISABLED)
            self.main_screen.cam1_ref_menu_var.set("Select Reference")
        else:
            self.main_screen.cam2_start_button.config(state=DISABLED)
            self.main_screen.cam1_ref_menu_var.set("Select Reference")
        self._redraw_lines(cam_id) # Clear lines on reset

    def _redraw_lines(self, cam_id):
        cam_data = self.cameras[cam_id]
        if self.screen_manager.current_screen == self.main_screen:
            if cam_id == 'cam1':
                self.main_screen.cam1_camera_view.update_image(processed_frame)
                self.main_screen.cam1_camera_view.draw_lines(cam_data['line1'], cam_data['line2'])
            else:
                self.main_screen.cam2_camera_view.update_image(processed_frame)
                self.main_screen.cam2_camera_view.draw_lines(cam_data['line1'], cam_data['line2'])
        elif self.screen_manager.current_screen == self.drawing_screen and self.drawing_cam_id == cam_id:
            self.drawing_screen.drawing_canvas.update_image(processed_frame)
            self.drawing_screen.drawing_canvas.draw_lines(cam_data['line1'], cam_data['line2'])

    def _draw_second_line_at_distance(self, cam_id):
        cam_data = self.cameras[cam_id]
        if not cam_data['line1']:
            return

        line1_start, line1_end = cam_data['line1']
        distance = cam_data['distance']

        # Calculate the vector of the first line
        dx = line1_end[0] - line1_start[0]
        dy = line1_end[1] - line1_start[1]

        # Calculate the perpendicular vector
        perp_dx = -dy
        perp_dy = dx

        # Normalize the perpendicular vector
        length = np.sqrt(perp_dx**2 + perp_dy**2)
        if length == 0:
            return

        norm_perp_dx = perp_dx / length
        norm_perp_dy = perp_dy / length

        scaled_distance = distance * Config.DEFAULT_SETTINGS['max_line_distance_pixels']

        # Calculate the start and end points of the second line
        line2_start = (int(line1_start[0] + norm_perp_dx * scaled_distance), int(line1_start[1] + norm_perp_dy * scaled_distance))
        line2_end = (int(line1_end[0] + norm_perp_dx * scaled_distance), int(line1_end[1] + norm_perp_dy * scaled_distance))

        cam_data['line2'] = (line2_start, line2_end)

    def _process_color_region(self, cam_id, frame, center_coords, _):
        try:
            # Define a 10x10 region around the center click
            region_size = 10
            x, y = center_coords
            
            # Define the ROI boundaries, ensuring they are within the frame dimensions
            roi_x = max(0, x - region_size // 2)
            roi_y = max(0, y - region_size // 2)
            roi_w = min(region_size, frame.shape[1] - roi_x)
            roi_h = min(region_size, frame.shape[0] - roi_y)

            if roi_w < 5 or roi_h < 5: # Ensure the ROI is still large enough
                self.logger.warning("Click point is too close to the edge to form a valid region.")
                self.after(0, self._reset_color_selection_state, cam_id)
                return

            # Extract the Region of Interest (ROI)
            roi = frame[roi_y:roi_y+roi_h, roi_x:roi_x+roi_w]
            hsv_roi = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)

            # Calculate the min and max for each channel
            h_min, s_min, v_min = np.min(hsv_roi, axis=(0, 1))
            h_max, s_max, v_max = np.max(hsv_roi, axis=(0, 1))

            # Add a fixed padding to the range for tolerance
            h_padding = 10
            s_padding = 25
            v_padding = 25

            lower_color = [
                int(max(0, h_min - h_padding)),
                int(max(0, s_min - s_padding)),
                int(max(0, v_min - v_padding))
            ]
            upper_color = [
                int(min(180, h_max + h_padding)),
                int(min(255, s_max + s_padding)),
                int(min(255, v_max + v_padding))
            ]
            
            # Special case for reds, which can wrap around the 0/180 hue boundary
            if h_min < h_padding or h_max > (180 - h_padding):
                self.logger.info("Red color detected, widening hue range to include wrap-around.")
                lower_color[0] = 0
                upper_color[0] = 180


            self.logger.info(f"ROI Min/Max (H,S,V): Min=({h_min},{s_min},{v_min}), Max=({h_max},{s_max},{v_max})")
            self.logger.info(f"Calculated Padded HSV Range: Lower={lower_color}, Upper={upper_color}")

            # Schedule update on the main thread and activate live preview
            self.after(0, self._update_color_thresholds_on_main_thread, cam_id, lower_color, upper_color)

        except Exception as e:
            self.logger.error(f"Error processing color region for {cam_id}: {e}", exc_info=True)
            self.after(0, self._reset_color_selection_state, cam_id)

    def _update_color_thresholds_on_main_thread(self, cam_id, lower_color, upper_color):
        cam_data = self.cameras[cam_id]
        cam_data['lower_color'] = lower_color
        cam_data['upper_color'] = upper_color
        cam_data['color_selected'] = True
        cam_data['selecting_color'] = False
        processor = self.processor_1 if cam_id == 'cam1' else self.processor_2
        processor.set_thresholds(cam_data['lower_color'], cam_data['upper_color'])
        self.drawing_state = 'drawing_lines'
        self.drawing_screen._update_button_states()
        #self.logger.debug(f"{cam_id}: Color selected: lower={cam_data['lower_color']}, upper={cam_data['upper_color']})

    def on_canvas_touch_down(self, cam_id, event):
        try:
            cam_data = self.cameras[cam_id]
            canvas_widget = None
            if self.screen_manager.current_screen == self.drawing_screen and self.drawing_cam_id == cam_id:
                canvas_widget = self.drawing_screen.drawing_canvas
            
            if not canvas_widget or cam_data['temp_line']:
                self.logger.warning("on_canvas_touch_down: canvas_widget not ready or temp_line exists")
                return
            
            with self.state_lock:
                coords = canvas_widget._canvas_to_frame_coords((event.x, event.y))
                if coords is None:
                    self.logger.warning("on_canvas_touch_down: could not convert canvas to frame coordinates")
                    return

                if cam_data['selecting_color']:
                    frame = cam_data['last_valid_frame']
                    if frame is not None:
                        # Offload color processing to a separate thread
                        Thread(target=self._process_color_region, args=(cam_id, frame.copy(), coords, coords), daemon=True).start()
                    else:
                        self.logger.warning("on_canvas_touch_down: No valid frame to select color from")
                elif cam_data['drawing']:
                    cam_data['line_start'] = (event.x, event.y)
                    color = "red" if not cam_data['line1'] else "green"
                    cam_data['temp_line'] = canvas_widget.create_line(event.x, event.y, event.x, event.y, fill=color, width=2, tags="temp_line")
        except Exception as e:
            self.logger.error(f"Error in on_canvas_touch_down: {e}", exc_info=True)

    def on_canvas_touch_move(self, cam_id, event):
        # self.logger.info(f"on_canvas_touch_move: cam_id={cam_id}, event=({event.x}, {event.y})")
        try:
            cam_data = self.cameras[cam_id]
            canvas_widget = None
            if self.screen_manager.current_screen == self.drawing_screen and self.drawing_cam_id == cam_id:
                canvas_widget = self.drawing_screen.drawing_canvas

            if not canvas_widget:
                return

            with self.state_lock:
                if cam_data['drawing'] and cam_data['line_start'] and cam_data['temp_line']:
                    canvas_widget.coords(cam_data['temp_line'], *cam_data['line_start'], event.x, event.y)
        except Exception as e:
            self.logger.error(f"Error in on_canvas_touch_move: {e}", exc_info=True)

    def on_canvas_touch_up(self, cam_id, event):
        # self.logger.info(f"on_canvas_touch_up: cam_id={cam_id}, event=({event.x}, {event.y})")
        try:
            cam_data = self.cameras[cam_id]
            canvas_widget = None
            if self.screen_manager.current_screen == self.drawing_screen and self.drawing_cam_id == cam_id:
                canvas_widget = self.drawing_screen.drawing_canvas

            if not canvas_widget:
                return

            with self.state_lock:
                if cam_data['drawing'] and cam_data['line_start']:
                    start_frame_coords = canvas_widget._canvas_to_frame_coords(cam_data['line_start'])
                    end_frame_coords = canvas_widget._canvas_to_frame_coords((event.x, event.y))
                    if start_frame_coords is None or end_frame_coords is None:
                        if cam_data['temp_line']:
                            canvas_widget.delete(cam_data['temp_line'])
                            cam_data['temp_line'] = None
                        cam_data['line_start'] = None
                        return

                    if not cam_data['line1']:
                        cam_data['undo_stack'].append(('line1', None))
                        cam_data['line1'] = (start_frame_coords, end_frame_coords)
                        self._draw_second_line_at_distance(cam_id)
                        self.drawing_state = 'lines_drawn'
                        self.after(0, self.drawing_screen._update_button_states)

                    if cam_data['temp_line']:
                        canvas_widget.delete(cam_data['temp_line'])
                        cam_data['temp_line'] = None
                    cam_data['line_start'] = None
                    self.after(0, self._redraw_lines, cam_id)
        except Exception as e:
            self.logger.error(f"Error in on_canvas_touch_up: {e}", exc_info=True)

    def _toggle_cycle(self, cam_id):
        logger.debug(f"_toggle_cycle for {cam_id} started.") # Added
        cam_data = self.cameras[cam_id]
        logger.debug(f"_toggle_cycle: cam_id={cam_id}, current_ref={cam_data['current_ref']}")
        if not cam_data['current_ref']:
            self.show_popup("Warning", f"No reference selected for {cam_id.upper()}.")
            logger.debug(f"_toggle_cycle for {cam_id} aborted: no reference selected.") # Added
            return
        cam_data['detecting'] = not cam_data['detecting']
        
        if cam_id == 'cam1':
            self.main_screen.cam1_start_button.config(text="Stop" if cam_data['detecting'] else "Start")
            self.main_screen.cam1_status_label.config(text=f"RUNNING: {cam_data['current_ref']}" if cam_data['detecting'] else f"LOADED: {cam_data['current_ref']}")
        else:
            self.main_screen.cam2_start_button.config(text="Stop" if cam_data['detecting'] else "Start")
            self.main_screen.cam2_status_label.config(text=f"RUNNING: {cam_data['current_ref']}" if cam_data['detecting'] else f"LOADED: {cam_data['current_ref']}")
        
        if not cam_data['detecting']:
            cam_data['cycle_count'] += 1
            if cam_id == 'cam1': self.main_screen.cam1_cycle_label.config(text=f"Cycles: {cam_data['cycle_count']}")
            else: self.main_screen.cam2_cycle_label.config(text=f"Cycles: {cam_data['cycle_count']}")
        logger.debug(f"_toggle_cycle for {cam_id} finished. Detecting: {cam_data['detecting']}") # Added

    def create_new_ref_popup(self, cam_id):
        popup = NewRefPopup(self, self, cam_id=cam_id)
        popup.wait_window()

    def create_new_ref(self, cam_id, ref_name, popup):
        if ref_name and ref_name not in self.references[cam_id]:
            if hasattr(self, 'settings_popup') and self.settings_popup.winfo_exists():
                self.settings_popup.destroy()
            popup.destroy()
            self.go_to_drawing_screen(ref_name, cam_id, is_new=True)
        else:
            self.show_popup("Error", f"Invalid or existing reference name: {ref_name}")

    def edit_ref(self, cam_id, settings_popup):
        ref_name = self.selected_ref_cam1 if cam_id == 'cam1' else self.selected_ref_cam2
        if ref_name:
            if hasattr(self, 'settings_popup') and self.settings_popup.winfo_exists():
                self.settings_popup.destroy()
            self.go_to_drawing_screen(ref_name, cam_id, is_new=False)
        else:
            self.show_popup("Warning", f"No reference selected for {cam_id.upper()}")

    def delete_ref(self, cam_id, settings_popup):
        ref_name = self.selected_ref_cam1 if cam_id == 'cam1' else self.selected_ref_cam2
        if ref_name:
            if self.reference_manager.delete_reference(ref_name, cam_id):
                self.references[cam_id].pop(ref_name, None)
                settings_popup.populate_reference_lists() # Update the listbox in the settings popup
                # Update main screen ref menu
                self.main_screen.cam1_ref_menu["menu"].delete(0, "end")
                self.main_screen.cam1_ref_menu["menu"].add_command(label="Select Reference", command=lambda: self.main_screen.cam1_ref_menu_var.set("Select Reference"))
                for r_name in sorted(list(self.references['cam1'].keys())):
                    self.main_screen.cam1_ref_menu["menu"].add_command(label=r_name, command=lambda name=r_name: self.main_screen.cam1_ref_menu_var.set(name) or self._load_ref('cam1', name))
                self.main_screen.cam1_ref_menu_var.set("Select Reference")

                self.main_screen.cam2_ref_menu["menu"].delete(0, "end")
                self.main_screen.cam2_ref_menu["menu"].add_command(label="Select Reference", command=lambda: self.main_screen.cam2_ref_menu_var.set("Select Reference"))
                for r_name in sorted(list(self.references['cam2'].keys())):
                    self.main_screen.cam2_ref_menu["menu"].add_command(label=r_name, command=lambda name=r_name: self.main_screen.cam2_ref_menu_var.set(name) or self._load_ref('cam2', name))
                self.main_screen.cam2_ref_menu_var.set("Select Reference")

                self.show_popup("Success", f"Reference '{ref_name}' deleted.")
                if cam_id == 'cam1': self.selected_ref_cam1 = ''
                else: self.selected_ref_cam2 = ''
            else:
                self.show_popup("Error", "Failed to delete reference '{ref_name}'.")
        else:
            self.show_popup("Warning", f"No reference selected for {cam_id.upper()}")

    def on_distance(self, value, cam_id):
        if self.drawing_cam_id:
            self.cameras[self.drawing_cam_id]['distance'] = float(value)
            self._draw_second_line_at_distance(self.drawing_cam_id)

    def on_focus(self, value, cam_id):
        if self.drawing_cam_id:
            self.cameras[self.drawing_cam_id]['focus'] = int(float(value))
            camera = self.camera_1 if self.drawing_cam_id == 'cam1' else self.camera_2
            if camera: camera.set_focus(int(float(value)))

    def on_tolerance(self, value, cam_id):
        if self.drawing_cam_id:
            self.cameras[self.drawing_cam_id]['alignment_tolerance'] = int(float(value))

    def undo_line(self, cam_id):
        with self.state_lock:
            cam_data = self.cameras[cam_id]
            if not cam_data['undo_stack']:
                return
            
            last_action = cam_data['undo_stack'].pop()
            action_type, old_line_data = last_action

            if action_type == 'line2':
                cam_data['redo_stack'].append(('line2', cam_data['line2']))
                cam_data['line2'] = None
            elif action_type == 'line1':
                cam_data['redo_stack'].append(('line1', cam_data['line1']))
                cam_data['line1'] = None
            
            self._redraw_lines(cam_id) # Will be called by CameraView's update method
            self.logger.info(f"{cam_id}: Undid last drawn line")
            # Update button states after undo
            if not cam_data['line1'] and not cam_data['line2']:
                self.drawing_state = 'select_color'
            elif cam_data['line1'] and not cam_data['line2']:
                self.drawing_state = 'drawing_lines'
            self.drawing_screen._update_button_states()

    def redo_line(self, cam_id):
        with self.state_lock:
            cam_data = self.cameras[cam_id]
            if not cam_data['redo_stack']:
                return
            
            last_undone_action = cam_data['redo_stack'].pop()
            action_type, line_data = last_undone_action

            if action_type == 'line1':
                cam_data['line1'] = line_data
            elif action_type == 'line2':
                cam_data['line2'] = line_data
            
            cam_data['undo_stack'].append((action_type, line_data))
            self._redraw_lines(cam_id) # Will be called by CameraView's update method
            self.logger.info(f"{cam_id}: Redid last undone line")
            # Update button states after redo
            if cam_data['line1'] and cam_data['line2']:
                self.drawing_state = 'lines_drawn'
            elif cam_data['line1'] and not cam_data['line2']:
                self.drawing_state = 'drawing_lines'
            self.drawing_screen._update_button_states()

    def reset_setup(self, cam_id):
        with self.state_lock:
            cam_data = self.cameras[cam_id]
            self._reset_reference_settings(cam_id)
            cam_data['color_selected'] = False
            cam_data['selecting_color'] = False # Should be false after reset
            cam_data['drawing'] = False
            cam_data['undo_stack'] = []
            cam_data['redo_stack'] = []
            self._redraw_lines(cam_id) # Will be called by CameraView's update method
            self.logger.info(f"{cam_id}: Setup reset")
            self.drawing_state = 'select_color' # Reset state after full reset
            self.drawing_screen._update_button_states()

    def save_current_reference(self):
        cam_id = self.drawing_cam_id
        name = self.drawing_ref_name
        cam_data = self.cameras[cam_id]
        if not all([cam_data['line1'], cam_data['line2'], cam_data['color_selected']]):
            self.show_popup("Warning", f"Select a color and draw both lines for {cam_id.upper()} before saving")
            return
        ref_data = {
            'line1': {'start': list(cam_data['line1'][0]), 'end': list(cam_data['line1'][1])},
            'distance': float(cam_data['distance']),
            'focus': int(float(cam_data['focus'])),
            'lower_color': list(map(int, cam_data['lower_color'])),
            'upper_color': list(map(int, cam_data['upper_color'])),
            'alignment_tolerance': int(float(cam_data['alignment_tolerance']))
        }
        if self.reference_manager.save_reference(name, cam_id, ref_data):
            self.references[cam_id][name] = ref_data
            self.show_popup("Success", f"Reference '{name}' saved.")
            
            # Reset both camera views on the main screen
            self._reset_reference_settings('cam1')
            self._reset_reference_settings('cam2')
            
            # Update the reference menus
            self._post_build_init()

            self.go_to_main_screen()
            self.drawing_state = 'initial' # Reset state after saving
        else:
            self.show_popup("Error", "Failed to save reference.")

    def select_reference(self, cam_id, ref_name):
        if cam_id == 'cam1':
            self.selected_ref_cam1 = ref_name
            listbox = self.settings_popup.ref_list_cam1
        else:
            self.selected_ref_cam2 = ref_name
            listbox = self.settings_popup.ref_list_cam2

        # Clear previous selections and apply new one
        listbox.selection_clear(0, tk.END)
        for i in range(listbox.size()):
            if listbox.get(i) == ref_name:
                listbox.selection_set(i)
                listbox.see(i)
                break

    def _poll_modbus(self):
        logger.debug("Entering optimized _poll_modbus loop")
        # Initialize these as instance variables if they don't exist
        if not hasattr(self, 'last_plc_ref_name'):
            self.last_plc_ref_name = None
        if not hasattr(self, 'last_plc_cam_id_num'):
            self.last_plc_cam_id_num = None

        last_cycle_start_signal = False # This is still local, as it's about rising edge detection within the loop
        last_cycle_end_signal = False   # This is still local, as it's about rising edge detection within the loop

        while not self.stop_event.is_set():
            try:
                if not self.modbus.connected:
                    logger.warning("Modbus not connected, attempting reconnection...")
                    if not self.modbus.connect():
                        time.sleep(1.0)
                        continue

                # Read the entire input block in one atomic operation
                plc_inputs = self.modbus.read_plc_input_block()

                if plc_inputs:
                    # Process cam_id and ref_name first, as they are less time-sensitive
                    current_plc_ref_name_read = ref_cam_inputs["reference"]
                    current_plc_cam_id_num_read = plc_inputs["cam_id"]
                    current_plc_cam_id_read = f"cam{current_plc_cam_id_num_read}"

                    self.current_plc_cam_id = current_plc_cam_id_read
                    self.current_plc_ref_name = current_plc_ref_name_read

                    if current_plc_ref_name_read != self.last_plc_ref_name or \
                       current_plc_cam_id_num_read != self.last_plc_cam_id_num:
                        if current_plc_cam_id_read in self.cameras and current_plc_ref_name_read in self.references.get(current_plc_cam_id_read, {}):
                            self.after(0, self._update_ref_from_plc, current_plc_cam_id_read, current_plc_ref_name_read)
                            self.plc_state = self.PLC_STATE_WAIT_FOR_START_CYCLE
                        else:
                            logger.error(f"PLC requested invalid ref '{current_plc_ref_name_read}' for {current_plc_cam_id_read}. Ignoring.")

                    self.last_plc_ref_name = current_plc_ref_name_read
                    self.last_plc_cam_id_num = current_plc_cam_id_num_read

                    # Now, handle the time-sensitive cycle signals from the same block read
                    start_cycle_signal = plc_inputs["start_cycle"]
                    end_cycle_signal = plc_inputs["end_cycle"]

                    if start_cycle_signal and not last_cycle_start_signal:
                        self.logger.info("PLC commanded CYCLE START")
                        if self.current_plc_cam_id and self.current_plc_ref_name:
                            self.cameras[self.current_plc_cam_id]["detecting"] = True
                            self.after(0, self._update_cycle_status, self.current_plc_cam_id, True)
                            self.plc_state = self.PLC_STATE_DETECTING
                        else:
                            self.logger.warning("PLC start signal received, but no valid ref/cam is loaded. Ignoring.")

                    if end_cycle_signal and not last_cycle_end_signal:
                        self.logger.info("PLC commanded CYCLE END. Stopping detection.")
                        active_cam = next((c_id for c_id, c_data in self.cameras.items() if c_data['detecting']), None)
                        if active_cam:
                            self.cameras[active_cam]['detecting'] = False
                            self.after(0, self._update_cycle_status, active_cam, False)
                        self.plc_state = self.PLC_STATE_WAIT_FOR_REF_CAM_ID

                    last_cycle_start_signal = start_cycle_signal
                    last_cycle_end_signal = end_cycle_signal

                # Process the write queue (prioritize writes)
                try:
                    # Block for a short time to wait for writes
                    direction, pixel_offset = self.modbus.write_queue.get(timeout=0.05) # Wait up to 50ms for a write
                    self.modbus._execute_write_outputs(direction, pixel_offset)
                    self.modbus.write_queue.task_done()
                    continue # Go back to the start of the loop to check queue again
                except queue.Empty:
                    pass # No writes in queue, proceed to read operations

            except Exception as e:
                logger.error(f"Modbus polling error: {e}", exc_info=True)
            
            time.sleep(0.1) # Main polling interval

    def _update_ref_from_plc(self, cam_id, ref_name):
        logger.debug(f"_update_ref_from_plc: Received cam_id={cam_id}, ref_name={ref_name}") # New log
        if cam_id == 'cam1':
            self.main_screen.cam1_ref_menu_var.set(ref_name)
        else:
            self.main_screen.cam2_ref_menu_var.set(ref_name)
        self._load_ref(cam_id, ref_name)
        self.logger.info(f"{cam_id}: Loaded reference '{ref_name}' from PLC")
        logger.debug(f"_update_ref_from_plc for {cam_id} finished.") # Added

    def _update_cycle_status(self, cam_id, is_running):
        logger.debug(f"_update_cycle_status for {cam_id} with running status {is_running} started.") # Added
        cam_data = self.cameras[cam_id]
        if is_running:
            if cam_id == 'cam1':
                self.main_screen.cam1_start_button.config(text="Stop", state=NORMAL)
                self.main_screen.cam1_status_label.config(text=f"RUNNING: {cam_data['current_ref']}")
            else:
                self.main_screen.cam2_start_button.config(text="Stop", state=NORMAL)
                self.main_screen.cam2_status_label.config(text=f"RUNNING: {cam_data['current_ref']}")
            self.logger.info(f"{cam_id}: Cycle started via PLC")
        else:
            if cam_id == 'cam1':
                self.main_screen.cam1_start_button.config(text="Start")
                cam_data['cycle_count'] += 1
                self.main_screen.cam1_cycle_label.config(text=f"Cycles: {cam_data['cycle_count']}")
                self.main_screen.cam1_status_label.config(text=f"LOADED: {cam_data['current_ref'] or 'No Reference'}")
            else:
                self.main_screen.cam2_start_button.config(text="Start")
                cam_data['cycle_count'] += 1
                self.main_screen.cam2_cycle_label.config(text=f"Cycles: {cam_data['cycle_count']}")
                self.main_screen.cam2_status_label.config(text=f"LOADED: {cam_data['current_ref'] or 'No Reference'}")
        logger.debug(f"_update_cycle_status for {cam_id} finished.") # Added

    def _monitor_cameras(self):
        logger.debug("Entering _monitor_cameras")
        while not self.stop_event.is_set():
            logger.debug("_monitor_cameras: Checking cameras (no state_lock acquired here).")
            for cam_id in ['cam1', 'cam2']:
                logger.debug(f"_monitor_cameras: Checking {cam_id}")
                camera = getattr(self, f"camera_{cam_id[-1]}")
                if camera is None:
                    logger.debug(f"{cam_id}: Camera object is None.")
                    self.after(0, self._update_camera_status, cam_id, "not available")
                    continue

                if not camera.running:
                    logger.warning(f"{cam_id} disconnected, attempting reconnection")
                    # camera.reinitialize() is internally thread-safe with its own init_lock
                    camera.reinitialize()
                    if camera.running:
                        logger.info(f"{cam_id} reconnected successfully")
                        self.after(0, self._update_camera_status, cam_id, "reconnected")
                    else:
                        logger.error(f"{cam_id} reconnection failed.")
                        self.after(0, self._update_camera_status, cam_id, "not responding")
            time.sleep(5.0)
        logger.debug("Exiting _monitor_cameras")

    def _update_camera_status(self, cam_id, status):
        logger.debug(f"_update_camera_status for {cam_id} with status {status} started.") # Added
        if cam_id == 'cam1':
            if status == "reconnected":
                self.main_screen.cam1_status_label.config(text=f"{'RUNNING' if self.cameras[cam_id]['detecting'] else 'LOADED'}: {self.cameras[cam_id]['current_ref'] or 'No Reference'}")
            else:
                self.main_screen.cam1_status_label.config(text=f"ERROR: {cam_id.upper()} {status}")
        else:
            if status == "reconnected":
                self.main_screen.cam2_status_label.config(text=f"{'RUNNING' if self.cameras[cam_id]['detecting'] else 'LOADED'}: {self.cameras[cam_id]['current_ref'] or 'No Reference'}")
            else:
                self.main_screen.cam2_status_label.config(text=f"ERROR: {cam_id.upper()} {status}")
        logger.debug(f"_update_camera_status for {cam_id} finished.") # Added

if __name__ == "__main__":
    app = ParallelLinesTkinterApp()
    app.mainloop()
