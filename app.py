import ctypes, hashlib, json, os, queue, shutil, subprocess, sys, tempfile, threading
from ctypes import wintypes as W
from pathlib import Path
from tkinter import filedialog, messagebox

import customtkinter as ctk
import pystray
from PIL import Image, ImageDraw, ImageOps

from search import SearchWindow

BASE = Path(sys.executable if getattr(sys, "frozen", False) else __file__).resolve().parent
WALLS, MPV = BASE / "wallpapers", BASE / "mpv" / "mpv.exe"
CFG, THUMBS = BASE / "settings.json", BASE / ".thumbs"
EXTS = {".mp4", ".mkv", ".webm", ".avi", ".mov", ".wmv", ".gif", ".edl"}
NOWIN = 0x08000000  # CREATE_NO_WINDOW

u = ctypes.windll.user32
u.FindWindowW.restype = u.FindWindowExW.restype = W.HWND
u.FindWindowW.argtypes = [W.LPCWSTR, W.LPCWSTR]
u.FindWindowExW.argtypes = [W.HWND, W.HWND, W.LPCWSTR, W.LPCWSTR]
u.SendMessageTimeoutW.argtypes = [W.HWND, W.UINT, W.WPARAM, W.LPARAM, W.UINT, W.UINT, ctypes.c_void_p]
ENUM = ctypes.WINFUNCTYPE(W.BOOL, W.HWND, W.LPARAM)


def desktop_handle():
    """Masaüstü simgelerinin arkasındaki WorkerW penceresini bulur."""
    progman = u.FindWindowW("Progman", None)
    u.SendMessageTimeoutW(progman, 0x052C, 0xD, 1, 0, 1000, None)
    found = []

    def check(hwnd, _):
        if u.FindWindowExW(hwnd, None, "SHELLDLL_DefView", None):
            worker = u.FindWindowExW(None, hwnd, "WorkerW", None)
            if worker:
                found.append(worker)
        return True

    u.EnumWindows(ENUM(check), 0)
    # Windows 11 24H2: WorkerW, Progman'ın alt penceresi
    return found[0] if found else u.FindWindowExW(progman, None, "WorkerW", None)


def restore_desktop():
    buf = ctypes.create_unicode_buffer(520)
    u.SystemParametersInfoW(0x73, 520, buf, 0)
    u.SystemParametersInfoW(0x14, 0, buf, 0)


def thumbnail(path):
    key = hashlib.md5(f"{path.name}{path.stat().st_mtime}".encode()).hexdigest()
    out = THUMBS / f"{key}.jpg"
    if not out.exists():
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run([str(MPV), "--no-config", "--no-audio", "--frames=1", "--start=10%",
                            "--vo=image", f"--vo-image-outdir={tmp}", str(path)],
                           creationflags=NOWIN, timeout=30)
            frame = next(Path(tmp).glob("*.jpg"), None)
            if not frame:
                return None
            ImageOps.fit(Image.open(frame).convert("RGB"), (440, 248)).save(out)
    return Image.open(out).copy()


class App(ctk.CTk):
    def __init__(self):
        super().__init__()
        WALLS.mkdir(exist_ok=True)
        THUMBS.mkdir(exist_ok=True)
        try:
            self.cfg = json.loads(CFG.read_text("utf-8"))
        except (OSError, ValueError):
            self.cfg = {}
        self.proc, self.files, self.cards, self.dialog = None, None, {}, None
        self.skip_ask = False
        self.search_win = None
        self.jobs = queue.Queue()  # diğer thread'lerden arayüze iş
        self.title("Canlı Duvar")
        self.geometry("780x560")
        self.minsize(520, 400)

        top = ctk.CTkFrame(self, fg_color="transparent")
        top.pack(fill="x", padx=20, pady=(16, 8))
        ctk.CTkLabel(top, text="Canlı Duvar", font=("Segoe UI", 24, "bold")).pack(side="left")
        for text, cmd in (("+ Ekle", self.add), ("Web'de ara", self.open_search), ("Klasörü aç", lambda: os.startfile(WALLS)),
                          ("Durdur", self.stop)):
            ctk.CTkButton(top, text=text, width=100, command=cmd).pack(side="right", padx=(8, 0))

        self.grid_box = ctk.CTkScrollableFrame(self, fg_color="transparent")
        self.grid_box.pack(fill="both", expand=True, padx=12)

        bottom = ctk.CTkFrame(self, fg_color="transparent")
        bottom.pack(fill="x", padx=20, pady=12)
        self.status = ctk.CTkLabel(bottom, text="Bir wallpaper seç")
        self.status.pack(side="left")
        self.sound = ctk.BooleanVar(value=self.cfg.get("sound", False))
        ctk.CTkSwitch(bottom, text="Ses", variable=self.sound, command=self.toggle_sound).pack(side="right")
        ctk.CTkButton(bottom, text="Kapatma tercihlerini sıfırla", fg_color="transparent",
                      border_width=1, text_color=("black", "white"),
                      command=self.reset_choices).pack(side="right", padx=16)

        self.protocol("WM_DELETE_WINDOW", lambda: self.ask("close"))
        self.bind("<Unmap>", self.on_unmap)
        self.make_tray()
        self.scan()
        self.pump()
        last = WALLS / self.cfg.get("last", "-")
        if last.is_file():
            self.play(last)

    def save(self):
        CFG.write_text(json.dumps(self.cfg), "utf-8")

    def pump(self):
        while not self.jobs.empty():
            self.jobs.get()()
        self.after(100, self.pump)

    def open_search(self):
        if self.search_win and self.search_win.winfo_exists():
            return self.search_win.lift()
        self.search_win = SearchWindow(self, WALLS, THUMBS)

    # ---- galeri ----
    def scan(self):
        files = sorted(p for p in WALLS.iterdir() if p.suffix.lower() in EXTS)
        if files != self.files:
            self.files = files
            self.draw()
        self.after(2000, self.scan)

    def draw(self):
        for w in self.grid_box.winfo_children():
            w.destroy()
        self.cards = {}
        if not self.files:
            ctk.CTkLabel(self.grid_box, text="Klasör boş. “+ Ekle” ile video veya GIF ekle.").grid(pady=80, padx=40)
        for i, path in enumerate(self.files):
            card = ctk.CTkButton(self.grid_box, text=path.stem[:28], compound="top", width=232, height=170,
                                 corner_radius=12, fg_color=("gray85", "gray17"), text_color=("black", "white"),
                                 hover_color=("gray75", "gray25"), border_color="#3b8ed0",
                                 command=lambda p=path: self.play(p))
            card.grid(row=i // 3, column=i % 3, padx=6, pady=6)
            self.cards[path.name] = card
        self.mark()
        threading.Thread(target=self.load_thumbs, args=(list(self.files), dict(self.cards)), daemon=True).start()

    def load_thumbs(self, files, cards):
        for path in files:
            try:
                img = thumbnail(path)
            except Exception:
                continue  # önizlemesi çıkmayan dosya yalnızca adıyla görünür
            if img:
                self.jobs.put(lambda c=cards[path.name], i=img: c.winfo_exists() and c.configure(
                    image=ctk.CTkImage(i, size=(220, 124))))

    def mark(self):
        active = self.cfg.get("last") if self.proc else None
        for name, card in self.cards.items():
            card.configure(border_width=3 if name == active else 0)
        self.status.configure(text=f"Oynatılıyor: {active}" if active else "Bir wallpaper seç")

    def add(self):
        types = [("Video / GIF", " ".join("*" + e for e in sorted(EXTS)))]
        for f in filedialog.askopenfilenames(filetypes=types):
            if Path(f).parent.resolve() != WALLS:
                shutil.copy2(f, WALLS)

    # ---- oynatma ----
    def play(self, path):
        hwnd = desktop_handle()
        if not MPV.exists() or not hwnd:
            messagebox.showerror("Hata", "mpv\\mpv.exe veya masaüstü penceresi bulunamadı.")
            return
        self.kill()
        self.proc = subprocess.Popen(
            [str(MPV), "--no-config", f"--wid={hwnd}", "--loop-file=inf", "--hwdec=auto", "--panscan=1.0",
             "--no-osc", "--no-input-default-bindings", "--stop-screensaver=no",
             f"--mute={'no' if self.sound.get() else 'yes'}", str(path)], creationflags=NOWIN)
        self.cfg["last"] = path.name
        self.save()
        self.mark()

    def kill(self):
        if self.proc:
            self.proc.terminate()
            self.proc.wait(timeout=5)
            self.proc = None

    def stop(self):
        self.kill()
        restore_desktop()
        self.mark()

    def next(self):
        if self.files:
            names = [p.name for p in self.files]
            last = self.cfg.get("last")
            i = names.index(last) + 1 if last in names else 0
            self.play(self.files[i % len(names)])

    def toggle_sound(self):
        self.cfg["sound"] = self.sound.get()
        self.save()
        if self.proc:
            self.play(WALLS / self.cfg["last"])

    # ---- tepsi / kapatma ----
    def make_tray(self):
        icon = Image.new("RGBA", (64, 64))
        d = ImageDraw.Draw(icon)
        d.rounded_rectangle((2, 2, 62, 62), 16, fill="#3b8ed0")
        d.polygon([(24, 18), (24, 46), (48, 32)], fill="white")
        item = lambda text, fn, **kw: pystray.MenuItem(text, lambda: self.jobs.put(fn), **kw)
        self.tray = pystray.Icon("CanliDuvar", icon, "Canlı Duvar", pystray.Menu(
            item("Göster", self.show, default=True), item("Sonraki wallpaper", self.next),
            item("Durdur", self.stop), item("Çıkış", self.quit_app)))
        self.tray.run_detached()

    def show(self):
        self.deiconify()
        self.lift()
        self.focus_force()

    def on_unmap(self, event):
        if event.widget is self and self.state() == "iconic":
            if self.skip_ask:  # küçültmeyi program kendisi yaptı
                self.skip_ask = False
            else:
                self.ask("minimize")

    def reset_choices(self):
        self.cfg.pop("close", None)
        self.cfg.pop("minimize", None)
        self.save()

    def ask(self, kind):
        if self.cfg.get(kind):
            return self.act(self.cfg[kind])
        if self.dialog and self.dialog.winfo_exists():
            return self.dialog.lift()
        if kind == "minimize":
            self.deiconify()
        self.dialog = dlg = ctk.CTkToplevel(self)
        dlg.title("Canlı Duvar")
        dlg.geometry(f"+{self.winfo_x() + 150}+{self.winfo_y() + 180}")
        dlg.resizable(False, False)
        dlg.transient(self)
        dlg.after(150, lambda: dlg.winfo_exists() and dlg.grab_set())
        ctk.CTkLabel(dlg, text="Sistem tepsisine (tray) gönderilsin mi?",
                     font=("Segoe UI", 15, "bold")).pack(padx=30, pady=(22, 12))
        remember = ctk.BooleanVar()
        ctk.CTkCheckBox(dlg, text="Seçimimi hatırla", variable=remember).pack()
        row = ctk.CTkFrame(dlg, fg_color="transparent")
        row.pack(padx=20, pady=18)

        def choose(action):
            if remember.get():
                self.cfg[kind] = action
                self.save()
            dlg.destroy()
            self.act(action)

        other = ("Hayır, kapat", "quit") if kind == "close" else ("Hayır, küçült", "taskbar")
        for text, action in (("Tepsiye gönder", "tray"), other):
            ctk.CTkButton(row, text=text, command=lambda a=action: choose(a)).pack(side="left", padx=5)

    def act(self, action):
        if action == "tray":
            self.withdraw()
        elif action == "quit":
            self.quit_app()
        elif self.state() != "iconic":
            self.skip_ask = True
            self.iconify()

    def quit_app(self):
        if self.proc:
            self.stop()
        self.tray.stop()
        self.destroy()


if __name__ == "__main__":
    mutex = ctypes.windll.kernel32.CreateMutexW(None, False, "CanliDuvarTekKopya")
    if ctypes.windll.kernel32.GetLastError() == 183:
        sys.exit()
    ctk.set_appearance_mode("dark")
    App().mainloop()
