"""Local, opt-out FHD preset for the CUDA installation."""

import json
import os

FHD_FILTER = (
    "scale=1920:1080:force_original_aspect_ratio=decrease:"
    "force_divisible_by=2:flags=lanczos,"
    "pad=1920:1080:(ow-iw)/2:(oh-ih)/2,setsar=1"
)
MODEL = "Nomos8k (Realistic) (High Quality Source) (4X) (Fast)"


def enabled(parent):
    return getattr(parent, "fhdPresetEnabled", False) and parent.upscaleCheckBox.isChecked()


def output_size(parent, width, height, scale):
    return (1920, 1080) if enabled(parent) else (width * scale, height * scale)


def install(parent):
    from PySide6.QtWidgets import QComboBox
    from ..constants import CWD
    from ..Util import log

    path = os.path.join(CWD, "upscale-preset.json")
    try:
        with open(path, encoding="utf-8") as preset_file:
            active = json.load(preset_file).get("default") == "fhd-balanced"
    except (OSError, ValueError, AttributeError):
        active = False

    selector = QComboBox(parent.generalUpscaleContainer)
    selector.addItems(["Manuel", "FHD 1080p — Équilibré (RTX / CUDA)"])
    selector.setToolTip(
        "Nomos8k SPAN, CUDA, FP16, HEVC NVENC p4 / CQ 18. "
        "1920 × 1080, proportions et FPS conservés, bandes noires si nécessaire. "
        "Choisir Manuel pour libérer la résolution de sortie."
    )
    parent.generalUpscaleContainer.layout().insertWidget(0, selector)
    parent.fhdPresetSelector = selector
    parent.fhdPresetEnabled = False

    def apply(index):
        if index and parent.backendComboBox.findText("pytorch") < 0:
            log("FHD preset requires the PyTorch CUDA backend.")
            selector.setCurrentIndex(0)
            return
        parent.fhdPresetEnabled = bool(index)
        if index:
            parent.backendComboBox.setCurrentText("pytorch")
            parent.upscaleModelComboBox.setCurrentText(MODEL)
            parent.upscaleCheckBox.setChecked(True)
            parent.upscaleScaleSpinBox.setValue(2)
            for checkbox in (
                parent.interpolateCheckBox, parent.sloMoModeCheckBox,
                parent.deblurCheckBox, parent.denoiseCheckBox,
                parent.decompressCheckBox, parent.benchmarkModeCheckBox,
            ):
                checkbox.setChecked(False)
            # Bound memory usage on the 6 GiB RTX 3060 Laptop.
            parent.tileSizeComboBox.setCurrentText("256")
            parent.tilingCheckBox.setChecked(True)
            parent.precision.setCurrentText("float16")
            parent.encoder.setCurrentText("x265_nvenc")
            parent.video_encoder_speed.setCurrentText("medium")
            parent.video_quality.setCurrentText("High")
            parent.video_pixel_format.setCurrentText("yuv420p")
            parent.video_container.setCurrentText("mkv")
            parent.audio_encoder.setCurrentText("copy_audio")
            parent.subtitle_encoder.setCurrentText("copy_subtitle")
        parent.settingsTab.updateFFMpegCommand()
        parent.updateVideoGUIDetails()
        try:
            with open(path, "w", encoding="utf-8") as preset_file:
                json.dump({"default": "fhd-balanced" if index else "manual"}, preset_file, indent=2)
                preset_file.write("\n")
        except OSError as error:
            log(f"Could not save upscale preset: {error}")

    selector.currentIndexChanged.connect(apply)
    parent.upscaleCheckBox.toggled.connect(parent.settingsTab.updateFFMpegCommand)
    if active:
        selector.setCurrentIndex(1)
