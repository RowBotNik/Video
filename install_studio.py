"""Install the Windows Studio edition inside this checkout's venv."""
import argparse
import hashlib
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent
MODELS_URL = "https://github.com/TNTwise/REAL-Video-Enhancer-models/releases/download/models/"
HASHES = {
    "2x_OpenProteus_Compact_i2_70K.pth": "a943566242a830ace576b768921a63ddde2baf826b90712e869d937603008708",
    "4xNomos8k_span_otf_weak_no_update_params.pth": "118e066fc10f8c05944f5d2441afb07205f3d12c65084841e5625cacd4c08050",
    "realesr-general-x4v3.pth": "8dc7edb9ac80ccdc30c3a5dca6616509367f05fbc184ad95b731f05bece96292",
}


def run(*args):
    subprocess.run(args, cwd=ROOT, check=True)


def check_model(path, expected):
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
            raise SystemExit(f"SHA-256 incorrect pour {path.name}. Verifie le fichier dans models.")


def models():
    folder = ROOT / "models"
    folder.mkdir(exist_ok=True)
    for name, digest in HASHES.items():
        dest = folder / name
        if not dest.exists():
            with tempfile.TemporaryDirectory(dir=folder) as temp:
                part = Path(temp) / name
                run("curl.exe", "-fL", "--retry", "3", MODELS_URL + name, "-o", part)
                check_model(part, digest)
                part.rename(dest)
        check_model(dest, digest)


def create_shortcut():
    """Keep the Windows shortcut local to this checkout."""
    run("powershell.exe", "-NoProfile", "-NonInteractive", "-Command", r"""
        $ErrorActionPreference = 'Stop'
        $root = (Get-Location).Path
        $shell = New-Object -ComObject WScript.Shell
        $link = $shell.CreateShortcut((Join-Path $root 'REAL Video Enhancer Studio.lnk'))
        $link.TargetPath = (Resolve-Path 'venv\Scripts\pythonw.exe').Path
        $link.Arguments = '-B rve_studio.py'
        $link.WorkingDirectory = $root
        $link.IconLocation = (Resolve-Path 'icons\logo-v2.ico').Path + ',0'
        $link.Description = 'REAL Video Enhancer Studio'
        $link.Save()
    """)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--device", choices=("auto", "cpu", "cu126"), default="auto")
    device = parser.parse_args().device
    if sys.version_info[:2] != (3, 12) or Path(sys.prefix) != ROOT / "venv":
        sys.exit("Utilise Installer.cmd avec un venv Python 3.12 local.")
    if device == "auto":
        device = "cu126" if shutil.which("nvidia-smi") else "cpu"
    print("PyTorch :", device, flush=True)
    models()
    pip = (sys.executable, "-m", "pip", "install", "--disable-pip-version-check")
    run(*pip, "-r", "requirements-studio.txt")
    run(*pip, f"torch==2.7.0+{device}", f"torchvision==0.22.0+{device}",
        "--index-url", f"https://download.pytorch.org/whl/{device}")
    run(sys.executable, "-m", "pip", "check")
    scripts = ROOT / "venv" / "Scripts"
    run(scripts / "pyside6-rcc.exe", "resources.qrc", "-o", "resources_rc.py")
    run(scripts / "pyside6-uic.exe", "testRVEInterface.ui", "-o", "mainwindow.py")
    run(sys.executable, "-B", "-c",
        "import torch, torchvision, cv2, rve_studio, mainwindow; print('CUDA:', torch.cuda.is_available())")
    (ROOT / ".runtime" / "studio-ready").write_text(device, encoding="ascii")
    try:
        create_shortcut()
    except (OSError, subprocess.CalledProcessError):
        print("Raccourci Windows indisponible. Utilise Studio.cmd.")


if __name__ == "__main__":
    main()
