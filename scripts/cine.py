"""
Kamera & Schnitt für alle Kanäle: macht aus Standbildern echte Einstellungen.

  - Tiefe (Depth Anything V2 small, Apache 2.0, läuft auf der CPU): Vorder- und Hintergrund bewegen sich
    unterschiedlich -> Kamerafahrt durch den Raum statt flachem Zoom. Ohne Modell: normale Fahrt.
  - weiche Fahrten (sanft anfahren/abbremsen, ohne Pixel-Ruckeln)
  - mehrere Einstellungen pro Bild (Totale, Nahaufnahme am Motiv)
  - alles in EINEM Encode (kein Qualitätsverlust durch Zwischendateien)

    render([Bild("a.png", 3.2, "push"), Clip("b.mp4", 4)], "out.mp4", 1080, 1920, fade=0)
"""
import os
import subprocess
from pathlib import Path

import cv2
import numpy as np

CACHE = Path(os.environ.get("CINE_CACHE", Path.home() / ".cache" / "cine"))
DEPTH_URL = "https://huggingface.co/onnx-community/depth-anything-v2-small/resolve/main/onnx/model.onnx"
_DEPTH = None            # None = noch nicht versucht, False = nicht verfügbar

# Bewegungen: (Zoom Anfang, Zoom Ende, Schwenk x, Schwenk y, Tiefenstärke); Schwenk als Anteil der Bildbreite/-höhe
MOVES = {
    "push":  (1.02, 1.13, 0.0, 0.0, 0.038),
    "pull":  (1.15, 1.03, 0.0, 0.0, 0.038),
    "right": (1.10, 1.12, 0.035, 0.0, 0.030),
    "left":  (1.10, 1.12, -0.035, 0.0, 0.030),
    "up":    (1.10, 1.12, 0.0, -0.030, 0.030),
    "close": (1.42, 1.52, 0.0, 0.0, 0.030),     # Nahaufnahme am Motiv
    "closeout": (1.50, 1.38, 0.012, 0.0, 0.030),
}


def _session():
    global _DEPTH
    if _DEPTH is None:
        _DEPTH = False
        try:
            import onnxruntime as ort
            import requests
            p = CACHE / "depth_v2_small.onnx"
            if not p.exists():
                p.parent.mkdir(parents=True, exist_ok=True)
                with requests.get(DEPTH_URL, stream=True, timeout=180) as r:
                    r.raise_for_status()
                    with open(p.with_suffix(".part"), "wb") as f:
                        for ch in r.iter_content(1 << 20):
                            f.write(ch)
                p.with_suffix(".part").replace(p)
            _DEPTH = ort.InferenceSession(str(p), providers=["CPUExecutionProvider"])
        except Exception as e:  # noqa: BLE001
            print(f"  ⚠ Tiefenmodell nicht verfügbar ({str(e)[:140]}) – Fahrten ohne Tiefe")
    return _DEPTH


def depth(rgb):
    """Tiefenkarte 0 (fern) … 1 (nah), weich – oder None."""
    s = _session()
    if not s:
        return None
    h, w = rgb.shape[:2]
    k = 518 / min(h, w)
    iw, ih = (max(14, round(x * k / 14) * 14) for x in (w, h))
    x = cv2.resize(rgb, (iw, ih), interpolation=cv2.INTER_AREA).astype(np.float32) / 255
    x = (x - np.array([0.485, 0.456, 0.406], np.float32)) / np.array([0.229, 0.224, 0.225], np.float32)
    try:
        d = np.squeeze(s.run(None, {s.get_inputs()[0].name: x.transpose(2, 0, 1)[None]})[0]).astype(np.float32)
    except Exception as e:  # noqa: BLE001
        print(f"  ⚠ Tiefe: {str(e)[:140]}")
        return None
    lo, hi = np.percentile(d, [2, 98])
    d = np.clip((d - lo) / max(1e-6, hi - lo), 0, 1)
    d = cv2.dilate(d, np.ones((7, 7), np.uint8))               # Kanten des Motivs schützen
    return cv2.GaussianBlur(d, (0, 0), 6)


def focus(rgb, d=None):
    """Grober Schwerpunkt des Motivs (Detailreichtum, ggf. mit Nähe gewichtet) als Anteil 0–1."""
    g = cv2.cvtColor(cv2.resize(rgb, (96, 96), interpolation=cv2.INTER_AREA), cv2.COLOR_RGB2GRAY).astype(np.float32)
    e = cv2.GaussianBlur(np.abs(cv2.Laplacian(cv2.GaussianBlur(g, (0, 0), 1), cv2.CV_32F)), (0, 0), 5)
    if d is not None:
        e = e * (0.35 + cv2.resize(d, (96, 96)))
    yy, xx = np.mgrid[0:96, 0:96] / 95.0
    e = e * np.exp(-((xx - 0.5) ** 2 + (yy - 0.48) ** 2) / 0.16)     # Mitte bevorzugen
    e = np.clip(e - np.percentile(e, 80), 0, None) + 1e-6
    return float(np.clip((e * xx).sum() / e.sum(), 0.28, 0.72)), float(np.clip((e * yy).sum() / e.sum(), 0.28, 0.70))


def _ease(p):
    """Fast gleichmäßige Fahrt mit weichem Anfang und Ende (kein Stillstand an Schnitten)."""
    p = min(1.0, max(0.0, p))
    return 0.65 * p + 0.35 * (p * p * (3 - 2 * p))


_LOADED = {}


def _load(path, w, h):
    """Bild formatfüllend (Motiv mittig), geschärft, mit Tiefenkarte; die letzten Bilder bleiben im Speicher."""
    key = (str(path), w, h)
    if key not in _LOADED:
        bgr = cv2.imread(str(path), cv2.IMREAD_COLOR)
        if bgr is None:
            raise ValueError(f"Bild nicht lesbar: {path}")
        rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
        ih, iw = rgb.shape[:2]
        # Zuschnitt auf das Zielformat rund um das Motiv
        fx, fy = focus(rgb)
        cw, ch = (iw, int(iw * h / w)) if iw * h / w <= ih else (int(ih * w / h), ih)
        x0 = int(np.clip(fx * iw - cw / 2, 0, iw - cw))
        y0 = int(np.clip(fy * ih - ch / 2, 0, ih - ch))
        rgb = rgb[y0:y0 + ch, x0:x0 + cw]
        k = 1.35                                               # Reserve für Nahaufnahmen
        big = cv2.resize(rgb, (int(w * k), int(h * k)), interpolation=cv2.INTER_LANCZOS4)
        big = cv2.addWeighted(big, 1.35, cv2.GaussianBlur(big, (0, 0), 1.6), -0.35, 0)
        d = depth(rgb)
        f = focus(rgb, d)
        dm = cv2.resize(d, (w, h), interpolation=cv2.INTER_CUBIC) if d is not None else None
        while len(_LOADED) >= 3:
            _LOADED.pop(next(iter(_LOADED)))
        _LOADED[key] = (big, dm, f)
    return _LOADED[key]


class Bild:
    """Eine Kameraeinstellung auf ein Standbild. move: siehe MOVES oder "loop" (nahtlos wiederholbar)."""

    def __init__(self, path, seconds, move="push"):
        self.path, self.seconds, self.move = path, seconds, move

    def open(self, w, h, fps, frames):
        self.w, self.h, self.n = w, h, max(2, frames)
        self.img, self.d, self.f = _load(self.path, w, h)
        # Koordinaten in halber Auflösung rechnen (Verlauf ist glatt) und hochskalieren -> doppelt so schnell
        xx, yy = np.meshgrid(np.arange(w // 2, dtype=np.float32) * 2 + 0.5, np.arange(h // 2, dtype=np.float32) * 2 + 0.5)
        self.dh = cv2.resize(self.d, (w // 2, h // 2), interpolation=cv2.INTER_AREA) if self.d is not None else None
        self.xx, self.yy = xx, yy

    def frame(self, i):
        w, h = self.w, self.h
        if self.move == "loop":
            a = 2 * np.pi * i / self.n
            zoom, px, py, dep = 1.09 - 0.045 * np.cos(a), 0.012 * np.sin(a), 0.006 * np.sin(2 * a), 0.035
            t = 0.5 - 0.5 * np.cos(a)
            sx = np.sin(a)
        else:
            z0, z1, mx, my, dep = MOVES[self.move]
            t = _ease(i / (self.n - 1))
            zoom, px, py = z0 + (z1 - z0) * t, mx * (t - 0.5), my * (t - 0.5)
            sx = (2 * t - 1) * (1 if mx >= 0 else -1)
            if z1 < z0:
                t = 1 - t
        # Drehpunkt: Motiv bei Nahaufnahme, sonst Bildmitte leicht zum Motiv verschoben
        near = 1.0 if self.move.startswith("close") else 0.35
        cx = w * (0.5 + (self.f[0] - 0.5) * near + px)
        cy = h * (0.5 + (self.f[1] - 0.5) * near + py)
        # Ausschnitt darf nie über den Rand hinaus
        m = 0.5 / zoom
        cx, cy = np.clip(cx, w * m, w * (1 - m)), np.clip(cy, h * m, h * (1 - m))
        if self.d is None:
            inv = 1.0 / zoom
            mapx = cx + (self.xx - w / 2) * inv
            mapy = cy + (self.yy - h / 2) * inv
        else:
            rel = self.dh - 0.5                                # nah bewegt sich stärker als fern
            inv = 1.0 / (zoom * (1 + dep * t * rel * 2))
            mapx = cx + (self.xx - w / 2) * inv - rel * dep * 0.35 * w * sx * 0.5
            mapy = cy + (self.yy - h / 2) * inv
        kx, ky = self.img.shape[1] / w, self.img.shape[0] / h
        mx_, my_ = (cv2.resize(m_.astype(np.float32), (w, h), interpolation=cv2.INTER_LINEAR) for m_ in (mapx * kx, mapy * ky))
        return cv2.remap(self.img, mx_, my_,
                         cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT_101)

    def close(self):
        self.xx = self.yy = None


class Clip:
    """Echtes Video (Stock), formatfüllend. speed < 1 = Zeitlupe."""

    def __init__(self, path, seconds, speed=0.87, start=0.0):
        self.path, self.seconds, self.speed, self.start = path, seconds, speed, start

    def open(self, w, h, fps, frames):
        self.w, self.h, self.last = w, h, None
        self.p = subprocess.Popen(
            ["ffmpeg", "-loglevel", "fatal", "-stream_loop", "-1", "-ss", f"{self.start:.2f}", "-i", str(self.path), "-an",
             "-vf", f"setpts=PTS/{self.speed},fps={fps},scale={w}:{h}:force_original_aspect_ratio=increase:flags=lanczos,"
                    f"crop={w}:{h}", "-frames:v", str(frames + 2), "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
            stdout=subprocess.PIPE)

    def frame(self, i):
        raw = self.p.stdout.read(self.w * self.h * 3)
        if len(raw) == self.w * self.h * 3:
            self.last = np.frombuffer(raw, np.uint8).reshape(self.h, self.w, 3)
        if self.last is None:
            raise RuntimeError(f"Video nicht lesbar: {self.path}")
        return self.last

    def close(self):
        self.p.stdout.close()
        self.p.kill()
        self.p.wait()


class Funken:
    """Leise schwebende Lichtpunkte (Glühwürmchen/Staub) für Kinder- und Nachtszenen; über T Sekunden nahtlos."""

    def __init__(self, w, h, T, n=26, color=(255, 226, 150), seed=1):
        r = np.random.default_rng(seed)
        self.w, self.h, self.T, self.color = w, h, T, np.array(color, np.float32)
        u = min(w, h)
        self.p = [(r.uniform(0, w), r.uniform(h * 0.25, h * 0.95), r.uniform(0.02, 0.07) * u, int(r.integers(1, 3)),
                   r.uniform(0, 6.28), int(r.integers(2, 6)), r.uniform(0.25, 0.75), int(r.integers(0, 3))) for _ in range(n)]
        self.s = []
        for rad in (0.006, 0.009, 0.013):
            R = max(4, int(u * rad * 2))
            y, x = np.mgrid[-R:R + 1, -R:R + 1] / (R / 2.4)
            self.s.append(np.exp(-(x * x + y * y))[..., None].astype(np.float32))

    def apply(self, f, t):
        f = f.copy()
        a = 2 * np.pi * t / self.T
        for x, y, r, k, ph, b, al, si in self.p:
            s = self.s[si]
            R = s.shape[0] // 2
            cx, cy = int(x + r * np.sin(k * a + ph)), int(y + r * 0.6 * np.cos(k * a + ph * 2))
            if cx < R or cy < R or cx >= self.w - R or cy >= self.h - R:
                continue
            g = al * (0.55 + 0.45 * np.sin(b * a + ph))
            roi = f[cy - R:cy + R + 1, cx - R:cx + R + 1]
            roi[:] = np.clip(roi + s * self.color * g, 0, 255).astype(np.uint8)
        return f


def render(shots, out, w, h, fps=30, fade=0.0, vf="null", crf=15, preset="fast", funken=None, extra=()):
    """Rendert alle Einstellungen in eine Datei. Einstellung k beginnt exakt bei der Summe der vorherigen Längen;
    bei fade > 0 läuft sie so lange unter der nächsten weiter (Länge bleibt = Summe der Sekunden)."""
    edges = np.round(np.cumsum([0.0] + [s.seconds for s in shots]) * fps).astype(int)
    nf = int(round(fade * fps))
    p = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}",
                          "-r", str(fps), "-i", "-", "-vf", f"{vf},format=yuv420p", "-c:v", "libx264", "-preset", preset,
                          "-crf", str(crf), "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
                          *extra, str(out)], stdin=subprocess.PIPE)
    prev = None                                              # (shot, start) – blendet noch aus
    try:
        for k, s in enumerate(shots):
            a, b = int(edges[k]), int(edges[k + 1])
            if b <= a:
                continue
            tail = nf if k < len(shots) - 1 else 0
            s.open(w, h, fps, b - a + tail)
            for i in range(a, b):
                f = s.frame(i - a)
                if prev and i - a < nf:
                    x = (i - a + 1) / (nf + 1)
                    x = x * x * (3 - 2 * x)
                    f = cv2.addWeighted(prev[0].frame(i - prev[1]), 1 - x, f, x, 0)
                elif prev:
                    prev[0].close()
                    prev = None
                if funken:
                    f = funken.apply(f, i / fps)
                p.stdin.write(f.tobytes())
            if prev:
                prev[0].close()
                prev = None
            if tail:
                prev = (s, a)
            else:
                s.close()
    finally:
        p.stdin.close()
        code = p.wait()
    if code:
        raise RuntimeError(f"ffmpeg-Fehler beim Rendern von {out}")
    return Path(out)


def cuts(subs, total, words=None, target=3.2, longest=4.4):
    """Schnittpunkte im Sprechrhythmus: an jedem Satzanfang, lange Sätze zusätzlich an einer Wortgrenze."""
    starts = [0.0] + [a for a, _, _ in subs[1:]]
    pts = []
    for k, a in enumerate(starts):
        b = starts[k + 1] if k + 1 < len(starts) else total
        n = max(1, int(round((b - a) / target)))
        if (b - a) / n > longest:
            n += 1
        pts.append(a)
        for j in range(1, n):
            t = a + (b - a) * j / n
            near = [w[1] for w in (words or []) if a + 1.2 < w[1] < b - 1.2]
            pts.append(min(near, key=lambda x: abs(x - t)) if near else t)
    out = []
    for t in sorted(pts):                                     # keine Blitzschnitte unter 1,3 s
        if not out or (t - out[-1] >= 1.3 and total - t >= 1.3):
            out.append(t)
    return out


WIDE = ["push", "right", "pull", "left", "up"]


def edit(sources, points, total):
    """Verteilt Quellen [(pfad, ist_bild)] der Reihe nach auf die Schnittpunkte; gleiche Quelle -> andere Einstellung."""
    ends = points[1:] + [total]
    shots, last, rep, wide = [], None, 0, 0
    for a, b in zip(points, ends):
        i = min(len(sources) - 1, int((a + b) / 2 / total * len(sources)))
        rep = rep + 1 if i == last else 0
        last = i
        src, is_img = sources[i]
        if not is_img:
            shots.append(Clip(src, b - a, start=0.0 if rep == 0 else 2.5 * rep))
        elif rep % 2:
            shots.append(Bild(src, b - a, "close" if rep % 4 == 1 else "closeout"))
        else:
            shots.append(Bild(src, b - a, WIDE[wide % len(WIDE)]))
            wide += 1
    return shots
