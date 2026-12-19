"""Schlafkanal: neue Spieluhr-Schlaflieder + Sternenhimmel-Loop, 1–3 Stunden."""
import subprocess
import sys
from pathlib import Path

import numpy as np
from scipy.io import wavfile

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from common import ASSETS, ffmpeg  # noqa: E402

import music  # noqa: E402
import visuals  # noqa: E402

FPS = 24
DUNKEL = "eq=brightness=-0.05:contrast=0.92:saturation=0.9"     # Schlafkanal: Bildschirm bleibt dunkel und ruhig


def write_wav(path, data, sr=44100):
    wavfile.write(str(path), sr, (np.clip(data, -1, 1) * 32767).astype(np.int16))


def render_loop(scene_fn, seed, seconds, out, size=(1920, 1080)):
    """Rendert eine Szene als nahtlosen Loop (intern 960x540, weich hochskaliert)."""
    rng = np.random.default_rng(seed)
    make = scene_fn(rng, float(seconds))
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
           "-s", f"{visuals.W}x{visuals.H}", "-r", str(FPS), "-i", "-",
           "-vf", f"scale={size[0]}:{size[1]}:flags=lanczos:force_original_aspect_ratio=increase,"
                  f"crop={size[0]}:{size[1]}",
           "-c:v", "libx264", "-profile:v", "high", "-level", "4.1", "-preset", "slow", "-crf", "22", "-pix_fmt", "yuv420p",
           "-g", str(FPS * 2), "-movflags", "+faststart", "-f", "mp4", str(out) + ".part"]
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    for i in range(int(seconds * FPS)):
        p.stdin.write(np.clip(make(i / FPS), 0, 255).astype(np.uint8).tobytes())
    p.stdin.close()
    if p.wait():
        raise RuntimeError("ffmpeg-Fehler beim Rendern der Szene")
    Path(str(out) + ".part").replace(out)


STIL = ("Empty uninhabited landscape painting, dreamy soft gouache, deep night, very dark indigo and navy, low contrast, only small "
        "warm golden lights, huge calm sky, layered depth with foreground, hills and distant horizon, soothing. "
        "Nobody is there: pure scenery")
MOTIVE = [                                                    # einmal malen lassen, danach liegen die Loops im Cache
    "A small glowing crescent moon high over soft rolling hills, a tiny distant cottage with lit windows, stars, thin clouds",
    "A sleeping village far away between snowy hills under a sky full of stars, tiny warm windows",
    "A calm lake at night mirroring a small full moon and stars, reeds in the foreground, dark pine forest behind",
    "An empty little wooden boat with a lantern resting on soft clouds beneath a small golden moon",
    "A dark flower meadow at night with tiny soft points of golden light floating in the air, a big old tree, crescent moon",
    "A distant lighthouse on a quiet coast under the milky way, gentle waves, soft golden light beam",
]


def bilder_ordner():
    return ASSETS / "schlaf" / "video" / "bilder"


def gemalt(hoch=False):
    """Gemalte Nachtszenen (einmalig per KI, quer und hochkant); leere Liste, wenn nicht verfügbar."""
    d, name = bilder_ordner(), "hoch" if hoch else "quer"
    pics = sorted(d.glob(f"{name}_*.png"))
    if len(pics) < len(MOTIVE):
        try:
            import bilder
            bilder.erzeuge([f"{m}. {STIL}" for m in MOTIVE], d, *((928, 1664) if hoch else (1664, 928)),
                           seed=560 if hoch else 500, name=name)
        except Exception as e:  # noqa: BLE001
            print(f"::warning title=Mondmelodie::gemalte Szenen nicht verfügbar: {repr(e)[:200]}")
        pics = sorted(d.glob(f"{name}_*.png"))
    return pics


def ensure_loops(variants=4, seconds=20):
    pics = gemalt()
    if pics:
        import cine
        fertig = []
        for k, pic in enumerate(pics):
            out = ASSETS / "schlaf" / "video" / f"nacht_{k:02d}.mp4"
            if not out.exists():
                part = out.with_suffix(".part.mp4")
                cine.render([cine.Bild(pic, 40, "loop")], part, 1920, 1080, FPS, vf=DUNKEL, crf=19, preset="slow",
                            funken=cine.Funken(1920, 1080, 40, n=30, seed=k), extra=["-profile:v", "high", "-level", "4.1",
                            "-g", str(FPS * 2), "-maxrate", "4500k", "-bufsize", "9000k", "-movflags", "+faststart"])
                part.replace(out)
                print(f"  ✓ {out.relative_to(ASSETS.parent)}")
            fertig.append(out)
        return fertig
    out_dir = ASSETS / "schlaf" / "video"
    out_dir.mkdir(parents=True, exist_ok=True)
    for v in range(1, variants + 1):
        out = out_dir / f"sky_{v:02d}.mp4"
        if not out.exists():
            render_loop(visuals.nachthimmel, 500 + v, seconds, out)
            print(f"  ✓ {out.relative_to(ASSETS.parent)}")
    return sorted(out_dir.glob("*.mp4"))


def produce(ch, seconds, work: Path, rnd):
    work.mkdir(parents=True, exist_ok=True)
    loops = ensure_loops()
    loop = rnd.choice(loops)

    # 1) 6–8 neue Schlaflieder komponieren (~25 Minuten Musik), danach wird geloopt
    pieces = []
    total = 0
    count = rnd.randint(6, 8)
    for _ in range(count):
        y = music.lullaby(rnd.randrange(2**31))
        pieces.append(y)
        pieces.append(np.zeros((int(2.5 * 44100), 2)))
        total += len(y)
        if total / 44100 >= seconds:
            break
    block = np.concatenate(pieces)
    block_wav = work / "music.wav"
    write_wav(block_wav, block)

    with_noise = rnd.random() < ch.get("with_noise_chance", 0.5)
    fade = 10
    chain = (f"[0:a]atrim=0:{seconds},asetpts=N/SR/TB[m];")
    inputs = ["-stream_loop", "-1", "-i", block_wav]
    if with_noise:
        inputs += ["-f", "lavfi", "-i", f"anoisesrc=color=pink:amplitude=0.5:seed={rnd.randrange(9999)}"]
        chain += (f"[1:a]lowpass=f=1800,volume=-26dB,atrim=0:{seconds},aformat=channel_layouts=stereo[n];"
                  f"[m][n]amix=inputs=2:normalize=0,")
    else:
        chain += "[m]"
    chain += (f"afade=t=in:d={fade},afade=t=out:st={seconds - fade}:d={fade},"
              f"loudnorm=I=-23:TP=-2:LRA=11,aresample=44100[out]")
    audio = work / "audio.m4a"
    ffmpeg(*inputs, "-filter_complex", chain, "-map", "[out]", "-t", seconds,
           "-c:a", "aac", "-b:a", "192k", audio)

    out = work / "video.mp4"
    from render import concat_loop
    concat_loop(loop, audio, seconds, out, work)
    block_wav.unlink(missing_ok=True)
    audio.unlink(missing_ok=True)
    return {"video_file": str(out), "loop": str(loop), "with_noise": with_noise, "songs": count}


def metadata(ch, info, minutes, rnd):
    theme = rnd.choice(ch["themes"])
    noise = " + sanftes Rauschen" if info["with_noise"] else ""
    title = rnd.choice(ch["title_templates"]).format(theme=theme, noise=noise)[:100]
    desc = "\n".join([
        f"Sanfte Spieluhr-Musik {theme}{noise} – genau richtig für die Einschlafphase.",
        "",
        "Ruhige Schlaflieder helfen deinem Baby beim Einschlafen.",
        "Der Bildschirm bleibt dunkel und ruhig – du kannst ihn auch einfach ausschalten",
        "oder das Handy weglegen und nur die Musik laufen lassen.",
        "",
        "🎵 Alle Melodien sind eigene Kompositionen und für diesen Kanal erstellt.",
        "",
        "💤 Tipp: Leise abspielen und das Gerät nicht direkt neben das Babybett legen.",
        "",
        "#Einschlafmusik #Spieluhr #Babyschlaf",
    ])
    return {"title": title, "description": desc, "tags": ch["tags"], "scene": theme,
            "thumb_label": "15 MIN", "thumb_sub": "SPIELUHR ZUM EINSCHLAFEN"}


def short_metadata(ch, info, rnd):
    title = rnd.choice(ch["short_titles"]).format(greeting=info["title_word"])[:100]
    desc = "\n".join([
        f"{info['title_word']} – {info['subtitle']}. 🌙",
        "Ein neues Spieluhr-Schlaflied, jeden Tag.",
        "",
        "Die ganze Einschlafmusik findest du auf dem Kanal.",
        "",
        "#shorts #Einschlafmusik #Spieluhr #Schlaflied",
    ])
    return {"title": title, "description": desc, "tags": ch["tags"] + ["shorts"]}
