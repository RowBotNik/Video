"""Local image sampling and full-export checks. Run slow work outside the Qt UI."""
import json
import shutil
import subprocess
import sys
from fractions import Fraction
from pathlib import Path
from statistics import median

FF = shutil.which("ffmpeg")
PROBE = shutil.which("ffprobe")
AUTO = "Auto"
NOMOS = "Nomos8k"
PROTEUS = "OpenProteus"
REAL = "RealESR"
MODELS = {
    NOMOS: ("4xNomos8k_span_otf_weak_no_update_params.pth", "×4  ·  Sources propres",
            "Pour les prises de vue nettes, les paysages et les textures fines. "
            "Un bon point de départ pour agrandir une image propre. Peut accentuer le grain ou les défauts de compression."),
    PROTEUS: ("2x_OpenProteus_Compact_i2_70K.pth", "×2  ·  HD et rapidité",
              "Pour une source HD ou Full HD et un agrandissement modéré. "
              "Moins de pixels à calculer qu’en ×4, pratique pour les longues séries. "
              "Au-delà de ×2, un redimensionnement classique complète le travail."),
    REAL: ("realesr-general-x4v3.pth", "×4  ·  Restauration",
           "À essayer sur les vidéos web compressées, bruitées ou peu définies. "
           "Le rendu peut lisser la peau, le grain du film et les petites textures. "
           "Vérifie les visages sur un essai court."),
}
AUTO_TEXT = ("Studio examine trois images de chaque sélection, la définition et le débit disponible. "
             "La recommandation tient compte de la taille de sortie. Un essai permet de juger le rendu.")


def probe(path, *, full=False):
    args = [PROBE, "-v", "error"]
    if full:
        args += ["-count_frames", "-count_packets", "-show_entries",
                 "stream=codec_type,codec_name,nb_read_frames,nb_read_packets,width,height:format=duration"]
    else:
        args += ["-select_streams", "V:0", "-show_entries",
                 "stream=width,height,avg_frame_rate,codec_name,bit_rate:format=duration"]
    proc = subprocess.run(args + ["-of", "json", str(path)], capture_output=True, check=True,
                          timeout=None if full else 15, creationflags=subprocess.CREATE_NO_WINDOW)
    if full and proc.stderr.strip():
        raise ValueError("Erreur de décodage pendant la vérification.")
    return json.loads(proc.stdout)


def metadata(data):
    stream = data["streams"][0]
    return (stream["width"], stream["height"], float(Fraction(stream["avg_frame_rate"])),
            float(data["format"]["duration"]), stream["codec_name"])


LOW_BPP = {"h264": .034, "hevc": .019, "vp9": .019, "av1": .015}


def measure(frame):
    # Work at native scale. Estimate noise in the least textured 8x8 blocks.
    import numpy as np
    y = frame.astype(np.float32)
    if y.std() < 5:
        return None
    h, w = y.shape
    blocks = y.reshape(h//8, 8, w//8, 8)
    noise = np.percentile(blocks.std(axis=(1, 3)), 25)
    dx = np.abs(np.diff(y, axis=1))
    dy = np.abs(np.diff(y, axis=0))
    edge = (dx.mean()+dy.mean())/2
    boundary = (dx[:, 7::8].mean()+dy[7::8, :].mean())/2
    blocks_ratio = boundary/(edge+0.5)
    # A sharp transition is already pronounced over one pixel. Blurred edges
    # tend to build up across several pixels. Check both axes at native scale.
    def sharp(delta, axis):
        if noise >= 4 or (blocks_ratio > 1.8 and edge > 1):
            return False
        peak = np.percentile(delta, 99.9)
        if peak < 16:
            return False
        lines = y if axis == 1 else y.T
        wide = np.percentile(np.abs(lines[:, 3:]-lines[:, :-3]), 99.9)
        return bool(peak >= .55*wide)
    return (float(noise), float(edge), float(blocks_ratio)), sharp(dx, 1) or sharp(dy, 0)


def analyze(path, bounds):
    import numpy as np
    data = probe(path)
    w, h, fps, duration, codec = metadata(data)
    start, end = [v/1000 for v in bounds] if bounds else (0, duration)
    cw, ch = min(w, 640)//16*16, min(h, 384)//16*16
    bitrate = int(data["streams"][0].get("bit_rate") or 0)
    samples = []
    clean = 0
    seen = set()
    for fraction in (0.15, 0.5, 0.85):
        if min(cw, ch) < 32:
            break
        t = start + max(0, end-start-1/fps)*fraction
        index = round((t-start)*fps)
        if index in seen:
            continue
        seen.add(index)
        # Align the crop with the source compression grid, including portrait inputs.
        crop = f"crop={cw}:{ch}:{(w-cw)//32*16}:{(h-ch)//32*16},format=gray"
        try:
            frame = subprocess.check_output(
                [FF, "-v", "error", "-nostdin", "-ss", str(t), "-noautorotate", "-i", str(path),
                 "-map", "0:V:0", "-frames:v", "1", "-vf", crop, "-f", "rawvideo", "-"],
                timeout=12, creationflags=subprocess.CREATE_NO_WINDOW, stderr=subprocess.DEVNULL)
            stats = measure(np.frombuffer(frame, np.uint8).reshape(ch, cw))
            if stats:
                metrics, clear_edges = stats
                samples.append(metrics)
                clean += int(clear_edges)
        except (ValueError, subprocess.SubprocessError):
            continue
    return dict(width=w, height=h, codec=codec, bpp=bitrate/(w*h*fps), count=len(samples), clean=clean,
                metrics=list(map(median, zip(*samples))) if samples else None)


def low_gain(info, target):
    """Warn only when the image fits without enlargement and looks clean."""
    if not info or info.get("clean", 0) < 2:
        return ""
    w, h = info["width"], info["height"]
    # Match the aspect-preserving scale and padding used by the encoder.
    if min(target[0]/w, target[1]/h) > 1.001:
        return ""
    if 0 < info["bpp"] < LOW_BPP.get(info["codec"], 0):
        return ""
    return (f"{w} × {h} → {target[0]} × {target[1]} sans agrandissement. "
            f"{info['clean']} images semblent nettes et peu bruitées.")


def recommend(info, target):
    """Explainable starting points, not scores for the rendered models."""
    if not info or not info.get("width"):
        return REAL, "Analyse indisponible, choix généraliste."
    w, h = info["width"], info["height"]
    bpp = info["bpp"]
    metrics = info["metrics"]
    if metrics:
        noise, detail, blocks = metrics
        if noise >= 6:
            return REAL, "Grain ou bruit marqué dans les zones les plus uniformes."
        if blocks > 1.8 and detail > 1:
            return REAL, "Des contours de blocs de compression sont visibles."
        limit = LOW_BPP.get(info["codec"], 0)
        if 0 < bpp < limit and detail > 2:
            return REAL, "Débit faible pour la quantité de détails détectée."
    scale = min(target[0]/w, target[1]/h)
    if min(w, h) >= 720 and scale <= 2.01:
        return PROTEUS, "Source HD et agrandissement limité à ×2. Calcul plus léger."
    if not metrics or metrics[1] < 1.5:
        return REAL, "Peu de détails exploitables. Modèle généraliste conseillé."
    return NOMOS, "Image détaillée, sans bruit marqué. Priorité aux textures fines."


def signature(path):
    stat = path.stat()
    return (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns)


def verify_export(source, result):
    original, rendered = (probe(p, full=True) for p in (source, result))
    def streams(data, kind):
        return [s for s in data["streams"] if s["codec_type"] == kind]
    if abs(float(original["format"]["duration"])-float(rendered["format"]["duration"])) > .35:
        raise ValueError("Les durées diffèrent.")
    for data in (original, rendered):
        if any(s["codec_type"] not in ("audio", "video", "subtitle") for s in data["streams"]):
            raise ValueError("Présence de pistes supplémentaires.")
        if len(streams(data, "video")) != 1:
            raise ValueError("Plusieurs pistes vidéo ou piste absente.")
    frames = [int(streams(d, "video")[0].get("nb_read_frames", 0)) for d in (original, rendered)]
    if not frames[0] or frames[0] != frames[1]:
        raise ValueError("Le nombre d’images diffère.")
    for kind in ("audio", "subtitle"):
        def inventory(data):
            return [(s["codec_name"], int(s["nb_read_packets"])) for s in streams(data, kind)]
        if inventory(original) != inventory(rendered):
            raise ValueError("Les pistes audio ou sous-titres diffèrent.")


if __name__ == "__main__":
    try:
        if sys.argv[1] == "analyze":
            print(json.dumps(analyze(Path(sys.argv[2]), json.loads(sys.argv[3]))))
        elif sys.argv[1] == "verify":
            verify_export(Path(sys.argv[2]), Path(sys.argv[3]))
            print("verified")
        else:
            raise ValueError("Commande inconnue.")
    except Exception as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(1)
