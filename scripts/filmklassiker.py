#!/usr/bin/env python3
"""
Filmklassiker-Kanal – Hochformat-Clips aus gemeinfreien Filmen. Veröffentlicht nichts, baut nur Vorschauen.

  python scripts/filmklassiker.py analyse --film fatalglass   Film laden, Mitschrift + Bildbögen nach out/
  python scripts/filmklassiker.py render [--clip id]          Clips aus config/filmklassiker.yaml bauen
"""
import argparse
import datetime as dt
import json
import subprocess
import urllib.parse
import wave
from pathlib import Path

import numpy as np
import yaml

ROOT = Path(__file__).resolve().parent.parent
W, H, FPS = 1080, 1920, 30
VIDEO_EXT = (".mp4", ".mpeg", ".mpg", ".avi", ".ogv", ".mkv", ".webm")


def run(*a):
    r = subprocess.run([str(x) for x in a], capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError(f"{a[0]}: {r.stderr[-1500:]}")
    return r.stdout


def rights_ok(key, film, year=None):
    """Schutz endet mit Ablauf des 70. Kalenderjahres nach dem Tod des letzten Urhebers."""
    year = year or dt.date.today().year
    authors = film.get("authors") or {}
    late = [n for n, d in authors.items() if not d or year <= int(d) + 70]
    if not authors or late or not film.get("us"):
        raise SystemExit(f"❌ {key}: Rechte nicht geklärt ({', '.join(late) or 'Angaben fehlen'}) – Film wird nicht benutzt.")


def fetch(key, film, work):
    import requests
    work.mkdir(parents=True, exist_ok=True)
    have = [p for p in work.glob(f"{key}.*") if p.suffix in VIDEO_EXT]
    if have:
        return have[0]
    r = requests.get(f"https://archive.org/metadata/{film['archive']}", timeout=60)
    r.raise_for_status()
    files = [f for f in r.json().get("files", []) if f["name"].lower().endswith(VIDEO_EXT)]
    if film.get("file"):
        files = [f for f in files if f["name"] == film["file"]]
    if not files:
        raise SystemExit(f"❌ {key}: keine Videodatei bei archive.org/{film['archive']}")
    files = [f for f in files if int(f.get("size", 0)) < 1.5e9] or files
    best = max(files, key=lambda f: (int(f.get("height") or 0), int(f.get("size", 0))))
    print(f"{key}: {best['name']} ({int(best.get('size', 0)) / 1e6:.0f} MB, {best.get('width')}x{best.get('height')})")
    out = work / f"{key}{Path(best['name']).suffix.lower()}"
    tmp = out.with_suffix(".part")
    url = f"https://archive.org/download/{film['archive']}/{urllib.parse.quote(best['name'])}"
    with requests.get(url, stream=True, timeout=120) as s, open(tmp, "wb") as fh:
        s.raise_for_status()
        for chunk in s.iter_content(1 << 20):
            fh.write(chunk)
    tmp.rename(out)
    return out


def words_of(src, a=0.0, dur=None, model="small.en"):
    from faster_whisper import WhisperModel
    wav = Path("work") / (Path(src).stem + "_16k.wav")
    wav.parent.mkdir(exist_ok=True)
    run("ffmpeg", "-y", "-loglevel", "error", "-ss", a, *(["-t", dur] if dur else []), "-i", src,
        "-vn", "-ac", 1, "-ar", 16000, wav)
    with wave.open(str(wav)) as w:                   # selbst einlesen: neue av-Versionen brechen faster-whisper
        audio = np.frombuffer(w.readframes(w.getnframes()), "<i2").astype(np.float32) / 32768
    segs, _ = WhisperModel(model, device="cpu", compute_type="int8").transcribe(
        audio, language="en", word_timestamps=True, condition_on_previous_text=False)
    return [[w.word.strip(), round(w.start, 2), round(w.end, 2)] for s in segs for w in s.words or [] if w.word.strip()]


def analyse(key, film, films, out):
    src = fetch(key, film, films)
    out.mkdir(parents=True, exist_ok=True)
    info = run("ffprobe", "-v", "error", "-show_entries", "stream=codec_type,width,height,r_frame_rate:format=duration",
               "-of", "json", src)
    (out / f"{key}_info.json").write_text(info)
    run("ffmpeg", "-y", "-loglevel", "error", "-i", src, "-vf",
        "fps=1/2,scale=240:-2,drawtext=text='%{pts\\:hms}':fontsize=20:fontcolor=yellow:box=1:boxcolor=black:x=4:y=4,"
        "tile=8x10", "-q:v", 5, out / f"{key}_%02d.jpg")
    if film.get("sound"):
        ws = words_of(src)
        (out / f"{key}_words.json").write_text(json.dumps(ws))
        lines, cur = [], []
        for w in ws:
            if cur and (w[1] - cur[-1][2] > 0.7 or cur[-1][0][-1] in ".?!"):
                lines.append(cur)
                cur = []
            cur.append(w)
        lines += [cur] if cur else []
        (out / f"{key}.txt").write_text("\n".join(f"{x[0][1]:8.2f} {x[-1][2]:8.2f}  {' '.join(w[0] for w in x)}"
                                                  for x in lines), encoding="utf-8")


def music(path, dur, seed=1, rate=44100):
    """Eigene kleine Stummfilm-Klaviermusik (frei erzeugt, keine fremde Komposition oder Aufnahme)."""
    rnd = np.random.default_rng(seed)
    n = int(dur * rate)
    buf = np.zeros(n + rate * 2)

    def note(t, midi, length, vol):
        f = 440 * 2 ** ((midi - 69) / 12)
        k = np.arange(int((length + 0.35) * rate)) / rate
        s = sum(np.sin(2 * np.pi * f * h * k * (1 + 0.0004 * h * h)) * a * np.exp(-k * (2.4 + h * 1.5))
                for h, a in ((1, 1), (2, .5), (3, .28), (4, .14), (5, .07)))
        s *= np.minimum(1, k / 0.004) * np.clip((length + 0.35 - k) / 0.12, 0, 1)
        i = int(t * rate)
        if i < n:
            s = s[:len(buf) - i]
            buf[i:i + len(s)] += s * vol
    beat = 60 / 176
    chords = [(48, (0, 4, 7)), (45, (0, 4, 7, 10)), (50, (0, 4, 7, 10)), (43, (0, 4, 7, 10))]
    motif = rnd.integers(0, 3, 8)
    t, bar = 0.0, 0
    while t < dur:
        root, iv = chords[bar % 4]
        for b in range(4):
            if b % 2 == 0:
                note(t + b * beat, root - 12 + (7 if b == 2 else 0), beat * .8, .5)
            else:
                for i in iv:
                    note(t + b * beat, root + 12 + i, beat * .4, .16)
        for e in range(8):
            if e in (0, 1, 3, 4, 6) or rnd.random() < .3:
                tone = iv[(int(motif[e]) + bar) % len(iv)]
                note(t + e * beat / 2, root + 24 + tone + (12 if rnd.random() < .2 else 0), beat * .45, .34)
        t += 4 * beat
        bar += 1
    buf = buf[:n]
    buf *= 0.6 / max(1e-6, np.abs(buf).max())
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes((buf * 32767).astype("<i2").tobytes())


def ass_color(c):
    return f"&H{c[5:7]}{c[3:5]}{c[1:3]}&".upper()


def ts(x):
    c = max(0, round(x * 100))
    return f"{c // 360000}:{c // 6000 % 60:02d}:{c // 100 % 60:02d}.{c % 100:02d}"


def spread(text, a, b):
    ws = text.split()
    tot = sum(len(w) + 2 for w in ws)
    out, t = [], a
    for w in ws:
        d = (b - a) * (len(w) + 2) / tot
        out.append([w, t, t + d])
        t += d
    return out


def captions(lines, path, total, color, font, mark):
    """lines: [[Wort, Start, Ende], …] je Zeile. Wörter poppen einzeln auf, mit Leuchtschein."""
    glow = ass_color(color)
    head = (f"[Script Info]\nScriptType: v4.00+\nPlayResX: {W}\nPlayResY: {H}\nWrapStyle: 0\n\n[V4+ Styles]\n"
            "Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,Underline,"
            "StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding\n"
            f"Style: T,{font},92,&H00FFFFFF,&H00FFFFFF,&H00101010,&H00000000,0,0,0,0,100,100,2,0,1,5,2,2,90,90,560,1\n"
            f"Style: M,{font},36,&H70FFFFFF,&H00FFFFFF,&H90000000,&H00000000,0,0,0,0,100,100,6,0,1,2,0,2,60,60,400,1\n"
            "\n[Events]\nFormat: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text\n")
    ev = [f"Dialogue: 0,{ts(0)},{ts(total)},M,,0,0,0,,{mark.upper()}"]
    for li, ln in enumerate(lines):
        nxt = lines[li + 1][0][1] if li + 1 < len(lines) else total
        end = min(ln[-1][2] + 0.5, nxt, total)
        for k in range(len(ln)):
            a, b = ln[k][1], ln[k + 1][1] if k + 1 < len(ln) else end
            if b <= a:
                continue
            for layer in (1, 2):
                parts = []
                for j, w in enumerate(ln):
                    txt = w[0].upper().replace("{", "(").replace("}", ")")
                    vis = j <= k                    # kommende Wörter unsichtbar, damit die Zeile nicht springt
                    if layer == 1:                  # Schein
                        tag = (f"\\1a&H50&\\3a&H60&\\1c{glow}\\3c{glow}\\bord12\\blur16\\shad0" if vis
                               else "\\alpha&HFF&")
                    else:
                        tag = (f"\\alpha&H00&\\1c{glow if j == k else '&HFFFFFF&'}" if vis else "\\alpha&HFF&")
                    parts.append("{\\r" + tag + "}" + txt)
                ev.append(f"Dialogue: {layer},{ts(a)},{ts(b)},T,,0,0,0,,{' '.join(parts)}")
    path.write_text(head + "\n".join(ev) + "\n", encoding="utf-8")


def group(words, size=3):
    out, cur = [], []
    for w in words:
        if cur and (len(cur) >= size or cur[-1][0][-1] in ".,!?;:" or w[1] - cur[-1][2] > .6):
            out.append(cur)
            cur = []
        cur.append(w)
    return out + ([cur] if cur else [])


def to_clip(t, parts):
    """Filmsekunde -> Clipsekunde"""
    pos = 0.0
    for _, a, d in parts:
        if a - 0.01 <= t <= a + d + 0.05:
            return pos + min(max(t - a, 0), d)
        pos += d
    raise SystemExit(f"❌ Untertitel bei {t} s liegt in keiner Einstellung")


def render(clip, cfg, work, out, font, fonts, films):
    film = cfg["films"][clip["film"]]
    rights_ok(clip["film"], film)
    src = fetch(clip["film"], film, films)
    out.mkdir(parents=True, exist_ok=True)
    cid = clip["id"]
    parts, total = [], 0.0
    for i, sh in enumerate(clip["shots"]):           # [von, bis, Bildmitte 0..1, Zoom] in Filmsekunden
        a, b, x, z = list(sh) + [0.5, 1.0][len(sh) - 2:]
        n = round((b - a) * FPS)
        p = work / f"{cid}_{i}.mp4"
        vf = (f"{film.get('filter', 'null')},scale=w='trunc(iw*sar/2)*2':h=ih,setsar=1,fps={FPS},crop=w='min(iw,ih*9/16)/{z}':h='ih/{z}':"
              f"x='clip(iw*{x}-ow/2,0,iw-ow)':y='(ih-oh)*0.2',scale={W}:{H}:flags=lanczos,setsar=1")
        run("ffmpeg", "-y", "-loglevel", "error", "-ss", a, "-t", b - a + .2, "-i", src, "-an", "-vf", vf,
            "-frames:v", n, "-c:v", "libx264", "-preset", "veryfast", "-crf", 14, "-pix_fmt", "yuv420p", p)
        parts.append((p, a, n / FPS))
        total += n / FPS
    lst = work / f"{cid}.txt"
    lst.write_text("".join(f"file '{p.resolve()}'\n" for p, _, _ in parts))
    snd = work / f"{cid}.wav"
    if film.get("sound"):
        wavs = []
        for i, (_, a, d) in enumerate(parts):
            wv = work / f"{cid}_{i}.wav"
            run("ffmpeg", "-y", "-loglevel", "error", "-ss", a, "-t", d, "-i", src, "-vn", "-ac", 1, "-ar", 48000,
                "-af", f"apad,atrim=0:{d}", wv)
            wavs.append(wv)
        wl = work / f"{cid}_a.txt"
        wl.write_text("".join(f"file '{w.resolve()}'\n" for w in wavs))
        run("ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", 0, "-i", wl,
            "-af", "highpass=f=90,lowpass=f=7500,afftdn=nf=-28,loudnorm=I=-15:TP=-1.5", "-ar", 48000, snd)
    else:
        music(snd, total, seed=sum(map(ord, cid)))
    if clip.get("lines"):                            # handgeschrieben/korrigiert: [von, bis, Text] in Filmsekunden
        lines = [g for a, b, t in clip["lines"] for g in group(spread(t, to_clip(a, parts), to_clip(b, parts)), 4)]
    else:
        lines = group(words_of(snd))
    sub = work / f"{cid}.ass"
    captions(lines, sub, total, clip.get("color", cfg["channel"]["color"]), font, cfg["channel"]["name"])
    look = ("hue=s=0,eq=contrast=1.16:brightness=-0.015,curves=r='0/0.02 0.5/0.55 1/1':g='0/0.015 0.5/0.5 1/0.95':"
            "b='0/0.05 0.5/0.43 1/0.82',unsharp=5:5:0.7,vignette=PI/6")
    mp4 = out / f"{cid}.mp4"
    run("ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", 0, "-i", lst, "-i", snd, "-vf",
        f"{look},ass={sub}:fontsdir={fonts}", "-af", f"afade=t=out:st={max(0, total - .25):.2f}:d=0.25",
        "-c:v", "libx264", "-preset", "medium", "-crf", 21, "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k",
        "-t", f"{total:.3f}", "-movflags", "+faststart", mp4)
    (out / f"{cid}.txt").write_text(
        f"{clip['title']} #shorts\n\n{clip.get('text', '')}\n\nFilm: {film['title']} ({film['year']}), public domain\n"
        f"Source: https://archive.org/details/{film['archive']}\n", encoding="utf-8")
    run("ffmpeg", "-y", "-loglevel", "error", "-i", mp4, "-vf", "fps=1,scale=216:-2,tile=8x5", "-frames:v", 1,
        "-q:v", 4, out / f"{cid}_bogen.jpg")
    print(f"✓ {cid}: {total:.1f} s")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["analyse", "render"])
    ap.add_argument("--film", default="alle")
    ap.add_argument("--clip", default="alle")
    ap.add_argument("--out", default="out")
    ap.add_argument("--work", default="work")
    ap.add_argument("--films", default="filme")
    ap.add_argument("--font", default="Bowlby One")
    ap.add_argument("--fonts", default="fonts")
    a = ap.parse_args()
    cfg = yaml.safe_load((ROOT / "config" / "filmklassiker.yaml").read_text(encoding="utf-8"))
    work, out = Path(a.work), Path(a.out)
    work.mkdir(parents=True, exist_ok=True)
    if a.mode == "analyse":
        for k, f in cfg["films"].items():
            if a.film in ("alle", k):
                rights_ok(k, f)
                analyse(k, f, Path(a.films), out)
        return
    todo = [c for c in cfg["clips"] if a.clip in ("alle", c["id"])]
    if not todo:
        raise SystemExit("❌ Kein passender Clip in config/filmklassiker.yaml")
    for c in todo:
        render(c, cfg, work, out, a.font, a.fonts, Path(a.films))


if __name__ == "__main__":
    main()
