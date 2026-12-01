"""Read the Bambu Lab A1 startup G-code by section."""

import re
import sys
import tkinter as tk
from dataclasses import dataclass
from pathlib import Path
from tkinter import messagebox, ttk
from tempfile import NamedTemporaryFile
from tkinter.scrolledtext import ScrolledText


FOLDER = Path(__file__).resolve().parent
VERSION = "1.0"


def position_windows_tooltip(window):
    from ctypes import Structure, WinDLL, byref, sizeof, wintypes

    class MonitorInfo(Structure):
        _fields_ = [
            ("size", wintypes.DWORD),
            ("monitor", wintypes.RECT),
            ("work", wintypes.RECT),
            ("flags", wintypes.DWORD),
        ]

    user32 = WinDLL("user32", use_last_error=True)
    user32.GetCursorPos.argtypes = [wintypes.LPPOINT]
    user32.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
    user32.MonitorFromPoint.restype = wintypes.HMONITOR
    user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, wintypes.LPVOID]
    user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
    user32.GetAncestor.restype = wintypes.HWND
    user32.GetWindowRect.argtypes = [wintypes.HWND, wintypes.LPRECT]
    user32.SetWindowPos.argtypes = [
        wintypes.HWND, wintypes.HWND, wintypes.INT, wintypes.INT,
        wintypes.INT, wintypes.INT, wintypes.UINT,
    ]

    cursor = wintypes.POINT()
    if not user32.GetCursorPos(byref(cursor)):
        return
    monitor = user32.MonitorFromPoint(cursor, 2)  # MONITOR_DEFAULTTONEAREST
    info = MonitorInfo()
    info.size = sizeof(info)
    if not user32.GetMonitorInfoW(monitor, byref(info)):
        return

    hwnd = user32.GetAncestor(window.winfo_id(), 2)  # GA_ROOT gets the Tk wrapper.
    bounds = wintypes.RECT()
    if not hwnd or not user32.GetWindowRect(hwnd, byref(bounds)):
        return
    width, height = bounds.right - bounds.left, bounds.bottom - bounds.top
    work = info.work
    left = max(work.left, min(cursor.x + 14, work.right - width))
    top = cursor.y + 20
    if top + height > work.bottom:
        top = cursor.y - height - 8
    top = max(work.top, min(top, work.bottom - height))
    user32.SetWindowPos(hwnd, None, left, top, 0, 0, 0x0015)  # NOSIZE | NOZORDER | NOACTIVATE
SECTION_MARKERS = (
    "start to heat heatbead&hotend",
    "start printer sound",
    "avoid end stop",
    "reset machine status",
    "cog noise reduction",
    "prepare print temperature and material",
    "auto extrude cali start",
    "mech mode fast check start",
    "wipe nozzle",
    "remove waste by touching start",
    "brush material wipe nozzle",
    "wipe nozzle end",
    "bed leveling",
    "home after wipe mouth",
    "nozzle load line",
    "extrude cali test",
    "turn off light and wait extrude temperature",
    "for Textured PEI Plate , lower the nozzle as the nozzle was touching topmost of the texture when homing",
)
SECTION_TITLES = (
    "Heat bed and hotend",
    "Startup sound",
    "Avoid end stops",
    "Reset machine status",
    "Cogging noise reduction",
    "Prepare temperature and material",
    "Automatic extrusion calibration",
    "Mechanical resonance check",
    "Nozzle wipe setup",
    "Remove waste by touching",
    "Brush and wipe the nozzle",
    "Finish nozzle wiping",
    "Bed leveling",
    "Home after nozzle wiping",
    "Nozzle load line",
    "Extrusion calibration test",
    "Final temperature and light setup",
    "Textured PEI plate offset",
)

SECTION_SUMMARIES = (
    "Identifies the A1 profile and its date. The printer disables clog detection and runs a Bambu-specific startup command whose exact behavior is unverified. The two commented-out commands are skipped.",
    "Starts heating the printer. The firmware reports the heating phase, records the initial filament type, and sets the nozzle to 140 °C and the bed to the slicer's first-layer temperature. Heating continues while startup proceeds.",
    "Plays the startup tune. The printer energizes the steppers, queues the sound sequence, waits for it to finish, then releases the steppers.",
    "Moves the nozzle away from the ends of Z travel before homing. The printer switches to relative positioning, makes guarded upward and downward Z moves, then returns to absolute positioning.",
    "Restores startup motion settings. The printer sets acceleration and motor currents, turns on the logo lamp, and resets speed, flow, and remaining-time scaling.",
    "Enables stepper noise reduction and prepares for material loading. The printer homes X, moves to the Z homing area, briefly feeds and retracts filament, homes Z, and sets the nozzle temperature. It checks for a build plate if that option is enabled.",
    "Loads and purges filament. The printer moves to the left-side purge area, runs the AMS material switch when applicable, flushes filament, then moves back and forth to shake off waste. It finishes with the part fan off.",
    "Prepares for optional dynamic extrusion calibration. The printer enables filament runout and tangle detection. If calibration is enabled, it heats the nozzle, measures extrusion behavior, retries on failure, and uses fan cooling and wiping moves to clear residue.",
    "Contains a disabled mechanical resonance check. The active lines set the nozzle to 170 °C and turn the fan to full speed for cleaning. The commented-out resonance test and homing commands are skipped.",
    "Prepares for the nozzle wipe. The printer reports the cleaning phase, enables vibration suppression, turns the fan to full speed, saves the software travel-limit state, and disables those limits for the service moves.",
    "Removes waste with a series of nozzle contacts. At 170 °C, the printer retracts filament, then makes guarded Z contacts along the front edge, lifting between contact points. It then re-homes Z near the rear and scrubs the nozzle in short arcs on the exposed steel surface.",
    "Wipes the nozzle across the rear brush in two passes, stepping sideways between strokes. The printer then returns to the exposed steel surface for another arc scrub, waits for the nozzle to reach 140 °C, and restores the saved travel-limit state.",
    "Marks the end of nozzle wiping. This section contains only comments and blank lines, so the printer takes no action here.",
    "Prepares the bed for printing. The printer enables mesh compensation, waits for the bed and nozzle temperatures, and turns off the fan. If bed leveling is enabled, it probes the first-layer footprint and saves the calibration data.",
    "Homes the axes after wiping if bed leveling was skipped. The printer then moves to the front-edge priming position, runs a Bambu-specific Z preparation command, and starts heating the nozzle to the first-layer temperature.",
    "Shows an older nozzle priming sequence. The movement, heating, and extrusion commands in this section are commented out, so the printer skips them.",
    "Primes the nozzle and exercises extrusion at alternating speeds. The printer saves and clears extrusion compensation for the first line, restores it afterward, and lays down a second line if extrusion calibration is enabled. It finishes at Z 0.2 mm.",
    "Clears the startup status and waits for queued motion to finish. The accessory shutdown commands appear in the End Section.",
    "Applies a plate-specific first-layer adjustment. If Textured PEI is selected in the slicer, the printer lowers the nozzle by 0.02 mm to account for homing on the tops of the texture.",
    "Hands off to the print. The printer switches off the listed light and fan channels, enables vibration suppression and filament mass estimation, sets absolute XYZ and relative extrusion modes, and runs Bambu-specific tool and leveling commands.",
)


@dataclass(frozen=True)
class Section:
    title: str
    first: int
    last: int
    content: str
    summary: str


def load_sections(folder: Path) -> list[Section]:
    original = (folder / "default.txt").read_text(encoding="utf-8-sig").splitlines()
    if len(original) != len(LINE_EXPLANATIONS):
        raise ValueError("Expected the supplied 599-line default.txt.")

    starts = [(1, "Beginning Section")]
    cursor = 6  # Zero-based search starts just after the beginning section.
    for marker, title in zip(SECTION_MARKERS, SECTION_TITLES, strict=True):
        for index in range(cursor, 584):
            match = re.fullmatch(r";={5,}\s*(.*?)\s*={2,}\s*", original[index])
            if match and match[1] == marker:
                starts.append((index + 1, title))
                cursor = index + 1
                break
        else:
            raise ValueError(f"Missing section marker for {title}.")

    # Line 7 is a separator before the first marker. Give it to the first middle section.
    starts[1] = (7, starts[1][1])
    starts.append((585, "End Section"))

    sections = []
    for i, (first, title) in enumerate(starts):
        last = starts[i + 1][0] - 1 if i + 1 < len(starts) else len(original)
        content = original[first - 1:last]
        sections.append(Section(title, first, last, "\n".join(content) + "\n", SECTION_SUMMARIES[i]))
    return sections


class GcodeViewer(ttk.Frame):
    def __init__(self, root: tk.Tk, sections: list[Section]):
        super().__init__(root, padding=12)
        self.sections = sections
        self.current_index = None
        self.editing = False
        self.edits = {}
        self.disabled_sections = set()
        self.pack(fill="both", expand=True)

        menu_bar = tk.Menu(root)
        file_menu = tk.Menu(menu_bar, tearoff=False)
        file_menu.add_command(label="Save", command=self.save_copy)
        file_menu.add_separator()
        file_menu.add_command(label="Exit", command=root.destroy)
        menu_bar.add_cascade(label="File", menu=file_menu)
        about_menu = tk.Menu(menu_bar, tearoff=False)
        about_menu.add_command(label=f"Version {VERSION}", command=self.show_about)
        menu_bar.add_cascade(label="About", menu=about_menu)
        root.configure(menu=menu_bar)

        panes = ttk.Panedwindow(self, orient="horizontal")
        panes.pack(fill="both", expand=True)

        left = ttk.Frame(panes, padding=(0, 0, 8, 0), width=280)
        right = ttk.Frame(panes, padding=(8, 0, 0, 0))
        panes.add(left, weight=0)
        panes.add(right, weight=1)

        ttk.Label(left, text="Sections").pack(anchor="w", pady=(0, 6))
        tree_frame = ttk.Frame(left)
        tree_frame.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(tree_frame, show="tree", selectmode="browse")
        self.tree.column("#0", width=260, minwidth=170)
        scrollbar = ttk.Scrollbar(tree_frame, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        self.tree.pack(side="left", fill="both", expand=True)

        self.heading = ttk.Label(right)
        self.heading.pack(anchor="w", pady=(0, 6))
        summary_frame = ttk.LabelFrame(right, text="Section summary", padding=8)
        summary_frame.pack(side="bottom", fill="x", pady=(10, 0))
        self.summary = ttk.Label(summary_frame, justify="left", anchor="w", wraplength=600)
        self.summary.pack(fill="x")
        summary_frame.bind("<Configure>", self.resize_summary)

        self.content = ScrolledText(right, wrap="word", font="TkFixedFont", state="disabled")
        self.content.pack(fill="both", expand=True)
        self.hover_line = None
        self.hover_timer = None
        self.tooltip = None
        self.content.bind("<Motion>", self.track_hover)
        self.content.bind("<Leave>", self.clear_hover)
        self.content.bind("<MouseWheel>", self.clear_hover)
        self.content.vbar.bind("<ButtonPress-1>", self.clear_hover)

        for index, section in enumerate(sections):
            self.tree.insert("", "end", iid=str(index), text=section.title)
        self.tree.bind("<<TreeviewSelect>>", self.show_section)
        self.tree.bind("<Button-3>", self.open_section_menu)
        self.section_menu = tk.Menu(self, tearoff=False)
        self.section_menu.add_command(label="Modify", command=self.toggle_editing)
        self.section_menu.add_command(label="Disable", command=self.toggle_disabled)
        self.tree.selection_set("0")
        self.tree.focus("0")
        self.tree.focus_set()
        self.show_section()

    def show_section(self, _event=None):
        selection = self.tree.selection()
        if not selection:
            return
        index = int(selection[0])
        if index == self.current_index:
            return
        self.finish_editing()
        self.current_index = index
        self.render_section()

    def open_section_menu(self, event):
        item = self.tree.identify_row(event.y)
        if not item:
            return
        self.tree.selection_set(item)
        self.tree.focus(item)
        self.show_section()
        self.section_menu.entryconfigure(0, label="Done modifying" if self.editing else "Modify")
        self.section_menu.entryconfigure(0, state="disabled" if self.current_index in self.disabled_sections else "normal")
        self.section_menu.entryconfigure(1, label="Enable" if self.current_index in self.disabled_sections else "Disable")
        self.clear_hover()
        try:
            self.section_menu.tk_popup(event.x_root, event.y_root)
        finally:
            self.section_menu.grab_release()

    def finish_editing(self):
        if self.editing:
            text = self.content.get("1.0", "end-1c")
            if text == self.sections[self.current_index].content:
                self.edits.pop(self.current_index, None)
            else:
                self.edits[self.current_index] = text
            self.editing = False

    def toggle_editing(self):
        if self.current_index in self.disabled_sections:
            return
        if self.editing:
            self.finish_editing()
            self.render_section()
        else:
            self.clear_hover()
            self.editing = True
            self.content.configure(state="normal")
            self.content.focus_set()
            self.update_heading()

    def toggle_disabled(self):
        self.finish_editing()
        index = self.current_index
        if index in self.disabled_sections:
            self.disabled_sections.remove(index)
        else:
            self.disabled_sections.add(index)
        title = self.sections[index].title
        self.tree.item(str(index), text=f"{title} (disabled)" if index in self.disabled_sections else title)
        self.render_section()

    def update_heading(self):
        section = self.current_section
        mode = "Editing" if self.editing else "Disabled" if self.current_index in self.disabled_sections else "Read-only"
        self.heading.configure(text=f"{section.title}  |  Original lines {section.first}–{section.last}  |  {mode}")

    def render_section(self):
        self.clear_hover()
        section = self.sections[self.current_index]
        self.current_section = section
        self.update_heading()
        self.summary.configure(text=section.summary)
        self.content.configure(state="normal")
        self.content.delete("1.0", "end")
        self.content.insert("1.0", self.section_text(self.current_index))
        self.content.configure(state="disabled")
        self.content.yview_moveto(0)

    def section_text(self, index):
        text = self.edits.get(index, self.sections[index].content)
        if index not in self.disabled_sections:
            return text
        return "".join(
            line if not line.strip() or line.lstrip().startswith(";") else f"; {line}"
            for line in text.splitlines(keepends=True)
        )

    def save_copy(self):
        if self.editing:
            self.finish_editing()
            self.render_section()

        output = FOLDER / "custom.txt"
        chunks = [self.section_text(index) for index in range(len(self.sections))]
        # Keep adjacent sections on separate lines even when an edit removes a newline.
        content = "".join(chunk if not chunk or chunk.endswith("\n") else chunk + "\n" for chunk in chunks)
        temporary_path = None
        try:
            with NamedTemporaryFile(mode="w", encoding="utf-8", dir=output.parent, delete=False) as temporary:
                temporary_path = Path(temporary.name)
                temporary.write(content)
            temporary_path.replace(output)
        except OSError as error:
            if temporary_path is not None:
                try:
                    temporary_path.unlink(missing_ok=True)
                except OSError:
                    pass
            messagebox.showerror("Could not save G-code", str(error), parent=self)
            return
        messagebox.showinfo("G-code saved", f"Saved to {output}", parent=self)

    def show_about(self):
        messagebox.showinfo("About", f"Bambu Lab A1 Start G-code Viewer\nVersion {VERSION}", parent=self)

    def resize_summary(self, event):
        wraplength = max(1, event.width - 24)
        if int(self.summary.cget("wraplength")) != wraplength:
            self.summary.configure(wraplength=wraplength)

    def track_hover(self, event):
        if self.editing or self.current_index in self.edits:
            return
        index = self.content.index(f"@{event.x},{event.y}")
        row = self.content.dlineinfo(index)
        line = self.current_section.first + int(index.split(".")[0]) - 1
        if row is None or not row[1] <= event.y < row[1] + row[3] or line > self.current_section.last:
            self.clear_hover()
            return
        if line != self.hover_line:
            self.clear_hover()
            self.hover_line = line
            self.hover_timer = self.after(450, self.show_tooltip, line, event.x_root, event.y_root)

    def show_tooltip(self, line, x, y):
        self.hover_timer = None
        status = " (section disabled)" if self.current_index in self.disabled_sections else ""
        self.tooltip = tk.Toplevel(self)
        self.tooltip.withdraw()
        self.tooltip.overrideredirect(True)
        self.tooltip.attributes("-topmost", True)
        label = tk.Label(
            self.tooltip, text=f"Line {line}{status}\n{LINE_EXPLANATIONS[line - 1]}",
            justify="left", anchor="w", wraplength=380, padx=10, pady=7,
            background="#fff7d6", foreground="#211c12", relief="solid", borderwidth=1,
        )
        label.pack()
        if sys.platform == "win32":
            self.tooltip.deiconify()
            self.tooltip.update_idletasks()
            position_windows_tooltip(self.tooltip)
            return

        width, height = label.winfo_reqwidth(), label.winfo_reqheight()
        left = min(x + 14, self.winfo_screenwidth() - width)
        top = y + 20 if y + 20 + height <= self.winfo_screenheight() else y - height - 8
        self.tooltip.geometry(f"+{max(0, left)}+{max(0, top)}")
        self.tooltip.deiconify()

    def clear_hover(self, _event=None):
        self.hover_line = None
        if self.hover_timer is not None:
            self.after_cancel(self.hover_timer)
            self.hover_timer = None
        if self.tooltip is not None:
            self.tooltip.destroy()
            self.tooltip = None


def main():
    root = tk.Tk()
    root.withdraw()
    try:
        sections = load_sections(FOLDER)
    except (OSError, ValueError) as error:
        messagebox.showerror("Could not load G-code", str(error), parent=root)
        root.destroy()
        return

    root.title("Bambu Lab A1 Start G-code")
    root.geometry("1080x710")
    root.minsize(670, 380)
    GcodeViewer(root, sections)
    root.deiconify()
    root.mainloop()


# Tooltip text in original default.txt line order. The viewer reads its G-code from default.txt.
LINE_EXPLANATIONS = (
    "Profile header identifying the Bambu Lab A1.",
    "Profile date stamp, August 22, 2025.",
    "Disable nozzle clog detection.",
    "Run a Bambu-specific startup command. Its firmware behavior is unverified.",
    "Disabled in the original. If enabled: Wait for queued moves to finish before proceeding.",
    "Disabled in the original. If enabled: Report 1.717% print progress.",
    "Blank separator.",
    "Begin preheating the bed and hotend.",
    "Set printer status 2 (heating).",
    "Tell firmware the material type of the initial non-support filament, as filled in by the slicer.",
    "Set the nozzle temperature to 140 C without waiting.",
    "Set the bed temperature to [bed_temperature_initial_layer_single] (filled in by the slicer) without waiting.",
    "Blank separator.",
    "Begin the startup tune.",
    "Energize the stepper motors.",
    "Wait for queued motion, then dwell for 1 second(s).",
    "Start the Bambu startup sound sequence.",
    "Queue one sound frame. The three pitch codes are 0, 37, and 37 (0 is silent). The remaining fields set timing and levels.",
    "Queue one sound frame. The three pitch codes are 0, 41, and 41 (0 is silent). The remaining fields set timing and levels.",
    "Queue one sound frame. The three pitch codes are 0, 44, and 44 (0 is silent). The remaining fields set timing and levels.",
    "Queue one sound frame. The three pitch codes are 0, 0, and 0 (0 is silent). The remaining fields set timing and levels.",
    "Queue one sound frame. The three pitch codes are 43, 46, and 39 (0 is silent). The remaining fields set timing and levels.",
    "Queue one sound frame. The three pitch codes are 0, 0, and 0 (0 is silent). The remaining fields set timing and levels.",
    "Queue one sound frame. The three pitch codes are 0, 43, and 39 (0 is silent). The remaining fields set timing and levels.",
    "Queue one sound frame. The three pitch codes are 0, 0, and 0 (0 is silent). The remaining fields set timing and levels.",
    "Queue one sound frame. The three pitch codes are 0, 41, and 41 (0 is silent). The remaining fields set timing and levels.",
    "Queue one sound frame. The three pitch codes are 0, 44, and 44 (0 is silent). The remaining fields set timing and levels.",
    "Queue one sound frame. The three pitch codes are 0, 49, and 49 (0 is silent). The remaining fields set timing and levels.",
    "Queue one sound frame. The three pitch codes are 0, 0, and 0 (0 is silent). The remaining fields set timing and levels.",
    "Queue one sound frame. The three pitch codes are 44, 48, and 39 (0 is silent). The remaining fields set timing and levels.",
    "Queue one sound frame. The three pitch codes are 0, 0, and 0 (0 is silent). The remaining fields set timing and levels.",
    "Queue one sound frame. The three pitch codes are 0, 44, and 39 (0 is silent). The remaining fields set timing and levels.",
    "Queue one sound frame. The three pitch codes are 0, 0, and 0 (0 is silent). The remaining fields set timing and levels.",
    "Queue one sound frame. The three pitch codes are 43, 46, and 39 (0 is silent). The remaining fields set timing and levels.",
    "Wait for the startup tune to finish.",
    "Release the stepper motors after the startup sound.",
    "End the startup tune.",
    "Blank separator.",
    "Move Z to establish clearance before homing.",
    "Use relative XYZ distances from the current position.",
    "Run a guarded Z move up by up to 40 mm at 1200 mm/min using Bambu mode S2.",
    "Run a guarded Z move down by up to 15 mm at 1200 mm/min using Bambu mode S3.",
    "Use absolute XYZ coordinates.",
    "Blank separator.",
    "Restore the printer's startup motion and control settings.",
    "Disabled in the original. If enabled: Apply small axis adjustments using Bambu's firmware-specific parameters.",
    "Set acceleration to 6000 mm/s^2.",
    "Blank separator.",
    "Issue a Bambu-specific command during startup state reset. The effect of S0 P0 is unverified.",
    "Use relative XYZ distances from the current position.",
    "Set stepper current for Z to 0.3 A.",
    "Blank separator.",
    "Use absolute XYZ coordinates.",
    "Set stepper current for X to 0.65 A, Y to 1.2 A, Z to 0.6 A.",
    "Switch on the logo lamp.",
    "Use absolute XYZ coordinates.",
    "Reset the motion speed multiplier to 100%.",
    "Reset the extrusion flow multiplier to 100%.",
    "Reset remaining-time scaling to 1.0.",
    "Disabled in the original. If enabled: Disable software travel limits on X, Y, and Z for service moves.",
    "Blank separator.",
    "Begin the stepper cogging-noise reduction setup.",
    "Enable stepper cogging-noise reduction.",
    "Blank separator.",
    "Set printer status 13 (homing).",
    "Blank separator.",
    "Run the Bambu profile's X homing command.",
    "Use relative XYZ distances from the current position.",
    "Move by Z 5 mm, set feedrate to 1200 mm/min.",
    "Use absolute XYZ coordinates.",
    "Move to X 128 mm, set feedrate to 30000 mm/min.",
    "Move to Y 254 mm, set feedrate to 3000 mm/min.",
    "Use relative XYZ distances from the current position.",
    "Move by Z -5 mm, set feedrate to 1200 mm/min.",
    "Blank separator.",
    "Wait for the nozzle temperature using 25 C. H140 supplies the upper bound for Bambu's temperature-window wait.",
    "Blank separator.",
    "Set stepper current for E to 0.3 A.",
    "Use relative extrusion. Each E value is a filament amount for that move.",
    "Extrude 10 mm of filament, set feedrate to 1200 mm/min.",
    "Retract 0.5 mm of filament, set feedrate to 30 mm/min.",
    "Restore default stepper current settings.",
    "Blank separator.",
    "Home Z in low-precision mode (P0), with Bambu temperature parameter T140.",
    "Set the nozzle temperature to {nozzle_temperature_initial_layer[initial_extruder]} (filled in by the slicer) without waiting.",
    "Blank separator.",
    "Read build_plate_detect_flag for the next firmware conditional.",
    "Start a firmware block that runs if build_plate_detect_flag is true.",
    "Run Bambu's build-plate detection routine.",
    "Use absolute XYZ coordinates.",
    "Move to Z 5 mm, set feedrate to 1200 mm/min.",
    "End the firmware block for build_plate_detect_flag.",
    "Blank separator.",
    "Disabled in the original. If enabled: Wait for queued moves to finish before proceeding.",
    "Disabled in the original. If enabled: Report 1.717% print progress.",
    "Blank separator.",
    "Begin material loading and nozzle temperature preparation.",
    "Set printer status 24 (filament and temperature preparation).",
    "Blank separator.",
    "Wait for queued moves to finish before proceeding.",
    "Disabled in the original. If enabled: Enable nozzle clog detection.",
    "Disable software travel limits on X, Y, and Z for service moves.",
    "Enable mechanical vibration suppression.",
    "Blank separator.",
    "Use absolute XYZ coordinates.",
    "Move to X -28.5 mm, set feedrate to 30000 mm/min. This position is on the left-side purge and wipe path.",
    "Move to X -48.2 mm, set feedrate to 3000 mm/min. This position is on the left-side purge and wipe path.",
    "Blank separator.",
    "Enable AMS filament-slot remapping.",
    "Begin the AMS material-switch block for the initial non-support filament.",
    "Set printer status 4 (filament change).",
    "Wait for queued moves to finish before proceeding.",
    "Temporarily mark filament type as unknown.",
    "Wait for the nozzle temperature using [nozzle_temperature_initial_layer] (filled in by the slicer).",
    "Set the nozzle temperature to 250 C without waiting.",
    "Wait for queued moves to finish before proceeding.",
    "Select the slicer-designated initial non-support filament.",
    "Move to X -48.2 mm, set feedrate to 3000 mm/min. This position is on the left-side purge and wipe path.",
    "Wait for queued moves to finish before proceeding.",
    "Blank separator.",
    "Set AMS flushing parameters. Divide volumetric speed by 2.4053 mm^2 (the area of 1.75 mm filament), then multiply by 60 for mm/min. The slicer supplies the flush temperature.",
    "Wait for the nozzle temperature using 250 C.",
    "Set fan channel 1 off.",
    "Reset the extruder coordinate to zero without moving filament.",
    "Extrude 50 mm of filament, set feedrate to 200 mm/min.",
    "Wait for queued moves to finish before proceeding.",
    "Tell firmware the material type of the initial non-support filament, as filled in by the slicer.",
    "Finish the AMS material-switch block for the selected filament.",
    "Blank separator.",
    "Wait for the nozzle temperature using {flush_temperatures[initial_no_support_extruder]} (filled in by the slicer). H300 supplies the upper bound for Bambu's temperature-window wait.",
    "Reset the extruder coordinate to zero without moving filament.",
    "Extrude 50 mm of filament, set feedrate to 200 mm/min.",
    "Wait for queued moves to finish before proceeding.",
    "Set fan channel 1 to 178/255.",
    "Reset the extruder coordinate to zero without moving filament.",
    "Extrude 5 mm of filament, set feedrate to 200 mm/min.",
    "Set the nozzle temperature to {nozzle_temperature_initial_layer[initial_no_support_extruder]} (filled in by the slicer) without waiting.",
    "Reset the extruder coordinate to zero without moving filament.",
    "Retract 0.5 mm of filament, set feedrate to 300 mm/min.",
    "Blank separator.",
    "Move to X -28.5 mm, set feedrate to 30000 mm/min. This position is on the left-side purge and wipe path.",
    "Move to X -48.2 mm, set feedrate to 3000 mm/min. This position is on the left-side purge and wipe path.",
    "Move to X -28.5 mm, set feedrate to 30000 mm/min. This pass shakes loose purge waste.",
    "Move to X -48.2 mm, set feedrate to 3000 mm/min. This position is on the left-side purge and wipe path.",
    "Move to X -28.5 mm, set feedrate to 30000 mm/min. This pass shakes loose purge waste.",
    "Move to X -48.2 mm, set feedrate to 3000 mm/min. This position is on the left-side purge and wipe path.",
    "Blank separator.",
    "Disabled in the original. If enabled: Disable nozzle clog detection.",
    "Blank separator.",
    "Wait for queued moves to finish before proceeding.",
    "Set fan channel 1 off.",
    "Section marker for prepare print temperature and material end.",
    "Blank separator.",
    "Disabled in the original. If enabled: Wait for queued moves to finish before proceeding.",
    "Disabled in the original. If enabled: Report 1.717% print progress.",
    "Blank separator.",
    "Begin the automatic extrusion calibration sequence.",
    "Enable mechanical vibration suppression.",
    "Disabled in the original. If enabled: Enable nozzle clog detection.",
    "Blank separator.",
    "Use absolute XYZ coordinates.",
    "Use relative extrusion. Each E value is a filament amount for that move.",
    "Issue Bambu's special T1000 tool-selection command. Its exact firmware effect is unverified.",
    "Move to X -48.2 mm, Y 0 mm, Z 10 mm, set feedrate to 10000 mm/min. This position is on the left-side purge and wipe path.",
    "Wait for queued moves to finish before proceeding.",
    "Temporarily mark filament type as unknown.",
    "Blank separator.",
    "Enable filament runout detection.",
    "Wait for queued motion, then dwell for 10 ms.",
    "Enable filament tangle detection.",
    "Wait for queued motion, then dwell for 2 second(s).",
    "Blank separator.",
    "Tell firmware the material type of the initial non-support filament, as filled in by the slicer.",
    "Blank separator.",
    "Disabled in the original. If enabled: Force the extrusion calibration flag on.",
    "Read extrude_cali_flag for the next firmware conditional.",
    "Blank separator.",
    "Start a firmware block that runs if extrude_cali_flag is true.",
    "Set printer status 8 (extrusion calibration).",
    "Blank separator.",
    "Wait for the nozzle temperature using {nozzle_temperature[initial_extruder]} (filled in by the slicer).",
    "Extrude 10 mm of filament, use slicer-calculated feedrate {outer_wall_volumetric_speed/2.4*60}.",
    "Run dynamic extrusion compensation calibration using a filament speed derived from outer-wall flow and the configured nozzle diameter. A0.3 is a firmware calibration parameter.",
    "Blank separator.",
    "Set fan channel 1 to 255/255 (full speed).",
    "Wait for queued motion, then dwell for 5 second(s).",
    "Move to X -28.5 mm, set feedrate to 18000 mm/min. This position is on the left-side purge and wipe path.",
    "Move to X -48.2 mm, set feedrate to 3000 mm/min. This position is on the left-side purge and wipe path.",
    "Move to X -28.5 mm, set feedrate to 18000 mm/min. This pass shakes loose purge waste.",
    "Move to X -48.2 mm, set feedrate to 3000 mm/min. This position is on the left-side purge and wipe path.",
    "Move to X -28.5 mm, set feedrate to 12000 mm/min. This pass shakes loose purge waste.",
    "Move to X -48.2 mm, set feedrate to 3000 mm/min. This position is on the left-side purge and wipe path.",
    "Wait for queued moves to finish before proceeding.",
    "Set fan channel 1 off.",
    "Blank separator.",
    "Check the result of the last extrusion calibration for the next conditional.",
    "Start a firmware block that runs if last extrusion calibration succeeded is false.",
    "Run dynamic extrusion compensation calibration using a filament speed derived from outer-wall flow and the configured nozzle diameter. A0.3 is a firmware calibration parameter.",
    "Set fan channel 1 to 255/255 (full speed).",
    "Wait for queued motion, then dwell for 5 second(s).",
    "Move to X -28.5 mm, set feedrate to 18000 mm/min. This position is on the left-side purge and wipe path.",
    "Move to X -48.2 mm, set feedrate to 3000 mm/min. This position is on the left-side purge and wipe path.",
    "Move to X -28.5 mm, set feedrate to 18000 mm/min. This pass shakes loose purge waste.",
    "Move to X -48.2 mm, set feedrate to 3000 mm/min. This position is on the left-side purge and wipe path.",
    "Move to X -28.5 mm, set feedrate to 12000 mm/min. This pass shakes loose purge waste.",
    "Wait for queued moves to finish before proceeding.",
    "Set fan channel 1 off.",
    "End the firmware block for last extrusion calibration succeeded.",
    "Blank separator.",
    "Move to X -48.2 mm, set feedrate to 3000 mm/min. This position is on the left-side purge and wipe path.",
    "Wait for queued moves to finish before proceeding.",
    "Run the next Bambu extrusion calibration command with the derived filament speed and nozzle diameter. The exact A, E, and S meanings are unverified.",
    "Set fan channel 1 to 178/255.",
    "Wait for queued motion, then dwell for 7 second(s).",
    "Move to X -28.5 mm, set feedrate to 18000 mm/min. This position is on the left-side purge and wipe path.",
    "Move to X -48.2 mm, set feedrate to 3000 mm/min. This position is on the left-side purge and wipe path.",
    "Move to X -28.5 mm, set feedrate to 18000 mm/min. This pass shakes loose purge waste.",
    "Move to X -48.2 mm, set feedrate to 3000 mm/min. This position is on the left-side purge and wipe path.",
    "Move to X -28.5 mm, set feedrate to 12000 mm/min. This pass shakes loose purge waste.",
    "Move to X -48.2 mm, set feedrate to 3000 mm/min. This position is on the left-side purge and wipe path.",
    "Wait for queued moves to finish before proceeding.",
    "Set fan channel 1 off.",
    "End the firmware block for extrude_cali_flag.",
    "Blank separator.",
    "Disabled in the original. If enabled: Disable nozzle clog detection.",
    "Section marker for auto extrude calibration end.",
    "Blank separator.",
    "Disabled in the original. If enabled: Wait for queued moves to finish before proceeding.",
    "Disabled in the original. If enabled: Report 1.717% print progress.",
    "Blank separator.",
    "Set the nozzle temperature to 170 C without waiting.",
    "Set the default part cooling fan to 255/255 (full speed).",
    "Blank separator.",
    "Begin the disabled mechanical resonance check sequence.",
    "Disabled in the original. If enabled: Set printer status 3 (mechanical check).",
    "Blank separator.",
    "Disabled in the original. If enabled: Move to X 128 mm, Y 128 mm, set feedrate to 20000 mm/min.",
    "Disabled in the original. If enabled: Move to Z 5 mm, set feedrate to 1200 mm/min.",
    "Disabled in the original. If enabled: Wait for queued motion, then dwell for 200 ms.",
    "Disabled in the original. If enabled: Run a Bambu mechanical resonance check on channel Q1 using firmware-specific test parameters.",
    "Disabled in the original. If enabled: Run the follow-up firmware step for the mechanical resonance check on channel Q1.",
    "Blank separator.",
    "Disabled in the original. If enabled: Run a Bambu mechanical resonance check on channel Q1 using firmware-specific test parameters.",
    "Disabled in the original. If enabled: Run the follow-up firmware step for the mechanical resonance check.",
    "Blank separator.",
    "Disabled in the original. If enabled: Move to X 128 mm, Y 128 mm, set feedrate to 20000 mm/min.",
    "Disabled in the original. If enabled: Move to Z 5 mm, set feedrate to 1200 mm/min.",
    "Disabled in the original. If enabled: Wait for queued motion, then dwell for 200 ms.",
    "Disabled in the original. If enabled: Run a Bambu mechanical resonance check on channel Q0 using firmware-specific test parameters.",
    "Disabled in the original. If enabled: Run the follow-up firmware step for the mechanical resonance check on channel Q0.",
    "Blank separator.",
    "Disabled in the original. If enabled: Run a Bambu mechanical resonance check on channel Q0 using firmware-specific test parameters.",
    "Disabled in the original. If enabled: Run the follow-up firmware step for the mechanical resonance check.",
    "Blank separator.",
    "Disabled in the original. If enabled: Enable mechanical vibration suppression.",
    "Disabled in the original. If enabled: Set feedrate to 30000 mm/min.",
    "Disabled in the original. If enabled: Move to X 0 mm, Y 5 mm, reuse the current feedrate.",
    "Disabled in the original. If enabled: Run the Bambu profile's X homing command.",
    "Blank separator.",
    "Disabled in the original. If enabled: Move to Z 4 mm, set feedrate to 1200 mm/min.",
    "Blank separator.",
    "Section marker for mech mode fast check end.",
    "Blank separator.",
    "Disabled in the original. If enabled: Wait for queued moves to finish before proceeding.",
    "Disabled in the original. If enabled: Report 1.717% print progress.",
    "Blank separator.",
    "Section marker for wipe nozzle.",
    "Set printer status 14 (nozzle cleaning).",
    "Blank separator.",
    "Enable mechanical vibration suppression.",
    "Set the default part cooling fan to 255/255 (full speed).",
    "Save the current software travel-limit state.",
    "Disable software travel limits on X, Y, and Z for service moves.",
    "Blank separator.",
    "Begin removing waste by lowering the nozzle at successive points.",
    "Blank separator.",
    "Set the nozzle temperature to 170 C without waiting.",
    "Blank separator.",
    "Use relative extrusion. Each E value is a filament amount for that move.",
    "Retract 1 mm of filament, set feedrate to 500 mm/min.",
    "Use absolute XYZ coordinates.",
    "Use relative extrusion. Each E value is a filament amount for that move.",
    "Blank separator.",
    "Wait for the nozzle temperature using 170 C.",
    "Move to X 108 mm, Y -0.5 mm, set feedrate to 30000 mm/min.",
    "Run a guarded Z move down by up to 5 mm at 1200 mm/min using Bambu mode S3.",
    "Move to Z 2 mm, lift between contact points, set feedrate to 1200 mm/min.",
    "Move to X 110 mm, set feedrate to 10000 mm/min.",
    "Run a guarded Z move down by up to 5 mm at 1200 mm/min using Bambu mode S3.",
    "Move to Z 2 mm, lift between contact points, set feedrate to 1200 mm/min.",
    "Move to X 112 mm, set feedrate to 10000 mm/min.",
    "Run a guarded Z move down by up to 5 mm at 1200 mm/min using Bambu mode S3.",
    "Move to Z 2 mm, lift between contact points, set feedrate to 1200 mm/min.",
    "Move to X 114 mm, set feedrate to 10000 mm/min.",
    "Run a guarded Z move down by up to 5 mm at 1200 mm/min using Bambu mode S3.",
    "Move to Z 2 mm, lift between contact points, set feedrate to 1200 mm/min.",
    "Move to X 116 mm, set feedrate to 10000 mm/min.",
    "Run a guarded Z move down by up to 5 mm at 1200 mm/min using Bambu mode S3.",
    "Move to Z 2 mm, lift between contact points, set feedrate to 1200 mm/min.",
    "Move to X 118 mm, set feedrate to 10000 mm/min.",
    "Run a guarded Z move down by up to 5 mm at 1200 mm/min using Bambu mode S3.",
    "Move to Z 2 mm, lift between contact points, set feedrate to 1200 mm/min.",
    "Move to X 120 mm, set feedrate to 10000 mm/min.",
    "Run a guarded Z move down by up to 5 mm at 1200 mm/min using Bambu mode S3.",
    "Move to Z 2 mm, lift between contact points, set feedrate to 1200 mm/min.",
    "Move to X 122 mm, set feedrate to 10000 mm/min.",
    "Run a guarded Z move down by up to 5 mm at 1200 mm/min using Bambu mode S3.",
    "Move to Z 2 mm, lift between contact points, set feedrate to 1200 mm/min.",
    "Move to X 124 mm, set feedrate to 10000 mm/min.",
    "Run a guarded Z move down by up to 5 mm at 1200 mm/min using Bambu mode S3.",
    "Move to Z 2 mm, lift between contact points, set feedrate to 1200 mm/min.",
    "Move to X 126 mm, set feedrate to 10000 mm/min.",
    "Run a guarded Z move down by up to 5 mm at 1200 mm/min using Bambu mode S3.",
    "Move to Z 2 mm, lift between contact points, set feedrate to 1200 mm/min.",
    "Move to X 128 mm, set feedrate to 10000 mm/min.",
    "Run a guarded Z move down by up to 5 mm at 1200 mm/min using Bambu mode S3.",
    "Move to Z 2 mm, lift between contact points, set feedrate to 1200 mm/min.",
    "Move to X 130 mm, set feedrate to 10000 mm/min.",
    "Run a guarded Z move down by up to 5 mm at 1200 mm/min using Bambu mode S3.",
    "Move to Z 2 mm, lift between contact points, set feedrate to 1200 mm/min.",
    "Move to X 132 mm, set feedrate to 10000 mm/min.",
    "Run a guarded Z move down by up to 5 mm at 1200 mm/min using Bambu mode S3.",
    "Move to Z 2 mm, lift between contact points, set feedrate to 1200 mm/min.",
    "Move to X 134 mm, set feedrate to 10000 mm/min.",
    "Run a guarded Z move down by up to 5 mm at 1200 mm/min using Bambu mode S3.",
    "Move to Z 2 mm, lift between contact points, set feedrate to 1200 mm/min.",
    "Move to X 136 mm, set feedrate to 10000 mm/min.",
    "Run a guarded Z move down by up to 5 mm at 1200 mm/min using Bambu mode S3.",
    "Move to Z 2 mm, lift between contact points, set feedrate to 1200 mm/min.",
    "Move to X 138 mm, set feedrate to 10000 mm/min.",
    "Run a guarded Z move down by up to 5 mm at 1200 mm/min using Bambu mode S3.",
    "Move to Z 2 mm, lift between contact points, set feedrate to 1200 mm/min.",
    "Move to X 140 mm, set feedrate to 10000 mm/min.",
    "Run a guarded Z move down by up to 5 mm at 1200 mm/min using Bambu mode S3.",
    "Move to Z 2 mm, lift between contact points, set feedrate to 1200 mm/min.",
    "Move to X 142 mm, set feedrate to 10000 mm/min.",
    "Run a guarded Z move down by up to 5 mm at 1200 mm/min using Bambu mode S3.",
    "Move to Z 2 mm, lift between contact points, set feedrate to 1200 mm/min.",
    "Move to X 144 mm, set feedrate to 10000 mm/min.",
    "Run a guarded Z move down by up to 5 mm at 1200 mm/min using Bambu mode S3.",
    "Move to Z 2 mm, lift between contact points, set feedrate to 1200 mm/min.",
    "Move to X 146 mm, set feedrate to 10000 mm/min.",
    "Run a guarded Z move down by up to 5 mm at 1200 mm/min using Bambu mode S3.",
    "Move to Z 2 mm, lift between contact points, set feedrate to 1200 mm/min.",
    "Move to X 148 mm, set feedrate to 10000 mm/min.",
    "Run a guarded Z move down by up to 5 mm at 1200 mm/min using Bambu mode S3.",
    "Blank separator.",
    "Move to Z 5 mm, set feedrate to 30000 mm/min.",
    "Section marker for remove waste by touching end.",
    "Blank separator.",
    "Move to Z 10 mm, set feedrate to 1200 mm/min.",
    "Move to X 118 mm, Y 261 mm, set feedrate to 30000 mm/min.",
    "Move to Z 5 mm, set feedrate to 1200 mm/min.",
    "Wait for the nozzle temperature using {nozzle_temperature_initial_layer[initial_extruder]-50} (filled in by the slicer).",
    "Blank separator.",
    "Home Z in low-precision mode (P0), with Bambu temperature parameter T300.",
    "Disable bed mesh compensation.",
    "Set the nozzle temperature to 140 C without waiting.",
    "Move to Z 5 mm, set feedrate to 20000 mm/min.",
    "Blank separator.",
    "Move to X 128 mm, Y 261 mm, set feedrate to 20000 mm/min.",
    "Move to Z -1.01 mm, set feedrate to 1200 mm/min. Bring the nozzle down to the steel wiping surface.",
    "Blank separator.",
    "Use relative XYZ distances from the current position.",
    "Wipe with a clockwise XY semicircle. Move X by 2 mm with the center 1 mm from the start in X and 0 mm in Y. Set feedrate to 2000.1 mm/min.",
    "Wipe with a clockwise XY semicircle. Move X by -1.5 mm with the center -0.75 mm from the start in X and 0 mm in Y. Reuse the arc feedrate.",
    "Wipe with a clockwise XY semicircle. Move X by 2 mm with the center 1 mm from the start in X and 0 mm in Y. Reuse the arc feedrate.",
    "Wipe with a clockwise XY semicircle. Move X by -1.5 mm with the center -0.75 mm from the start in X and 0 mm in Y. Reuse the arc feedrate.",
    "Wipe with a clockwise XY semicircle. Move X by 2 mm with the center 1 mm from the start in X and 0 mm in Y. Reuse the arc feedrate.",
    "Wipe with a clockwise XY semicircle. Move X by -1.5 mm with the center -0.75 mm from the start in X and 0 mm in Y. Reuse the arc feedrate.",
    "Wipe with a clockwise XY semicircle. Move X by 2 mm with the center 1 mm from the start in X and 0 mm in Y. Reuse the arc feedrate.",
    "Wipe with a clockwise XY semicircle. Move X by -1.5 mm with the center -0.75 mm from the start in X and 0 mm in Y. Reuse the arc feedrate.",
    "Wipe with a clockwise XY semicircle. Move X by 2 mm with the center 1 mm from the start in X and 0 mm in Y. Reuse the arc feedrate.",
    "Wipe with a clockwise XY semicircle. Move X by -1.5 mm with the center -0.75 mm from the start in X and 0 mm in Y. Reuse the arc feedrate.",
    "Wipe with a clockwise XY semicircle. Move X by 2 mm with the center 1 mm from the start in X and 0 mm in Y. Reuse the arc feedrate.",
    "Wipe with a clockwise XY semicircle. Move X by -1.5 mm with the center -0.75 mm from the start in X and 0 mm in Y. Reuse the arc feedrate.",
    "Wipe with a clockwise XY semicircle. Move X by 2 mm with the center 1 mm from the start in X and 0 mm in Y. Reuse the arc feedrate.",
    "Wipe with a clockwise XY semicircle. Move X by -1.5 mm with the center -0.75 mm from the start in X and 0 mm in Y. Reuse the arc feedrate.",
    "Wipe with a clockwise XY semicircle. Move X by 2 mm with the center 1 mm from the start in X and 0 mm in Y. Reuse the arc feedrate.",
    "Wipe with a clockwise XY semicircle. Move X by -1.5 mm with the center -0.75 mm from the start in X and 0 mm in Y. Reuse the arc feedrate.",
    "Wipe with a clockwise XY semicircle. Move X by 2 mm with the center 1 mm from the start in X and 0 mm in Y. Reuse the arc feedrate.",
    "Wipe with a clockwise XY semicircle. Move X by -1.5 mm with the center -0.75 mm from the start in X and 0 mm in Y. Reuse the arc feedrate.",
    "Wipe with a clockwise XY semicircle. Move X by 2 mm with the center 1 mm from the start in X and 0 mm in Y. Reuse the arc feedrate.",
    "Wipe with a clockwise XY semicircle. Move X by -1.5 mm with the center -0.75 mm from the start in X and 0 mm in Y. Reuse the arc feedrate.",
    "Blank separator.",
    "Use absolute XYZ coordinates.",
    "Move to Z 10 mm, set feedrate to 1200 mm/min.",
    "Blank separator.",
    "Begin wiping the nozzle back and forth across the brush.",
    "Blank separator.",
    "Use absolute XYZ coordinates.",
    "Move to Y 250 mm, set feedrate to 30000 mm/min.",
    "Move to X 55 mm, reuse the current feedrate.",
    "Move to Z 1.300 mm, set feedrate to 1200 mm/min.",
    "Move to Y 262.5 mm, set feedrate to 6000 mm/min.",
    "Use relative XYZ distances from the current position.",
    "Move by X -35 mm, set feedrate to 30000 mm/min.",
    "Move by Y -0.5 mm, shift to the next brush pass, reuse the current feedrate.",
    "Move by X 45 mm, reuse the current feedrate.",
    "Move by Y -0.5 mm, shift to the next brush pass, reuse the current feedrate.",
    "Move by X -45 mm, reuse the current feedrate.",
    "Move by Y -0.5 mm, shift to the next brush pass, reuse the current feedrate.",
    "Move by X 45 mm, reuse the current feedrate.",
    "Move by Y -0.5 mm, shift to the next brush pass, reuse the current feedrate.",
    "Move by X -45 mm, reuse the current feedrate.",
    "Move by Y -0.5 mm, shift to the next brush pass, reuse the current feedrate.",
    "Move by X 45 mm, reuse the current feedrate.",
    "Move by Z 5.000 mm, set feedrate to 1200 mm/min.",
    "Blank separator.",
    "Use absolute XYZ coordinates.",
    "Move to X 30 mm, Y 250.000 mm, set feedrate to 30000 mm/min.",
    "Move to Z 1.300 mm, set feedrate to 1200 mm/min.",
    "Move to Y 262.5 mm, set feedrate to 6000 mm/min.",
    "Use relative XYZ distances from the current position.",
    "Move by X 35 mm, set feedrate to 30000 mm/min.",
    "Move by Y -0.5 mm, shift to the next brush pass, reuse the current feedrate.",
    "Move by X -45 mm, reuse the current feedrate.",
    "Move by Y -0.5 mm, shift to the next brush pass, reuse the current feedrate.",
    "Move by X 45 mm, reuse the current feedrate.",
    "Move by Y -0.5 mm, shift to the next brush pass, reuse the current feedrate.",
    "Move by X -45 mm, reuse the current feedrate.",
    "Move by Y -0.5 mm, shift to the next brush pass, reuse the current feedrate.",
    "Move by X 45 mm, reuse the current feedrate.",
    "Move by Y -0.5 mm, shift to the next brush pass, reuse the current feedrate.",
    "Move by X -45 mm, reuse the current feedrate.",
    "Move by Z 10.000 mm, set feedrate to 1200 mm/min.",
    "Blank separator.",
    "Section marker for brush material wipe nozzle end.",
    "Blank separator.",
    "Use absolute XYZ coordinates.",
    "Disabled in the original. If enabled: Move to X 128 mm, Y 261 mm, set feedrate to 20000 mm/min.",
    "Move to Y 250 mm, set feedrate to 30000 mm/min.",
    "Move to X 138 mm, reuse the current feedrate.",
    "Move to Y 261 mm, reuse the current feedrate.",
    "Move to Z -1.01 mm, set feedrate to 1200 mm/min. Bring the nozzle down to the steel wiping surface.",
    "Blank separator.",
    "Use relative XYZ distances from the current position.",
    "Wipe with a clockwise XY semicircle. Move X by 2 mm with the center 1 mm from the start in X and 0 mm in Y. Set feedrate to 2000.1 mm/min.",
    "Wipe with a clockwise XY semicircle. Move X by -1.5 mm with the center -0.75 mm from the start in X and 0 mm in Y. Reuse the arc feedrate.",
    "Wipe with a clockwise XY semicircle. Move X by 2 mm with the center 1 mm from the start in X and 0 mm in Y. Reuse the arc feedrate.",
    "Wipe with a clockwise XY semicircle. Move X by -1.5 mm with the center -0.75 mm from the start in X and 0 mm in Y. Reuse the arc feedrate.",
    "Wipe with a clockwise XY semicircle. Move X by 2 mm with the center 1 mm from the start in X and 0 mm in Y. Reuse the arc feedrate.",
    "Wipe with a clockwise XY semicircle. Move X by -1.5 mm with the center -0.75 mm from the start in X and 0 mm in Y. Reuse the arc feedrate.",
    "Wipe with a clockwise XY semicircle. Move X by 2 mm with the center 1 mm from the start in X and 0 mm in Y. Reuse the arc feedrate.",
    "Wipe with a clockwise XY semicircle. Move X by -1.5 mm with the center -0.75 mm from the start in X and 0 mm in Y. Reuse the arc feedrate.",
    "Wipe with a clockwise XY semicircle. Move X by 2 mm with the center 1 mm from the start in X and 0 mm in Y. Reuse the arc feedrate.",
    "Wipe with a clockwise XY semicircle. Move X by -1.5 mm with the center -0.75 mm from the start in X and 0 mm in Y. Reuse the arc feedrate.",
    "Wipe with a clockwise XY semicircle. Move X by 2 mm with the center 1 mm from the start in X and 0 mm in Y. Reuse the arc feedrate.",
    "Wipe with a clockwise XY semicircle. Move X by -1.5 mm with the center -0.75 mm from the start in X and 0 mm in Y. Reuse the arc feedrate.",
    "Wipe with a clockwise XY semicircle. Move X by 2 mm with the center 1 mm from the start in X and 0 mm in Y. Reuse the arc feedrate.",
    "Wipe with a clockwise XY semicircle. Move X by -1.5 mm with the center -0.75 mm from the start in X and 0 mm in Y. Reuse the arc feedrate.",
    "Wipe with a clockwise XY semicircle. Move X by 2 mm with the center 1 mm from the start in X and 0 mm in Y. Reuse the arc feedrate.",
    "Wipe with a clockwise XY semicircle. Move X by -1.5 mm with the center -0.75 mm from the start in X and 0 mm in Y. Reuse the arc feedrate.",
    "Wipe with a clockwise XY semicircle. Move X by 2 mm with the center 1 mm from the start in X and 0 mm in Y. Reuse the arc feedrate.",
    "Wipe with a clockwise XY semicircle. Move X by -1.5 mm with the center -0.75 mm from the start in X and 0 mm in Y. Reuse the arc feedrate.",
    "Wipe with a clockwise XY semicircle. Move X by 2 mm with the center 1 mm from the start in X and 0 mm in Y. Reuse the arc feedrate.",
    "Wipe with a clockwise XY semicircle. Move X by -1.5 mm with the center -0.75 mm from the start in X and 0 mm in Y. Reuse the arc feedrate.",
    "Blank separator.",
    "Wait for the nozzle temperature using 140 C.",
    "Set the default part cooling fan to 255/255 (full speed).",
    "Blank separator.",
    "Restore the saved software travel-limit state.",
    "Blank separator.",
    "Section marker for wipe nozzle end.",
    "Blank separator.",
    "Disabled in the original. If enabled: Wait for queued moves to finish before proceeding.",
    "Disabled in the original. If enabled: Report 1.717% print progress.",
    "Blank separator.",
    "Section marker for bed leveling.",
    "Read g29_before_print_flag for the next firmware conditional.",
    "Blank separator.",
    "Use absolute XYZ coordinates.",
    "Move to Z 5 mm, set feedrate to 1200 mm/min.",
    "Move to X 0 mm, Y 0 mm, set feedrate to 30000 mm/min.",
    "Enable bed mesh compensation.",
    "Blank separator.",
    "Wait for the bed temperature using [bed_temperature_initial_layer_single] (filled in by the slicer).",
    "Wait for the nozzle temperature using 140 C.",
    "Set the default part cooling fan off.",
    "Blank separator.",
    "Start a firmware block that runs if g29_before_print_flag is true.",
    "Set printer status 1 (bed leveling).",
    "Probe the bed over the slicer-supplied first-layer rectangle. X/Y are its minimum coordinates and I/J are its width and depth.",
    "Wait for queued moves to finish before proceeding.",
    "Save the calibration data to printer storage.",
    "End the firmware block for g29_before_print_flag.",
    "Section marker for bed leveling end.",
    "Blank separator.",
    "Begin the conditional re-home after wiping.",
    "Read g29_before_print_flag for the next firmware conditional.",
    "Start a firmware block that runs if g29_before_print_flag is false.",
    "Blank separator.",
    "Set printer status 13 (homing).",
    "Home all axes.",
    "Blank separator.",
    "End the firmware block for g29_before_print_flag.",
    "Blank separator.",
    "Section marker for home after nozzle cleaning end.",
    "Blank separator.",
    "Disabled in the original. If enabled: Wait for queued moves to finish before proceeding.",
    "Disabled in the original. If enabled: Report 1.717% print progress.",
    "Blank separator.",
    "Move to X 108.000 mm, Y -0.500 mm, set feedrate to 30000 mm/min.",
    "Move to Z 0.300 mm, set feedrate to 1200 mm/min.",
    "Wait for queued moves to finish before proceeding.",
    "Run a Bambu-specific Z preparation command before the priming line, passing Z0.32. Its exact firmware behavior is unverified.",
    "Blank separator.",
    "Set the nozzle temperature to {nozzle_temperature_initial_layer[initial_extruder]} (filled in by the slicer) without waiting.",
    "Blank separator.",
    "Begin an older, disabled nozzle priming line.",
    "Disabled in the original. If enabled: Use absolute XYZ coordinates.",
    "Disabled in the original. If enabled: Use relative extrusion. Each E value is a filament amount for that move.",
    "Disabled in the original. If enabled: Move to absolute Z 5 mm, set feedrate to 1200 mm/min.",
    "Disabled in the original. If enabled: Move to absolute X 88 mm, Y -0.5 mm, set feedrate to 20000 mm/min.",
    "Disabled in the original. If enabled: Move to absolute Z 0.3 mm, set feedrate to 1200 mm/min.",
    "Blank separator.",
    "Disabled in the original. If enabled: Wait for the nozzle temperature using {nozzle_temperature_initial_layer[initial_extruder]} (filled in by the slicer).",
    "Blank separator.",
    "Disabled in the original. If enabled: Extrude 2 mm of filament, set feedrate to 300 mm/min.",
    "Disabled in the original. If enabled: Move to absolute X 168 mm, extrude 4.989 mm of filament, set feedrate to 6000 mm/min.",
    "Disabled in the original. If enabled: Move to absolute Z 1 mm, set feedrate to 1200 mm/min.",
    "Section marker for nozzle load line end.",
    "Blank separator.",
    "Begin the front-edge priming and extrusion test lines.",
    "Blank separator.",
    "Wait for queued moves to finish before proceeding.",
    "Save the current extrusion compensation setting.",
    "Clear extrusion compensation for the first test line.",
    "Use absolute XYZ coordinates.",
    "Use relative extrusion. Each E value is a filament amount for that move.",
    "Blank separator.",
    "Wait for the nozzle temperature using {nozzle_temperature_initial_layer[initial_extruder]} (filled in by the slicer).",
    "Move to X 128 mm, extrude 8 mm of filament, drawing the first line's initial prime at a speed derived from outer-wall flow.",
    "Move to X 133 mm, extrude .3742 mm of filament, at one quarter of the test speed calculated from outer-wall flow and a 0.3 x 0.5 mm cross-section.",
    "Move to X 138 mm, extrude .3742 mm of filament, at the full test speed calculated from outer-wall flow and a 0.3 x 0.5 mm cross-section.",
    "Move to X 143 mm, extrude .3742 mm of filament, at one quarter of the test speed calculated from outer-wall flow and a 0.3 x 0.5 mm cross-section.",
    "Move to X 148 mm, extrude .3742 mm of filament, at the full test speed calculated from outer-wall flow and a 0.3 x 0.5 mm cross-section.",
    "Move to X 153 mm, extrude .3742 mm of filament, at one quarter of the test speed calculated from outer-wall flow and a 0.3 x 0.5 mm cross-section.",
    "Use relative XYZ distances from the current position.",
    "Move by X 1 mm, Z -0.300 mm, reuse the current feedrate. This starts the end-of-line nozzle move without commanded extrusion.",
    "Move by X 4 mm, reuse the current feedrate.",
    "Move by Z 1 mm, set feedrate to 1200 mm/min.",
    "Use absolute XYZ coordinates.",
    "Wait for queued moves to finish before proceeding.",
    "Blank separator.",
    "Restore the saved extrusion compensation setting.",
    "Blank separator.",
    "Read extrude_cali_flag for the next firmware conditional.",
    "Start a firmware block that runs if extrude_cali_flag is true.",
    "Use absolute XYZ coordinates.",
    "Move to X 108.000 mm, Y 1.000 mm, set feedrate to 30000 mm/min.",
    "Use relative XYZ distances from the current position.",
    "Move by Z -0.700 mm, set feedrate to 1200 mm/min.",
    "Use absolute XYZ coordinates.",
    "Use relative extrusion. Each E value is a filament amount for that move.",
    "Move to X 128 mm, extrude 10 mm of filament, drawing the second line's initial prime at a speed derived from outer-wall flow.",
    "Move to X 133 mm, extrude .3742 mm of filament, at one quarter of the test speed calculated from outer-wall flow and a 0.3 x 0.5 mm cross-section.",
    "Move to X 138 mm, extrude .3742 mm of filament, at the full test speed calculated from outer-wall flow and a 0.3 x 0.5 mm cross-section.",
    "Move to X 143 mm, extrude .3742 mm of filament, at one quarter of the test speed calculated from outer-wall flow and a 0.3 x 0.5 mm cross-section.",
    "Move to X 148 mm, extrude .3742 mm of filament, at the full test speed calculated from outer-wall flow and a 0.3 x 0.5 mm cross-section.",
    "Move to X 153 mm, extrude .3742 mm of filament, at one quarter of the test speed calculated from outer-wall flow and a 0.3 x 0.5 mm cross-section.",
    "Use relative XYZ distances from the current position.",
    "Move by X 1 mm, Z -0.300 mm, reuse the current feedrate. This starts the end-of-line nozzle move without commanded extrusion.",
    "Move by X 4 mm, reuse the current feedrate.",
    "Move by Z 1 mm, set feedrate to 1200 mm/min.",
    "Use absolute XYZ coordinates.",
    "Wait for queued moves to finish before proceeding.",
    "End the firmware block for extrude_cali_flag.",
    "Blank separator.",
    "Move to Z 0.2 mm, reuse the current feedrate.",
    "Blank separator.",
    "Disabled in the original. If enabled: Wait for queued moves to finish before proceeding.",
    "Disabled in the original. If enabled: Report 1.717% print progress.",
    "Blank separator.",
    "Begin the final temperature and accessory setup before printing.",
    "Set printer status 0 (clear the startup status).",
    "Wait for queued moves to finish before proceeding.",
    "Blank separator.",
    "Explain the Textured PEI offset. Z homing touches the tops of the plate texture.",
    "Comment showing the slicer's current build-plate variable.",
    "Slicer condition. Include the following offset only when the chosen plate is Textured PEI.",
    "Apply a -0.02 mm Z offset for Textured PEI, lowering the nozzle by 0.02 mm.",
    "End the slicer's plate-type condition.",
    "Blank separator.",
    "Switch off Bambu light/laser channel 1.",
    "Switch off Bambu light/laser channel 2.",
    "Set the default part cooling fan off.",
    "Set fan channel 2 off.",
    "Set fan channel 3 off.",
    "Blank separator.",
    "Enable mechanical vibration suppression.",
    "Use absolute XYZ coordinates.",
    "Use relative extrusion. Each E value is a filament amount for that move.",
    "Issue Bambu's special T1000 tool-selection command. Its exact firmware effect is unverified.",
    "Blank separator.",
    "Disable software travel limits on X, Y, and Z for service moves.",
    "Disabled in the original. If enabled: Enable nozzle clog detection.",
    "Enable filament mass estimation.",
    "Run a Bambu-specific leveling-related command at the startup handoff. Its exact firmware effect is unverified.",
)


if __name__ == "__main__":
    main()
