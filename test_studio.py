"""Windows smoke test. Uses only synthetic data and never recycles files."""
import os
from pathlib import Path
import subprocess
import tempfile
import time

os.environ["CUDA_VISIBLE_DEVICES"] = "-1"
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["OMP_NUM_THREADS"] = "2"

from rve_studio import QApplication, FF, Studio, inspect_video
from studio_media import verify_export


def wait(app, window, ready, timeout=180):
    limit = time.monotonic() + timeout
    while not ready():
        app.processEvents()
        if time.monotonic() > limit:
            window.cancel()
            raise TimeoutError(window.status.text())
        time.sleep(0.02)


def main(rate=24):
    app = QApplication([])
    window = Studio()
    window.show()
    with tempfile.TemporaryDirectory() as folder:
        source = Path(folder) / "test source.mp4"
        subprocess.run([FF, "-v", "error", "-f", "lavfi", "-i",
                        f"testsrc2=size=128x96:rate={rate}:duration=1",
                        "-c:v", "libx264", str(source)], check=True)
        window.add_files([source])
        window.short.setChecked(True)
        window.resolution.setCurrentIndex(2)
        window.codec.setCurrentIndex(1)
        wait(app, window, window.go.isEnabled)
        assert not window.cuda and not window.trash.isEnabled()
        window.start()
        wait(app, window, lambda: not window.running)
        if window.success != 1:
            raise RuntimeError(window.queue.item(0).toolTip())
        window.close()
        assert source.exists() and window.result != source
        assert inspect_video(window.result)[:2] == (128, 96)
        verify_export(source, window.result)
        print("Studio OK", window.queue.item(0).text())


if __name__ == "__main__":
    main()
