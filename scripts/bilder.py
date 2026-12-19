"""KI-Bilder für alle Kanäle: erzeuge([prompt, …], ordner) -> Liste von Dateien (None, wenn eines nicht klappt)."""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "anime"))


def mit_app(maschine, prompts, ordner, width, height, seed=100, negative="", name="bild"):
    """Bilder erzeugen, wenn die Modal-App schon läuft."""
    ordner = Path(ordner)
    ordner.mkdir(parents=True, exist_ok=True)
    out, t0, r = [], time.time(), {}
    for i, p in enumerate(prompts):
        dst = ordner / f"{name}_{i:02d}.png"
        try:
            r = maschine.generate.remote(p, seed=seed + i, width=width, height=height, negative=negative)
            dst.write_bytes(r["png"])
            out.append(dst)
            print(f"  Bild {i + 1}/{len(prompts)}: {r['seconds']} s GPU{'' if r['fast'] else ' (ohne Lightning)'} "
                  f"({time.time() - t0:.0f} s gesamt)", flush=True)
        except Exception as e:  # noqa: BLE001
            print(f"  ⚠ Bild {i + 1}: {repr(e)[:200]}", flush=True)
            out.append(None)
            if i == 0:                                        # Modal nicht erreichbar -> nicht weiter probieren
                return [None] * len(prompts)
    if r.get("note"):
        print(f"::warning title=Bilder::Lightning nicht aktiv: {r['note']}")
    return out


def erzeuge(prompts, ordner, width=1328, height=1328, seed=100, negative="", name="bild"):
    from modal_app import BilderSchnell, app, download_bilder
    tts = sys.modules.get("tts")
    if tts is not None and getattr(tts, "_cb", {}).get("voice") is not None:   # App läuft schon (Kinder-Stimme)
        download_bilder.remote()
        return mit_app(BilderSchnell(), prompts, ordner, width, height, seed, negative, name)
    with app.run():
        download_bilder.remote()
        return mit_app(BilderSchnell(), prompts, ordner, width, height, seed, negative, name)
