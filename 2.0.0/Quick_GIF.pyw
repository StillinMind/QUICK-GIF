import customtkinter as ctk
import subprocess
import os
import threading
import json
import sys
import ctypes
from tkinter import filedialog, messagebox

# Appearance Settings
ctk.set_appearance_mode("Dark")
ctk.set_default_color_theme("blue")

def get_app_dir():
    if getattr(sys, 'frozen', False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))

PRESETS_FILE = os.path.join(get_app_dir(), "presets.json")

def resolve_ffmpeg_path():
    # 1) PyInstaller onefile unpack dir
    if getattr(sys, 'frozen', False) and hasattr(sys, '_MEIPASS'):
        candidate = os.path.join(sys._MEIPASS, "ffmpeg.exe")
        if os.path.exists(candidate):
            return candidate
    # 2) Next to exe / script
    candidate = os.path.join(get_app_dir(), "ffmpeg.exe")
    if os.path.exists(candidate):
        return candidate
    # 3) Fallback to PATH
    return "ffmpeg"

class App(ctk.CTk):
    def __init__(self):
        super().__init__()

        # Single-instance mutex (Windows). If already running, exit quietly.
        if os.name == 'nt':
            self._mutex = ctypes.windll.kernel32.CreateMutexW(None, False, "QUICK_GIF_MUTEX")
            if self._mutex == 0:
                raise SystemExit("Failed to create mutex")
            if ctypes.windll.kernel32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
                messagebox.showinfo("Already running", "Програма вже запущена.")
                self.destroy()
                raise SystemExit

        self.title("Quick GIF")
        self.geometry("500x780") 
        self.resizable(False, False)

        # Variables
        self.files_to_process = []
        self.processing = False
        self.entries = {} 
        
        # Load Presets (Seeds defaults if file missing)
        self.presets = self.load_presets()

        # --- UI LAYOUT ---
        self.logo_label = ctk.CTkLabel(self, text="QUICK GIF", font=ctk.CTkFont(size=20, weight="bold"))
        self.logo_label.pack(pady=20)

        # File Selection
        self.file_frame = ctk.CTkFrame(self)
        self.file_frame.pack(pady=10, padx=20, fill="x")
        
        self.btn_select = ctk.CTkButton(self.file_frame, text="📂 Select Files (MP4)", command=self.select_files)
        self.btn_select.pack(pady=10, padx=10, fill="x")
        
        self.lbl_selected = ctk.CTkLabel(self.file_frame, text="Files selected: 0", text_color="gray")
        self.lbl_selected.pack(pady=(0, 10))

        # --- SETTINGS & PRESETS ---
        self.settings_frame = ctk.CTkFrame(self)
        self.settings_frame.pack(pady=10, padx=20, fill="x")

        # Preset Controls
        self.preset_label = ctk.CTkLabel(self.settings_frame, text="Presets:", font=ctk.CTkFont(weight="bold"))
        self.preset_label.grid(row=0, column=0, padx=10, pady=10, sticky="w")

        self.preset_var = ctk.StringVar(value="Default")
        self.preset_menu = ctk.CTkOptionMenu(self.settings_frame, variable=self.preset_var, values=list(self.presets.keys()), command=self.apply_preset)
        self.preset_menu.grid(row=0, column=1, padx=10, pady=10, sticky="ew")

        # Preset Action Buttons
        self.btn_frame = ctk.CTkFrame(self.settings_frame, fg_color="transparent")
        self.btn_frame.grid(row=1, column=0, columnspan=2, pady=5, sticky="ew")

        # 1. Update Current
        self.btn_update = ctk.CTkButton(self.btn_frame, text="💾 Update", width=80, fg_color="#F57C00", hover_color="#E65100", command=self.update_current_preset)
        self.btn_update.pack(side="left", padx=5, expand=True)

        # 2. Save As New
        self.btn_save_new = ctk.CTkButton(self.btn_frame, text="➕ New", width=80, command=self.save_as_new_preset)
        self.btn_save_new.pack(side="left", padx=5, expand=True)
        
        # 3. Delete
        self.btn_del_preset = ctk.CTkButton(self.btn_frame, text="🗑️", width=40, fg_color="#C62828", hover_color="#8E1C1C", command=self.delete_preset)
        self.btn_del_preset.pack(side="left", padx=5)

        # Divider
        ctk.CTkLabel(self.settings_frame, text="— Settings —", text_color="gray").grid(row=2, column=0, columnspan=2, pady=5)

        # Settings Entries
        self.create_setting_entry("fps", "FPS:", "15", 3)
        self.create_setting_entry("scale", "Scale (0.1 - 1.0):", "1.0", 4)
        self.create_setting_entry("speed", "Speed (1.0 = normal):", "1.0", 5)

        # Loop Switch
        self.loop_var = ctk.BooleanVar(value=False)
        self.switch_loop = ctk.CTkSwitch(self.settings_frame, text="🔁 Pendulum Loop (Boomerang)", variable=self.loop_var)
        self.switch_loop.grid(row=6, column=0, columnspan=2, pady=15, padx=10)

        # Action Area
        self.progress_bar = ctk.CTkProgressBar(self)
        self.progress_bar.set(0)
        self.progress_bar.pack(pady=10, padx=20, fill="x")

        self.btn_convert = ctk.CTkButton(self, text="🚀 START CONVERSION", command=self.start_thread, fg_color="green", hover_color="darkgreen")
        self.btn_convert.pack(pady=5, padx=20, fill="x")

        # Console Log
        self.log_box = ctk.CTkTextbox(self, height=150)
        self.log_box.pack(pady=20, padx=20, fill="both", expand=True)
        self.log_box.configure(state="disabled")

        # Apply default preset on load
        if "Default" in self.presets:
            self.apply_preset("Default")

    # --- PRESET LOGIC ---
    def load_presets(self):
        # UPDATED DEFAULTS HERE
        defaults = {
            "Default": {"fps": "15", "scale": "1.0", "speed": "1.0", "loop": False},
            "High Quality": {"fps": "25", "scale": "1.0", "speed": "1.0", "loop": False}, # Updated to 25
            "Low Quality": {"fps": "15", "scale": "0.5", "speed": "1.0", "loop": False},  # Renamed & Updated to 15
            "Fast Loop": {"fps": "15", "scale": "0.8", "speed": "1.5", "loop": True}
        }
        
        if not os.path.exists(PRESETS_FILE):
            # First run: Save defaults to file
            try:
                with open(PRESETS_FILE, "w") as f:
                    json.dump(defaults, f, indent=4)
            except Exception as e:
                print(f"Error creating preset file: {e}")
            return defaults
        else:
            # Load from file
            try:
                with open(PRESETS_FILE, "r") as f:
                    return json.load(f)
            except:
                return defaults

    def save_presets_to_file(self):
        with open(PRESETS_FILE, "w") as f:
            json.dump(self.presets, f, indent=4)

    def apply_preset(self, choice):
        data = self.presets.get(choice)
        if data:
            self.entries['fps'].delete(0, "end")
            self.entries['fps'].insert(0, data.get("fps", "15"))
            
            self.entries['scale'].delete(0, "end")
            self.entries['scale'].insert(0, data.get("scale", "1.0"))
            
            self.entries['speed'].delete(0, "end")
            self.entries['speed'].insert(0, data.get("speed", "1.0"))
            
            self.loop_var.set(data.get("loop", False))
            self.log(f"Preset loaded: {choice}")

    def update_current_preset(self):
        current_name = self.preset_var.get()
        
        new_data = {
            "fps": self.entries['fps'].get(),
            "scale": self.entries['scale'].get(),
            "speed": self.entries['speed'].get(),
            "loop": self.loop_var.get()
        }
        
        self.presets[current_name] = new_data
        self.save_presets_to_file()
        self.log(f"✅ Preset '{current_name}' updated successfully!")

    def save_as_new_preset(self):
        dialog = ctk.CTkInputDialog(text="Enter new preset name:", title="Save As New")
        name = dialog.get_input()
        
        if name:
            if name in self.presets:
                messagebox.showwarning("Exist", "Preset already exists. Use 'Update' to overwrite.")
                return

            new_data = {
                "fps": self.entries['fps'].get(),
                "scale": self.entries['scale'].get(),
                "speed": self.entries['speed'].get(),
                "loop": self.loop_var.get()
            }
            self.presets[name] = new_data
            self.save_presets_to_file()
            
            self.preset_menu.configure(values=list(self.presets.keys()))
            self.preset_var.set(name)
            self.log(f"✨ New preset saved: {name}")

    def delete_preset(self):
        current = self.preset_var.get()
        
        if len(self.presets) <= 1:
             messagebox.showwarning("Error", "You must keep at least one preset.")
             return

        if current in self.presets:
            del self.presets[current]
            self.save_presets_to_file()
            
            keys = list(self.presets.keys())
            self.preset_menu.configure(values=keys)
            
            if keys:
                self.preset_var.set(keys[0])
                self.apply_preset(keys[0])
            self.log(f"🗑️ Preset deleted: {current}")

    # --- GUI HELPERS ---
    def create_setting_entry(self, key_name, label_text, default_val, row):
        label = ctk.CTkLabel(self.settings_frame, text=label_text, anchor="w")
        label.grid(row=row, column=0, padx=10, pady=5, sticky="w")
        
        entry = ctk.CTkEntry(self.settings_frame, width=150)
        entry.insert(0, default_val)
        entry.grid(row=row, column=1, padx=10, pady=5, sticky="e")
        self.entries[key_name] = entry

    def log(self, message):
        self.log_box.configure(state="normal")
        self.log_box.insert("end", f"> {message}\n")
        self.log_box.see("end")
        self.log_box.configure(state="disabled")

    # --- LOGIC ---
    def select_files(self):
        files = filedialog.askopenfilenames(filetypes=[("MP4 files", "*.mp4")])
        if files:
            self.files_to_process = list(files)
            self.lbl_selected.configure(text=f"Files selected: {len(files)}")
            self.log(f"Loaded {len(files)} file(s).")

    def start_thread(self):
        if not self.files_to_process:
            messagebox.showwarning("Warning", "Please select files first!")
            return
        if self.processing: return

        self.processing = True
        self.btn_convert.configure(state="disabled")
        self.btn_select.configure(state="disabled")
        self.progress_bar.configure(mode="indeterminate")
        self.progress_bar.start()

        threading.Thread(target=self.process_logic, daemon=True).start()

    def process_logic(self):
        try:
            fps = self.entries['fps'].get()
            scale = self.entries['scale'].get()
            speed = self.entries['speed'].get()
            is_loop = self.loop_var.get()

            first_file = self.files_to_process[0]
            parent_folder = os.path.dirname(first_file)
            folder_name = os.path.basename(parent_folder)
            output_dir = os.path.join(parent_folder, f"GIF_{folder_name}")
            os.makedirs(output_dir, exist_ok=True)

            total = len(self.files_to_process)
            for index, file_path in enumerate(self.files_to_process):
                filename = os.path.basename(file_path)
                self.log(f"Processing [{index+1}/{total}]: {filename}...")
                output_path = os.path.join(output_dir, os.path.splitext(filename)[0] + ".gif")
                self.convert_file(file_path, output_path, fps, scale, speed, is_loop)
                self.log(f" Done: {filename}")

            self.log(" All files successfully converted!")
            if os.name == 'nt':
                os.startfile(output_dir)
            else:
                subprocess.call(['xdg-open', output_dir])

        except Exception as e:
            self.log(f" ERROR: {str(e)}")
        finally:
            self.files_to_process = []
            self.after(0, self.reset_ui)

    def reset_ui(self):
        self.processing = False
        self.progress_bar.stop()
        self.progress_bar.configure(mode="determinate")
        self.progress_bar.set(1)

        self.btn_convert.configure(state="normal")
        self.btn_select.configure(state="normal")
        self.lbl_selected.configure(text="Files selected: 0")

    def convert_file(self, input_path, output_path, fps, scale, speed, is_loop):
        # 1. Base filters
        try:
            sp_val = float(speed)
            if sp_val <= 0:
                sp_val = 1.0
            pts_factor = 1 / sp_val
        except:
            pts_factor = 1.0

        ffmpeg_exe = resolve_ffmpeg_path()

        scale_filter = f"scale=iw*{scale}:-1:flags=lanczos" 
        base_filter = f"fps={fps},setpts=PTS*{pts_factor},{scale_filter}"

        # 2. Complex Filter Construction
        if is_loop:
            filter_complex = (
                f"[0:v]{base_filter}[base];"
                f"[base]split[fwd][to_rev];"
                f"[to_rev]reverse[rev];"
                f"[fwd][rev]concat=n=2:v=1:a=0[full];"
                f"[full]split[x][z];"
                f"[x]palettegen[p];"
                f"[z][p]paletteuse"
            )
        else:
            filter_complex = (
                f"[0:v]{base_filter}[base];"
                f"[base]split[x][z];"
                f"[x]palettegen[p];"
                f"[z][p]paletteuse"
            )
            
        cmd = [
            ffmpeg_exe, "-y", 
            "-i", input_path,
            "-filter_complex", filter_complex,
            output_path
        ]

        run_kwargs = dict(stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        if os.name == 'nt' and hasattr(subprocess, 'CREATE_NO_WINDOW'):
            run_kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW

        result = subprocess.run(cmd, **run_kwargs)
        if result.returncode != 0:
            raise RuntimeError(f"ffmpeg failed: {result.stderr.strip()}")

if __name__ == "__main__":
    app = App()
    app.mainloop()