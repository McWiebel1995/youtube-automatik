"""Gute-Nacht-Geschichten: Text wählen (oder per KI schreiben), vorlesen, bebildern, untertiteln."""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import numpy as np
import yaml
from scipy.io import wavfile
from scipy.signal import resample_poly

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from common import ASSETS, ROOT  # noqa: E402

import music  # noqa: E402
import tts  # noqa: E402
import visuals  # noqa: E402
from schlaf import render_loop  # noqa: E402

SR = 44100
LIB = ROOT / "data" / "stories.yaml"
USED = ROOT / "data" / "stories_used.json"


# ----------------------------------------------------------------- Text
def _used():
    return json.loads(USED.read_text(encoding="utf-8")) if USED.exists() else []


def mark_used(title):
    used = _used()
    used.append(title)
    USED.write_text(json.dumps(used, ensure_ascii=False, indent=1), encoding="utf-8")


def from_library(rnd):
    stories = yaml.safe_load(LIB.read_text(encoding="utf-8"))
    used = _used()
    fresh = [s for s in stories if s["title"] not in used]
    if not fresh:  # alle verwendet -> von vorn, ältestes zuerst
        order = {t: i for i, t in enumerate(used)}
        fresh = sorted(stories, key=lambda s: order.get(s["title"], -1))[:3]
    return rnd.choice(fresh)


def from_claude(rnd):
    """Schreibt eine neue Geschichte mit Claude (Secret ANTHROPIC_API_KEY)."""
    import anthropic

    animals = ["Igel", "Eichhörnchen", "Häschen", "Entlein", "Bärchen", "Kätzchen", "Schaf", "Maus",
               "Rehkitz", "Pinguin", "Schildkröte", "Otter", "Eule", "Marienkäfer"]
    themes = ["Freundschaft", "Mut", "Teilen", "Geduld", "Neugier", "Helfen", "Dankbarkeit", "Ruhe finden"]
    places = ["im Wald", "am See", "auf dem Bauernhof", "am Meer", "auf einer Blumenwiese", "in den Bergen",
              "im Garten", "unter dem Sternenhimmel"]
    used = _used()[-30:]
    prompt = (
        "Schreibe eine neue, ruhige Gute-Nacht-Geschichte auf Deutsch für Kinder von 2 bis 6 Jahren.\n"
        f"Hauptfigur: ein {rnd.choice(animals)}. Ort: {rnd.choice(places)}. Thema: {rnd.choice(themes)}.\n"
        "Regeln: 300 bis 450 Wörter, 6 bis 8 Absätze, kurze einfache Sätze, keine Anführungszeichen "
        "(wörtliche Rede einfach mit 'sagte' einleiten), nichts Gruseliges, keine Gefahr, keine Markennamen "
        "oder bekannten Figuren. Die Geschichte wird zum Ende hin immer ruhiger und endet damit, dass die "
        "Figur einschläft, plus ein sanftes 'Gute Nacht'.\n"
        f"Diese Titel gab es schon, wähle etwas anderes: {', '.join(used) or '–'}\n"
        'Antworte NUR mit JSON: {"title": "...", "paragraphs": ["...", "..."]}'
    )
    client = anthropic.Anthropic()
    msg = client.messages.create(
        model=os.environ.get("CLAUDE_MODEL", "claude-sonnet-5-5"),
        max_tokens=2000,
        messages=[{"role": "user", "content": prompt}],
    )
    text = "".join(b.text for b in msg.content if getattr(b, "type", "") == "text")
    data = json.loads(text[text.index("{"): text.rindex("}") + 1])
    assert data["title"] and len(data["paragraphs"]) >= 4
    return data


ANIMALS = ["Igel", "Eichhörnchen", "Häschen", "Entlein", "Bärchen", "Kätzchen", "Schaf", "Maus", "Rehkitz",
           "Pinguin", "Schildkröte", "Otter", "Eule", "Marienkäfer", "Fuchs", "Dachs", "Glühwürmchen", "Frosch",
           "Elefantenkind", "Seehund", "Küken", "Waschbär", "Koala", "Faultier"]
THEMES = ["Freundschaft", "Mut", "Teilen", "Geduld", "Neugier", "Helfen", "Dankbarkeit", "Ruhe finden",
          "Anderssein", "Verzeihen", "Heimweh", "etwas Neues lernen", "Zuhören"]
PLACES = ["im Wald", "am See", "auf dem Bauernhof", "am Meer", "auf einer Blumenwiese", "in den Bergen",
          "im Garten", "unter dem Sternenhimmel", "in einem verschneiten Dorf", "auf einer kleinen Insel",
          "in einem alten Leuchtturm", "auf einer Wolke"]


def from_gemini(rnd):
    """Schreibt eine neue lange Geschichte (~12 Min.) + Mini-Version für den Short (Gemini, Gratis-Kontingent)."""
    sys.path.insert(0, str(ROOT / "anime"))
    import gemini

    used = _used()[-40:]
    prompt = (
        "Schreibe eine neue, ruhige Gute-Nacht-Geschichte auf Deutsch für Kinder von 2 bis 6 Jahren.\n"
        f"Hauptfigur: ein {rnd.choice(ANIMALS)}. Ort: {rnd.choice(PLACES)}. Thema: {rnd.choice(THEMES)}.\n"
        "Regeln: 1100 bis 1400 Wörter, 12 bis 16 Absätze, kurze einfache Sätze, keine Anführungszeichen "
        "(wörtliche Rede einfach mit 'sagte' einleiten), nichts Gruseliges, keine Gefahr, keine Markennamen "
        "oder bekannten Figuren. Liebevolle Details (Geräusche, Farben, Gerüche), ein, zwei Nebenfiguren. "
        "Die Geschichte wird zum Ende hin immer ruhiger und endet damit, dass die Figur einschläft, "
        "plus ein sanftes 'Gute Nacht'.\n"
        "Zusätzlich eine MINI-Version für einen 45-Sekunden-Clip: 55 bis 75 Wörter, beginnt neugierig machend, "
        "endet mit dem Satz: Die ganze Geschichte hörst du auf unserem Kanal. Gute Nacht!\n"
        f"Diese Titel gab es schon, wähle etwas anderes: {', '.join(used) or '–'}\n"
        'Antworte NUR mit JSON: {"title": "...", "paragraphs": ["...", "..."], "mini": "..."}'
    )
    data = gemini.ask_json(prompt, temperature=0.95)
    assert data["title"] and len(data["paragraphs"]) >= 6 and data.get("mini")
    words = sum(len(p.split()) for p in data["paragraphs"])
    for _ in range(2):                                  # zu kurz? -> ausbauen lassen (Ziel ~8–12 Minuten)
        if words >= 950:
            break
        more = gemini.ask_json(
            "Hier ist eine Gute-Nacht-Geschichte (JSON). Sie ist zu kurz. Erweitere sie auf 1200 bis 1400 Wörter "
            "in 14 bis 18 Absätzen: gleiche Figuren, gleicher Ablauf und gleicher Schluss, aber mehr liebevolle "
            "Details, kleine Begegnungen und ruhige Momente. Gleiche Regeln (keine Anführungszeichen, nichts "
            "Gruseliges). Antworte NUR mit JSON {\"title\": \"...\", \"paragraphs\": [\"...\"]}.\n\n"
            + json.dumps({"title": data["title"], "paragraphs": data["paragraphs"]}, ensure_ascii=False),
            temperature=0.8)
        w2 = sum(len(p.split()) for p in more.get("paragraphs", []))
        if w2 > words:
            data["paragraphs"], words = more["paragraphs"], w2
    print(f"  Geschichte: {words} Wörter")
    while words > 1600 and len(data["paragraphs"]) > 8:     # max. ~14 Minuten
        words -= len(data["paragraphs"].pop(len(data["paragraphs"]) // 2).split())
    return data


def mini_of(story):
    """Mini-Text für den Short (falls die KI keinen geliefert hat)."""
    if story.get("mini"):
        return story["mini"]
    text, out = " ".join(story["paragraphs"][:2]), []
    for s_ in sentences(text):
        if len(" ".join(out + [s_]).split()) > 55:
            break
        out.append(s_)
    return " ".join(out) + " Wie es weitergeht, hörst du in der ganzen Geschichte auf unserem Kanal. Gute Nacht!"


def pick_story(ch, rnd):
    if ch.get("ai_stories") and os.environ.get("GEMINI_API_KEY"):
        try:
            return from_gemini(rnd), "ki"
        except Exception as e:  # noqa: BLE001
            print(f"  ⚠ Gemini-Geschichte fehlgeschlagen ({str(e)[:200]})")
    if ch.get("ai_stories") and os.environ.get("ANTHROPIC_API_KEY"):
        try:
            return from_claude(rnd), "ki"
        except Exception as e:  # noqa: BLE001
            print(f"  ⚠ KI-Geschichte fehlgeschlagen ({e}) – nehme eine aus der Sammlung.")
    return from_library(rnd), "sammlung"


def sentences(paragraph):
    parts = re.split(r"(?<=[.!?])\s+", paragraph.strip())
    return [p for p in parts if p]


# ----------------------------------------------------------------- Ton + Untertitel
def ass_time(t):
    h, rem = divmod(t, 3600)
    m, s = divmod(rem, 60)
    return f"{int(h)}:{int(m):02d}:{s:05.2f}"


def build_gemini(story, work, gvoice):
    """High-End-Stimme (Gemini-TTS): wenige große Stücke statt einzelner Sätze."""
    sys.path.insert(0, str(ROOT / "scripts"))
    import gtts
    intro = f"Heute erzähle ich dir eine Geschichte. Sie heißt: {story['title']}."
    groups = gtts.chunks(story["paragraphs"])
    blocks = [intro + "\n\n" + "\n\n".join(groups[0])] + ["\n\n".join(g) for g in groups[1:]]
    def split(text):
        return [x for para in text.split("\n\n") for x in sentences(para)]
    audio, subs, model = gtts.spoken_with_timing(blocks, gvoice, work, SR, split)
    audio = np.concatenate([audio, np.zeros(int(6 * SR), np.float32)])
    vpath = work / "voice.wav"
    wavfile.write(vpath, SR, (np.clip(audio, -1, 1) * 32767).astype(np.int16))
    return vpath, subs, len(audio) / SR


def build(story, work, voice, rate, rnd, gvoice=None):
    if gvoice and os.environ.get("GEMINI_API_KEY"):
        try:
            return build_gemini(story, work, gvoice)
        except Exception as e:  # noqa: BLE001
            print(f"  ⚠ Gemini-Stimme nicht verfügbar ({str(e)[:160]}) – nutze Piper")
            print(f"::warning title=Stimme::Gemini-Stimme nicht verfügbar, Ersatzstimme genutzt: {str(e)[:300]}")
    lines = [(f"Heute erzähle ich dir eine Geschichte. Sie heißt: {story['title']}.", 1.4)]
    for para in story["paragraphs"]:
        ss = sentences(para)
        for i, s in enumerate(ss):
            lines.append((s, 1.1 if i == len(ss) - 1 else 0.45))
    pieces, subs, t = [np.zeros(int(2.0 * SR))], [], 2.0
    for i, (text, pause) in enumerate(lines):
        wav = work / f"l_{i:03d}.wav"
        tts.speak(text, wav, voice, rate)
        sr, data = wavfile.read(wav)
        data = data.astype(np.float32) / 32768
        if data.ndim > 1:
            data = data.mean(axis=1)
        if sr != SR:
            data = resample_poly(data, SR, sr).astype(np.float32)
        dur = len(data) / SR
        subs.append((t, t + dur + min(pause, 0.6), text))
        pieces += [data, np.zeros(int(pause * SR))]
        t += dur + pause
        wav.unlink(missing_ok=True)
    pieces.append(np.zeros(int(6 * SR)))  # Musik klingt aus
    voice_track = np.concatenate(pieces)
    vpath = work / "voice.wav"
    wavfile.write(vpath, SR, (np.clip(voice_track, -1, 1) * 32767).astype(np.int16))
    return vpath, subs, len(voice_track) / SR


def write_ass(path, title, subs, font_name, title_font=None):
    def esc(s):
        return s.replace("{", "(").replace("}", ")")

    head = f"""[Script Info]
ScriptType: v4.00+
PlayResX: 1920
PlayResY: 1080
WrapStyle: 0

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Sub,{font_name},64,&H00F5F5FF,&H000000FF,&H00301818,&H64000000,0,0,0,0,100,100,0,0,1,3,1,2,160,160,70,1
Style: Title,{title_font or font_name},140,&H00C8F0FF,&H000000FF,&H00301818,&H64000000,1,0,0,0,100,100,0,0,1,5,2,8,100,100,150,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    ev = [f"Dialogue: 0,{ass_time(0.3)},{ass_time(6.5)},Title,,0,0,0,,{{\\fad(800,800)}}{esc(title)}"]
    for a, b, text in subs:
        ev.append(f"Dialogue: 0,{ass_time(a)},{ass_time(b)},Sub,,0,0,0,,{{\\fad(250,250)}}{esc(text)}")
    path.write_text(head + "\n".join(ev) + "\n", encoding="utf-8")


def ensure_loops(variants=4, seconds=20):
    out_dir = ASSETS / "geschichten" / "video"
    out_dir.mkdir(parents=True, exist_ok=True)
    for v in range(1, variants + 1):
        out = out_dir / f"book_{v:02d}.mp4"
        if not out.exists():
            render_loop(visuals.bilderbuch, 900 + v, seconds, out)
            print(f"  ✓ {out.relative_to(ROOT)}")
    return sorted(out_dir.glob("*.mp4"))


# ----------------------------------------------------------------- Bilderbuch: eigene Bilder zu jeder Geschichte
BILDER = 10
STIL = ("storybook animal illustration, soft gouache and watercolor on textured paper, warm bedtime mood, gentle moonlight "
        "and golden lamplight, rounded friendly shapes, rich cozy details, layered foreground and background, "
        "calm deep blue and warm amber palette, main character fully visible near the center")
NICHT = "photo, 3d render, scary, dark face, sharp teeth, weapon, human child, frame, border, collage"


def bilderplan(story, n=BILDER):
    """Gemini beschreibt Figuren (immer gleich) und n Szenen der Geschichte auf Englisch."""
    sys.path.insert(0, str(ROOT / "anime"))
    import gemini
    js = gemini.ask_json(
        "You are the illustrator of a picture book for children aged 2 to 6. Read this German bedtime story and plan "
        f"exactly {n} illustrations in story order. The story is split into {n} parts; illustration k shows the key moment "
        "of part k.\n"
        "characters: for every character its name and two fields. label = what it is, with article, no name ('the little red "
        "ladybug', 'the brown ant'). look = ONE precise visual description (species, size, fur/feather/shell colors, one "
        "unmistakable feature), reused word for word so the character looks the same in every picture.\n"
        "scenes: for each part one English sentence: who does what, where, light, and what is in the foreground and far background. "
        "Write characters as {Name} in curly braces. At most 3 characters per picture. Gentle, safe, only animals and nature, "
        "never humans, no text. The pictures get calmer and darker towards the end; the last one shows the main character asleep.\n"
        'Answer ONLY JSON: {"characters": {"Name": {"label": "...", "look": "..."}}, "scenes": [{"who": ["Name"], '
        '"scene": "{Name} ..."}]}\n\n'
        + "\n".join(f"[Part {k + 1}] {' '.join(g)}" for k, g in enumerate(gruppen(story, n))), temperature=0.5)
    return [bildtext(sc, js.get("characters") or {}) for sc in js["scenes"][:n]]


def bildtext(sc, figs):
    """Szene -> Bildauftrag. Eigennamen werden ersetzt: „Alma“ oder „Sam“ malt das Modell sonst als Menschenkind."""
    txt, wer = sc["scene"], []
    for name, f in figs.items():
        neu = re.sub(r"\{?\b" + re.escape(name) + r"\b\}?", f["label"], txt)
        if neu != txt or name in sc.get("who", []):
            wer.append(f"{f['label']}: {f['look']}")
        txt = neu
    txt = txt.replace("{", "").replace("}", "").strip()
    return f"{txt[:1].upper()}{txt[1:]} Exactly these animals and nobody else: {'; '.join(wer)}. {STIL}" if wer else f"{txt} {STIL}"


def gruppen(story, n):
    """Absätze in n zusammenhängende, etwa gleich lange Teile (leere Teile vermeiden)."""
    ps = story["paragraphs"]
    n = min(n, len(ps))
    laenge = np.cumsum([0] + [len(p) for p in ps])
    g = [[] for _ in range(n)]
    for i, p in enumerate(ps):
        g[min(n - 1, int((laenge[i] + len(p) / 2) / laenge[-1] * n))].append(p)
    return [x for x in g if x]


def illustriere(story, work):
    """Bilder zur Geschichte; leere Liste, wenn die KI-Bilder nicht verfügbar sind (dann gezeichnete Nachtszene)."""
    try:
        import bilder
        n = len(gruppen(story, BILDER))
        pics = [p for p in bilder.erzeuge(bilderplan(story, n), work / "bilder", negative=NICHT) if p]
        if len(pics) >= max(3, n // 2):
            return pics
        print(f"::warning title=Bilderbuch::nur {len(pics)} Bilder – nutze gezeichnete Szene")
    except Exception as e:  # noqa: BLE001
        print(f"::warning title=Bilderbuch::KI-Bilder nicht verfügbar, gezeichnete Szene genutzt: {repr(e)[:250]}")
    return []


def bilderfilm(pics, story, subs, total, out, vf="null"):
    """Ruhiger Bilderbuch-Film: Bildwechsel, wenn der passende Teil der Geschichte beginnt; zwei Einstellungen pro Bild."""
    import cine
    teile = gruppen(story, len(pics))
    starts, k = [0.0], 1                                       # subs[0] ist die Ansage
    for g in teile[:-1]:
        k += sum(len(sentences(p)) for p in g)
        starts.append(subs[min(k, len(subs) - 1)][0] - 0.8)
    ends = starts[1:] + [total]
    shots, wide = [], ["push", "right", "pull", "left"]
    for i, (a, b) in enumerate(zip(starts, ends)):
        n = max(1, round((b - a) / 28))
        for j in range(n):
            mv = wide[(i + j) % 4] if j % 2 == 0 else ("close" if j % 4 == 1 else "closeout")
            shots.append(cine.Bild(pics[min(i, len(pics) - 1)], (b - a) / n, mv))
    print(f"  🎨 Bilderbuch: {len(pics)} Bilder, {len(shots)} Einstellungen")
    return cine.render(shots, out, 1920, 1080, 24, fade=1.6, vf=vf, crf=19, preset="medium",
                       funken=cine.Funken(1920, 1080, 40, n=22))


# ----------------------------------------------------------------- Hauptfunktion
def produce(ch, work: Path, rnd, voice, rate):
    work.mkdir(parents=True, exist_ok=True)
    story, source = pick_story(ch, rnd)
    print(f"  Geschichte: {story['title']} ({source})")
    loop = rnd.choice(ensure_loops())
    vpath, subs, total = build(story, work, voice, rate, rnd, ch.get("gemini_voice"))
    pics = illustriere(story, work)
    m = music.lullaby(rnd.randrange(2**31), repeats=2, bpm=(48, 58))
    mpath = work / "music.wav"
    wavfile.write(mpath, SR, (np.clip(m, -1, 1) * 32767).astype(np.int16))

    fdir = ROOT / "assets" / "fonts"
    font_name = "Baloo 2" if (fdir / "Baloo2.ttf").exists() else "Fredoka" if (fdir / "Kids.ttf").exists() else "DejaVu Sans"
    title_font = "Baloo 2" if (fdir / "Baloo2.ttf").exists() else font_name
    write_ass(work / "story.ass", story["title"], subs, font_name, title_font)
    fonts_dir = (ROOT / "assets" / "fonts").as_posix()

    out = work / "video.mp4"
    if pics:                                              # Bilder, Untertitel und Ausblende in einem Durchgang
        ass = (work / "story.ass").as_posix()
        loop = bilderfilm(pics, story, subs, total, work / "bilderfilm.mp4",
                          vf=f"subtitles='{ass}':fontsdir='{fonts_dir}',fade=t=out:st={total - 4}:d=4")
    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
           *([] if pics else ["-stream_loop", "-1"]), "-i", str(Path(loop).resolve()), "-i", vpath.name, "-stream_loop", "-1", "-i", mpath.name,
           "-filter_complex",
           ("" if pics else f"[0:v]subtitles=story.ass:fontsdir='{fonts_dir}',fade=t=out:st={total - 4}:d=4[v];") +
           f"[2:a]volume=-24dB,afade=t=out:st={total - 8}:d=8[m];[1:a][m]amix=inputs=2:normalize=0:duration=first,"
           "loudnorm=I=-18:TP=-1.5:LRA=11,aresample=44100[a]",
           "-map", "0:v" if pics else "[v]", "-map", "[a]", "-t", f"{total:.2f}",
           *(["-c:v", "copy"] if pics else ["-c:v", "libx264", "-preset", "medium", "-crf", "19", "-pix_fmt", "yuv420p"]),
           "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", out.name]
    res = subprocess.run(cmd, cwd=work, capture_output=True, text=True)
    if res.returncode:
        raise RuntimeError(res.stderr)
    for f in (vpath, mpath):
        f.unlink(missing_ok=True)
    return {"video_file": str(out), "loop": str(loop), "story": story, "source": source, "bilder": [str(p) for p in pics],
            "seconds": round(total, 1)}


def metadata(ch, info, rnd):
    st = info["story"]
    title = rnd.choice(ch["title_templates"]).format(title=st["title"])[:100]
    mins = max(1, round(info["seconds"] / 60))
    teaser = sentences(st["paragraphs"][0])[:2]
    desc = "\n".join([
        f"🌙 {st['title']} – eine ruhige Gute-Nacht-Geschichte zum Zuhören (ca. {mins} Minuten).",
        "",
        " ".join(teaser),
        "",
        "Perfekt zum Einschlafen: sanfte Stimme, leise Spieluhr-Musik und ein ruhiges Bild.",
        "Für Kinder von ca. 2 bis 6 Jahren.",
        "",
        "Alle Geschichten, Bilder und Melodien wurden für diesen Kanal erstellt."
        + (" Die Geschichte wurde mit KI-Unterstützung geschrieben und von uns geprüft." if info["source"] == "ki" else ""),
        "",
        "#GuteNachtGeschichte #Einschlafgeschichte #Kindergeschichten",
    ])
    return {"title": title, "description": desc, "tags": ch["tags"], "scene": st["title"]}
