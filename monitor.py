import tkinter as tk
from tkinter import ttk, font
import threading
import time
import sys
import os

try:
    import psutil
    PSUTIL_OK = True
except ImportError:
    PSUTIL_OK = False

try:
    import wmi
    WMI_OK = True
except ImportError:
    WMI_OK = False

try:
    import GPUtil
    GPUTIL_OK = True
except ImportError:
    GPUTIL_OK = False


# ─────────────────────────────────────────
#  Color / style constants
# ─────────────────────────────────────────
BG       = "#1a1a2e"
CARD_BG  = "#16213e"
ACCENT   = "#0f3460"
TEXT     = "#e0e0e0"
GREEN    = "#00d2ff"
YELLOW   = "#f7971e"
RED      = "#f64f59"
BLUE     = "#4facfe"
PURPLE   = "#a18cd1"
DARK_TXT = "#888"

def clr(pct: float) -> str:
    if pct < 60:
        return GREEN
    if pct < 80:
        return YELLOW
    return RED


# ─────────────────────────────────────────
#  Hardware data collection
# ─────────────────────────────────────────
class HardwareInfo:
    def __init__(self):
        self._wmi = None
        self._init_wmi()

    def _init_wmi(self):
        if WMI_OK:
            try:
                import pythoncom
                pythoncom.CoInitialize()
                self._wmi = wmi.WMI(namespace="root\\OpenHardwareMonitor")
            except Exception:
                try:
                    self._wmi = wmi.WMI(namespace="root\\LibreHardwareMonitor")
                except Exception:
                    self._wmi = None

    # CPU
    def cpu_percent(self) -> float:
        return psutil.cpu_percent(interval=None) if PSUTIL_OK else 0.0

    def cpu_per_core(self) -> list:
        return psutil.cpu_percent(interval=None, percpu=True) if PSUTIL_OK else []

    def cpu_freq(self):
        try:
            return psutil.cpu_freq()
        except Exception:
            return None

    def cpu_temp(self) -> float | None:
        # Try psutil sensors (Linux/Mac) first
        if PSUTIL_OK and hasattr(psutil, "sensors_temperatures"):
            try:
                temps = psutil.sensors_temperatures()
                for key in ("coretemp", "k10temp", "cpu_thermal", "acpitz"):
                    if key in temps and temps[key]:
                        return temps[key][0].current
            except Exception:
                pass
        # Try WMI / OpenHardwareMonitor
        if self._wmi:
            try:
                for sensor in self._wmi.Sensor():
                    if sensor.SensorType == "Temperature" and "CPU" in sensor.Name:
                        return float(sensor.Value)
            except Exception:
                pass
        return None

    # RAM
    def ram(self):
        return psutil.virtual_memory() if PSUTIL_OK else None

    def swap(self):
        return psutil.swap_memory() if PSUTIL_OK else None

    # Disk
    def disks(self) -> list:
        result = []
        if not PSUTIL_OK:
            return result
        for part in psutil.disk_partitions(all=False):
            try:
                usage = psutil.disk_usage(part.mountpoint)
                io = None
                try:
                    counters = psutil.disk_io_counters(perdisk=True)
                    dev = part.device.replace("\\", "").replace(":", "").replace(".", "")
                    for k, v in counters.items():
                        if dev.lower() in k.lower() or k.lower() in dev.lower():
                            io = v
                            break
                except Exception:
                    pass
                result.append({
                    "mountpoint": part.mountpoint,
                    "device": part.device,
                    "fstype": part.fstype,
                    "total": usage.total,
                    "used": usage.used,
                    "free": usage.free,
                    "percent": usage.percent,
                    "io": io,
                })
            except PermissionError:
                pass
        return result

    # Network
    def net_io(self):
        try:
            return psutil.net_io_counters()
        except Exception:
            return None

    # GPU
    def gpus(self) -> list:
        if GPUTIL_OK:
            try:
                gpus = GPUtil.getGPUs()
                return [{
                    "name": g.name,
                    "load": g.load * 100,
                    "mem_used": g.memoryUsed,
                    "mem_total": g.memoryTotal,
                    "temp": g.temperature,
                } for g in gpus]
            except Exception:
                pass
        # Fallback via WMI
        if self._wmi:
            result = []
            try:
                for sensor in self._wmi.Sensor():
                    if sensor.SensorType == "Load" and "GPU" in sensor.Name:
                        result.append({"name": sensor.Name, "load": float(sensor.Value),
                                       "mem_used": 0, "mem_total": 0, "temp": None})
                return result
            except Exception:
                pass
        return []


# ─────────────────────────────────────────
#  Reusable widgets
# ─────────────────────────────────────────
def make_label(parent, text, font_obj, color=TEXT, anchor="w", **kwargs):
    lbl = tk.Label(parent, text=text, font=font_obj, fg=color,
                   bg=parent.cget("bg"), anchor=anchor, **kwargs)
    return lbl


class BarWidget(tk.Canvas):
    """Animated horizontal progress bar."""
    def __init__(self, parent, width=260, height=14, **kwargs):
        super().__init__(parent, width=width, height=height,
                         bg=CARD_BG, highlightthickness=0, **kwargs)
        self._w = width
        self._h = height
        self._bar = self.create_rectangle(0, 0, 0, height, fill=GREEN, outline="")
        self._bg  = self.create_rectangle(0, 0, width, height,
                                          fill="#2a2a4a", outline="")
        self.tag_lower(self._bg)

    def set(self, pct: float, color: str | None = None):
        pct = max(0.0, min(100.0, pct))
        w   = int(self._w * pct / 100)
        c   = color or clr(pct)
        self.coords(self._bar, 0, 0, w, self._h)
        self.itemconfig(self._bar, fill=c)


class SectionFrame(tk.Frame):
    """Card-style section with title."""
    def __init__(self, parent, title: str, icon: str = "", **kwargs):
        super().__init__(parent, bg=CARD_BG, padx=12, pady=8, **kwargs)
        hdr = tk.Frame(self, bg=CARD_BG)
        hdr.pack(fill="x", pady=(0, 6))
        tk.Label(hdr, text=f"{icon}  {title}", font=("Segoe UI", 10, "bold"),
                 fg=BLUE, bg=CARD_BG, anchor="w").pack(side="left")
        ttk.Separator(self, orient="horizontal").pack(fill="x", pady=(0, 6))


# ─────────────────────────────────────────
#  Network speed tracker
# ─────────────────────────────────────────
class NetSpeedTracker:
    def __init__(self):
        self._prev = None
        self._prev_time = None

    def update(self, io) -> tuple[float, float]:
        now = time.monotonic()
        if io is None:
            return 0.0, 0.0
        if self._prev is None:
            self._prev = io
            self._prev_time = now
            return 0.0, 0.0
        dt = now - self._prev_time
        if dt <= 0:
            return 0.0, 0.0
        sent = (io.bytes_sent - self._prev.bytes_sent) / dt
        recv = (io.bytes_recv - self._prev.bytes_recv) / dt
        self._prev = io
        self._prev_time = now
        return sent, recv


def fmt_bytes(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if abs(n) < 1024.0:
            return f"{n:.1f} {unit}"
        n /= 1024.0
    return f"{n:.1f} PB"


def fmt_speed(bps: float) -> str:
    return fmt_bytes(bps) + "/s"


# ─────────────────────────────────────────
#  Main application
# ─────────────────────────────────────────
class App(tk.Tk):
    REFRESH_MS = 1500

    def __init__(self):
        super().__init__()
        self.title("硬件监控  Hardware Monitor")
        self.configure(bg=BG)
        self.resizable(True, True)
        self.minsize(560, 400)

        self._hw   = HardwareInfo()
        self._net  = NetSpeedTracker()

        # Fonts
        self._f_title  = font.Font(family="Segoe UI", size=9, weight="bold")
        self._f_val    = font.Font(family="Consolas",  size=9)
        self._f_small  = font.Font(family="Segoe UI", size=8)
        self._f_header = font.Font(family="Segoe UI", size=11, weight="bold")

        self._build_ui()
        self._schedule_update()

    # ── UI construction ──────────────────
    def _build_ui(self):
        # Top title bar
        top = tk.Frame(self, bg=ACCENT, pady=6)
        top.pack(fill="x")
        tk.Label(top, text="⚡  Hardware Monitor", font=("Segoe UI", 13, "bold"),
                 fg=TEXT, bg=ACCENT).pack(side="left", padx=12)
        self._lbl_time = tk.Label(top, text="", font=self._f_small,
                                  fg=DARK_TXT, bg=ACCENT)
        self._lbl_time.pack(side="right", padx=12)

        # Scrollable canvas
        outer = tk.Frame(self, bg=BG)
        outer.pack(fill="both", expand=True)
        canvas = tk.Canvas(outer, bg=BG, highlightthickness=0)
        vsb    = ttk.Scrollbar(outer, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=vsb.set)
        vsb.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)

        self._scroll_frame = tk.Frame(canvas, bg=BG)
        self._win_id = canvas.create_window((0, 0), window=self._scroll_frame,
                                            anchor="nw")
        self._scroll_frame.bind(
            "<Configure>",
            lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>",
                    lambda e: canvas.itemconfig(self._win_id, width=e.width))
        # Mouse wheel
        canvas.bind_all("<MouseWheel>",
                        lambda e: canvas.yview_scroll(-1*(e.delta//120), "units"))

        self._canvas = canvas
        self._build_sections(self._scroll_frame)

    def _padded(self, parent):
        f = tk.Frame(parent, bg=BG, padx=10, pady=6)
        f.pack(fill="x")
        return f

    def _build_sections(self, root):
        # ── CPU ──────────────────────────
        sec = SectionFrame(root, "CPU", "🖥")
        sec.pack(fill="x", padx=10, pady=6)

        row = tk.Frame(sec, bg=CARD_BG)
        row.pack(fill="x")
        self._cpu_total_lbl = make_label(row, "总体  0.0%", self._f_title, GREEN)
        self._cpu_total_lbl.pack(side="left")
        self._cpu_temp_lbl  = make_label(row, "温度  --°C", self._f_title, YELLOW)
        self._cpu_temp_lbl.pack(side="right")

        self._cpu_bar = BarWidget(sec, width=500)
        self._cpu_bar.pack(fill="x", pady=4)

        freq_row = tk.Frame(sec, bg=CARD_BG)
        freq_row.pack(fill="x")
        self._cpu_freq_lbl = make_label(freq_row, "频率  -- MHz", self._f_small, DARK_TXT)
        self._cpu_freq_lbl.pack(side="left")
        self._cpu_cores_lbl = make_label(freq_row, "", self._f_small, DARK_TXT)
        self._cpu_cores_lbl.pack(side="right")

        # Per-core grid
        self._core_frame = tk.Frame(sec, bg=CARD_BG)
        self._core_frame.pack(fill="x", pady=(6, 0))
        self._core_widgets = []  # list of (label, bar)

        # ── RAM ──────────────────────────
        sec2 = SectionFrame(root, "内存 RAM", "💾")
        sec2.pack(fill="x", padx=10, pady=6)

        r = tk.Frame(sec2, bg=CARD_BG)
        r.pack(fill="x")
        self._ram_lbl  = make_label(r, "RAM   0.0%", self._f_title, BLUE)
        self._ram_lbl.pack(side="left")
        self._ram_detail = make_label(r, "", self._f_small, DARK_TXT)
        self._ram_detail.pack(side="right")
        self._ram_bar = BarWidget(sec2, width=500)
        self._ram_bar.pack(fill="x", pady=4)

        sr = tk.Frame(sec2, bg=CARD_BG)
        sr.pack(fill="x")
        self._swap_lbl  = make_label(sr, "SWAP  0.0%", self._f_small, PURPLE)
        self._swap_lbl.pack(side="left")
        self._swap_detail = make_label(sr, "", self._f_small, DARK_TXT)
        self._swap_detail.pack(side="right")
        self._swap_bar = BarWidget(sec2, height=8)
        self._swap_bar.pack(fill="x", pady=2)

        # ── GPU ──────────────────────────
        self._gpu_sec = SectionFrame(root, "GPU", "🎮")
        self._gpu_sec.pack(fill="x", padx=10, pady=6)
        self._gpu_rows = []  # list of dicts with widgets

        # ── Disk ─────────────────────────
        self._disk_sec = SectionFrame(root, "磁盘 Disk", "💿")
        self._disk_sec.pack(fill="x", padx=10, pady=6)
        self._disk_rows = []

        # ── Network ──────────────────────
        sec5 = SectionFrame(root, "网络 Network", "🌐")
        sec5.pack(fill="x", padx=10, pady=6)

        nr = tk.Frame(sec5, bg=CARD_BG)
        nr.pack(fill="x")
        self._net_up   = make_label(nr, "↑ 上传  --", self._f_val, GREEN)
        self._net_up.pack(side="left", padx=(0, 20))
        self._net_dn   = make_label(nr, "↓ 下载  --", self._f_val, BLUE)
        self._net_dn.pack(side="left")
        self._net_total = make_label(nr, "", self._f_small, DARK_TXT)
        self._net_total.pack(side="right")

        # Footer
        ftr = tk.Frame(root, bg=BG, pady=4)
        ftr.pack(fill="x")
        tk.Label(ftr, text="刷新间隔 1.5s  •  需安装 psutil / GPUtil / OpenHardwareMonitor",
                 font=self._f_small, fg=DARK_TXT, bg=BG).pack()

    # ── Dynamic core rows ────────────────
    def _ensure_cores(self, n: int):
        current = len(self._core_widgets)
        if current >= n:
            return
        COLS = 4
        for i in range(current, n):
            col = i % COLS
            row = i // COLS
            cell = tk.Frame(self._core_frame, bg=CARD_BG, padx=4, pady=2)
            cell.grid(row=row, column=col, sticky="ew", padx=2, pady=1)
            self._core_frame.columnconfigure(col, weight=1)
            lbl = make_label(cell, f"C{i:02d}  --", self._f_small, DARK_TXT)
            lbl.pack(anchor="w")
            bar = BarWidget(cell, width=110, height=8)
            bar.pack(fill="x")
            self._core_widgets.append((lbl, bar))

    # ── Dynamic GPU rows ─────────────────
    def _ensure_gpus(self, n: int):
        current = len(self._gpu_rows)
        if current >= n:
            return
        for i in range(current, n):
            f = tk.Frame(self._gpu_sec, bg=CARD_BG, pady=4)
            f.pack(fill="x")
            rw = tk.Frame(f, bg=CARD_BG)
            rw.pack(fill="x")
            name_lbl = make_label(rw, f"GPU {i}", self._f_title, PURPLE)
            name_lbl.pack(side="left")
            temp_lbl = make_label(rw, "温度 --°C", self._f_small, YELLOW)
            temp_lbl.pack(side="right")
            load_bar = BarWidget(f, width=500)
            load_bar.pack(fill="x", pady=2)
            detail = make_label(f, "显存 -- / --", self._f_small, DARK_TXT)
            detail.pack(anchor="w")
            self._gpu_rows.append({"name": name_lbl, "temp": temp_lbl,
                                   "bar": load_bar, "detail": detail})

    # ── Dynamic disk rows ────────────────
    def _ensure_disks(self, n: int):
        current = len(self._disk_rows)
        if current >= n:
            return
        for _ in range(current, n):
            f = tk.Frame(self._disk_sec, bg=CARD_BG, pady=3)
            f.pack(fill="x")
            rw = tk.Frame(f, bg=CARD_BG)
            rw.pack(fill="x")
            mnt_lbl   = make_label(rw, "--", self._f_title, TEXT)
            mnt_lbl.pack(side="left")
            pct_lbl   = make_label(rw, "--", self._f_title, GREEN)
            pct_lbl.pack(side="right")
            bar       = BarWidget(f, width=500)
            bar.pack(fill="x", pady=2)
            detail    = make_label(f, "已用 -- / 总计 --", self._f_small, DARK_TXT)
            detail.pack(anchor="w")
            self._disk_rows.append({"mnt": mnt_lbl, "pct": pct_lbl,
                                    "bar": bar, "detail": detail})

    # ── Update loop ──────────────────────
    def _schedule_update(self):
        self._lbl_time.config(
            text=time.strftime("更新时间 %H:%M:%S"))
        threading.Thread(target=self._collect_and_update, daemon=True).start()

    def _collect_and_update(self):
        data = {}
        if PSUTIL_OK:
            data["cpu"]   = self._hw.cpu_percent()
            data["cores"] = self._hw.cpu_per_core()
            data["freq"]  = self._hw.cpu_freq()
            data["ram"]   = self._hw.ram()
            data["swap"]  = self._hw.swap()
            data["disks"] = self._hw.disks()
            data["net"]   = self._hw.net_io()
        data["cpu_temp"] = self._hw.cpu_temp()
        data["gpus"]     = self._hw.gpus()
        self.after(0, lambda: self._apply(data))

    def _apply(self, d):
        # ── CPU
        cpu = d.get("cpu", 0.0)
        self._cpu_total_lbl.config(
            text=f"总体  {cpu:.1f}%", fg=clr(cpu))
        self._cpu_bar.set(cpu)

        t = d.get("cpu_temp")
        self._cpu_temp_lbl.config(
            text=f"温度  {t:.0f}°C" if t is not None else "温度  --°C",
            fg=clr(t / 100 * 100) if t is not None else DARK_TXT)

        freq = d.get("freq")
        if freq:
            self._cpu_freq_lbl.config(
                text=f"当前 {freq.current:.0f} MHz  最大 {freq.max:.0f} MHz")

        cores = d.get("cores", [])
        if cores:
            self._cpu_cores_lbl.config(text=f"{len(cores)} 核心")
            self._ensure_cores(len(cores))
            for i, pct in enumerate(cores):
                lbl, bar = self._core_widgets[i]
                lbl.config(text=f"C{i:02d} {pct:5.1f}%", fg=clr(pct))
                bar.set(pct)

        # ── RAM
        ram = d.get("ram")
        if ram:
            self._ram_lbl.config(
                text=f"RAM  {ram.percent:.1f}%", fg=clr(ram.percent))
            self._ram_bar.set(ram.percent)
            self._ram_detail.config(
                text=f"{fmt_bytes(ram.used)}  /  {fmt_bytes(ram.total)}")
        swap = d.get("swap")
        if swap:
            self._swap_lbl.config(
                text=f"SWAP  {swap.percent:.1f}%")
            self._swap_bar.set(swap.percent)
            self._swap_detail.config(
                text=f"{fmt_bytes(swap.used)}  /  {fmt_bytes(swap.total)}")

        # ── GPU
        gpus = d.get("gpus", [])
        self._ensure_gpus(len(gpus))
        for i, g in enumerate(gpus):
            row = self._gpu_rows[i]
            row["name"].config(text=g["name"][:40])
            row["bar"].set(g["load"])
            row["detail"].config(
                text=f"显存  {g['mem_used']:.0f} MB / {g['mem_total']:.0f} MB  "
                     f"占用 {g['load']:.1f}%")
            if g.get("temp") is not None:
                row["temp"].config(
                    text=f"温度  {g['temp']:.0f}°C", fg=clr(g["temp"]))
            else:
                row["temp"].config(text="温度 --°C", fg=DARK_TXT)

        # ── Disks
        disks = d.get("disks", [])
        self._ensure_disks(len(disks))
        for i, dk in enumerate(disks):
            row = self._disk_rows[i]
            row["mnt"].config(text=f"{dk['mountpoint']}  ({dk['fstype']})")
            row["pct"].config(
                text=f"{dk['percent']:.1f}%", fg=clr(dk["percent"]))
            row["bar"].set(dk["percent"])
            row["detail"].config(
                text=f"已用 {fmt_bytes(dk['used'])}  /  总计 {fmt_bytes(dk['total'])}  "
                     f"剩余 {fmt_bytes(dk['free'])}")

        # ── Network
        net = d.get("net")
        sent_s, recv_s = self._net.update(net)
        self._net_up.config(text=f"↑ 上传  {fmt_speed(sent_s)}")
        self._net_dn.config(text=f"↓ 下载  {fmt_speed(recv_s)}")
        if net:
            self._net_total.config(
                text=f"累计发送 {fmt_bytes(net.bytes_sent)}  "
                     f"累计接收 {fmt_bytes(net.bytes_recv)}")

        self.after(self.REFRESH_MS, self._schedule_update)


# ─────────────────────────────────────────
#  Entry point
# ─────────────────────────────────────────
if __name__ == "__main__":
    if not PSUTIL_OK:
        import tkinter.messagebox as mb
        root = tk.Tk(); root.withdraw()
        mb.showerror("缺少依赖", "请先安装依赖:\n  pip install psutil gputil wmi\n\n程序将退出。")
        sys.exit(1)

    # Single-instance lock (Windows)
    if sys.platform == "win32":
        try:
            import ctypes
            mutex = ctypes.windll.kernel32.CreateMutexW(None, False, "HardwareMonitor_SingleInstance")
            if ctypes.windll.kernel32.GetLastError() == 183:
                import tkinter.messagebox as mb
                root = tk.Tk(); root.withdraw()
                mb.showinfo("已运行", "Hardware Monitor 已在运行中。")
                sys.exit(0)
        except Exception:
            pass

    app = App()
    app.mainloop()
