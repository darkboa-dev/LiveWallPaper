import html, io, re, threading, urllib.parse, urllib.request, webbrowser

import customtkinter as ctk
from PIL import Image, ImageOps

BASE = "https://moewalls.com"
DOWNLOAD = "https://go.moewalls.com/download.php?video="
ARTICLE = re.compile(r'<article\b[^>]*class="[^"]*post-\d+[^"]*"[^>]*>(.*?)</article>', re.S | re.I)
TITLE = re.compile(r'<h[1-6][^>]*class="[^"]*entry-title[^"]*"[^>]*>\s*<a[^>]*href="([^"]+)"[^>]*>(.*?)</a>', re.S | re.I)
THUMB = re.compile(r'<img[^>]*?src="(https://moewalls\.com/wp-content/uploads/[^"]+?\.(?:jpe?g|png|webp))"', re.I)
RES = re.compile(r'/resolution/(\d+)x(\d+)/')
TOKEN = re.compile(r'id="moe-download"[\s\S]{0,300}?data-url="([^"]+)"', re.I)


LINK = re.compile(r'<a\b([^>]*?href=["\']?([^"\' >]+)[^>]*)>(.*?)</a>', re.S | re.I)
IMG = re.compile(r'<img\b[^>]*?\s(?:data-src|data-lazy-src|src)=["\']?((?!data:)[^"\' >]+)', re.I)


def fetch(url):
    home = "{0.scheme}://{0.netloc}/".format(urllib.parse.urlsplit(url))
    if "go.moewalls.com" in url:
        home = BASE + "/"
    req = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) CanliDuvar", "Referer": home})
    return urllib.request.urlopen(req, timeout=30)


def text(url):
    with fetch(url) as r:
        return r.read().decode("utf-8", "replace")


def moewalls_list(term, only_hd):
    for block in ARTICLE.findall(text(f"{BASE}/?s={urllib.parse.quote(term)}")):
        title, thumb, res = TITLE.search(block), THUMB.search(block), RES.search(block)
        if title and thumb and not (only_hd and res and int(res[1]) > 1920):
            yield re.sub(r"<[^>]+>", "", title[2]), title[1], thumb[1]


def moewalls_link(page_url, only_hd):
    return DOWNLOAD + html.unescape(TOKEN.search(text(page_url))[1])


def linked_images(url, path_ok):
    """Listeleme sayfasındaki resimli bağlantıları toplar."""
    seen = set()
    for attrs, href, inner in LINK.findall(text(url)):
        img, full = IMG.search(inner), urllib.parse.urljoin(url, href)
        parts = urllib.parse.urlsplit(full)
        if not img or full in seen or parts.netloc != urllib.parse.urlsplit(url).netloc or not path_ok(parts.path):
            continue
        seen.add(full)
        title = re.search(r'title=["\']([^"\']+)', attrs)
        name = title[1] if title else parts.path.strip("/").split("/")[-1].replace("-", " ").title()
        yield name, full, urllib.parse.urljoin(url, img[1])


def motionbgs_list(term, only_hd):
    url = "https://motionbgs.com/" + (f"search?q={urllib.parse.quote(term)}" if term else "")
    return linked_images(url, lambda p: re.fullmatch(r"/[a-z0-9-]+/?", p))


def motionbgs_link(page_url, only_hd):
    page = text(page_url)
    found = dict(re.findall(r"/dl/(hd|4k)/(\d+)", page))
    quality = "hd" if "hd" in found and (only_hd or "4k" not in found) else "4k"
    return f"https://motionbgs.com/dl/{quality}/{found[quality]}"


def generic(home):
    def listing(term, only_hd):
        url = f"{home}/?s={urllib.parse.quote(term)}"
        return linked_images(url, lambda p: len(p.strip("/")) > 12 and not re.search(
            r"/(category|tag|page|author|resolution)/", p))

    def link(page_url, only_hd):
        page = text(page_url)
        found = re.findall(r'(?:href|src)=["\']([^"\']+\.(?:mp4|webm)[^"\']*)', page, re.I)
        found += [h for a, h, inner in LINK.findall(page) if "download" in (a + inner).lower() and "/download" in h]
        full = [u for u in found if "preview" not in u.lower()]
        return urllib.parse.urljoin(page_url, html.unescape(full[0]))

    return listing, link


SITES = {
    "MoeWalls": (moewalls_list, moewalls_link),
    "MotionBGs": (motionbgs_list, motionbgs_link),
    "MyLiveWallpapers": generic("https://mylivewallpapers.com"),
    "DesktopHut": generic("https://www.desktophut.com"),
}


class SearchWindow(ctk.CTkToplevel):
    def __init__(self, app, folder, cache):
        super().__init__(app)
        self.app, self.folder, self.query_id, self.count = app, folder, 0, 0
        self.title("Web'de wallpaper ara ")
        self.geometry("780x580")
        self.after(200, self.lift)

        top = ctk.CTkFrame(self, fg_color="transparent")
        top.pack(fill="x", padx=16, pady=12)
        self.entry = ctk.CTkEntry(top, placeholder_text="İngilizce yaz: rain, space, forest (boş = en yeniler)")
        self.entry.pack(side="left", fill="x", expand=True)
        self.entry.bind("<Return>", lambda e: self.search())
        ctk.CTkButton(top, text="Ara", width=90, command=self.search).pack(side="left", padx=(8, 0))

        self.only_hd = ctk.BooleanVar(value=app.cfg.get("only_hd", False))
        ctk.CTkSwitch(self, text="Yalnızca 1920 ve altı", variable=self.only_hd,
                      command=self.set_filter).pack(pady=(0, 8))
        self.results = ctk.CTkScrollableFrame(self, fg_color="transparent")
        self.results.pack(fill="both", expand=True, padx=8)
        self.status = ctk.CTkLabel(self, text="")
        self.status.pack(pady=(0, 8))
        self.search()

    def ui(self, fn):
        """Arka plan thread'inden arayüzü güvenle günceller."""
        self.app.jobs.put(lambda: self.winfo_exists() and fn())

    def set_filter(self):
        self.app.cfg["only_hd"] = self.only_hd.get()
        self.app.save()
        self.search()

    def search(self):
        self.query_id += 1
        for w in self.results.winfo_children():
            w.destroy()
        self.count, self.pending = 0, len(SITES)
        self.status.configure(text="Aranıyor…")
        for site in SITES:
            args = (self.query_id, site, self.entry.get().strip(), self.only_hd.get())
            threading.Thread(target=self.load, args=args, daemon=True).start()

    def load(self, qid, site, term, only_hd):
        try:
            for number, (name, page_url, thumb) in enumerate(SITES[site][0](term, only_hd)):
                if qid != self.query_id or number >= 15:
                    break
                try:
                    with fetch(thumb) as r:
                        img = ImageOps.fit(Image.open(io.BytesIO(r.read())).convert("RGB"), (440, 248))
                except Exception:
                    continue
                name = html.unescape(name).replace(" Live Wallpaper", "").replace(" live wallpaper", "").strip()
                label = f"{name[:28]}\n{site}"
                self.ui(lambda l=label, u=page_url, i=img, s=site: qid == self.query_id and self.card(l, s, u, i))
        except Exception:
            pass  # ulaşılamayan site atlanır, diğerleri aramaya devam eder
        self.ui(lambda: qid == self.query_id and self.finish())

    def finish(self):
        self.pending -= 1
        state = f"{self.count} sonuç. İndirmek için tıkla." if self.count else "Sonuç bulunamadı."
        self.status.configure(text="Aranıyor… " + str(self.count) if self.pending else state)

    def card(self, label, site, page_url, img):
        button = ctk.CTkButton(self.results, text=label, compound="top", width=232, corner_radius=12,
                               fg_color="gray17", image=ctk.CTkImage(img, size=(220, 124)))
        button.configure(command=lambda: self.download(button, site, page_url))
        button.grid(row=self.count // 3, column=self.count % 3, padx=6, pady=6)
        self.count += 1

    def download(self, button, site, page_url):
        target = self.folder / (page_url.rstrip("/").split("/")[-1][:80] + ".mp4")
        only_hd = self.only_hd.get()
        if target.exists():
            return button.configure(text="Zaten klasörde ✓")
        button.configure(text="İndiriliyor…", state="disabled")

        def show(**kw):
            self.ui(lambda: button.winfo_exists() and button.configure(**kw))

        def work():
            part = target.with_suffix(".part")
            try:
                with fetch(SITES[site][1](page_url, only_hd)) as r, open(part, "wb") as f:
                    if not r.headers.get("Content-Type", "").startswith(("video/", "application/octet-stream")):
                        raise ValueError("video yerine sayfa geldi")
                    total, done, shown = int(r.headers.get("Content-Length") or 0), 0, -10
                    while chunk := r.read(1 << 20):
                        f.write(chunk)
                        done += len(chunk)
                        if total and done * 100 // total >= shown + 10:
                            shown = done * 100 // total
                            show(text=f"İndiriliyor… %{shown}")
                part.replace(target)
                show(text="İndirildi ✓")
            except Exception:
                part.unlink(missing_ok=True)
                show(text="Olmadı, tarayıcıda açıldı", state="normal")
                webbrowser.open(page_url)  # elle indirip "+ Ekle" ile eklenebilir

        threading.Thread(target=work, daemon=True).start()
