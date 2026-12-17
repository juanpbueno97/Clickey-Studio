"""
Clickey Studio - Suite de Producción para Tutoriales & Teleprompter
===================================================================
Aplicación de escritorio para Windows diseñada para grabar tutoriales,
demostraciones de software y presentaciones en pantalla.

Módulos integrados:
1. Grabación de Pantalla & Lupa (x2): Captura MP4 H.264 (24 FPS) de pantalla
   completa o región personalizada con soporte de Pausa/Reanudación en la
   misma pista, más lupa de visor fijo (x2) activable en vivo y arrastrable.
2. Teleprompter: Ventana flotante con soporte Markdown, diapositivas múltiples
   reordenables con animación estilo Chrome y renombrables con doble clic,
   autoscroll y transiciones suaves.
3. Mouse & Focus Clicker: Registro de clics/scroll, ondas visuales alrededor
   del cursor y puntero ampliado.
4. Teclas (Show Keys): Renderizado en vivo de pulsaciones, combinaciones y
   cola de historial configurable.
5. Hotkeys & Presets: Configuración centralizada de atajos de teclado y
   guardado/carga rápida de perfiles.
"""

import os
import re
import sys
import copy
import json
import time
import ctypes
import threading
import subprocess
from datetime import datetime
import tkinter as tk
from tkinter import colorchooser, ttk, messagebox, simpledialog
from pynput import keyboard, mouse

# Dependencias opcionales para grabación de video y lupa en tiempo real
try:
    import mss
    import numpy as np
    import imageio_ffmpeg
    HAS_RECORDER_LIBS = True
except ImportError:
    HAS_RECORDER_LIBS = False

try:
    from PIL import Image, ImageTk, ImageDraw
    HAS_PIL = True
except ImportError:
    HAS_PIL = False

user32 = ctypes.windll.user32

# Identificador único para que Windows muestre el ícono propio en la barra de tareas
try:
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("clickey.studio.app.1")
except Exception:
    pass


def resource_path(relative_path):
    """Obtiene la ruta absoluta de un recurso (compatible con desarrollo y PyInstaller)."""
    if hasattr(sys, "_MEIPASS"):
        return os.path.join(sys._MEIPASS, relative_path)
    return os.path.join(os.path.abspath("."), relative_path)


def get_presets_file_path():
    """Devuelve la ruta persistente para guardar los presets junto al ejecutable/script."""
    if getattr(sys, "frozen", False):
        base_dir = os.path.dirname(sys.executable)
    else:
        base_dir = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base_dir, "clickey_presets.json")


# Soporte Per-Monitor DPI Aware para pantallas Full HD / 2K / 4K
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    user32.SetProcessDPIAware()

# Constantes Win32 API
WDA_EXCLUDEFROMCAPTURE = 0x00000011

# Paleta de colores centralizada (Catppuccin Mocha Refined)
THEME = {
    "bg_main": "#161622",
    "bg_card": "#1e1e2e",
    "bg_input": "#2a2b3d",
    "bg_hover": "#36384f",
    "border": "#313244",
    "text_primary": "#cdd6f4",
    "text_secondary": "#9399b2",
    "text_disabled": "#585b70",
    "accent_blue": "#89b4fa",
    "accent_green": "#a6e3a1",
    "accent_yellow": "#f9e2af",
    "accent_red": "#f38ba8",
    "accent_purple": "#cba6f7",
    "dark_ink": "#11111b",
}

DEFAULT_TEMPLATE = """# Título Principal
## Subtítulo de sección
- Punto clave 1
- Texto en *cursiva*
- Texto en **negrita**"""

DEFAULT_HOTKEYS = {
    "rec_toggle": "",
    "rec_pause": "Shift+P",
    "zoom_toggle": "Shift+L",
    "slide_prev": "Ctrl+Left",
    "slide_next": "Ctrl+Right",
}

HOTKEY_LABELS = {
    "rec_toggle": ("Iniciar / Detener grabación", "Inicia o finaliza la captura de video MP4."),
    "rec_pause": ("Pausar / Reanudar grabación", "Pausa y continúa la grabación en la misma pista."),
    "zoom_toggle": ("Activar / Desactivar Lupa x2", "Enciende o apaga la lupa flotante en vivo."),
    "slide_prev": ("Diapositiva anterior (Teleprompter)", "Retrocede a la diapositiva anterior del guion."),
    "slide_next": ("Siguiente diapositiva (Teleprompter)", "Avanza a la siguiente diapositiva del guion."),
}


class POINT(ctypes.Structure):
    """Estructura Win32 para obtener coordenadas (X, Y) del cursor."""
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


class ToolTip:
    """
    Ventana emergente flotante (hover) con retardo suave y ajuste automático
    a los bordes del monitor para describir herramientas y controles.
    """

    def __init__(self, widget, text, delay_ms=420):
        self.widget = widget
        self.text = text
        self.delay_ms = delay_ms
        self.tip_window = None
        self.after_id = None

        self.widget.bind("<Enter>", self.schedule_show, add="+")
        self.widget.bind("<Leave>", self.hide, add="+")
        self.widget.bind("<ButtonPress>", self.hide, add="+")

    def schedule_show(self, event=None):
        self.cancel_schedule()
        self.after_id = self.widget.after(self.delay_ms, self.show)

    def cancel_schedule(self):
        if self.after_id:
            try:
                self.widget.after_cancel(self.after_id)
            except Exception:
                pass
            self.after_id = None

    def show(self):
        if self.tip_window or not self.widget.winfo_exists():
            return

        x = self.widget.winfo_rootx() + 14
        y = self.widget.winfo_rooty() + self.widget.winfo_height() + 6

        self.tip_window = tk.Toplevel(self.widget)
        self.tip_window.wm_overrideredirect(True)
        self.tip_window.wm_attributes("-topmost", True)

        frame = tk.Frame(
            self.tip_window,
            bg="#11111b",
            highlightbackground=THEME["accent_blue"],
            highlightthickness=1,
            padx=9,
            pady=5
        )
        frame.pack()

        lbl = tk.Label(
            frame,
            text=self.text,
            justify="left",
            wraplength=260,
            bg="#11111b",
            fg=THEME["text_primary"],
            font=("Segoe UI", 8)
        )
        lbl.pack()

        self.tip_window.update_idletasks()
        tip_w = self.tip_window.winfo_width()
        tip_h = self.tip_window.winfo_height()
        scr_w = self.widget.winfo_screenwidth()
        scr_h = self.widget.winfo_screenheight()

        if x + tip_w > scr_w - 10:
            x = max(10, scr_w - tip_w - 10)
        if y + tip_h > scr_h - 10:
            y = max(10, self.widget.winfo_rooty() - tip_h - 6)

        self.tip_window.wm_geometry(f"+{x}+{y}")

    def hide(self, event=None):
        self.cancel_schedule()
        if self.tip_window:
            try:
                self.tip_window.destroy()
            except Exception:
                pass
            self.tip_window = None


class ClickeyStudioApp:
    """Controlador principal de Clickey Studio."""

    def __init__(self):
        self.root = tk.Tk()
        self.root.title("Clickey Studio")

        icon_file = resource_path("clickey_studio.ico")
        if os.path.exists(icon_file):
            try:
                self.root.iconbitmap(icon_file)
            except Exception:
                pass

        self.root.configure(bg=THEME["bg_main"])
        self.root.resizable(False, False)
        self.root.protocol("WM_DELETE_WINDOW", self.quit_app)

        self.screen_w = user32.GetSystemMetrics(0)
        self.screen_h = user32.GetSystemMetrics(1) - 1

        # ------------------------------------------------------
        # ESTADO: HOTKEYS CONFIGURABLES
        # ------------------------------------------------------
        self.hotkeys = copy.deepcopy(DEFAULT_HOTKEYS)
        self.capturing_hotkey_action = None
        self.hotkey_buttons = {}

        # ------------------------------------------------------
        # ESTADO: SHOW KEYS & MOUSE
        # ------------------------------------------------------
        self.box_size = 70
        self.font_size = 24
        self.border_radius = 14

        self.active_keys_enabled = tk.BooleanVar(value=False)
        self.history_enabled = tk.BooleanVar(value=False)
        self.mouse_log_enabled = tk.BooleanVar(value=False)
        self.focus_enabled = tk.BooleanVar(value=True)
        self.focus_style_var = tk.StringVar(value="Ondas expansivas")
        self.wave_width = 4

        self.left_click_color = "#FFD700"
        self.right_click_color = "#FF4500"

        self.cursor_scale_val = 1
        self.custom_cursor_size = int(38 + (self.cursor_scale_val * 1.1))

        # ------------------------------------------------------
        # ESTADO: LUPA DE ZOOM (x2, ARRASTRABLE CON EL MOUSE)
        # ------------------------------------------------------
        self.zoom_enabled = tk.BooleanVar(value=False)
        self.zoom_live_active = tk.BooleanVar(value=False)
        self.zoom_factor = 2.0
        self.zoom_corner_radius = 18
        self.zoom_w = 420
        self.zoom_h = 260
        self.zoom_margin_x = 32
        self.zoom_margin_bottom = 60

        self.zoom_x = max(self.zoom_margin_x, self.screen_w - self.zoom_w - self.zoom_margin_x)
        self.zoom_y = max(20, self.screen_h - self.zoom_h - self.zoom_margin_bottom)

        self.zoom_preview_win = None
        self.zoom_win = None
        self.zoom_canvas = None
        self.zoom_img_item = None
        self.zoom_badge_item = None
        self._zoom_win_size = (0, 0)
        self._zoom_mask_cache = (0, 0, 0, None)
        self._zoom_photo_ref = None
        self._zoom_sct = None

        self.active_ms_var = tk.StringVar(value="1500")
        self.history_ms_var = tk.StringVar(value="500")
        self.history_limit = 1
        self.direction = "UP"

        self.pos_x = 140
        self.pos_y = self.screen_h - 180

        # ------------------------------------------------------
        # ESTADO: GRABADOR DE VIDEO (FULLSCREEN POR DEFECTO)
        # ------------------------------------------------------
        self.rec_enabled = tk.BooleanVar(value=True)
        self.rec_format_var = tk.StringVar(value="Fullscreen")
        self.rec_x = 0
        self.rec_y = 0
        self.rec_w = self.screen_w
        self.rec_h = self.screen_h
        self.is_recording = False
        self.is_paused = False
        self.rec_thread = None
        self.rec_start_time = 0.0
        self.rec_paused_accum = 0.0
        self.rec_pause_started_at = 0.0
        self.rec_output_path = ""
        self.rec_frame_win = None

        # ------------------------------------------------------
        # ESTADO: TELEPROMPTER
        # ------------------------------------------------------
        self.textbox_enabled = tk.BooleanVar(value=False)
        self.default_tb_bg = THEME["bg_card"]
        self.slides = [{"name": "1", "text": DEFAULT_TEMPLATE, "bg": self.default_tb_bg}]
        self.current_slide_idx = 0

        self.tb_font_size = tk.IntVar(value=15)
        self.tb_speed_var = tk.StringVar(value="Normal")
        self.tb_transition_var = tk.StringVar(value="Normal")
        self.tb_corner_radius = 18

        self.tb_bg_color = self.default_tb_bg
        self.tb_text_color = THEME["text_primary"]

        self.tb_w = 500
        self.tb_h = 250
        self.tb_x = (self.screen_w - self.tb_w) // 2
        self.tb_y = 65

        self.tb_win = None
        self.tb_is_preview = False
        self.tb_scroll_job = None
        self.tb_fade_job = None
        self.tb_is_fading = False
        self.tb_target_alpha = 0.92
        self.tb_scroll_pos = 0.0
        self.tb_pause_ticks = 0
        self.tb_active_speed = 25
        self.tb_active_f_size = 15

        # Estado de animación de pestañas estilo Chrome
        self._tab_anim_job = None
        self._tab_pills = []
        self._tab_widths = []
        self._tab_current_x = {}
        self._tab_target_x = {}
        self._tab_add_current_x = 0.0
        self._tab_add_target_x = 0
        self._tab_drag = {"idx": None, "target_idx": None, "start_x_root": 0, "start_pill_x": 0, "dragged": False}

        # ------------------------------------------------------
        # ESTADO EN VIVO GENERAL Y BARRA FLOTANTE
        # ------------------------------------------------------
        self.is_running = False
        self.key_queue = []
        self.focus_clicks = []
        self.pressed_mods = set()
        self.building_combo = False
        self.last_scroll_dir = None
        self.last_scroll_t = 0.0

        self.key_listener = None
        self.mouse_listener = None
        self.overlay = None
        self.preview = None
        self.floating_bar = None

        # Estado de auto-ocultamiento y animación de la barra flotante
        self.bar_w = 660
        self.bar_h = 42
        self.bar_x = (self.screen_w - self.bar_w) // 2
        self.bar_visible_y = 10
        self.bar_hidden_y = -self.bar_h + 4
        self.bar_current_y = float(self.bar_visible_y)
        self.bar_target_y = float(self.bar_visible_y)
        self.bar_is_hidden = False
        self.bar_is_dragging = False
        self.bar_last_active_t = 0.0

        # ------------------------------------------------------
        # ESTADO: PRESETS DE CONFIGURACIÓN
        # ------------------------------------------------------
        self.presets_file = get_presets_file_path()
        self.selected_preset_var = tk.StringVar(value="Por defecto")
        self.presets_data = {"Por defecto": self.capture_current_preset()}
        self.load_presets_from_disk()

        self.configure_ttk_styles()
        self.build_config_ui()
        self.root.mainloop()

    # ==========================================================
    # GESTIÓN DE PRESETS (GUARDAR / CARGAR / ELIMINAR)
    # ==========================================================
    def capture_current_preset(self):
        """Serializa toda la configuración actual de las 5 pestañas."""
        self.save_current_editor_slide()

        if self.zoom_preview_win and self.zoom_preview_win.winfo_exists():
            self.zoom_x = self.zoom_preview_win.winfo_x()
            self.zoom_y = self.zoom_preview_win.winfo_y()
            self.zoom_w = self.zoom_preview_win.winfo_width()
            self.zoom_h = self.zoom_preview_win.winfo_height()

        if self.tb_win and self.tb_win.winfo_exists():
            self.tb_x = self.tb_win.winfo_x()
            self.tb_y = self.tb_win.winfo_y()
            self.tb_w = self.tb_win.winfo_width()
            self.tb_h = self.tb_win.winfo_height()

        if self.preview and self.preview.winfo_exists() and self.active_keys_enabled.get():
            self.pos_x = self.preview.winfo_x()
            self.pos_y = self.preview.winfo_y()

        try:
            tb_fsize = int(self.tb_font_size.get())
        except Exception:
            tb_fsize = 15

        return {
            # Grabación y Lupa
            "rec_enabled": bool(self.rec_enabled.get()),
            "rec_format": self.rec_format_var.get(),
            "rec_x": int(self.rec_x),
            "rec_y": int(self.rec_y),
            "rec_w": int(self.rec_w),
            "rec_h": int(self.rec_h),
            "zoom_enabled": bool(self.zoom_enabled.get()),
            "zoom_x": int(self.zoom_x),
            "zoom_y": int(self.zoom_y),
            "zoom_w": int(self.zoom_w),
            "zoom_h": int(self.zoom_h),
            # Teleprompter
            "textbox_enabled": bool(self.textbox_enabled.get()),
            "slides": copy.deepcopy(self.slides),
            "current_slide_idx": int(self.current_slide_idx),
            "tb_font_size": tb_fsize,
            "tb_speed": self.tb_speed_var.get(),
            "tb_transition": self.tb_transition_var.get(),
            "tb_x": int(self.tb_x),
            "tb_y": int(self.tb_y),
            "tb_w": int(self.tb_w),
            "tb_h": int(self.tb_h),
            # Mouse
            "mouse_log_enabled": bool(self.mouse_log_enabled.get()),
            "focus_enabled": bool(self.focus_enabled.get()),
            "focus_style": self.focus_style_var.get(),
            "wave_width": int(self.wave_width),
            "left_click_color": self.left_click_color,
            "right_click_color": self.right_click_color,
            "cursor_scale_val": int(self.cursor_scale_val),
            # Teclas
            "active_keys_enabled": bool(self.active_keys_enabled.get()),
            "box_size": int(self.box_size),
            "font_size": int(self.font_size),
            "active_ms": self.active_ms_var.get(),
            "history_enabled": bool(self.history_enabled.get()),
            "history_ms": self.history_ms_var.get(),
            "history_limit": int(self.history_limit),
            "direction": self.direction,
            "pos_x": int(self.pos_x),
            "pos_y": int(self.pos_y),
            # Hotkeys
            "hotkeys": copy.deepcopy(self.hotkeys),
        }

    def load_presets_from_disk(self):
        if not os.path.exists(self.presets_file):
            return
        try:
            with open(self.presets_file, "r", encoding="utf-8") as f:
                loaded = json.load(f)
            if isinstance(loaded, dict):
                for name, cfg in loaded.items():
                    if isinstance(name, str) and isinstance(cfg, dict):
                        self.presets_data[name] = cfg
        except Exception:
            pass

    def save_presets_to_disk(self):
        user_presets = {k: v for k, v in self.presets_data.items() if k != "Por defecto"}
        try:
            with open(self.presets_file, "w", encoding="utf-8") as f:
                json.dump(user_presets, f, indent=2, ensure_ascii=False)
        except Exception as e:
            messagebox.showerror("Error", f"No se pudo guardar el archivo de presets:\n{e}")

    def refresh_preset_combobox(self):
        if hasattr(self, "combo_presets") and self.combo_presets.winfo_exists():
            names = list(self.presets_data.keys())
            self.combo_presets["values"] = names
            if self.selected_preset_var.get() not in names:
                self.selected_preset_var.set("Por defecto")

    def on_save_preset_click(self):
        current_name = self.selected_preset_var.get()
        initial_name = "" if current_name == "Por defecto" else current_name

        name = simpledialog.askstring(
            "Guardar Preset",
            "Nombre del preset:",
            initialvalue=initial_name,
            parent=self.root
        )
        if name is None:
            return
        name = name.strip()
        if not name:
            return
        if name.lower() == "por defecto":
            messagebox.showwarning(
                "Nombre reservado",
                "El preset 'Por defecto' está protegido. Elige otro nombre."
            )
            return

        if name in self.presets_data and name != current_name:
            if not messagebox.askyesno("Sobrescribir preset", f"Ya existe el preset '{name}'. ¿Deseas reemplazarlo?"):
                return

        self.presets_data[name] = self.capture_current_preset()
        self.save_presets_to_disk()
        self.selected_preset_var.set(name)
        self.refresh_preset_combobox()
        messagebox.showinfo("Preset guardado", f"Configuración guardada en el preset '{name}'.")

    def on_preset_selected(self, event=None):
        name = self.selected_preset_var.get()
        cfg = self.presets_data.get(name)
        if cfg:
            self.apply_preset(cfg)

    def on_delete_preset_click(self):
        name = self.selected_preset_var.get()
        if name == "Por defecto" or name not in self.presets_data:
            messagebox.showinfo("Presets", "El preset 'Por defecto' no se puede eliminar.")
            return
        if not messagebox.askyesno("Eliminar preset", f"¿Eliminar el preset '{name}'?"):
            return

        del self.presets_data[name]
        self.save_presets_to_disk()
        self.selected_preset_var.set("Por defecto")
        self.refresh_preset_combobox()
        self.apply_preset(self.presets_data["Por defecto"])

    def apply_preset(self, cfg):
        """Aplica un diccionario de configuración y refresca todos los controles y vistas previas."""
        # Grabación y Lupa
        self.rec_enabled.set(bool(cfg.get("rec_enabled", True)))
        self.rec_format_var.set(cfg.get("rec_format", "Fullscreen"))
        self.rec_x = int(cfg.get("rec_x", 0))
        self.rec_y = int(cfg.get("rec_y", 0))
        self.rec_w = int(cfg.get("rec_w", self.screen_w))
        self.rec_h = int(cfg.get("rec_h", self.screen_h))

        self.zoom_enabled.set(bool(cfg.get("zoom_enabled", False)))
        self.zoom_x = int(cfg.get("zoom_x", max(self.zoom_margin_x, self.screen_w - 420 - self.zoom_margin_x)))
        self.zoom_y = int(cfg.get("zoom_y", max(20, self.screen_h - 260 - self.zoom_margin_bottom)))
        self.zoom_w = int(cfg.get("zoom_w", 420))
        self.zoom_h = int(cfg.get("zoom_h", 260))

        # Teleprompter
        loaded_slides = cfg.get("slides")
        if isinstance(loaded_slides, list) and loaded_slides:
            self.slides = copy.deepcopy(loaded_slides)
        else:
            self.slides = [{"name": "1", "text": DEFAULT_TEMPLATE, "bg": self.default_tb_bg}]
        self.current_slide_idx = max(0, min(len(self.slides) - 1, int(cfg.get("current_slide_idx", 0))))
        self.tb_font_size.set(int(cfg.get("tb_font_size", 15)))
        self.tb_speed_var.set(cfg.get("tb_speed", "Normal"))
        self.tb_transition_var.set(cfg.get("tb_transition", "Normal"))
        self.tb_x = int(cfg.get("tb_x", (self.screen_w - 500) // 2))
        self.tb_y = int(cfg.get("tb_y", 65))
        self.tb_w = int(cfg.get("tb_w", 500))
        self.tb_h = int(cfg.get("tb_h", 250))
        self.textbox_enabled.set(bool(cfg.get("textbox_enabled", False)))

        # Mouse
        self.mouse_log_enabled.set(bool(cfg.get("mouse_log_enabled", False)))
        self.focus_enabled.set(bool(cfg.get("focus_enabled", True)))
        self.focus_style_var.set(cfg.get("focus_style", "Ondas expansivas"))
        self.wave_width = int(cfg.get("wave_width", 4))
        self.left_click_color = cfg.get("left_click_color", "#FFD700")
        self.right_click_color = cfg.get("right_click_color", "#FF4500")
        self.cursor_scale_val = int(cfg.get("cursor_scale_val", 1))

        # Teclas
        self.active_keys_enabled.set(bool(cfg.get("active_keys_enabled", False)))
        self.box_size = int(cfg.get("box_size", 70))
        self.font_size = int(cfg.get("font_size", 24))
        self.active_ms_var.set(str(cfg.get("active_ms", "1500")))
        self.history_enabled.set(bool(cfg.get("history_enabled", False)))
        self.history_ms_var.set(str(cfg.get("history_ms", "500")))
        self.history_limit = int(cfg.get("history_limit", 1))
        self.direction = cfg.get("direction", "UP")
        self.pos_x = int(cfg.get("pos_x", 140))
        self.pos_y = int(cfg.get("pos_y", self.screen_h - 180))

        # Hotkeys
        saved_hk = cfg.get("hotkeys", {})
        self.hotkeys = copy.deepcopy(DEFAULT_HOTKEYS)
        if isinstance(saved_hk, dict):
            for k in self.hotkeys:
                if k in saved_hk and isinstance(saved_hk[k], str):
                    self.hotkeys[k] = saved_hk[k]
        self.refresh_hotkey_buttons()
        self.refresh_zoom_shortcut_badge()

        # Sincronizar widgets de la interfaz si están montados
        if hasattr(self, "slider_wave_width"):
            self.slider_wave_width.set(self.wave_width)
            self.lbl_wave_width.config(text=f"Ancho de ondas expansivas: {self.wave_width} px")
        if hasattr(self, "btn_left_col"):
            self.btn_left_col.config(fg=self.left_click_color)
            self.btn_right_col.config(fg=self.right_click_color)
        if hasattr(self, "slider_cursor"):
            self.slider_cursor.set(self.cursor_scale_val)
            self.on_cursor_scale_change(self.cursor_scale_val)
        if hasattr(self, "slider_box"):
            self.slider_box.set(self.box_size)
            self.lbl_box.config(text=f"Tamaño de cuadro: {self.box_size} px")
            max_allowed_font = max(10, self.box_size - 12)
            self.slider_font.config(to=max_allowed_font)
            self.font_size = min(self.font_size, max_allowed_font)
            self.slider_font.set(self.font_size)
            self.lbl_font.config(text=f"Tamaño de letra: {self.font_size} px")
        if hasattr(self, "slider_limit"):
            self.slider_limit.set(self.history_limit)
            self.lbl_limit.config(text=f"Límite de historial en pantalla: {self.history_limit}")

        self.sync_editor_to_current_slide()

        # Aplicar estados visuales y ventanas flotantes de vista previa
        self.on_rec_toggle()
        if self.rec_enabled.get():
            self.rec_x = int(cfg.get("rec_x", self.rec_x))
            self.rec_y = int(cfg.get("rec_y", self.rec_y))
            self.rec_w = int(cfg.get("rec_w", self.rec_w))
            self.rec_h = int(cfg.get("rec_h", self.rec_h))
            self.update_rec_frame_geometry()

        self.on_zoom_toggle()
        self.on_textbox_toggle()
        self.on_focus_toggle()
        self.on_active_keys_toggle()

    # ==========================================================
    # UTILIDADES DE UI Y WIN32
    # ==========================================================
    def add_tooltip(self, widget, text):
        ToolTip(widget, text)

    def create_card(self, parent, pady=(6, 0), padx=12, inner_pady=7):
        card = tk.Frame(
            parent,
            bg=THEME["bg_card"],
            highlightbackground=THEME["border"],
            highlightthickness=1,
            padx=padx,
            pady=inner_pady
        )
        card.pack(fill="x", pady=pady)
        return card

    def configure_ttk_styles(self):
        style = ttk.Style()
        try:
            style.theme_use("clam")
        except Exception:
            pass

        style.configure("TNotebook", background=THEME["bg_main"], borderwidth=0)
        style.configure(
            "TNotebook.Tab",
            background=THEME["bg_card"],
            foreground=THEME["text_secondary"],
            padding=[10, 7],
            font=("Segoe UI", 8, "bold"),
            borderwidth=0
        )
        style.map(
            "TNotebook.Tab",
            background=[("selected", THEME["bg_input"])],
            foreground=[("selected", THEME["accent_blue"])]
        )
        style.configure("TabPage.TFrame", background=THEME["bg_main"])

        style.configure(
            "TCombobox",
            fieldbackground=THEME["bg_input"],
            background=THEME["bg_input"],
            foreground=THEME["text_primary"],
            arrowcolor=THEME["accent_blue"],
            borderwidth=0,
            padding=4
        )
        style.map(
            "TCombobox",
            fieldbackground=[("readonly", THEME["bg_input"]), ("disabled", THEME["bg_main"])],
            foreground=[("readonly", THEME["text_primary"]), ("disabled", THEME["text_disabled"])]
        )

    def validate_numeric(self, new_value):
        return new_value.isdigit() or new_value == ""

    def set_window_capture_excluded(self, win, exclude=True):
        try:
            win.update_idletasks()
            hwnd = user32.GetParent(win.winfo_id()) or win.winfo_id()
            flag = WDA_EXCLUDEFROMCAPTURE if exclude else 0x00000000
            user32.SetWindowDisplayAffinity(hwnd, flag)
        except Exception:
            pass

    def make_window_clickthrough(self, win):
        try:
            win.update_idletasks()
            hwnd = user32.GetParent(win.winfo_id()) or win.winfo_id()
            ex_style = user32.GetWindowLongW(hwnd, -20)
            user32.SetWindowLongW(hwnd, -20, ex_style | 0x80000 | 0x20)
        except Exception:
            pass

    def blend_hex_color(self, hex_fg, hex_bg, alpha):
        hex_fg = hex_fg.lstrip("#")
        hex_bg = hex_bg.lstrip("#")
        r1, g1, b1 = int(hex_fg[0:2], 16), int(hex_fg[2:4], 16), int(hex_fg[4:6], 16)
        r2, g2, b2 = int(hex_bg[0:2], 16), int(hex_bg[2:4], 16), int(hex_bg[4:6], 16)
        r = int(r1 * alpha + r2 * (1 - alpha))
        g = int(g1 * alpha + g2 * (1 - alpha))
        b = int(b1 * alpha + b2 * (1 - alpha))
        return f"#{r:02x}{g:02x}{b:02x}"

    def get_videos_folder(self):
        videos_dir = os.path.join(os.path.expanduser("~"), "Videos")
        if not os.path.exists(videos_dir):
            videos_dir = os.getcwd()
        return videos_dir

    def open_videos_folder(self):
        folder = self.get_videos_folder()
        try:
            os.startfile(folder)
        except Exception as e:
            messagebox.showerror("Error", f"No se pudo abrir la carpeta de videos:\n{e}")

    # ==========================================================
    # 1. INTERFAZ PRINCIPAL DE CONFIGURACIÓN
    # ==========================================================
    def build_config_ui(self):
        self.is_running = False
        self.is_recording = False
        self.is_paused = False
        self.capturing_hotkey_action = None
        self.zoom_live_active.set(False)
        self.destroy_zoom_window()

        for attr in ("floating_bar", "rec_frame_win", "zoom_preview_win"):
            win = getattr(self, attr, None)
            if win:
                win.destroy()
                setattr(self, attr, None)
        self.destroy_textbox_window()

        for widget in self.root.winfo_children():
            widget.destroy()

        self.root.geometry("510x765+45+15")
        self.root.attributes("-topmost", True)
        self.root.deiconify()

        # Vista previa flotante del cuadro de teclas ('A')
        self.preview = tk.Toplevel(self.root)
        self.preview.overrideredirect(True)
        self.preview.attributes("-topmost", True)
        self.transparent_color = "#010101"
        self.preview.config(bg=self.transparent_color)
        self.preview.attributes("-transparentcolor", self.transparent_color)
        self.preview.attributes("-alpha", 0.95)
        self.preview.geometry(f"{self.box_size}x{self.box_size}+{self.pos_x}+{self.pos_y}")

        self.prev_canvas = tk.Canvas(
            self.preview, width=self.box_size, height=self.box_size,
            bg=self.transparent_color, highlightthickness=0, cursor="fleur"
        )
        self.prev_canvas.pack(fill="both", expand=True)
        self.add_tooltip(
            self.prev_canvas,
            "Vista previa de teclas: arrastra este cuadro a cualquier lugar del escritorio para fijar su posición."
        )

        self.drag_data = {"x": 0, "y": 0, "orig_x": self.pos_x, "orig_y": self.pos_y}
        self.prev_canvas.bind("<ButtonPress-1>", self.on_prev_press)
        self.prev_canvas.bind("<B1-Motion>", self.on_prev_drag)

        # Cabecera estética
        header = tk.Frame(self.root, bg=THEME["bg_main"], padx=18, pady=8)
        header.pack(fill="x")

        title_row = tk.Frame(header, bg=THEME["bg_main"])
        title_row.pack(fill="x")

        tk.Label(
            title_row, text="✦ Clickey Studio",
            font=("Segoe UI", 15, "bold"), bg=THEME["bg_main"], fg=THEME["text_primary"]
        ).pack(side="left")

        badge = tk.Label(
            title_row, text="STUDIO",
            font=("Segoe UI", 7, "bold"), bg=THEME["bg_input"], fg=THEME["accent_blue"],
            padx=7, pady=2
        )
        badge.pack(side="right", pady=4)

        tk.Label(
            header, text="Configura grabación, lupa x2, teleprompter, puntero, teclas y hotkeys.",
            font=("Segoe UI", 8), bg=THEME["bg_main"], fg=THEME["text_secondary"]
        ).pack(anchor="w", pady=(2, 0))

        # Zona inferior fuera de las pestañas: Presets + Botón Iniciar
        bottom_bar = tk.Frame(self.root, bg=THEME["bg_main"], padx=16, pady=8)
        bottom_bar.pack(side="bottom", fill="x")

        preset_row = tk.Frame(
            bottom_bar, bg=THEME["bg_card"],
            highlightbackground=THEME["border"], highlightthickness=1,
            padx=10, pady=6
        )
        preset_row.pack(fill="x", pady=(0, 8))

        tk.Label(
            preset_row, text="Preset:",
            font=("Segoe UI", 8, "bold"), bg=THEME["bg_card"], fg=THEME["text_secondary"]
        ).pack(side="left", padx=(0, 6))

        self.combo_presets = ttk.Combobox(
            preset_row, textvariable=self.selected_preset_var, state="readonly",
            values=list(self.presets_data.keys())
        )
        self.combo_presets.pack(side="left", fill="x", expand=True, padx=(0, 6))
        self.combo_presets.bind("<<ComboboxSelected>>", self.on_preset_selected)
        self.add_tooltip(self.combo_presets, "Selecciona un preset guardado para cargar toda su configuración al instante.")

        btn_save_preset = tk.Button(
            preset_row, text="💾 Guardar Preset",
            font=("Segoe UI", 8, "bold"), bg=THEME["accent_blue"], fg=THEME["dark_ink"],
            activebackground="#b4befe", activeforeground=THEME["dark_ink"],
            relief="flat", cursor="hand2", padx=10, pady=3,
            command=self.on_save_preset_click
        )
        btn_save_preset.pack(side="left", padx=(0, 4))
        self.add_tooltip(btn_save_preset, "Guarda toda la configuración actual (incluyendo hotkeys) como un preset.")

        btn_del_preset = tk.Button(
            preset_row, text="🗑",
            font=("Segoe UI", 8, "bold"), bg=THEME["bg_input"], fg=THEME["accent_red"],
            activebackground=THEME["accent_red"], activeforeground=THEME["dark_ink"],
            relief="flat", cursor="hand2", padx=7, pady=3,
            command=self.on_delete_preset_click
        )
        btn_del_preset.pack(side="left")
        self.add_tooltip(btn_del_preset, "Elimina el preset seleccionado.")

        btn_start = tk.Button(
            bottom_bar, text="▶  Iniciar Sesión en Vivo",
            font=("Segoe UI", 11, "bold"), bg=THEME["accent_green"], fg=THEME["dark_ink"],
            activebackground="#94e2d5", activeforeground=THEME["dark_ink"],
            relief="flat", cursor="hand2", height=2,
            command=self.start_running_mode
        )
        btn_start.pack(fill="x")
        self.add_tooltip(
            btn_start,
            "Oculta este panel de configuración y activa la captura en vivo sobre tu escritorio."
        )

        # Contenedor de pestañas (5 pestañas)
        self.notebook = ttk.Notebook(self.root)
        self.notebook.pack(side="top", fill="both", expand=True, padx=16, pady=(0, 2))

        tab_rec = ttk.Frame(self.notebook, style="TabPage.TFrame")
        tab_text = ttk.Frame(self.notebook, style="TabPage.TFrame")
        tab_mouse = ttk.Frame(self.notebook, style="TabPage.TFrame")
        tab_keys = ttk.Frame(self.notebook, style="TabPage.TFrame")
        tab_hotkeys = ttk.Frame(self.notebook, style="TabPage.TFrame")

        self.notebook.add(tab_rec, text=" 🎥 Grabación ")
        self.notebook.add(tab_text, text=" 📝 Teleprompter ")
        self.notebook.add(tab_mouse, text=" 🖱 Mouse ")
        self.notebook.add(tab_keys, text=" ⌨ Teclas ")
        self.notebook.add(tab_hotkeys, text=" ⚡ Hotkeys ")

        self.build_tab_recorder(tab_rec)
        self.build_tab_textbox(tab_text)
        self.build_tab_mouse(tab_mouse)
        self.build_tab_keys(tab_keys)
        self.build_tab_hotkeys(tab_hotkeys)

        self.root.bind("<KeyPress>", self.on_config_key_capture)

        self.on_rec_toggle()
        self.on_zoom_toggle()
        self.on_textbox_toggle()
        self.on_focus_toggle()
        self.on_active_keys_toggle()

    # ----------------------------------------------------------
    # PESTAÑA 1: GRABACIÓN DE VIDEO + LUPA x2
    # ----------------------------------------------------------
    def build_tab_recorder(self, parent):
        card_rec = self.create_card(parent, pady=(10, 6), inner_pady=10)
        tk.Label(
            card_rec, text="Grabación de Pantalla (MP4 H.264)",
            font=("Segoe UI", 10, "bold"), bg=THEME["bg_card"], fg=THEME["accent_red"]
        ).pack(anchor="w", pady=(0, 5))

        self.chk_rec = tk.Checkbutton(
            card_rec, text="Habilitar marco de captura y controles de grabación",
            variable=self.rec_enabled, command=self.on_rec_toggle,
            font=("Segoe UI", 9, "bold"), bg=THEME["bg_card"], fg=THEME["text_primary"],
            selectcolor=THEME["bg_input"], activebackground=THEME["bg_card"],
            activeforeground=THEME["text_primary"], cursor="hand2"
        )
        self.chk_rec.pack(anchor="w", pady=(0, 8))
        self.add_tooltip(
            self.chk_rec,
            "Activa el marco guía y añade los botones Grabar y Pausar/Reanudar a la barra superior."
        )

        fmt_row = tk.Frame(card_rec, bg=THEME["bg_card"])
        fmt_row.pack(fill="x", pady=3)

        self.lbl_rec_fmt = tk.Label(
            fmt_row, text="Formato / Proporción:",
            font=("Segoe UI", 9, "bold"), bg=THEME["bg_card"], fg=THEME["text_primary"]
        )
        self.lbl_rec_fmt.pack(side="left")

        self.combo_rec_fmt = ttk.Combobox(
            fmt_row, textvariable=self.rec_format_var, state="readonly", width=18,
            values=["Fullscreen", "Full HD (16:9)", "Cuadrado (1:1)", "Celular (9:16)", "Libre"]
        )
        self.combo_rec_fmt.pack(side="right")
        self.combo_rec_fmt.bind("<<ComboboxSelected>>", self.on_rec_format_change)
        self.add_tooltip(
            self.combo_rec_fmt,
            "Bloquea la relación de aspecto del área de grabación (Fullscreen, 16:9, 9:16, 1:1 o Libre)."
        )

        fs_row = tk.Frame(card_rec, bg=THEME["bg_card"])
        fs_row.pack(fill="x", pady=(6, 3))

        self.btn_rec_fullscreen = tk.Button(
            fs_row, text="⛶  Fullscreen automático (Toda la pantalla)",
            font=("Segoe UI", 8, "bold"), bg=THEME["bg_input"], fg=THEME["accent_blue"],
            activebackground=THEME["accent_blue"], activeforeground=THEME["dark_ink"],
            relief="flat", cursor="hand2", pady=4,
            command=self.set_rec_fullscreen
        )
        self.btn_rec_fullscreen.pack(fill="x")
        self.add_tooltip(self.btn_rec_fullscreen, "Ajusta automáticamente el marco de grabación al 100% de tu monitor.")

        folder_row = tk.Frame(card_rec, bg=THEME["bg_card"])
        folder_row.pack(fill="x", pady=(2, 2))

        self.btn_open_videos = tk.Button(
            folder_row, text="📂  Abrir carpeta de videos guardados",
            font=("Segoe UI", 8, "bold"), bg=THEME["bg_input"], fg=THEME["accent_green"],
            activebackground=THEME["accent_green"], activeforeground=THEME["dark_ink"],
            relief="flat", cursor="hand2", pady=4,
            command=self.open_videos_folder
        )
        self.btn_open_videos.pack(fill="x")
        self.add_tooltip(self.btn_open_videos, "Abre en el Explorador de archivos la carpeta donde se guardan las grabaciones.")

        self.lbl_rec_dims = tk.Label(
            card_rec, text=f"Área: {self.rec_w}x{self.rec_h} px",
            font=("Segoe UI", 8, "bold"), bg=THEME["bg_card"], fg=THEME["text_secondary"]
        )
        self.lbl_rec_dims.pack(anchor="w", pady=(6, 0))

        # Tarjeta Lupa de Zoom (x2) integrada en Grabación
        card_zoom = self.create_card(parent, pady=6, inner_pady=10)
        zoom_hdr = tk.Frame(card_zoom, bg=THEME["bg_card"])
        zoom_hdr.pack(fill="x", pady=(0, 4))

        tk.Label(
            zoom_hdr, text="Lupa de Zoom (x2)",
            font=("Segoe UI", 10, "bold"), bg=THEME["bg_card"], fg=THEME["accent_green"]
        ).pack(side="left")

        zoom_hk_txt = self.hotkeys.get("zoom_toggle") or "Sin hotkey"
        self.lbl_zoom_hk_badge = tk.Label(
            zoom_hdr, text=zoom_hk_txt,
            font=("Segoe UI", 7, "bold"), bg=THEME["bg_input"], fg=THEME["accent_blue"],
            padx=7, pady=2
        )
        self.lbl_zoom_hk_badge.pack(side="right")

        self.chk_zoom = tk.Checkbutton(
            card_zoom, text="Habilitar Lupa de Zoom",
            variable=self.zoom_enabled, command=self.on_zoom_toggle,
            font=("Segoe UI", 9, "bold"), bg=THEME["bg_card"], fg=THEME["text_primary"],
            selectcolor=THEME["bg_input"], activebackground=THEME["bg_card"],
            activeforeground=THEME["text_primary"], cursor="hand2"
        )
        self.chk_zoom.pack(anchor="w", pady=(0, 4))
        self.add_tooltip(
            self.chk_zoom,
            "Muestra el recuadro guía blanco abajo a la derecha (puedes ajustarlo) y habilita su control en la barra flotante."
        )

        self.lbl_zoom_dims = tk.Label(
            card_zoom,
            text="Lupa desactivada",
            font=("Segoe UI", 8, "bold"), bg=THEME["bg_card"], fg=THEME["text_disabled"]
        )
        self.lbl_zoom_dims.pack(anchor="w", pady=(0, 4))

        tk.Label(
            card_zoom,
            text="• Puedes pausar y reanudar la grabación en la misma pista desde la barra o su hotkey.\n"
                 "• Enciende o apaga la lupa x2 en vivo con su hotkey o desde la barra flotante.\n"
                 "• Si pasas el mouse por encima de la caja del zoom en vivo, puedes arrastrarla.",
            font=("Segoe UI", 8), bg=THEME["bg_card"], fg=THEME["text_secondary"], justify="left"
        ).pack(anchor="w")

    def refresh_zoom_shortcut_badge(self):
        if hasattr(self, "lbl_zoom_hk_badge") and self.lbl_zoom_hk_badge.winfo_exists():
            txt = self.hotkeys.get("zoom_toggle") or "Sin hotkey"
            self.lbl_zoom_hk_badge.config(text=txt)

    # ----------------------------------------------------------
    # PESTAÑA 2: TELEPROMPTER
    # ----------------------------------------------------------
    def build_tab_textbox(self, parent):
        card_top = self.create_card(parent, pady=(10, 4), inner_pady=8)
        chk_tb = tk.Checkbutton(
            card_top, text="Mostrar Teleprompter",
            variable=self.textbox_enabled, command=self.on_textbox_toggle,
            font=("Segoe UI", 9, "bold"), bg=THEME["bg_card"], fg=THEME["accent_green"],
            selectcolor=THEME["bg_input"], activebackground=THEME["bg_card"],
            activeforeground=THEME["accent_green"], cursor="hand2"
        )
        chk_tb.pack(anchor="w")
        self.add_tooltip(
            chk_tb,
            "Abre una ventana flotante con tu guion en formato Markdown. Puedes moverla y redimensionarla libremente."
        )

        self.tab_bar_frame = tk.Frame(parent, bg=THEME["bg_main"], height=26)
        self.tab_bar_frame.pack(fill="x", pady=(4, 2))
        self.tab_bar_frame.pack_propagate(False)
        self.refresh_tab_bar()

        current_bg = self.slides[self.current_slide_idx]["bg"]
        editor_frame = tk.Frame(
            parent, bg=current_bg,
            highlightbackground=THEME["border"], highlightthickness=1
        )
        editor_frame.pack(fill="both", expand=True, pady=(0, 6))

        scrollbar = tk.Scrollbar(editor_frame, bg=THEME["bg_input"], troughcolor=THEME["bg_card"])
        scrollbar.pack(side="right", fill="y")

        self.editor_text = tk.Text(
            editor_frame, wrap="word", font=("Segoe UI", 10), height=6,
            bg=current_bg, fg=self.tb_text_color, insertbackground=THEME["accent_yellow"],
            selectbackground=THEME["bg_hover"], relief="flat", bd=8,
            yscrollcommand=scrollbar.set
        )
        self.editor_text.pack(side="left", fill="both", expand=True)
        scrollbar.config(command=self.editor_text.yview)
        self.editor_text.insert("1.0", self.slides[self.current_slide_idx]["text"])
        self.editor_text.bind("<KeyRelease>", self.on_editor_live_change)
        self.add_tooltip(
            self.editor_text,
            "Escribe tu guion usando sintaxis Markdown (# Título, ## Subtítulo, **negrita**, *cursiva*, - listas)."
        )

        card_settings = self.create_card(parent, pady=(0, 4))

        row1 = tk.Frame(card_settings, bg=THEME["bg_card"])
        row1.pack(fill="x", pady=4)
        tk.Label(
            row1, text="Tamaño de letra:",
            font=("Segoe UI", 8, "bold"), bg=THEME["bg_card"], fg=THEME["text_primary"]
        ).pack(side="left")
        sp_font = tk.Spinbox(
            row1, from_=10, to=48, textvariable=self.tb_font_size,
            width=6, font=("Segoe UI", 8, "bold"),
            bg=THEME["bg_input"], fg=THEME["accent_yellow"], buttonbackground=THEME["bg_hover"],
            relief="flat", justify="center", command=self.on_tb_settings_live_change
        )
        sp_font.pack(side="right", ipady=1)
        sp_font.bind("<KeyRelease>", self.on_tb_settings_live_change)
        self.add_tooltip(sp_font, "Ajusta el tamaño base del texto en la ventana del Teleprompter.")

        row_speed = tk.Frame(card_settings, bg=THEME["bg_card"])
        row_speed.pack(fill="x", pady=4)
        tk.Label(
            row_speed, text="Velocidad desplazamiento:",
            font=("Segoe UI", 8, "bold"), bg=THEME["bg_card"], fg=THEME["accent_blue"]
        ).pack(side="left")
        self.combo_tb_speed = ttk.Combobox(
            row_speed, textvariable=self.tb_speed_var, state="readonly", width=18,
            values=["Sin desplazamiento", "Lenta", "Normal", "Rápida"]
        )
        self.combo_tb_speed.pack(side="right")
        self.combo_tb_speed.bind("<<ComboboxSelected>>", self.on_tb_settings_live_change)
        self.add_tooltip(
            self.combo_tb_speed,
            "Velocidad de desplazamiento vertical automático cuando el texto supera el alto de la caja."
        )

        row_trans = tk.Frame(card_settings, bg=THEME["bg_card"])
        row_trans.pack(fill="x", pady=4)
        tk.Label(
            row_trans, text="Velocidad de transición:",
            font=("Segoe UI", 8, "bold"), bg=THEME["bg_card"], fg=THEME["accent_purple"]
        ).pack(side="left")
        self.combo_tb_trans = ttk.Combobox(
            row_trans, textvariable=self.tb_transition_var, state="readonly", width=18,
            values=["Instantánea", "Rápida", "Normal", "Lenta"]
        )
        self.combo_tb_trans.pack(side="right")
        self.add_tooltip(
            self.combo_tb_trans,
            "Duración del desvanecimiento al cambiar de diapositiva."
        )

    # ----------------------------------------------------------
    # PESTAÑA 3: MOUSE (KEY MOUSE, FOCUS CLICKER, CURSOR SIZE)
    # ----------------------------------------------------------
    def build_tab_mouse(self, parent):
        card_log = self.create_card(parent, pady=(10, 5), inner_pady=8)
        tk.Label(
            card_log, text="Registro de Eventos (Key Mouse)",
            font=("Segoe UI", 9, "bold"), bg=THEME["bg_card"], fg=THEME["accent_blue"]
        ).pack(anchor="w", pady=(0, 2))

        chk_mlog = tk.Checkbutton(
            card_log, text="Registrar clics y rueda de scroll en el cuadro de teclas",
            variable=self.mouse_log_enabled,
            font=("Segoe UI", 8, "bold"), bg=THEME["bg_card"], fg=THEME["text_primary"],
            selectcolor=THEME["bg_input"], activebackground=THEME["bg_card"],
            activeforeground=THEME["text_primary"], cursor="hand2"
        )
        chk_mlog.pack(anchor="w")
        self.add_tooltip(chk_mlog, "Muestra 'Clic Izq', 'Clic Der' y 'Scroll ↑/↓' dentro del cuadro de teclas.")

        card_focus = self.create_card(parent, pady=5, inner_pady=8)
        tk.Label(
            card_focus, text="Focus Clicker (Efectos visuales al hacer clic)",
            font=("Segoe UI", 9, "bold"), bg=THEME["bg_card"], fg=THEME["accent_yellow"]
        ).pack(anchor="w", pady=(0, 2))

        chk_focus = tk.Checkbutton(
            card_focus, text="Activar efecto visual alrededor del cursor",
            variable=self.focus_enabled, command=self.on_focus_toggle,
            font=("Segoe UI", 8, "bold"), bg=THEME["bg_card"], fg=THEME["text_primary"],
            selectcolor=THEME["bg_input"], activebackground=THEME["bg_card"],
            activeforeground=THEME["text_primary"], cursor="hand2"
        )
        chk_focus.pack(anchor="w", pady=(0, 5))
        self.add_tooltip(chk_focus, "Dibuja una animación luminosa cada vez que haces clic para resaltar tus acciones.")

        style_row = tk.Frame(card_focus, bg=THEME["bg_card"])
        style_row.pack(fill="x", pady=(0, 5))

        self.lbl_focus_style = tk.Label(
            style_row, text="Estilo de efecto:",
            font=("Segoe UI", 8, "bold"), bg=THEME["bg_card"], fg=THEME["text_primary"]
        )
        self.lbl_focus_style.pack(side="left")

        self.combo_focus_style = ttk.Combobox(
            style_row, textvariable=self.focus_style_var, state="readonly", width=20,
            values=["Ondas expansivas", "Círculo en punta"]
        )
        self.combo_focus_style.pack(side="right")
        self.combo_focus_style.bind("<<ComboboxSelected>>", self.on_focus_style_change)
        self.add_tooltip(self.combo_focus_style, "Elige entre un anillo expansivo o un punto sólido con halo al hacer clic.")

        self.lbl_wave_width = tk.Label(
            card_focus, text=f"Ancho de ondas expansivas: {self.wave_width} px",
            font=("Segoe UI", 8, "bold"), bg=THEME["bg_card"], fg=THEME["text_primary"]
        )
        self.lbl_wave_width.pack(anchor="w", pady=(0, 2))

        self.slider_wave_width = tk.Scale(
            card_focus, from_=1, to=12, orient="horizontal", showvalue=False,
            bg=THEME["bg_card"], troughcolor=THEME["bg_input"], highlightthickness=0,
            activebackground=THEME["accent_yellow"], command=self.on_wave_width_change
        )
        self.slider_wave_width.set(self.wave_width)
        self.slider_wave_width.pack(fill="x", pady=(0, 8))
        self.add_tooltip(self.slider_wave_width, "Ajusta el grosor del trazo (en píxeles) del anillo de las ondas expansivas.")

        color_row = tk.Frame(card_focus, bg=THEME["bg_card"])
        color_row.pack(fill="x")

        self.btn_left_col = tk.Button(
            color_row, text="● Color Clic Izquierdo", font=("Segoe UI", 8, "bold"),
            bg=THEME["bg_input"], fg=self.left_click_color, relief="flat", cursor="hand2",
            command=self.pick_left_color
        )
        self.btn_left_col.pack(side="left", expand=True, fill="x", padx=(0, 5), ipady=3)
        self.add_tooltip(self.btn_left_col, "Personaliza el color de la onda al presionar el botón izquierdo del ratón.")

        self.btn_right_col = tk.Button(
            color_row, text="● Color Clic Derecho", font=("Segoe UI", 8, "bold"),
            bg=THEME["bg_input"], fg=self.right_click_color, relief="flat", cursor="hand2",
            command=self.pick_right_color
        )
        self.btn_right_col.pack(side="right", expand=True, fill="x", padx=(5, 0), ipady=3)
        self.add_tooltip(self.btn_right_col, "Personaliza el color de la onda al presionar el botón derecho del ratón.")

        card_size = self.create_card(parent, pady=5, inner_pady=8)
        cursor_txt = "Apagado (0)" if self.cursor_scale_val == 0 else f"Activado ({self.cursor_scale_val}%)"
        self.lbl_cursor_size = tk.Label(
            card_size, text=f"Escala visual del puntero (Mouse Size): {cursor_txt}",
            font=("Segoe UI", 8, "bold"), bg=THEME["bg_card"],
            fg=THEME["text_secondary"] if self.cursor_scale_val == 0 else THEME["accent_purple"]
        )
        self.lbl_cursor_size.pack(anchor="w", pady=(0, 2))

        self.slider_cursor = tk.Scale(
            card_size, from_=0, to=100, orient="horizontal", showvalue=False,
            bg=THEME["bg_card"], troughcolor=THEME["bg_input"], highlightthickness=0,
            activebackground=THEME["accent_purple"], command=self.on_cursor_scale_change
        )
        self.slider_cursor.set(self.cursor_scale_val)
        self.slider_cursor.pack(fill="x", pady=(2, 0))
        self.add_tooltip(
            self.slider_cursor,
            "Superpone un puntero blanco con borde negro de mayor tamaño para mejorar su visibilidad en pantallas grandes."
        )

    # ----------------------------------------------------------
    # PESTAÑA 4: TECLAS (SHOW KEYS)
    # ----------------------------------------------------------
    def build_tab_keys(self, parent):
        vcmd = (self.root.register(self.validate_numeric), "%P")

        card_top = self.create_card(parent, pady=(10, 5), inner_pady=8)
        chk_act = tk.Checkbutton(
            card_top, text="Mostrar teclas activas en pantalla",
            variable=self.active_keys_enabled, command=self.on_active_keys_toggle,
            font=("Segoe UI", 9, "bold"), bg=THEME["bg_card"], fg=THEME["accent_green"],
            selectcolor=THEME["bg_input"], activebackground=THEME["bg_card"],
            activeforeground=THEME["accent_green"], cursor="hand2"
        )
        chk_act.pack(anchor="w")
        self.add_tooltip(chk_act, "Muestra un indicador visual cada vez que presionas una tecla o atajo.")

        card_sliders = self.create_card(parent, pady=5)
        self.lbl_box = tk.Label(
            card_sliders, text=f"Tamaño de cuadro: {self.box_size} px",
            font=("Segoe UI", 9, "bold"), bg=THEME["bg_card"], fg=THEME["text_primary"]
        )
        self.lbl_box.pack(anchor="w")

        self.slider_box = tk.Scale(
            card_sliders, from_=40, to=160, orient="horizontal", showvalue=False,
            bg=THEME["bg_card"], troughcolor=THEME["bg_input"], highlightthickness=0,
            activebackground=THEME["accent_blue"], command=self.on_box_size_change
        )
        self.slider_box.set(self.box_size)
        self.slider_box.pack(fill="x", pady=(3, 8))
        self.add_tooltip(self.slider_box, "Ajusta el ancho y alto base (en píxeles) de las teclas mostradas.")

        self.lbl_font = tk.Label(
            card_sliders, text=f"Tamaño de letra: {self.font_size} px",
            font=("Segoe UI", 9, "bold"), bg=THEME["bg_card"], fg=THEME["text_primary"]
        )
        self.lbl_font.pack(anchor="w")

        max_font_init = max(10, self.box_size - 12)
        self.slider_font = tk.Scale(
            card_sliders, from_=10, to=max_font_init, orient="horizontal", showvalue=False,
            bg=THEME["bg_card"], troughcolor=THEME["bg_input"], highlightthickness=0,
            activebackground=THEME["accent_yellow"], command=self.on_font_size_change
        )
        self.slider_font.set(self.font_size)
        self.slider_font.pack(fill="x", pady=(3, 0))
        self.add_tooltip(self.slider_font, "Define el tamaño de la tipografía dentro de cada tecla.")

        card_time = self.create_card(parent, pady=5)
        self.lbl_dur_title = tk.Label(
            card_time, text="Duración e Historial de Pulsaciones",
            font=("Segoe UI", 9, "bold"), bg=THEME["bg_card"], fg=THEME["accent_blue"]
        )
        self.lbl_dur_title.pack(anchor="w", pady=(0, 5))

        row_act = tk.Frame(card_time, bg=THEME["bg_card"])
        row_act.pack(fill="x", pady=2)
        self.lbl_act_ms = tk.Label(
            row_act, text="Teclas activas (ms):",
            font=("Segoe UI", 8, "bold"), bg=THEME["bg_card"], fg=THEME["text_primary"]
        )
        self.lbl_act_ms.pack(side="left")
        self.ent_act_ms = tk.Entry(
            row_act, textvariable=self.active_ms_var, width=8,
            font=("Segoe UI", 9, "bold"), bg=THEME["bg_input"], fg=THEME["accent_green"],
            disabledbackground=THEME["bg_main"], disabledforeground=THEME["text_disabled"],
            insertbackground="#ffffff", relief="flat", justify="center",
            validate="key", validatecommand=vcmd
        )
        self.ent_act_ms.pack(side="right", ipady=2)
        self.add_tooltip(self.ent_act_ms, "Tiempo en milisegundos que la tecla principal permanece visible (1000 ms = 1 seg).")

        self.chk_history = tk.Checkbutton(
            card_time, text="Habilitar historial de teclas",
            variable=self.history_enabled, command=self.on_history_toggle,
            font=("Segoe UI", 8, "bold"), bg=THEME["bg_card"], fg=THEME["text_primary"],
            selectcolor=THEME["bg_input"], activebackground=THEME["bg_card"],
            activeforeground=THEME["text_primary"], cursor="hand2"
        )
        self.chk_history.pack(anchor="w", pady=(6, 2))
        self.add_tooltip(self.chk_history, "Conserva en pantalla las teclas anteriores mientras sigues escribiendo.")

        row_hist_ms = tk.Frame(card_time, bg=THEME["bg_card"])
        row_hist_ms.pack(fill="x", pady=2)
        self.lbl_hist_ms = tk.Label(
            row_hist_ms, text="Historial de teclas (ms):",
            font=("Segoe UI", 8, "bold"), bg=THEME["bg_card"], fg=THEME["text_primary"]
        )
        self.lbl_hist_ms.pack(side="left")

        self.entry_hist_ms = tk.Entry(
            row_hist_ms, textvariable=self.history_ms_var, width=8,
            font=("Segoe UI", 9, "bold"), bg=THEME["bg_input"], fg=THEME["accent_yellow"],
            disabledbackground=THEME["bg_main"], disabledforeground=THEME["text_disabled"],
            insertbackground="#ffffff", relief="flat", justify="center",
            validate="key", validatecommand=vcmd
        )
        self.entry_hist_ms.pack(side="right", ipady=2)
        self.add_tooltip(self.entry_hist_ms, "Tiempo en milisegundos que duran visiblemente las teclas del historial.")

        self.lbl_limit = tk.Label(
            card_time, text=f"Límite de historial en pantalla: {self.history_limit}",
            font=("Segoe UI", 8, "bold"), bg=THEME["bg_card"], fg=THEME["text_primary"]
        )
        self.lbl_limit.pack(anchor="w", pady=(6, 0))

        self.slider_limit = tk.Scale(
            card_time, from_=0, to=5, orient="horizontal", showvalue=False,
            bg=THEME["bg_card"], troughcolor=THEME["bg_input"], highlightthickness=0,
            activebackground=THEME["accent_purple"], command=self.on_limit_change
        )
        self.slider_limit.set(self.history_limit)
        self.slider_limit.pack(fill="x", pady=(3, 0))
        self.add_tooltip(self.slider_limit, "Cantidad máxima de teclas previas que se apilan simultáneamente (0 a 5).")

        card_dir = self.create_card(parent, pady=5)
        self.lbl_dir = tk.Label(
            card_dir, text="Dirección del historial:",
            font=("Segoe UI", 8, "bold"), bg=THEME["bg_card"], fg=THEME["text_primary"]
        )
        self.lbl_dir.pack(anchor="w")

        btn_row = tk.Frame(card_dir, bg=THEME["bg_card"])
        btn_row.pack(anchor="w", pady=(6, 0))

        dir_tips = {
            "UP": "Apilar el historial hacia arriba",
            "DOWN": "Apilar el historial hacia abajo",
            "LEFT": "Apilar el historial hacia la izquierda",
            "RIGHT": "Apilar el historial hacia la derecha",
        }
        self.dir_buttons = {}
        for d, arrow_sym in [("UP", "↑"), ("DOWN", "↓"), ("LEFT", "←"), ("RIGHT", "→")]:
            sq_cell = tk.Frame(btn_row, width=38, height=38, bg=THEME["bg_card"])
            sq_cell.pack_propagate(False)
            sq_cell.pack(side="left", padx=(0, 8))

            b = tk.Button(
                sq_cell, text=arrow_sym, font=("Segoe UI", 11, "bold"),
                bg=THEME["bg_input"], fg=THEME["text_primary"], relief="flat", cursor="hand2",
                command=lambda val=d: self.set_direction(val)
            )
            b.pack(fill="both", expand=True)
            self.add_tooltip(b, dir_tips[d])
            self.dir_buttons[d] = b

    # ----------------------------------------------------------
    # PESTAÑA 5: HOTKEYS (ATAJOS DE TECLADO CONFIGURABLES)
    # ----------------------------------------------------------
    def build_tab_hotkeys(self, parent):
        card_hk = self.create_card(parent, pady=(10, 6), inner_pady=10)
        tk.Label(
            card_hk, text="Atajos de Teclado Globales (Hotkeys)",
            font=("Segoe UI", 10, "bold"), bg=THEME["bg_card"], fg=THEME["accent_purple"]
        ).pack(anchor="w", pady=(0, 3))

        tk.Label(
            card_hk,
            text="Haz clic en el botón de una acción y presiona la combinación de teclas deseada.\n"
                 "Los hotkeys funcionan globalmente durante la sesión en vivo sin interferir con Show Keys.",
            font=("Segoe UI", 8), bg=THEME["bg_card"], fg=THEME["text_secondary"], justify="left"
        ).pack(anchor="w", pady=(0, 8))

        self.hotkey_buttons = {}
        for action_key, (title, desc) in HOTKEY_LABELS.items():
            row = tk.Frame(
                card_hk, bg=THEME["bg_input"],
                highlightbackground=THEME["border"], highlightthickness=1,
                padx=8, pady=6
            )
            row.pack(fill="x", pady=3)

            lbl_title = tk.Label(
                row, text=title,
                font=("Segoe UI", 8, "bold"), bg=THEME["bg_input"], fg=THEME["text_primary"]
            )
            lbl_title.pack(side="left")
            self.add_tooltip(lbl_title, desc)

            btn_clear = tk.Button(
                row, text="✕", font=("Segoe UI", 8, "bold"),
                bg=THEME["bg_card"], fg=THEME["accent_red"],
                activebackground=THEME["accent_red"], activeforeground=THEME["dark_ink"],
                relief="flat", cursor="hand2", padx=6, pady=2,
                command=lambda ak=action_key: self.clear_hotkey(ak)
            )
            btn_clear.pack(side="right", padx=(4, 0))
            self.add_tooltip(btn_clear, "Desactivar / limpiar este atajo.")

            current_val = self.hotkeys.get(action_key) or "Sin asignar"
            btn_bind = tk.Button(
                row, text=current_val, width=16,
                font=("Segoe UI", 8, "bold"), bg=THEME["bg_card"], fg=THEME["accent_yellow"],
                activebackground=THEME["accent_blue"], activeforeground=THEME["dark_ink"],
                relief="flat", cursor="hand2", pady=2,
                command=lambda ak=action_key: self.start_hotkey_capture(ak)
            )
            btn_bind.pack(side="right")
            self.add_tooltip(btn_bind, "Haz clic y luego presiona la combinación (ej. Shift+P, Ctrl+F9, Alt+R).")
            self.hotkey_buttons[action_key] = btn_bind

        btn_reset_hk = tk.Button(
            card_hk, text="↺  Restaurar hotkeys por defecto",
            font=("Segoe UI", 8, "bold"), bg=THEME["bg_input"], fg=THEME["accent_blue"],
            activebackground=THEME["accent_blue"], activeforeground=THEME["dark_ink"],
            relief="flat", cursor="hand2", pady=5,
            command=self.reset_default_hotkeys
        )
        btn_reset_hk.pack(fill="x", pady=(10, 0))
        self.add_tooltip(btn_reset_hk, "Restablece todos los atajos a su configuración inicial.")

    def refresh_hotkey_buttons(self):
        for ak, btn in self.hotkey_buttons.items():
            if btn.winfo_exists():
                val = self.hotkeys.get(ak) or "Sin asignar"
                btn.config(text=val, bg=THEME["bg_card"], fg=THEME["accent_yellow"])
        self.refresh_zoom_shortcut_badge()

    def start_hotkey_capture(self, action_key):
        self.capturing_hotkey_action = action_key
        self.refresh_hotkey_buttons()
        btn = self.hotkey_buttons.get(action_key)
        if btn and btn.winfo_exists():
            btn.config(text="Presiona teclas...", bg=THEME["accent_blue"], fg=THEME["dark_ink"])
        self.root.focus_set()

    def clear_hotkey(self, action_key):
        if self.capturing_hotkey_action == action_key:
            self.capturing_hotkey_action = None
        self.hotkeys[action_key] = ""
        self.refresh_hotkey_buttons()

    def reset_default_hotkeys(self):
        self.capturing_hotkey_action = None
        self.hotkeys = copy.deepcopy(DEFAULT_HOTKEYS)
        self.refresh_hotkey_buttons()

    def _normalize_tk_keysym(self, keysym):
        mapping = {
            "space": "Space",
            "Return": "Enter",
            "BackSpace": "⌫",
            "Tab": "Tab",
            "Escape": "Esc",
            "Delete": "Del",
            "Up": "Up",
            "Down": "Down",
            "Left": "Left",
            "Right": "Right",
            "Prior": "PgUp",
            "Next": "PgDn",
            "Home": "Home",
            "End": "End",
            "Insert": "Ins",
        }
        if keysym in mapping:
            return mapping[keysym]
        if re.fullmatch(r"F\d{1,2}", keysym, re.IGNORECASE):
            return keysym.upper()
        if len(keysym) == 1:
            return keysym.upper()
        return keysym.capitalize()

    def on_config_key_capture(self, event):
        if not self.capturing_hotkey_action:
            return

        # Ignorar si solo se presionó una tecla modificadora aislada
        if event.keysym in (
            "Shift_L", "Shift_R", "Control_L", "Control_R",
            "Alt_L", "Alt_R", "Super_L", "Super_R", "Win_L", "Win_R"
        ):
            return "break"

        if event.keysym == "Escape":
            self.capturing_hotkey_action = None
            self.refresh_hotkey_buttons()
            return "break"

        mods = []
        if event.state & 0x0004:
            mods.append("Ctrl")
        if event.state & 0x0001:
            mods.append("Shift")
        if event.state & 0x0008 or event.state & 0x20000:
            mods.append("Alt")

        main_key = self._normalize_tk_keysym(event.keysym)
        combo_str = "+".join(mods + [main_key]) if mods else main_key

        # Evitar duplicados en otras acciones limpiando conflictos
        for other_ak, existing in self.hotkeys.items():
            if other_ak != self.capturing_hotkey_action and existing == combo_str:
                self.hotkeys[other_ak] = ""

        self.hotkeys[self.capturing_hotkey_action] = combo_str
        self.capturing_hotkey_action = None
        self.refresh_hotkey_buttons()
        return "break"

    def _normalize_pynput_label_for_hotkey(self, label):
        arrow_map = {"↑": "Up", "↓": "Down", "←": "Left", "→": "Right"}
        return arrow_map.get(label, label)

    def _build_current_combo_string(self, active_mods, label):
        norm_label = self._normalize_pynput_label_for_hotkey(label)
        return "+".join(active_mods + [norm_label]) if active_mods else norm_label

    def trigger_hotkey_action(self, action_key):
        if action_key == "rec_toggle":
            if self.rec_enabled.get():
                self.toggle_screen_recording()
        elif action_key == "rec_pause":
            if self.rec_enabled.get() and self.is_recording:
                self.toggle_pause_recording()
        elif action_key == "zoom_toggle":
            if self.zoom_enabled.get():
                self.toggle_live_zoom()
        elif action_key == "slide_prev":
            if self.textbox_enabled.get():
                self.prev_slide()
        elif action_key == "slide_next":
            if self.textbox_enabled.get():
                self.next_slide()

    def on_active_keys_toggle(self):
        enabled = self.active_keys_enabled.get()
        if self.preview and self.preview.winfo_exists():
            if enabled:
                self.preview.deiconify()
                self.update_preview_box()
            else:
                self.preview.withdraw()

        if enabled:
            self.lbl_box.config(fg=THEME["text_primary"])
            self.slider_box.config(state="normal", troughcolor=THEME["bg_input"])
            self.lbl_font.config(fg=THEME["text_primary"])
            self.slider_font.config(state="normal", troughcolor=THEME["bg_input"])
            self.lbl_dur_title.config(fg=THEME["accent_blue"])
            self.lbl_act_ms.config(fg=THEME["text_primary"])
            self.ent_act_ms.config(state="normal")
            self.chk_history.config(state="normal", fg=THEME["text_primary"])
        else:
            self.lbl_box.config(fg=THEME["text_disabled"])
            self.slider_box.config(state="disabled", troughcolor=THEME["bg_main"])
            self.lbl_font.config(fg=THEME["text_disabled"])
            self.slider_font.config(state="disabled", troughcolor=THEME["bg_main"])
            self.lbl_dur_title.config(fg=THEME["text_disabled"])
            self.lbl_act_ms.config(fg=THEME["text_disabled"])
            self.ent_act_ms.config(state="disabled")
            self.chk_history.config(state="disabled", fg=THEME["text_disabled"])

        self.on_history_toggle()

    def get_scroll_speed_value(self):
        mode = self.tb_speed_var.get()
        if mode == "Sin desplazamiento":
            return 0
        if mode == "Lenta":
            return 12
        if mode == "Rápida":
            return 55
        return 25

    def on_editor_live_change(self, event=None):
        self.save_current_editor_slide()
        if self.tb_win and self.tb_win.winfo_exists():
            self.apply_slide_visuals(self.current_slide_idx, reset_scroll=False)

    def on_tb_settings_live_change(self, event=None):
        if not self.tb_win or not self.tb_win.winfo_exists():
            return
        try:
            f_size = max(10, min(60, int(self.tb_font_size.get())))
        except Exception:
            f_size = self.tb_active_f_size
        self.tb_active_f_size = f_size
        self.tb_active_speed = self.get_scroll_speed_value()
        self.apply_slide_visuals(self.current_slide_idx, reset_scroll=False)

    def on_textbox_toggle(self):
        if self.textbox_enabled.get():
            self.save_current_editor_slide()
            self.launch_textbox_window(is_preview=not self.is_running)
        else:
            self.destroy_textbox_window()

    # ==========================================================
    # 2. GESTIÓN DE DIAPOSITIVAS DEL TELEPROMPTER (ESTILO CHROME)
    # ==========================================================
    def save_current_editor_slide(self):
        if hasattr(self, "editor_text") and self.editor_text.winfo_exists():
            if 0 <= self.current_slide_idx < len(self.slides):
                self.slides[self.current_slide_idx]["text"] = self.editor_text.get("1.0", "end-1c")

    def sync_editor_to_current_slide(self):
        slide = self.slides[self.current_slide_idx]
        self.tb_bg_color = slide["bg"]
        self.refresh_tab_bar()
        if hasattr(self, "editor_text") and self.editor_text.winfo_exists():
            self.editor_text.config(bg=slide["bg"], fg=self.tb_text_color)
            self.editor_text.delete("1.0", "end")
            self.editor_text.insert("1.0", slide["text"])
            self.editor_text.focus_set()

    def select_editor_slide(self, idx):
        self.save_current_editor_slide()
        self.current_slide_idx = max(0, min(len(self.slides) - 1, idx))
        self.sync_editor_to_current_slide()
        if self.tb_win and self.tb_win.winfo_exists():
            self.transition_to_slide(self.current_slide_idx)

    def add_editor_slide(self):
        self.save_current_editor_slide()
        new_num = len(self.slides) + 1
        self.slides.append({"name": str(new_num), "text": DEFAULT_TEMPLATE, "bg": self.default_tb_bg})
        self.current_slide_idx = len(self.slides) - 1
        self.sync_editor_to_current_slide()
        if self.tb_win and self.tb_win.winfo_exists():
            self.redraw_textbox_background()
            self.transition_to_slide(self.current_slide_idx)

    def remove_editor_slide(self, idx):
        if len(self.slides) <= 1:
            return
        self.save_current_editor_slide()
        self.slides.pop(idx)
        if self.current_slide_idx >= len(self.slides):
            self.current_slide_idx = len(self.slides) - 1
        elif idx < self.current_slide_idx:
            self.current_slide_idx -= 1
        self.sync_editor_to_current_slide()
        if self.tb_win and self.tb_win.winfo_exists():
            self.redraw_textbox_background()
            self.apply_slide_visuals(self.current_slide_idx)

    def move_slide(self, from_idx, to_idx):
        """Reordena una diapositiva en self.slides manteniendo el seguimiento de la activa."""
        if from_idx == to_idx or not (0 <= from_idx < len(self.slides)) or not (0 <= to_idx < len(self.slides)):
            return
        self.save_current_editor_slide()

        slide_data = self.slides.pop(from_idx)
        self.slides.insert(to_idx, slide_data)

        if self.current_slide_idx == from_idx:
            self.current_slide_idx = to_idx
        elif from_idx < self.current_slide_idx <= to_idx:
            self.current_slide_idx -= 1
        elif to_idx <= self.current_slide_idx < from_idx:
            self.current_slide_idx += 1

    def _compute_tab_targets(self, drag_idx=None, drag_x=None):
        """Calcula las posiciones X destino de cada pestaña y el botón +."""
        gap = 4
        order = list(range(len(self._tab_pills)))

        if drag_idx is not None and drag_x is not None:
            drag_w = self._tab_widths[drag_idx]
            drag_center = drag_x + drag_w / 2
            temp_x = 0
            insert_pos = len(order) - 1
            other_indices = [i for i in order if i != drag_idx]
            for k, i in enumerate(other_indices):
                w = self._tab_widths[i]
                if drag_center < temp_x + w / 2:
                    insert_pos = k
                    break
                temp_x += w + gap

            order.remove(drag_idx)
            order.insert(insert_pos, drag_idx)
            self._tab_drag["target_idx"] = insert_pos

        targets = {}
        x = 0
        for i in order:
            targets[i] = x
            x += self._tab_widths[i] + gap

        return targets, x + 2

    def _animate_tabs_step(self):
        """Interpola suavemente la posición horizontal de las pestañas (efecto Chrome)."""
        if not hasattr(self, "tab_bar_frame") or not self.tab_bar_frame.winfo_exists():
            self._tab_anim_job = None
            return

        bar_h = 26
        drag_idx = self._tab_drag.get("idx") if hasattr(self, "_tab_drag") and self._tab_drag.get("dragged") else None
        still_moving = False

        for i, pill in enumerate(self._tab_pills):
            if not pill.winfo_exists() or i == drag_idx:
                continue
            target_x = self._tab_target_x.get(i, 0)
            curr_x = self._tab_current_x.get(i, target_x)
            diff = target_x - curr_x
            if abs(diff) > 0.6:
                curr_x += diff * 0.32
                still_moving = True
            else:
                curr_x = float(target_x)
            self._tab_current_x[i] = curr_x
            pill.place(x=int(round(curr_x)), y=0, height=bar_h)

        # Animar también el botón '+'
        if hasattr(self, "_btn_add_slide") and self._btn_add_slide.winfo_exists():
            add_target = self._tab_add_target_x
            add_curr = self._tab_add_current_x
            diff = add_target - add_curr
            if abs(diff) > 0.6:
                add_curr += diff * 0.32
                still_moving = True
            else:
                add_curr = float(add_target)
            self._tab_add_current_x = add_curr
            self._btn_add_slide.place(x=int(round(add_curr)), y=0, height=bar_h)

        if still_moving or drag_idx is not None:
            self._tab_anim_job = self.root.after(12, self._animate_tabs_step)
        else:
            self._tab_anim_job = None

    def _start_tab_animation(self):
        if not getattr(self, "_tab_anim_job", None):
            self._tab_anim_job = self.root.after(12, self._animate_tabs_step)

    def _on_tab_press(self, event, idx):
        if hasattr(self, "_rename_entry") and self._rename_entry and self._rename_entry.winfo_exists():
            return
        pill = self._tab_pills[idx]
        self._tab_drag = {
            "idx": idx,
            "target_idx": idx,
            "start_x_root": event.x_root,
            "start_pill_x": pill.winfo_x(),
            "dragged": False,
        }

    def _on_tab_motion(self, event):
        if not hasattr(self, "_tab_drag") or self._tab_drag.get("idx") is None:
            return
        idx = self._tab_drag["idx"]
        dx = event.x_root - self._tab_drag["start_x_root"]

        if abs(dx) > 4:
            self._tab_drag["dragged"] = True

        if self._tab_drag["dragged"]:
            bar_h = 26
            max_x = max(0, self.tab_bar_frame.winfo_width() - self._tab_widths[idx] - 32)
            new_x = max(0, min(max_x, self._tab_drag["start_pill_x"] + dx))

            # La pestaña arrastrada sigue exactamente al mouse por encima de las demás
            pill = self._tab_pills[idx]
            pill.place(x=int(new_x), y=0, height=bar_h)
            pill.lift()
            self._tab_current_x[idx] = float(new_x)

            # Recalcular a dónde deben deslizarse las demás
            targets, add_x = self._compute_tab_targets(drag_idx=idx, drag_x=new_x)
            self._tab_target_x = targets
            self._tab_add_target_x = add_x
            self._start_tab_animation()

    def _on_tab_release(self, event):
        if not hasattr(self, "_tab_drag") or self._tab_drag.get("idx") is None:
            return
        from_idx = self._tab_drag["idx"]
        to_idx = self._tab_drag.get("target_idx", from_idx)
        dragged = self._tab_drag["dragged"]
        self._tab_drag = {"idx": None, "target_idx": None, "start_x_root": 0, "start_pill_x": 0, "dragged": False}

        if not dragged:
            self.select_editor_slide(from_idx)
            return

        if to_idx != from_idx:
            self.move_slide(from_idx, to_idx)
            self.sync_editor_to_current_slide()
            if self.tb_win and self.tb_win.winfo_exists():
                self.apply_slide_visuals(self.current_slide_idx, reset_scroll=False)
        else:
            targets, add_x = self._compute_tab_targets()
            self._tab_target_x = targets
            self._tab_add_target_x = add_x
            self._start_tab_animation()

    def _on_tab_double_click(self, event, idx):
        """Permite renombrar la pestaña directamente haciendo doble clic."""
        self._tab_drag = {"idx": None, "target_idx": None, "start_x_root": 0, "start_pill_x": 0, "dragged": False}
        pill = self._tab_pills[idx]
        if not pill.winfo_exists():
            return

        current_name = self.slides[idx].get("name") or str(idx + 1)

        entry = tk.Entry(
            pill, font=("Segoe UI", 8, "bold"),
            bg=THEME["bg_hover"], fg=THEME["accent_yellow"],
            insertbackground=THEME["accent_yellow"],
            relief="flat", bd=0, justify="center",
            width=max(6, len(current_name) + 2)
        )
        entry.insert(0, current_name)
        entry.select_range(0, "end")
        entry.place(x=1, y=1, relwidth=1, relheight=1, width=-2, height=-2)
        entry.focus_set()
        self._rename_entry = entry

        def save_name(e=None):
            if not entry.winfo_exists():
                return
            new_name = entry.get().strip()
            if new_name:
                self.slides[idx]["name"] = new_name[:20]
            self._rename_entry = None
            entry.destroy()
            self.refresh_tab_bar()

        def cancel_name(e=None):
            if not entry.winfo_exists():
                return
            self._rename_entry = None
            entry.destroy()
            self.refresh_tab_bar()

        entry.bind("<Return>", save_name)
        entry.bind("<FocusOut>", save_name)
        entry.bind("<Escape>", cancel_name)

    def refresh_tab_bar(self):
        if not hasattr(self, "tab_bar_frame") or not self.tab_bar_frame.winfo_exists():
            return

        # Cancelar cualquier animación pendiente antes de reconstruir
        if getattr(self, "_tab_anim_job", None):
            try:
                self.root.after_cancel(self._tab_anim_job)
            except Exception:
                pass
            self._tab_anim_job = None

        for w in self.tab_bar_frame.winfo_children():
            w.destroy()

        self._tab_pills = []
        self._tab_widths = []
        self._tab_current_x = {}
        self._tab_target_x = {}
        self._tab_drag = {"idx": None, "target_idx": None, "start_x_root": 0, "start_pill_x": 0, "dragged": False}

        for i, slide in enumerate(self.slides):
            is_active = (i == self.current_slide_idx)
            bg_col = THEME["bg_input"] if is_active else THEME["bg_card"]
            fg_col = THEME["accent_yellow"] if is_active else THEME["text_secondary"]
            tab_label = slide.get("name") or str(i + 1)

            tab_pill = tk.Frame(
                self.tab_bar_frame, bg=bg_col,
                highlightbackground=THEME["accent_blue"] if is_active else THEME["border"],
                highlightthickness=1
            )

            lbl_num = tk.Label(
                tab_pill, text=f" {tab_label} ", font=("Segoe UI", 8, "bold"),
                bg=bg_col, fg=fg_col, cursor="hand2", padx=4, pady=2
            )
            lbl_num.pack(side="left", fill="y")
            lbl_num.bind("<ButtonPress-1>", lambda e, idx=i: self._on_tab_press(e, idx))
            lbl_num.bind("<B1-Motion>", self._on_tab_motion)
            lbl_num.bind("<ButtonRelease-1>", self._on_tab_release)
            lbl_num.bind("<Double-Button-1>", lambda e, idx=i: self._on_tab_double_click(e, idx))
            self.add_tooltip(lbl_num, "Clic: seleccionar | Doble clic: renombrar | Arrastrar: mover")

            if len(self.slides) > 1:
                btn_del = tk.Button(
                    tab_pill, text="×", font=("Segoe UI", 8, "bold"),
                    bg=bg_col, fg=THEME["accent_red"], activebackground=THEME["accent_red"],
                    activeforeground=THEME["dark_ink"], relief="flat", bd=0,
                    cursor="hand2", padx=3, command=lambda idx=i: self.remove_editor_slide(idx)
                )
                btn_del.pack(side="left", fill="y", padx=(0, 2))
                self.add_tooltip(btn_del, f"Eliminar pestaña '{tab_label}'")

            tab_pill.update_idletasks()
            pill_w = max(36, tab_pill.winfo_reqwidth() + 4)
            self._tab_pills.append(tab_pill)
            self._tab_widths.append(pill_w)

        self._btn_add_slide = tk.Button(
            self.tab_bar_frame, text=" + ", font=("Segoe UI", 8, "bold"),
            bg=THEME["bg_card"], fg=THEME["accent_green"], activebackground=THEME["accent_green"],
            activeforeground=THEME["dark_ink"], relief="flat", bd=0,
            cursor="hand2", command=self.add_editor_slide
        )
        self.add_tooltip(self._btn_add_slide, "Añadir una nueva diapositiva al Teleprompter")

        self.tab_bar_frame.update_idletasks()
        targets, add_x = self._compute_tab_targets()
        self._tab_target_x = targets
        self._tab_current_x = {i: float(x) for i, x in targets.items()}
        self._tab_add_target_x = add_x
        self._tab_add_current_x = float(add_x)

        bar_h = 26
        for i, pill in enumerate(self._tab_pills):
            pill.place(x=targets[i], y=0, height=bar_h)
        self._btn_add_slide.place(x=add_x, y=0, height=bar_h)

    # ==========================================================
    # 3. RENDERIZADOR MARKDOWN PARA EL TELEPROMPTER
    # ==========================================================
    def setup_markdown_tags(self, text_widget, base_size, text_color):
        h1_sz = int(base_size * 1.55)
        h2_sz = int(base_size * 1.30)
        h3_sz = int(base_size * 1.15)

        text_widget.tag_configure("h1", font=("Segoe UI", h1_sz, "bold"), foreground=THEME["accent_blue"], spacing3=6)
        text_widget.tag_configure("h2", font=("Segoe UI", h2_sz, "bold"), foreground=THEME["accent_yellow"], spacing3=4)
        text_widget.tag_configure("h3", font=("Segoe UI", h3_sz, "bold"), foreground=THEME["accent_green"], spacing3=3)

        text_widget.tag_configure("bold", font=("Segoe UI", base_size, "bold"))
        text_widget.tag_configure("italic", font=("Segoe UI", base_size, "italic"))
        text_widget.tag_configure("bold_italic", font=("Segoe UI", base_size, "bold italic"))
        text_widget.tag_configure("strike", font=("Segoe UI", base_size, "overstrike"), foreground=THEME["text_secondary"])

        for h_tag, h_sz in (("h1", h1_sz), ("h2", h2_sz), ("h3", h3_sz)):
            text_widget.tag_configure(f"{h_tag}_bold", font=("Segoe UI", h_sz, "bold"))
            text_widget.tag_configure(f"{h_tag}_italic", font=("Segoe UI", h_sz, "bold italic"))
            text_widget.tag_configure(f"{h_tag}_bold_italic", font=("Segoe UI", h_sz, "bold italic"))

        text_widget.tag_configure(
            "code", font=("Consolas", max(9, base_size - 1)),
            background=THEME["bg_input"], foreground=THEME["accent_red"]
        )
        text_widget.tag_configure(
            "code_block", font=("Consolas", max(9, base_size - 1)),
            background="#11111b", foreground=THEME["accent_green"], lmargin1=12, lmargin2=12
        )
        text_widget.tag_configure("quote", font=("Segoe UI", base_size, "italic"), foreground=THEME["text_secondary"], lmargin1=14, lmargin2=14)
        text_widget.tag_configure("bullet", lmargin1=14, lmargin2=26, foreground=text_color)

    def insert_inline_markdown(self, text_widget, line_text, extra_tags=(), heading_prefix=None):
        token_pattern = re.compile(r"(\*\*\*.+?\*\*\*|\*\*.+?\*\*|\*.+?\*|~~.+?~~|`.+?`)")
        pos = 0
        for match in token_pattern.finditer(line_text):
            if match.start() > pos:
                text_widget.insert("end", line_text[pos:match.start()], extra_tags)
            token = match.group(0)

            if token.startswith("***") and token.endswith("***"):
                style_tag = f"{heading_prefix}_bold_italic" if heading_prefix else "bold_italic"
                text_widget.insert("end", token[3:-3], extra_tags + (style_tag,))
            elif token.startswith("**") and token.endswith("**"):
                style_tag = f"{heading_prefix}_bold" if heading_prefix else "bold"
                text_widget.insert("end", token[2:-2], extra_tags + (style_tag,))
            elif token.startswith("*") and token.endswith("*"):
                style_tag = f"{heading_prefix}_italic" if heading_prefix else "italic"
                text_widget.insert("end", token[1:-1], extra_tags + (style_tag,))
            elif token.startswith("~~") and token.endswith("~~"):
                text_widget.insert("end", token[2:-2], extra_tags + ("strike",))
            elif token.startswith("`") and token.endswith("`"):
                text_widget.insert("end", f" {token[1:-1]} ", extra_tags + ("code",))
            pos = match.end()

        if pos < len(line_text):
            text_widget.insert("end", line_text[pos:], extra_tags)

    def render_markdown(self, text_widget, raw_md):
        lines = raw_md.splitlines()
        in_code_block = False

        for i, line in enumerate(lines):
            stripped = line.lstrip()

            if stripped.startswith("```"):
                in_code_block = not in_code_block
                continue

            if in_code_block:
                text_widget.insert("end", line + "\n", ("code_block",))
                continue

            m_h3 = re.match(r"^###\s*(.+)$", stripped)
            m_h2 = re.match(r"^##(?!#)\s*(.+)$", stripped)
            m_h1 = re.match(r"^#(?!#)\s*(.+)$", stripped)
            m_quote = re.match(r"^>\s*(.+)$", stripped)
            m_bullet = re.match(r"^[-*+]\s*(.+)$", stripped)
            m_num = re.match(r"^(\d+\.)\s*(.+)$", stripped)

            if m_h3:
                self.insert_inline_markdown(text_widget, m_h3.group(1), ("h3",), heading_prefix="h3")
            elif m_h2:
                self.insert_inline_markdown(text_widget, m_h2.group(1), ("h2",), heading_prefix="h2")
            elif m_h1:
                self.insert_inline_markdown(text_widget, m_h1.group(1), ("h1",), heading_prefix="h1")
            elif m_quote:
                text_widget.insert("end", "▎ ", ("quote",))
                self.insert_inline_markdown(text_widget, m_quote.group(1), ("quote",))
            elif m_bullet:
                text_widget.insert("end", "• ", ("bullet", "bold"))
                self.insert_inline_markdown(text_widget, m_bullet.group(1), ("bullet",))
            elif m_num:
                text_widget.insert("end", f"{m_num.group(1)} ", ("bullet", "bold"))
                self.insert_inline_markdown(text_widget, m_num.group(2), ("bullet",))
            else:
                self.insert_inline_markdown(text_widget, line)

            if i < len(lines) - 1:
                text_widget.insert("end", "\n")

    # ==========================================================
    # 4. VENTANA FLOTANTE DEL TELEPROMPTER
    # ==========================================================
    def launch_textbox_window(self, is_preview=False):
        if self.tb_win and self.tb_win.winfo_exists():
            self.destroy_textbox_window()

        self.tb_is_preview = is_preview

        try:
            f_size = max(10, min(60, int(self.tb_font_size.get())))
        except Exception:
            f_size = 15
        self.tb_active_f_size = f_size
        self.tb_active_speed = self.get_scroll_speed_value()

        alpha = self.tb_target_alpha
        current_bg = self.slides[self.current_slide_idx]["bg"]
        self.tb_bg_color = current_bg

        self.tb_win = tk.Toplevel(self.root)
        self.tb_win.overrideredirect(True)
        self.tb_win.attributes("-topmost", True)
        self.tb_win.attributes("-alpha", alpha)

        self.tb_trans_key = "#010101"
        self.tb_win.config(bg=self.tb_trans_key)
        self.tb_win.attributes("-transparentcolor", self.tb_trans_key)
        self.tb_win.geometry(f"{self.tb_w}x{self.tb_h}+{self.tb_x}+{self.tb_y}")

        self.set_window_capture_excluded(self.tb_win, exclude=False)

        self.tb_win.bind("<Control-Left>", self.prev_slide)
        self.tb_win.bind("<Control-Right>", self.next_slide)

        self.tb_bg_canvas = tk.Canvas(
            self.tb_win, bg=self.tb_trans_key, highlightthickness=0, cursor="fleur"
        )
        self.tb_bg_canvas.pack(fill="both", expand=True)

        self.tb_text_holder = tk.Frame(self.tb_win, bg=current_bg)

        self.tb_display_area = tk.Text(
            self.tb_text_holder, wrap="word", font=("Segoe UI", f_size),
            bg=current_bg, fg=self.tb_text_color, relief="flat", bd=0,
            highlightthickness=0, cursor="fleur"
        )
        self.tb_display_area.pack(fill="both", expand=True)

        self.tb_close_btn = tk.Button(
            self.tb_win, text="✕", font=("Segoe UI", 10, "bold"),
            bg=current_bg, fg=THEME["accent_red"], activebackground=THEME["accent_red"],
            activeforeground=THEME["dark_ink"], relief="flat", bd=0,
            cursor="hand2", command=self.hide_textbox_window
        )
        self.add_tooltip(self.tb_close_btn, "Cerrar Teleprompter")

        self.tb_resize_grip = tk.Label(
            self.tb_win, text="◢", font=("Segoe UI", 9),
            bg=current_bg, fg=self.tb_text_color, cursor="size_nw_se"
        )
        self.add_tooltip(self.tb_resize_grip, "Arrastra para redimensionar la caja del Teleprompter")

        self.tb_preview_badge = None
        if is_preview:
            self.tb_preview_badge = tk.Label(
                self.tb_win, text="VISTA PREVIA", font=("Segoe UI", 7, "bold"),
                bg=THEME["accent_blue"], fg=THEME["dark_ink"], padx=6, pady=1
            )

        self.tb_nav_frame = None
        self.tb_btn_prev = None
        self.tb_btn_next = None
        if len(self.slides) > 1:
            self.tb_nav_frame = tk.Frame(self.tb_win, bg=current_bg)

            self.tb_btn_prev = tk.Button(
                self.tb_nav_frame, text="←", font=("Segoe UI", 9, "bold"),
                bg=current_bg, fg=self.tb_text_color,
                activebackground=THEME["bg_input"], activeforeground="#ffffff",
                relief="flat", bd=0, cursor="hand2", padx=4,
                command=self.prev_slide
            )
            self.tb_btn_prev.pack(side="left")
            self.add_tooltip(self.tb_btn_prev, "Diapositiva anterior")

            self.lbl_slide_ind = tk.Label(
                self.tb_nav_frame, text=f"{self.current_slide_idx + 1}/{len(self.slides)}",
                font=("Segoe UI", 8, "bold"), bg=current_bg, fg=THEME["text_secondary"]
            )
            self.lbl_slide_ind.pack(side="left", padx=2)

            self.tb_btn_next = tk.Button(
                self.tb_nav_frame, text="→", font=("Segoe UI", 9, "bold"),
                bg=current_bg, fg=self.tb_text_color,
                activebackground=THEME["bg_input"], activeforeground="#ffffff",
                relief="flat", bd=0, cursor="hand2", padx=4,
                command=self.next_slide
            )
            self.tb_btn_next.pack(side="left")
            self.add_tooltip(self.tb_btn_next, "Siguiente diapositiva")

        drag_data = {"x": 0, "y": 0}

        def on_drag_start(event):
            drag_data["x"] = event.x_root - self.tb_win.winfo_x()
            drag_data["y"] = event.y_root - self.tb_win.winfo_y()

        def on_drag_motion(event):
            nx = event.x_root - drag_data["x"]
            ny = event.y_root - drag_data["y"]
            self.tb_win.geometry(f"+{nx}+{ny}")

        for w_drag in (self.tb_bg_canvas, self.tb_display_area):
            w_drag.bind("<ButtonPress-1>", on_drag_start)
            w_drag.bind("<B1-Motion>", on_drag_motion)

        resize_data = {"x": 0, "y": 0, "w": self.tb_w, "h": self.tb_h}

        def on_resize_start(event):
            resize_data["x"] = event.x_root
            resize_data["y"] = event.y_root
            resize_data["w"] = self.tb_win.winfo_width()
            resize_data["h"] = self.tb_win.winfo_height()

        def on_resize_motion(event):
            dx = event.x_root - resize_data["x"]
            dy = event.y_root - resize_data["y"]
            nw = max(220, resize_data["w"] + dx)
            nh = max(100, resize_data["h"] + dy)
            self.tb_win.geometry(f"{nw}x{nh}")
            self.tb_win.update_idletasks()
            self.redraw_textbox_background()

        self.tb_resize_grip.bind("<ButtonPress-1>", on_resize_start)
        self.tb_resize_grip.bind("<B1-Motion>", on_resize_motion)

        self.apply_slide_visuals(self.current_slide_idx)
        self.tb_win.update_idletasks()
        self.redraw_textbox_background()

        self.tb_auto_scroll_step()

    def redraw_textbox_background(self):
        if not self.tb_win or not self.tb_win.winfo_exists():
            return
        w = self.tb_win.winfo_width()
        h = self.tb_win.winfo_height()
        r = self.tb_corner_radius
        bg_col = self.tb_bg_color

        self.tb_bg_canvas.config(width=w, height=h)
        self.tb_bg_canvas.delete("all")
        self.draw_rounded_box(
            self.tb_bg_canvas, 2, 2, w - 4, h - 4, r,
            bg_col, THEME["border"], border_w=1
        )

        self.tb_text_holder.config(bg=bg_col)
        self.tb_display_area.config(bg=bg_col, fg=self.tb_text_color)
        self.tb_close_btn.config(bg=bg_col)
        self.tb_resize_grip.config(bg=bg_col, fg=self.tb_text_color)

        has_multi = len(self.slides) > 1
        pad_x = int(r * 0.65) + 8
        pad_top = int(r * 0.45) + (18 if self.tb_is_preview else 6)
        pad_bottom = (int(r * 0.45) + 24) if has_multi else (int(r * 0.45) + 8)

        self.tb_text_holder.place(
            x=pad_x, y=pad_top,
            width=max(50, w - pad_x - 28),
            height=max(30, h - pad_top - pad_bottom)
        )

        if self.tb_preview_badge and self.tb_preview_badge.winfo_exists():
            self.tb_preview_badge.place(x=pad_x, y=6)

        self.tb_close_btn.place(x=w - (int(r * 0.4) + 22), y=int(r * 0.3) + 4)
        self.tb_resize_grip.place(x=w - (int(r * 0.4) + 12), y=h - (int(r * 0.4) + 12))

        if has_multi and self.tb_nav_frame:
            self.tb_nav_frame.config(bg=bg_col)
            if self.tb_btn_prev:
                self.tb_btn_prev.config(bg=bg_col, fg=self.tb_text_color)
            if self.tb_btn_next:
                self.tb_btn_next.config(bg=bg_col, fg=self.tb_text_color)
            if hasattr(self, "lbl_slide_ind") and self.lbl_slide_ind.winfo_exists():
                self.lbl_slide_ind.config(bg=bg_col)
            self.tb_nav_frame.place(x=w - 115, y=h - 26)

    def apply_slide_visuals(self, idx, reset_scroll=True):
        if not self.tb_win or not self.tb_win.winfo_exists():
            return
        self.current_slide_idx = idx % len(self.slides)
        slide = self.slides[self.current_slide_idx]
        self.tb_bg_color = slide["bg"]
        raw_text = slide["text"].strip() or "(Diapositiva vacía)"

        prev_yview = self.tb_display_area.yview()[0] if not reset_scroll else 0.0

        self.redraw_textbox_background()

        self.tb_display_area.config(state="normal")
        self.tb_display_area.delete("1.0", "end")
        self.setup_markdown_tags(self.tb_display_area, self.tb_active_f_size, self.tb_text_color)
        self.render_markdown(self.tb_display_area, raw_text)
        self.tb_display_area.config(state="disabled")

        if reset_scroll:
            self.tb_display_area.yview_moveto(0.0)
            self.tb_scroll_pos = 0.0
            self.tb_pause_ticks = 50
        else:
            self.tb_display_area.yview_moveto(prev_yview)

        if hasattr(self, "lbl_slide_ind") and self.lbl_slide_ind.winfo_exists():
            self.lbl_slide_ind.config(text=f"{self.current_slide_idx + 1}/{len(self.slides)}")

    def get_transition_params(self):
        mode = self.tb_transition_var.get()
        if mode == "Instantánea":
            return 0, 0
        if mode == "Rápida":
            return 4, 12
        if mode == "Lenta":
            return 12, 28
        return 7, 18

    def transition_to_slide(self, target_idx):
        if not self.tb_win or not self.tb_win.winfo_exists():
            return

        if self.tb_fade_job:
            self.root.after_cancel(self.tb_fade_job)
            self.tb_fade_job = None

        steps, interval_ms = self.get_transition_params()
        target_alpha = self.tb_target_alpha

        if steps == 0:
            self.apply_slide_visuals(target_idx, reset_scroll=True)
            self.tb_win.attributes("-alpha", target_alpha)
            self.tb_is_fading = False
            return

        min_alpha = 0.08
        step_delta = (target_alpha - min_alpha) / steps
        self.tb_is_fading = True

        def fade_out(curr_alpha):
            if not self.tb_win or not self.tb_win.winfo_exists():
                self.tb_is_fading = False
                return
            next_alpha = curr_alpha - step_delta
            if next_alpha <= min_alpha:
                self.tb_win.attributes("-alpha", min_alpha)
                self.apply_slide_visuals(target_idx, reset_scroll=True)
                fade_in(min_alpha)
            else:
                self.tb_win.attributes("-alpha", next_alpha)
                self.tb_fade_job = self.root.after(interval_ms, lambda: fade_out(next_alpha))

        def fade_in(curr_alpha):
            if not self.tb_win or not self.tb_win.winfo_exists():
                self.tb_is_fading = False
                return
            next_alpha = curr_alpha + step_delta
            if next_alpha >= target_alpha:
                self.tb_win.attributes("-alpha", target_alpha)
                self.tb_is_fading = False
                self.tb_fade_job = None
            else:
                self.tb_win.attributes("-alpha", next_alpha)
                self.tb_fade_job = self.root.after(interval_ms, lambda: fade_in(next_alpha))

        try:
            start_alpha = float(self.tb_win.attributes("-alpha"))
        except Exception:
            start_alpha = target_alpha

        fade_out(start_alpha)

    def prev_slide(self, event=None):
        if len(self.slides) > 1 and not self.tb_is_fading:
            new_idx = (self.current_slide_idx - 1) % len(self.slides)
            if self.tb_is_preview:
                self.current_slide_idx = new_idx
                self.sync_editor_to_current_slide()
            self.transition_to_slide(new_idx)

    def next_slide(self, event=None):
        if len(self.slides) > 1 and not self.tb_is_fading:
            new_idx = (self.current_slide_idx + 1) % len(self.slides)
            if self.tb_is_preview:
                self.current_slide_idx = new_idx
                self.sync_editor_to_current_slide()
            self.transition_to_slide(new_idx)

    def tb_auto_scroll_step(self):
        if not self.tb_win or not self.tb_win.winfo_exists():
            return

        speed = self.tb_active_speed
        if speed > 0:
            first, last = self.tb_display_area.yview()
            visible_ratio = last - first

            if visible_ratio < 0.999:
                if self.tb_pause_ticks > 0:
                    self.tb_pause_ticks -= 1
                else:
                    max_offset = 1.0 - visible_ratio
                    step = 0.0003 + (speed / 100.0) * 0.0045
                    self.tb_scroll_pos += step

                    if self.tb_scroll_pos >= max_offset:
                        self.tb_display_area.yview_moveto(max_offset)
                        self.tb_scroll_pos = 0.0
                        self.tb_pause_ticks = 65
                    else:
                        if self.tb_pause_ticks == 0 and self.tb_scroll_pos <= step:
                            self.tb_display_area.yview_moveto(0.0)
                        else:
                            self.tb_display_area.yview_moveto(self.tb_scroll_pos)

        self.tb_scroll_job = self.root.after(30, self.tb_auto_scroll_step)

    def hide_textbox_window(self):
        self.textbox_enabled.set(False)
        self.destroy_textbox_window()

    def destroy_textbox_window(self):
        if self.tb_scroll_job:
            self.root.after_cancel(self.tb_scroll_job)
            self.tb_scroll_job = None

        if self.tb_fade_job:
            self.root.after_cancel(self.tb_fade_job)
            self.tb_fade_job = None
        self.tb_is_fading = False

        if self.tb_win and self.tb_win.winfo_exists():
            self.tb_x = self.tb_win.winfo_x()
            self.tb_y = self.tb_win.winfo_y()
            self.tb_w = self.tb_win.winfo_width()
            self.tb_h = self.tb_win.winfo_height()
            self.tb_win.destroy()
            self.tb_win = None

        self.tb_is_preview = False

    # ==========================================================
    # 5. LUPA DE ZOOM (x2 FIJO, ARRASTRABLE CON EL MOUSE)
    # ==========================================================
    def on_zoom_toggle(self):
        if self.zoom_enabled.get():
            if not HAS_RECORDER_LIBS or not HAS_PIL:
                messagebox.showwarning(
                    "Librerías requeridas",
                    "Instala mss y Pillow para usar la Lupa de Zoom:\n"
                    "pip install mss pillow"
                )
                self.zoom_enabled.set(False)
                return
            self.show_zoom_preview_selector()
        else:
            if hasattr(self, "lbl_zoom_dims") and self.lbl_zoom_dims.winfo_exists():
                self.lbl_zoom_dims.config(text="Lupa desactivada", fg=THEME["text_disabled"])
            if self.zoom_preview_win:
                self.zoom_preview_win.destroy()
                self.zoom_preview_win = None

    def show_zoom_preview_selector(self):
        if self.zoom_preview_win:
            self.zoom_preview_win.destroy()

        self.zoom_preview_win = tk.Toplevel(self.root)
        self.zoom_preview_win.overrideredirect(True)
        self.zoom_preview_win.attributes("-topmost", True)
        t_col = "#020202"
        self.zoom_preview_win.config(bg=t_col)
        self.zoom_preview_win.attributes("-transparentcolor", t_col)

        self.set_window_capture_excluded(self.zoom_preview_win, exclude=True)

        self.zoom_prev_canvas = tk.Canvas(
            self.zoom_preview_win, bg=t_col, highlightthickness=0, cursor="fleur"
        )
        self.zoom_prev_canvas.pack(fill="both", expand=True)

        self.zoom_drag = {"mode": None, "x": 0, "y": 0, "ox": 0, "oy": 0, "ow": 0, "oh": 0}
        self.zoom_prev_canvas.bind("<ButtonPress-1>", self.on_zoom_canvas_press)
        self.zoom_prev_canvas.bind("<B1-Motion>", self.on_zoom_canvas_drag)

        self.update_zoom_preview_geometry()

    def update_zoom_preview_geometry(self):
        self.zoom_w = max(140, min(self.screen_w, self.zoom_w))
        self.zoom_h = max(100, min(self.screen_h, self.zoom_h))
        self.zoom_x = max(0, min(self.screen_w - self.zoom_w, self.zoom_x))
        self.zoom_y = max(0, min(self.screen_h - self.zoom_h, self.zoom_y))

        if hasattr(self, "lbl_zoom_dims") and self.lbl_zoom_dims.winfo_exists():
            if self.zoom_enabled.get():
                self.lbl_zoom_dims.config(
                    text=f"Posición: ({self.zoom_x}, {self.zoom_y})  |  Tamaño: {self.zoom_w}×{self.zoom_h} px",
                    fg=THEME["accent_yellow"]
                )
            else:
                self.lbl_zoom_dims.config(text="Lupa desactivada", fg=THEME["text_disabled"])

        if not self.zoom_preview_win or not self.zoom_preview_win.winfo_exists():
            return

        self.zoom_preview_win.geometry(f"{self.zoom_w}x{self.zoom_h}+{self.zoom_x}+{self.zoom_y}")
        self.zoom_prev_canvas.config(width=self.zoom_w, height=self.zoom_h)
        self.zoom_prev_canvas.delete("all")

        self.draw_rounded_box(
            self.zoom_prev_canvas, 2, 2, self.zoom_w - 4, self.zoom_h - 4,
            self.zoom_corner_radius, "", "#FFFFFF", border_w=3
        )
        banner_w = min(220, self.zoom_w - 24)
        self.zoom_prev_canvas.create_rectangle(
            14, 2, banner_w, 24,
            fill="#FFFFFF", outline=""
        )
        self.zoom_prev_canvas.create_text(
            20, 13, anchor="w",
            text=f"🔍 Lupa x2 ({self.zoom_w}×{self.zoom_h})",
            fill=THEME["dark_ink"], font=("Segoe UI", 8, "bold")
        )
        self.zoom_prev_canvas.create_polygon(
            self.zoom_w - 24, self.zoom_h - 4,
            self.zoom_w - 4, self.zoom_h - 4,
            self.zoom_w - 4, self.zoom_h - 24,
            fill="#FFFFFF", outline=THEME["dark_ink"]
        )

    def on_zoom_canvas_press(self, event):
        self.zoom_drag["x"] = event.x_root
        self.zoom_drag["y"] = event.y_root
        self.zoom_drag["ox"] = self.zoom_x
        self.zoom_drag["oy"] = self.zoom_y
        self.zoom_drag["ow"] = self.zoom_w
        self.zoom_drag["oh"] = self.zoom_h

        if event.x >= self.zoom_w - 28 and event.y >= self.zoom_h - 28:
            self.zoom_drag["mode"] = "resize"
        else:
            self.zoom_drag["mode"] = "move"

    def on_zoom_canvas_drag(self, event):
        if not self.zoom_drag["mode"]:
            return
        dx = event.x_root - self.zoom_drag["x"]
        dy = event.y_root - self.zoom_drag["y"]

        if self.zoom_drag["mode"] == "move":
            self.zoom_x = self.zoom_drag["ox"] + dx
            self.zoom_y = self.zoom_drag["oy"] + dy
        elif self.zoom_drag["mode"] == "resize":
            new_w = max(140, self.zoom_drag["ow"] + dx)
            new_h = max(100, self.zoom_drag["oh"] + dy)
            if self.zoom_x + new_w > self.screen_w:
                new_w = self.screen_w - self.zoom_x
            if self.zoom_y + new_h > self.screen_h:
                new_h = self.screen_h - self.zoom_y
            self.zoom_w = new_w
            self.zoom_h = new_h

        self.update_zoom_preview_geometry()

    def toggle_live_zoom(self):
        """Enciende o apaga la lupa x2 en vivo desde la barra flotante o su hotkey."""
        if not self.zoom_enabled.get() or not HAS_RECORDER_LIBS or not HAS_PIL:
            self.zoom_live_active.set(False)
            return
        new_state = not self.zoom_live_active.get()
        self.zoom_live_active.set(new_state)
        if not new_state:
            self.destroy_zoom_window()

    def on_live_zoom_checkbox(self):
        if not self.zoom_live_active.get():
            self.destroy_zoom_window()

    def _get_rounded_mask(self, w, h, radius):
        cached_w, cached_h, cached_r, cached_mask = self._zoom_mask_cache
        if cached_mask is not None and (cached_w, cached_h, cached_r) == (w, h, radius):
            return cached_mask

        r = max(2, min(radius, w // 2, h // 2))
        mask = Image.new("L", (w, h), 0)
        draw = ImageDraw.Draw(mask)
        draw.rounded_rectangle((0, 0, w - 1, h - 1), radius=r, fill=255)
        self._zoom_mask_cache = (w, h, radius, mask)
        return mask

    def ensure_zoom_window(self):
        out_w = self.zoom_w
        out_h = self.zoom_h
        trans_key = "#010101"

        if self.zoom_win is None or not self.zoom_win.winfo_exists():
            self.zoom_win = tk.Toplevel(self.root)
            self.zoom_win.overrideredirect(True)
            self.zoom_win.attributes("-topmost", True)
            self.zoom_win.config(bg=trans_key)
            self.zoom_win.attributes("-transparentcolor", trans_key)
            self.zoom_win.geometry(f"{out_w}x{out_h}+{self.zoom_x}+{self.zoom_y}")

            self.zoom_canvas = tk.Canvas(
                self.zoom_win, width=out_w, height=out_h,
                bg=trans_key, highlightthickness=0, cursor="fleur"
            )
            self.zoom_canvas.pack(fill="both", expand=True)

            live_drag = {"x": 0, "y": 0, "ox": self.zoom_x, "oy": self.zoom_y}

            def on_live_zoom_press(event):
                live_drag["x"] = event.x_root
                live_drag["y"] = event.y_root
                live_drag["ox"] = self.zoom_win.winfo_x()
                live_drag["oy"] = self.zoom_win.winfo_y()

            def on_live_zoom_drag(event):
                nx = max(0, min(self.screen_w - out_w, live_drag["ox"] + (event.x_root - live_drag["x"])))
                ny = max(0, min(self.screen_h - out_h, live_drag["oy"] + (event.y_root - live_drag["y"])))
                self.zoom_x = nx
                self.zoom_y = ny
                self.zoom_win.geometry(f"+{nx}+{ny}")

            self.zoom_canvas.bind("<ButtonPress-1>", on_live_zoom_press)
            self.zoom_canvas.bind("<B1-Motion>", on_live_zoom_drag)

            self.set_window_capture_excluded(self.zoom_win, exclude=True)
            self._zoom_win_size = (0, 0)

        if self._zoom_win_size != (out_w, out_h):
            self._zoom_win_size = (out_w, out_h)
            self.zoom_win.geometry(f"{out_w}x{out_h}+{self.zoom_x}+{self.zoom_y}")
            self.zoom_canvas.config(width=out_w, height=out_h)
            self.zoom_canvas.delete("all")

            self.zoom_img_item = self.zoom_canvas.create_image(0, 0, anchor="nw")
            self.draw_rounded_box(
                self.zoom_canvas, 1, 1, out_w - 2, out_h - 2,
                self.zoom_corner_radius, "", "#FFFFFF", border_w=3
            )
            self.zoom_badge_item = self.zoom_canvas.create_text(
                out_w - 14, 15, anchor="e",
                text="🔍 x2", fill="#FFFFFF", font=("Segoe UI", 8, "bold")
            )

        return out_w, out_h

    def update_zoom_window(self, cursor_x, cursor_y):
        """Mantiene la ventana fija en su posición (arrastrable con el mouse) y amplía x2."""
        if not HAS_RECORDER_LIBS or not HAS_PIL:
            return

        out_w, out_h = self.ensure_zoom_window()
        factor = self.zoom_factor

        if self._zoom_sct is None:
            self._zoom_sct = mss.mss()

        src_w = max(32, int(round(out_w / factor)))
        src_h = max(32, int(round(out_h / factor)))

        left = max(0, min(self.screen_w - src_w, int(cursor_x - src_w // 2)))
        top = max(0, min(self.screen_h - src_h, int(cursor_y - src_h // 2)))

        try:
            sct_img = self._zoom_sct.grab({
                "left": left,
                "top": top,
                "width": src_w,
                "height": src_h
            })
        except Exception:
            return

        pil_img = Image.frombytes("RGB", sct_img.size, sct_img.bgra, "raw", "BGRX")
        resampler = Image.Resampling.BILINEAR if hasattr(Image, "Resampling") else Image.BILINEAR
        zoomed = pil_img.resize((out_w, out_h), resampler)

        rounded_frame = Image.new("RGB", (out_w, out_h), (1, 1, 1))
        mask = self._get_rounded_mask(out_w, out_h, self.zoom_corner_radius)
        rounded_frame.paste(zoomed, (0, 0), mask)

        photo = ImageTk.PhotoImage(rounded_frame)
        self._zoom_photo_ref = photo
        self.zoom_canvas.itemconfig(self.zoom_img_item, image=photo)
        self.zoom_win.lift()

    def destroy_zoom_window(self):
        if self.zoom_win:
            try:
                self.zoom_win.destroy()
            except Exception:
                pass
            self.zoom_win = None
        self.zoom_canvas = None
        self.zoom_img_item = None
        self.zoom_badge_item = None
        self._zoom_win_size = (0, 0)
        self._zoom_photo_ref = None

    # ==========================================================
    # 6. CONTROLES DE GRABADOR, MOUSE Y SHOW KEYS
    # ==========================================================
    def get_aspect_ratio(self):
        fmt = self.rec_format_var.get()
        if fmt == "Fullscreen":
            return "FULLSCREEN"
        if "16:9" in fmt:
            return 16.0 / 9.0
        if "1:1" in fmt:
            return 1.0
        if "9:16" in fmt:
            return 9.0 / 16.0
        return None

    def set_rec_fullscreen(self):
        if not self.rec_enabled.get():
            return
        self.rec_format_var.set("Fullscreen")
        self.rec_x = 0
        self.rec_y = 0
        self.rec_w = self.screen_w
        self.rec_h = self.screen_h
        self.update_rec_frame_geometry()

    def on_rec_toggle(self):
        enabled = self.rec_enabled.get()
        if enabled:
            if not HAS_RECORDER_LIBS:
                messagebox.showwarning(
                    "Librerías requeridas",
                    "Instala mss, imageio-ffmpeg y numpy para grabar video:\n"
                    "pip install mss imageio-ffmpeg numpy"
                )
                self.rec_enabled.set(False)
                return
            self.combo_rec_fmt.config(state="readonly")
            self.lbl_rec_fmt.config(fg=THEME["text_primary"])
            self.btn_rec_fullscreen.config(state="normal", bg=THEME["bg_input"], fg=THEME["accent_blue"])
            self.on_rec_format_change()
            self.show_rec_frame_selector()
        else:
            self.combo_rec_fmt.config(state="disabled")
            self.lbl_rec_fmt.config(fg=THEME["text_disabled"])
            self.btn_rec_fullscreen.config(state="disabled", bg=THEME["bg_main"], disabledforeground=THEME["text_disabled"])
            self.lbl_rec_dims.config(text="Grabador desactivado", fg=THEME["text_disabled"])
            if self.rec_frame_win:
                self.rec_frame_win.destroy()
                self.rec_frame_win = None

    def on_rec_format_change(self, event=None):
        ratio = self.get_aspect_ratio()
        if ratio == "FULLSCREEN":
            self.rec_x = 0
            self.rec_y = 0
            self.rec_w = self.screen_w
            self.rec_h = self.screen_h
        elif ratio is not None:
            if ratio >= 1.0:
                w = min(int(self.screen_w * 0.65), 1280)
                h = int(round(w / ratio))
                if h > self.screen_h - 100:
                    h = self.screen_h - 100
                    w = int(round(h * ratio))
            else:
                h = min(int(self.screen_h * 0.72), 850)
                w = int(round(h * ratio))
                if w > self.screen_w - 80:
                    w = self.screen_w - 80
                    h = int(round(w / ratio))
            self.rec_w = max(160, w)
            self.rec_h = max(160, h)
            self.rec_x = max(10, (self.screen_w - self.rec_w) // 2)
            self.rec_y = max(55, (self.screen_h - self.rec_h) // 2)

        self.update_rec_frame_geometry()

    def show_rec_frame_selector(self):
        if self.rec_frame_win:
            self.rec_frame_win.destroy()

        self.rec_frame_win = tk.Toplevel(self.root)
        self.rec_frame_win.overrideredirect(True)
        self.rec_frame_win.attributes("-topmost", True)
        t_col = "#020202"
        self.rec_frame_win.config(bg=t_col)
        self.rec_frame_win.attributes("-transparentcolor", t_col)

        self.set_window_capture_excluded(self.rec_frame_win, exclude=True)

        self.rec_canvas = tk.Canvas(
            self.rec_frame_win, bg=t_col, highlightthickness=0
        )
        self.rec_canvas.pack(fill="both", expand=True)

        self.rec_drag = {"mode": None, "x": 0, "y": 0, "ox": 0, "oy": 0, "ow": 0, "oh": 0}
        self.rec_canvas.bind("<ButtonPress-1>", self.on_rec_canvas_press)
        self.rec_canvas.bind("<B1-Motion>", self.on_rec_canvas_drag)

        self.update_rec_frame_geometry()

    def update_rec_frame_geometry(self):
        self.rec_w = max(120, self.rec_w - (self.rec_w % 2))
        self.rec_h = max(120, self.rec_h - (self.rec_h % 2))
        self.rec_x = max(0, min(self.screen_w - self.rec_w, self.rec_x))
        self.rec_y = max(0, min(self.screen_h - self.rec_h, self.rec_y))

        if hasattr(self, "lbl_rec_dims") and self.lbl_rec_dims.winfo_exists():
            self.lbl_rec_dims.config(
                text=f"Área: {self.rec_w}x{self.rec_h} px | Arrastra borde o esquina ◢",
                fg=THEME["accent_red"] if self.rec_enabled.get() else THEME["text_disabled"]
            )

        if not self.rec_frame_win or not self.rec_frame_win.winfo_exists():
            return

        self.rec_frame_win.geometry(f"{self.rec_w}x{self.rec_h}+{self.rec_x}+{self.rec_y}")
        self.rec_canvas.config(width=self.rec_w, height=self.rec_h)
        self.rec_canvas.delete("all")

        if not self.is_recording:
            border_col = THEME["accent_red"]
        elif self.is_paused:
            border_col = THEME["accent_yellow"]
        else:
            border_col = THEME["accent_green"]

        self.rec_canvas.create_rectangle(
            2, 2, self.rec_w - 2, self.rec_h - 2,
            outline=border_col, width=3, dash=(8, 4)
        )

        if not self.is_recording:
            self.rec_canvas.create_rectangle(
                2, 2, min(220, self.rec_w - 2), 24,
                fill=THEME["accent_red"], outline=""
            )
            self.rec_canvas.create_text(
                10, 13, anchor="w",
                text=f"✥ Área ({self.rec_w}x{self.rec_h})",
                fill=THEME["dark_ink"], font=("Segoe UI", 8, "bold")
            )
            self.rec_canvas.create_polygon(
                self.rec_w - 22, self.rec_h - 2,
                self.rec_w - 2, self.rec_h - 2,
                self.rec_w - 2, self.rec_h - 22,
                fill=THEME["accent_red"], outline=THEME["dark_ink"]
            )

    def on_rec_canvas_press(self, event):
        if self.is_recording:
            return
        self.rec_drag["x"] = event.x_root
        self.rec_drag["y"] = event.y_root
        self.rec_drag["ox"] = self.rec_x
        self.rec_drag["oy"] = self.rec_y
        self.rec_drag["ow"] = self.rec_w
        self.rec_drag["oh"] = self.rec_h

        if event.x >= self.rec_w - 28 and event.y >= self.rec_h - 28:
            self.rec_drag["mode"] = "resize"
        else:
            self.rec_drag["mode"] = "move"

    def on_rec_canvas_drag(self, event):
        if self.is_recording or not self.rec_drag["mode"]:
            return
        dx = event.x_root - self.rec_drag["x"]
        dy = event.y_root - self.rec_drag["y"]

        if self.rec_drag["mode"] == "move":
            self.rec_x = self.rec_drag["ox"] + dx
            self.rec_y = self.rec_drag["oy"] + dy
        elif self.rec_drag["mode"] == "resize":
            new_w = max(160, self.rec_drag["ow"] + dx)
            ratio = self.get_aspect_ratio()
            if isinstance(ratio, float):
                new_h = int(round(new_w / ratio))
            else:
                new_h = max(160, self.rec_drag["oh"] + dy)

            if self.rec_x + new_w > self.screen_w:
                new_w = self.screen_w - self.rec_x
                if isinstance(ratio, float):
                    new_h = int(round(new_w / ratio))
            if self.rec_y + new_h > self.screen_h:
                new_h = self.screen_h - self.rec_y
                if isinstance(ratio, float):
                    new_w = int(round(new_h * ratio))

            self.rec_w = new_w
            self.rec_h = new_h

        self.update_rec_frame_geometry()

    def on_cursor_scale_change(self, val):
        v = int(float(val))
        self.cursor_scale_val = v
        if v <= 0:
            self.custom_cursor_size = 32
            self.lbl_cursor_size.config(
                text="Escala visual del puntero (Mouse Size): Apagado (0)",
                fg=THEME["text_secondary"]
            )
        else:
            self.custom_cursor_size = int(38 + (v * 1.1))
            self.lbl_cursor_size.config(
                text=f"Escala visual del puntero (Mouse Size): Activado ({v}%)",
                fg=THEME["accent_purple"]
            )

    def on_box_size_change(self, val):
        self.box_size = int(float(val))
        self.lbl_box.config(text=f"Tamaño de cuadro: {self.box_size} px")

        max_allowed_font = max(10, self.box_size - 12)
        self.slider_font.config(to=max_allowed_font)
        if self.font_size > max_allowed_font:
            self.font_size = max_allowed_font
            self.slider_font.set(self.font_size)
            self.lbl_font.config(text=f"Tamaño de letra: {self.font_size} px")

        if self.active_keys_enabled.get():
            self.update_preview_box()

    def on_font_size_change(self, val):
        requested = int(float(val))
        max_allowed_font = max(10, self.box_size - 12)
        self.font_size = min(requested, max_allowed_font)
        self.lbl_font.config(text=f"Tamaño de letra: {self.font_size} px")
        if self.active_keys_enabled.get():
            self.update_preview_box()

    def on_limit_change(self, val):
        self.history_limit = int(float(val))
        self.lbl_limit.config(text=f"Límite de historial en pantalla: {self.history_limit}")

    def on_history_toggle(self):
        enabled = self.active_keys_enabled.get() and self.history_enabled.get()
        if enabled:
            self.entry_hist_ms.config(state="normal")
            self.lbl_hist_ms.config(fg=THEME["text_primary"])
            self.slider_limit.config(state="normal", troughcolor=THEME["bg_input"])
            self.lbl_limit.config(fg=THEME["text_primary"])
            self.lbl_dir.config(fg=THEME["text_primary"])
        else:
            self.entry_hist_ms.config(state="disabled")
            self.lbl_hist_ms.config(fg=THEME["text_disabled"])
            self.slider_limit.config(state="disabled", troughcolor=THEME["bg_main"])
            self.lbl_limit.config(fg=THEME["text_disabled"])
            self.lbl_dir.config(fg=THEME["text_disabled"])

        for k, btn in self.dir_buttons.items():
            if enabled:
                btn.config(
                    state="normal",
                    bg=THEME["accent_blue"] if k == self.direction else THEME["bg_input"],
                    fg=THEME["dark_ink"] if k == self.direction else THEME["text_primary"]
                )
            else:
                btn.config(state="disabled", bg=THEME["bg_main"], fg=THEME["text_disabled"])

    def on_wave_width_change(self, val):
        self.wave_width = int(float(val))
        self.lbl_wave_width.config(text=f"Ancho de ondas expansivas: {self.wave_width} px")

    def on_focus_style_change(self, event=None):
        self.update_wave_width_state()

    def update_wave_width_state(self):
        is_wave = self.focus_enabled.get() and (self.focus_style_var.get() == "Ondas expansivas")
        if is_wave:
            self.lbl_wave_width.config(fg=THEME["text_primary"])
            self.slider_wave_width.config(state="normal", troughcolor=THEME["bg_input"])
        else:
            self.lbl_wave_width.config(fg=THEME["text_disabled"])
            self.slider_wave_width.config(state="disabled", troughcolor=THEME["bg_main"])

    def on_focus_toggle(self):
        if self.focus_enabled.get():
            self.lbl_focus_style.config(fg=THEME["text_primary"])
            self.combo_focus_style.config(state="readonly")
            self.btn_left_col.config(state="normal", bg=THEME["bg_input"], fg=self.left_click_color)
            self.btn_right_col.config(state="normal", bg=THEME["bg_input"], fg=self.right_click_color)
        else:
            self.lbl_focus_style.config(fg=THEME["text_disabled"])
            self.combo_focus_style.config(state="disabled")
            self.btn_left_col.config(state="disabled", bg=THEME["bg_main"], disabledforeground=THEME["text_disabled"])
            self.btn_right_col.config(state="disabled", bg=THEME["bg_main"], disabledforeground=THEME["text_disabled"])
        self.update_wave_width_state()

    def pick_left_color(self):
        if not self.focus_enabled.get():
            return
        color = colorchooser.askcolor(color=self.left_click_color, title="Color para Clic Izquierdo")[1]
        if color:
            self.left_click_color = color
            self.btn_left_col.config(fg=self.left_click_color)

    def pick_right_color(self):
        if not self.focus_enabled.get():
            return
        color = colorchooser.askcolor(color=self.right_click_color, title="Color para Clic Derecho")[1]
        if color:
            self.right_click_color = color
            self.btn_right_col.config(fg=self.right_click_color)

    def set_direction(self, d):
        if not (self.active_keys_enabled.get() and self.history_enabled.get()):
            return
        self.direction = d
        self.on_history_toggle()

    def on_prev_press(self, event):
        self.drag_data["x"] = event.x_root
        self.drag_data["y"] = event.y_root
        self.drag_data["orig_x"] = self.preview.winfo_x()
        self.drag_data["orig_y"] = self.preview.winfo_y()

    def on_prev_drag(self, event):
        dx = event.x_root - self.drag_data["x"]
        dy = event.y_root - self.drag_data["y"]
        nx = max(0, min(self.screen_w - self.box_size, self.drag_data["orig_x"] + dx))
        ny = max(0, min(self.screen_h - self.box_size, self.drag_data["orig_y"] + dy))
        self.pos_x, self.pos_y = nx, ny
        self.preview.geometry(f"{self.box_size}x{self.box_size}+{nx}+{ny}")

    def update_preview_box(self):
        if not self.preview or not self.preview.winfo_exists():
            return
        if not self.active_keys_enabled.get():
            self.preview.withdraw()
            return
        bs = self.box_size
        self.pos_x = max(0, min(self.screen_w - bs, self.pos_x))
        self.pos_y = max(0, min(self.screen_h - bs, self.pos_y))
        self.preview.geometry(f"{bs}x{bs}+{self.pos_x}+{self.pos_y}")
        self.prev_canvas.config(width=bs, height=bs)
        self.prev_canvas.delete("all")

        self.draw_rounded_box(
            self.prev_canvas, 1, 1, bs - 2, bs - 2,
            self.border_radius, THEME["bg_card"], THEME["accent_yellow"], 2
        )
        self.prev_canvas.create_text(
            bs / 2, bs / 2, text="A", fill="#ffffff",
            font=("Segoe UI", -self.font_size, "bold")
        )

    # ==========================================================
    # 7. BARRA FLOTANTE MAESTRA EN VIVO (DISEÑO PÍLDORA & AUTO-HIDE)
    # ==========================================================
    def create_floating_bar(self):
        self.floating_bar = tk.Toplevel(self.root)
        self.floating_bar.overrideredirect(True)
        self.floating_bar.attributes("-topmost", True)
        self.floating_bar.attributes("-alpha", 0.94)

        trans_key = "#010101"
        self.floating_bar.configure(bg=trans_key)
        self.floating_bar.attributes("-transparentcolor", trans_key)

        has_rec = self.rec_enabled.get()
        has_zoom = self.zoom_enabled.get()

        bar_w = 655
        if has_rec:
            bar_w += 245
        if has_zoom:
            bar_w += 135

        bar_h = 42
        bar_x = (self.screen_w - bar_w) // 2
        bar_y = 10

        self.bar_w = bar_w
        self.bar_h = bar_h
        self.bar_x = bar_x
        self.bar_visible_y = bar_y
        self.bar_hidden_y = -bar_h + 4
        self.bar_current_y = float(bar_y)
        self.bar_target_y = float(bar_y)
        self.bar_is_hidden = False
        self.bar_is_dragging = False
        self.bar_last_active_t = time.time()

        self.floating_bar.geometry(f"{bar_w}x{bar_h}+{bar_x}+{bar_y}")
        self.set_window_capture_excluded(self.floating_bar, exclude=True)

        bg_canvas = tk.Canvas(
            self.floating_bar, width=bar_w, height=bar_h,
            bg=trans_key, highlightthickness=0
        )
        bg_canvas.place(x=0, y=0, width=bar_w, height=bar_h)

        pill_bg = "#13131f"
        self.draw_rounded_box(
            bg_canvas, 1, 1, bar_w - 2, bar_h - 2,
            19, pill_bg, "#3b3e5b", border_w=1
        )
        bg_canvas.create_line(
            bar_w // 2 - 26, bar_h - 3,
            bar_w // 2 + 26, bar_h - 3,
            fill=THEME["accent_blue"], width=2, capstyle="round"
        )

        inner = tk.Frame(self.floating_bar, bg=pill_bg)
        inner.place(x=14, y=4, width=bar_w - 28, height=bar_h - 8)

        grip = tk.Label(
            inner, text="⠿", font=("Segoe UI", 11, "bold"),
            bg=pill_bg, fg="#6c7086", padx=5, cursor="fleur"
        )
        grip.pack(side="left")
        self.add_tooltip(grip, "Arrastra horizontalmente para reubicar la barra")

        bar_drag = {"x": 0, "ox": bar_x}

        def on_bar_press(e):
            self.bar_is_dragging = True
            self.bar_last_active_t = time.time()
            bar_drag["x"] = e.x_root
            bar_drag["ox"] = self.bar_x

        def on_bar_drag(e):
            nx = max(10, min(self.screen_w - self.bar_w - 10, bar_drag["ox"] + (e.x_root - bar_drag["x"])))
            self.bar_x = nx
            self.bar_last_active_t = time.time()
            self.floating_bar.geometry(f"+{nx}+{int(round(self.bar_current_y))}")

        def on_bar_release(e):
            self.bar_is_dragging = False
            self.bar_last_active_t = time.time()

        for w_drag in (bg_canvas, grip):
            w_drag.bind("<ButtonPress-1>", on_bar_press)
            w_drag.bind("<B1-Motion>", on_bar_drag)
            w_drag.bind("<ButtonRelease-1>", on_bar_release)

        if has_rec:
            self.btn_rec_toggle = tk.Button(
                inner, text="● Grabar", font=("Segoe UI", 8, "bold"),
                bg=THEME["accent_red"], fg=THEME["dark_ink"],
                activebackground="#eba0ac", activeforeground=THEME["dark_ink"],
                relief="flat", padx=10, pady=2, cursor="hand2",
                command=self.toggle_screen_recording
            )
            self.btn_rec_toggle.pack(side="left", padx=(3, 4))
            self.add_tooltip(self.btn_rec_toggle, "Inicia o finaliza la grabación de video en MP4 H.264")

            pause_hk = self.hotkeys.get("rec_pause")
            pause_tip = (
                f"Pausa o reanuda la grabación en la misma pista ({pause_hk})"
                if pause_hk else
                "Pausa o reanuda la grabación en la misma pista"
            )
            self.btn_rec_pause = tk.Button(
                inner, text="⏸ Pausar", font=("Segoe UI", 8, "bold"),
                bg="#26283b", fg=THEME["text_disabled"],
                activebackground=THEME["accent_yellow"], activeforeground=THEME["dark_ink"],
                disabledforeground=THEME["text_disabled"],
                state="disabled", relief="flat", padx=9, pady=2, cursor="hand2",
                command=self.toggle_pause_recording
            )
            self.btn_rec_pause.pack(side="left", padx=(0, 5))
            self.add_tooltip(self.btn_rec_pause, pause_tip)

        btn_stop = tk.Button(
            inner, text="■ Detener", font=("Segoe UI", 8, "bold"),
            bg="#26283b", fg=THEME["accent_red"],
            activebackground=THEME["accent_red"], activeforeground=THEME["dark_ink"],
            relief="flat", padx=10, pady=2, cursor="hand2",
            command=self.stop_running_mode
        )
        btn_stop.pack(side="left", padx=(2, 6))
        self.add_tooltip(btn_stop, "Finaliza la sesión en vivo y vuelve al panel de configuración")

        tk.Frame(inner, bg="#2f324a", width=1, height=20).pack(side="left", padx=4)

        chk_k = tk.Checkbutton(
            inner, text="Teclas activas",
            variable=self.active_keys_enabled, command=self.on_live_toggle,
            font=("Segoe UI", 8, "bold"), bg=pill_bg, fg=THEME["accent_green"],
            selectcolor="#26283b", activebackground=pill_bg,
            activeforeground=THEME["accent_green"], cursor="hand2"
        )
        chk_k.pack(side="left", padx=4)
        self.add_tooltip(chk_k, "Activa o pausa el visor de teclas en pantalla")

        chk_h = tk.Checkbutton(
            inner, text="Historial",
            variable=self.history_enabled, command=self.on_live_toggle,
            font=("Segoe UI", 8, "bold"), bg=pill_bg, fg=THEME["accent_blue"],
            selectcolor="#26283b", activebackground=pill_bg,
            activeforeground=THEME["accent_blue"], cursor="hand2"
        )
        chk_h.pack(side="left", padx=4)
        self.add_tooltip(chk_h, "Muestra u oculta las teclas anteriores en la cola")

        chk_f = tk.Checkbutton(
            inner, text="Focus Clicker",
            variable=self.focus_enabled, command=self.on_live_toggle,
            font=("Segoe UI", 8, "bold"), bg=pill_bg, fg=THEME["accent_yellow"],
            selectcolor="#26283b", activebackground=pill_bg,
            activeforeground=THEME["accent_yellow"], cursor="hand2"
        )
        chk_f.pack(side="left", padx=4)
        self.add_tooltip(chk_f, "Activa o desactiva las ondas visuales al hacer clic")

        if has_zoom:
            zoom_hk = self.hotkeys.get("zoom_toggle")
            zoom_lbl = f"Zoom ({zoom_hk})" if zoom_hk else "Zoom"
            chk_zoom = tk.Checkbutton(
                inner, text=zoom_lbl,
                variable=self.zoom_live_active, command=self.on_live_zoom_checkbox,
                font=("Segoe UI", 8, "bold"), bg=pill_bg, fg=THEME["accent_green"],
                selectcolor="#26283b", activebackground=pill_bg,
                activeforeground=THEME["accent_green"], cursor="hand2"
            )
            chk_zoom.pack(side="left", padx=4)
            self.add_tooltip(chk_zoom, "Activa o desactiva la lupa x2 en el visor fijo")

        chk_t = tk.Checkbutton(
            inner, text="Teleprompter",
            variable=self.textbox_enabled, command=self.on_live_textbox_toggle,
            font=("Segoe UI", 8, "bold"), bg=pill_bg, fg=THEME["accent_purple"],
            selectcolor="#26283b", activebackground=pill_bg,
            activeforeground=THEME["accent_purple"], cursor="hand2"
        )
        chk_t.pack(side="left", padx=4)
        self.add_tooltip(chk_t, "Muestra u oculta la ventana del Teleprompter durante la sesión")

    def update_floating_bar_visibility(self, cx, cy, now):
        """Auto-oculta la barra tras 2s de inactividad y la muestra al chocar el mouse arriba."""
        if not self.floating_bar or not self.floating_bar.winfo_exists():
            return

        in_x_zone = (self.bar_x - 30) <= cx <= (self.bar_x + self.bar_w + 30)
        hit_top_edge = (cy <= 3) and in_x_zone

        hovering_bar = (
            not self.bar_is_hidden
            and (self.bar_x - 8) <= cx <= (self.bar_x + self.bar_w + 8)
            and 0 <= cy <= (self.bar_visible_y + self.bar_h + 10)
        )

        if self.bar_is_dragging or hit_top_edge or hovering_bar:
            self.bar_last_active_t = now
            self.bar_is_hidden = False
            self.bar_target_y = float(self.bar_visible_y)
        elif (now - self.bar_last_active_t) >= 2.0:
            self.bar_is_hidden = True
            self.bar_target_y = float(self.bar_hidden_y)

        diff = self.bar_target_y - self.bar_current_y
        if abs(diff) > 0.3:
            self.bar_current_y += diff * 0.28
            self.floating_bar.geometry(f"+{self.bar_x}+{int(round(self.bar_current_y))}")
        elif self.bar_current_y != self.bar_target_y:
            self.bar_current_y = self.bar_target_y
            self.floating_bar.geometry(f"+{self.bar_x}+{int(round(self.bar_current_y))}")

    def on_live_textbox_toggle(self):
        if self.textbox_enabled.get():
            self.launch_textbox_window(is_preview=False)
        else:
            self.destroy_textbox_window()

    def toggle_screen_recording(self):
        if not self.is_recording:
            self.start_recording()
        else:
            self.stop_recording()

    def toggle_pause_recording(self):
        """Pausa o reanuda la grabación manteniendo el mismo archivo MP4 abierto."""
        if not self.is_recording:
            return

        now = time.time()
        if not self.is_paused:
            self.is_paused = True
            self.rec_pause_started_at = now
            if hasattr(self, "btn_rec_pause") and self.btn_rec_pause.winfo_exists():
                self.btn_rec_pause.config(
                    text="▶ Reanudar",
                    bg=THEME["accent_yellow"],
                    fg=THEME["dark_ink"]
                )
            if hasattr(self, "btn_rec_toggle") and self.btn_rec_toggle.winfo_exists():
                self.btn_rec_toggle.config(
                    bg=THEME["accent_yellow"],
                    fg=THEME["dark_ink"]
                )
        else:
            self.rec_paused_accum += (now - self.rec_pause_started_at)
            self.is_paused = False
            if hasattr(self, "btn_rec_pause") and self.btn_rec_pause.winfo_exists():
                self.btn_rec_pause.config(
                    text="⏸ Pausar",
                    bg="#26283b",
                    fg=THEME["accent_yellow"]
                )
            if hasattr(self, "btn_rec_toggle") and self.btn_rec_toggle.winfo_exists():
                self.btn_rec_toggle.config(
                    bg=THEME["accent_green"],
                    fg=THEME["dark_ink"]
                )

        self.update_rec_frame_geometry()

    def start_recording(self):
        if self.is_recording or not HAS_RECORDER_LIBS:
            return
        self.is_recording = True
        self.is_paused = False
        self.rec_start_time = time.time()
        self.rec_paused_accum = 0.0
        self.rec_pause_started_at = 0.0

        videos_dir = self.get_videos_folder()
        ts = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        self.rec_output_path = os.path.join(videos_dir, f"ClickeyStudio_Rec_{ts}.mp4")

        self.update_rec_frame_geometry()
        if hasattr(self, "btn_rec_toggle") and self.btn_rec_toggle.winfo_exists():
            self.btn_rec_toggle.config(text="⏹ 00:00", bg=THEME["accent_green"], fg=THEME["dark_ink"])
        if hasattr(self, "btn_rec_pause") and self.btn_rec_pause.winfo_exists():
            self.btn_rec_pause.config(
                state="normal",
                text="⏸ Pausar",
                bg="#26283b",
                fg=THEME["accent_yellow"]
            )

        self.rec_thread = threading.Thread(target=self._record_worker, daemon=True)
        self.rec_thread.start()

    def stop_recording(self):
        if not self.is_recording:
            return
        self.is_recording = False
        self.is_paused = False
        if self.rec_thread:
            self.rec_thread.join(timeout=3.0)
            self.rec_thread = None

        self.update_rec_frame_geometry()
        if hasattr(self, "btn_rec_toggle") and self.btn_rec_toggle.winfo_exists():
            self.btn_rec_toggle.config(text="● Grabar", bg=THEME["accent_red"], fg=THEME["dark_ink"])
        if hasattr(self, "btn_rec_pause") and self.btn_rec_pause.winfo_exists():
            self.btn_rec_pause.config(
                state="disabled",
                text="⏸ Pausar",
                bg="#26283b",
                fg=THEME["text_disabled"]
            )

    def _record_worker(self):
        fps = 24.0
        frame_interval = 1.0 / fps
        region = {
            "left": int(self.rec_x),
            "top": int(self.rec_y),
            "width": int(self.rec_w),
            "height": int(self.rec_h)
        }

        ffmpeg_exe = imageio_ffmpeg.get_ffmpeg_exe()
        cmd = [
            ffmpeg_exe,
            "-y",
            "-f", "rawvideo",
            "-vcodec", "rawvideo",
            "-s", f"{region['width']}x{region['height']}",
            "-pix_fmt", "bgr24",
            "-r", str(fps),
            "-i", "-",
            "-an",
            "-vcodec", "libx264",
            "-preset", "veryfast",
            "-crf", "23",
            "-pix_fmt", "yuv420p",
            "-movflags", "+faststart",
            self.rec_output_path
        ]

        startupinfo = None
        if os.name == "nt":
            startupinfo = subprocess.STARTUPINFO()
            startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW

        process = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            startupinfo=startupinfo
        )

        try:
            with mss.mss() as sct:
                while self.is_recording:
                    if self.is_paused:
                        time.sleep(0.03)
                        continue

                    t0 = time.time()
                    sct_img = sct.grab(region)
                    frame = np.asarray(sct_img)[:, :, :3].tobytes()

                    try:
                        process.stdin.write(frame)
                    except BrokenPipeError:
                        break

                    elapsed = time.time() - t0
                    sleep_t = frame_interval - elapsed
                    if sleep_t > 0:
                        time.sleep(sleep_t)
        finally:
            if process.stdin:
                process.stdin.close()
            process.wait()

    def on_live_toggle(self):
        if not self.active_keys_enabled.get():
            self.key_queue.clear()
            self.building_combo = False
        if not self.focus_enabled.get():
            self.focus_clicks.clear()

    def start_running_mode(self):
        self.capturing_hotkey_action = None

        if self.zoom_preview_win and self.zoom_preview_win.winfo_exists():
            self.zoom_x = self.zoom_preview_win.winfo_x()
            self.zoom_y = self.zoom_preview_win.winfo_y()
            self.zoom_w = self.zoom_preview_win.winfo_width()
            self.zoom_h = self.zoom_preview_win.winfo_height()
            self.zoom_preview_win.destroy()
            self.zoom_preview_win = None

        self.zoom_live_active.set(False)
        self.destroy_zoom_window()
        self.save_current_editor_slide()
        self.destroy_textbox_window()

        raw_act = self.active_ms_var.get().strip()
        act_ms = int(raw_act) if raw_act.isdigit() and int(raw_act) > 0 else 1500
        self.active_sec = act_ms / 1000.0
        self.active_ms_var.set(str(act_ms))

        raw_hist = self.history_ms_var.get().strip()
        hist_ms = int(raw_hist) if raw_hist.isdigit() and int(raw_hist) > 0 else 500
        self.history_sec = hist_ms / 1000.0
        self.history_ms_var.set(str(hist_ms))

        if self.active_keys_enabled.get() and self.preview and self.preview.winfo_exists():
            self.pos_x = self.preview.winfo_x()
            self.pos_y = self.preview.winfo_y()

        if self.preview:
            self.preview.destroy()
            self.preview = None

        self.root.withdraw()

        self.overlay = tk.Toplevel(self.root)
        self.overlay.overrideredirect(True)
        self.overlay.attributes("-topmost", True)

        self.transparent_color = "#010101"
        self.overlay.config(bg=self.transparent_color)
        self.overlay.attributes("-transparentcolor", self.transparent_color)
        self.overlay.attributes("-alpha", 0.96)
        self.overlay.geometry(f"{self.screen_w}x{self.screen_h}+0+0")

        self.canvas = tk.Canvas(
            self.overlay, width=self.screen_w, height=self.screen_h,
            bg=self.transparent_color, highlightthickness=0
        )
        self.canvas.pack()

        self.make_window_clickthrough(self.overlay)

        self.create_floating_bar()

        if self.textbox_enabled.get():
            self.launch_textbox_window(is_preview=False)

        self.key_queue.clear()
        self.focus_clicks.clear()
        self.pressed_mods.clear()
        self.building_combo = False
        self.is_running = True

        self.key_listener = keyboard.Listener(on_press=self.on_key_press, on_release=self.on_key_release)
        self.mouse_listener = mouse.Listener(on_click=self.on_mouse_click, on_scroll=self.on_mouse_scroll)
        self.key_listener.start()
        self.mouse_listener.start()

        self.render_loop()

    def stop_running_mode(self):
        if self.is_recording:
            self.stop_recording()
        self.is_running = False
        self.is_paused = False
        self.zoom_live_active.set(False)
        self.destroy_zoom_window()
        self.destroy_textbox_window()

        if self.key_listener:
            self.key_listener.stop()
            self.key_listener = None
        if self.mouse_listener:
            self.mouse_listener.stop()
            self.mouse_listener = None
        if self.overlay:
            self.overlay.destroy()
            self.overlay = None
        if self.floating_bar:
            self.floating_bar.destroy()
            self.floating_bar = None
        self.key_queue.clear()
        self.focus_clicks.clear()
        self.build_config_ui()

    def get_cursor_pos(self):
        pt = POINT()
        user32.GetCursorPos(ctypes.byref(pt))
        return pt.x, pt.y

    def draw_scaled_cursor(self, x, y, size):
        s = size / 32.0
        pts = [
            x, y,
            x, y + 26 * s,
            x + 6 * s, y + 20 * s,
            x + 11 * s, y + 30 * s,
            x + 15 * s, y + 28 * s,
            x + 10 * s, y + 18 * s,
            x + 19 * s, y + 18 * s
        ]
        border_w = max(2, int(2.2 * s))
        self.canvas.create_polygon(pts, fill="#FFFFFF", outline="#000000", width=border_w)

    def format_key_name(self, key):
        special_map = {
            keyboard.Key.space: "Space",
            keyboard.Key.enter: "Enter",
            keyboard.Key.backspace: "⌫",
            keyboard.Key.tab: "Tab",
            keyboard.Key.esc: "Esc",
            keyboard.Key.delete: "Del",
            keyboard.Key.up: "↑",
            keyboard.Key.down: "↓",
            keyboard.Key.left: "←",
            keyboard.Key.right: "→",
            keyboard.Key.caps_lock: "Caps",
            keyboard.Key.page_up: "PgUp",
            keyboard.Key.page_down: "PgDn",
            keyboard.Key.home: "Home",
            keyboard.Key.end: "End",
            keyboard.Key.insert: "Ins",
        }
        if key in special_map:
            return special_map[key]
        if hasattr(key, "name") and key.name:
            if key.name.startswith("f") and key.name[1:].isdigit():
                return key.name.upper()
            return key.name.capitalize()
        if hasattr(key, "char") and key.char:
            code = ord(key.char)
            if 1 <= code <= 26:
                return chr(code + 64)
            return key.char.upper()
        return None

    def get_modifier_name(self, key):
        if key in (keyboard.Key.ctrl_l, keyboard.Key.ctrl_r):
            return "Ctrl"
        if key in (keyboard.Key.shift, keyboard.Key.shift_l, keyboard.Key.shift_r):
            return "Shift"
        if key in (keyboard.Key.alt_l, keyboard.Key.alt_r, keyboard.Key.alt_gr):
            return "Alt"
        if key in (keyboard.Key.cmd, keyboard.Key.cmd_l, keyboard.Key.cmd_r):
            return "Win"
        return None

    def get_ordered_mods(self):
        order = ["Ctrl", "Shift", "Alt", "Win"]
        return [m for m in order if m in self.pressed_mods]

    def push_entry(self, text, is_partial=False):
        if not self.active_keys_enabled.get():
            return

        now = time.time()
        total_slots = 1 + (self.history_limit if self.history_enabled.get() else 0)

        if self.building_combo and self.key_queue:
            self.key_queue[0]["text"] = text
            self.key_queue[0]["t"] = now
            self.key_queue[0]["partial"] = is_partial
            self.building_combo = is_partial
        else:
            if total_slots > 1:
                if self.key_queue:
                    self.key_queue[0]["t"] = now
                    self.key_queue[0]["partial"] = False
                self.key_queue.insert(0, {"text": text, "t": now, "partial": is_partial})
                self.key_queue = self.key_queue[:total_slots]
            else:
                self.key_queue = [{"text": text, "t": now, "partial": is_partial}]
            self.building_combo = is_partial

    def on_key_press(self, key):
        if not self.is_running:
            return

        mod = self.get_modifier_name(key)
        if mod:
            if mod not in self.pressed_mods:
                self.pressed_mods.add(mod)
                mods_str = "+".join(self.get_ordered_mods()) + " + ..."
                self.push_entry(mods_str, is_partial=True)
            return

        label = self.format_key_name(key)
        if not label:
            return

        active_mods = self.get_ordered_mods()
        combo_str = self._build_current_combo_string(active_mods, label)

        # Verificar coincidencia con cualquier Hotkey configurado
        for action_key, assigned_combo in self.hotkeys.items():
            if assigned_combo and combo_str == assigned_combo:
                # Limpiar indicador parcial si estaba mostrando "Shift + ..."
                if self.building_combo and self.key_queue:
                    self.key_queue.pop(0)
                    self.building_combo = False
                self.root.after(0, lambda ak=action_key: self.trigger_hotkey_action(ak))
                return

        full_text = "+".join(active_mods + [label]) if active_mods else label
        self.push_entry(full_text, is_partial=False)

    def on_key_release(self, key):
        mod = self.get_modifier_name(key)
        if mod and mod in self.pressed_mods:
            self.pressed_mods.discard(mod)
            if self.building_combo and self.key_queue:
                if self.pressed_mods:
                    mods_str = "+".join(self.get_ordered_mods()) + " + ..."
                    self.key_queue[0]["text"] = mods_str
                    self.key_queue[0]["t"] = time.time()
                else:
                    self.key_queue[0]["text"] = mod
                    self.key_queue[0]["partial"] = False
                    self.building_combo = False

    def on_mouse_click(self, x, y, button, pressed):
        if not self.is_running or not pressed:
            return

        now = time.time()

        if self.focus_enabled.get():
            if button == mouse.Button.left:
                self.focus_clicks.append({"x": x, "y": y, "t": now, "color": self.left_click_color})
            elif button == mouse.Button.right:
                self.focus_clicks.append({"x": x, "y": y, "t": now, "color": self.right_click_color})

        if self.mouse_log_enabled.get() and self.active_keys_enabled.get():
            btn_map = {
                mouse.Button.left: "Clic Izq",
                mouse.Button.right: "Clic Der",
                mouse.Button.middle: "Clic Central",
            }
            label = btn_map.get(button, str(button.name).capitalize())
            active_mods = self.get_ordered_mods()
            full_text = "+".join(active_mods + [label]) if active_mods else label
            self.push_entry(full_text, is_partial=False)

    def on_mouse_scroll(self, x, y, dx, dy):
        if not self.is_running or dy == 0:
            return

        if not self.mouse_log_enabled.get() or not self.active_keys_enabled.get():
            return

        direction = "Scroll ↑" if dy > 0 else "Scroll ↓"
        now = time.time()

        if direction == self.last_scroll_dir and (now - self.last_scroll_t) < 0.18 and self.key_queue and not self.building_combo:
            self.key_queue[0]["t"] = now
            self.last_scroll_t = now
            return

        self.last_scroll_dir = direction
        self.last_scroll_t = now

        active_mods = self.get_ordered_mods()
        full_text = "+".join(active_mods + [direction]) if active_mods else direction
        self.push_entry(full_text, is_partial=False)

    def draw_rounded_box(self, canvas, x, y, w, h, r, fill_color, outline_color, border_w=2):
        r = max(0, min(r, w / 2, h / 2))
        points = [
            x + r, y,
            x + w - r, y,
            x + w, y,
            x + w, y + r,
            x + w, y + h - r,
            x + w, y + h,
            x + w - r, y + h,
            x + r, y + h,
            x, y + h,
            x, y + h - r,
            x, y + r,
            x, y
        ]
        canvas.create_polygon(points, smooth=True, fill=fill_color, outline=outline_color, width=border_w)

    def render_loop(self):
        if not self.is_running or not self.overlay:
            return

        self.canvas.delete("all")
        now = time.time()
        cx, cy = self.get_cursor_pos()

        # Actualizar auto-ocultamiento y aparición de la barra flotante
        self.update_floating_bar_visibility(cx, cy, now)

        if self.is_recording and hasattr(self, "btn_rec_toggle") and self.btn_rec_toggle.winfo_exists():
            if self.is_paused:
                active_elapsed = self.rec_pause_started_at - self.rec_start_time - self.rec_paused_accum
                mm, ss = divmod(max(0, int(active_elapsed)), 60)
                self.btn_rec_toggle.config(text=f"⏸ {mm:02d}:{ss:02d}")
            else:
                active_elapsed = now - self.rec_start_time - self.rec_paused_accum
                mm, ss = divmod(max(0, int(active_elapsed)), 60)
                self.btn_rec_toggle.config(text=f"⏹ {mm:02d}:{ss:02d}")

        # 1. Lupa de Zoom x2 (solo si está habilitada y activada en vivo)
        if self.zoom_enabled.get() and self.zoom_live_active.get():
            self.update_zoom_window(cx, cy)
        elif self.zoom_win is not None:
            self.destroy_zoom_window()

        # 2. Ondas de Focus Clicker
        if self.focus_enabled.get():
            focus_mode = self.focus_style_var.get()
            alive_focus = []
            for c in self.focus_clicks:
                dt = now - c["t"]
                if dt < 0.35:
                    alive_focus.append(c)
                    progress = dt / 0.35
                    if focus_mode == "Círculo en punta":
                        cr = 4 + progress * 22
                        fade_col = self.blend_hex_color(c["color"], self.transparent_color, max(0.15, 1.0 - progress * 0.85))
                        self.canvas.create_oval(
                            c["x"] - cr, c["y"] - cr, c["x"] + cr, c["y"] + cr,
                            fill=fade_col, outline=c["color"], width=2
                        )
                    else:
                        cr = 10 + progress * 35
                        self.canvas.create_oval(
                            c["x"] - cr, c["y"] - cr, c["x"] + cr, c["y"] + cr,
                            outline=c["color"], width=self.wave_width
                        )
            self.focus_clicks = alive_focus

        # 3. Teclas Activas e Historial
        if self.active_keys_enabled.get():
            total_slots = 1 + (self.history_limit if self.history_enabled.get() else 0)
            alive = []
            for idx, k in enumerate(self.key_queue):
                if idx == 0 and k.get("partial", False):
                    alive.append(k)
                    continue
                limit_sec = self.active_sec if idx == 0 else self.history_sec
                if (now - k["t"]) < limit_sec:
                    alive.append(k)

            if not alive:
                self.building_combo = False
            self.key_queue = alive[:total_slots]

            gap = 10
            bs = self.box_size
            offset_x = 0

            for idx, item in enumerate(self.key_queue):
                text_len = len(item["text"])
                box_w = max(bs, int(bs + (text_len - 2) * (self.font_size * 0.56))) if text_len > 2 else bs
                box_h = bs

                if idx == 0:
                    bx = self.pos_x
                    by = self.pos_y
                else:
                    if self.direction == "UP":
                        bx = self.pos_x
                        by = self.pos_y - idx * (bs + gap)
                    elif self.direction == "DOWN":
                        bx = self.pos_x
                        by = self.pos_y + idx * (bs + gap)
                    elif self.direction == "LEFT":
                        bx = self.pos_x - offset_x - box_w
                        by = self.pos_y
                    else:
                        bx = self.pos_x + offset_x
                        by = self.pos_y

                if idx == 0:
                    offset_x = box_w + gap
                else:
                    offset_x += box_w + gap

                is_newest = (idx == 0)
                is_partial = item.get("partial", False)
                bg_col = THEME["bg_card"] if is_newest else THEME["bg_input"]
                border_col = THEME["accent_blue"] if is_partial else (THEME["accent_yellow"] if is_newest else "#6c7086")
                text_col = "#ffffff" if is_newest else "#bac2de"

                self.draw_rounded_box(self.canvas, bx, by, box_w, box_h, self.border_radius, bg_col, border_col, 2)
                self.canvas.create_text(
                    bx + box_w / 2, by + box_h / 2,
                    text=item["text"], fill=text_col,
                    font=("Segoe UI", -self.font_size, "bold")
                )

        # 4. Puntero ampliado (Mouse Size)
        if self.cursor_scale_val > 0:
            self.draw_scaled_cursor(cx, cy, self.custom_cursor_size)

        if self.zoom_win and self.zoom_win.winfo_exists():
            self.zoom_win.lift()
        self.overlay.lift()
        if self.rec_frame_win and self.rec_frame_win.winfo_exists():
            self.rec_frame_win.lift()
        if self.tb_win and self.tb_win.winfo_exists():
            self.tb_win.lift()
        if self.floating_bar and self.floating_bar.winfo_exists():
            self.floating_bar.lift()
        self.root.after(16, self.render_loop)

    def quit_app(self):
        self.is_running = False
        self.is_recording = False
        self.is_paused = False
        self.destroy_zoom_window()
        try:
            if self.key_listener:
                self.key_listener.stop()
        except Exception:
            pass
        try:
            if self.mouse_listener:
                self.mouse_listener.stop()
        except Exception:
            pass
        for win in (self.tb_win, self.preview, self.overlay, self.floating_bar, self.rec_frame_win, self.zoom_preview_win, self.zoom_win):
            try:
                if win and win.winfo_exists():
                    win.destroy()
            except Exception:
                pass
        try:
            self.root.destroy()
        except Exception:
            pass
        os._exit(0)


if __name__ == "__main__":
    ClickeyStudioApp()