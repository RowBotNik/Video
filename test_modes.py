"""Run Studio modes on a temporary clip. Pass --full-hd to time the GPU."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

os.environ["QT_QPA_PLATFORM"] = "offscreen"
from rve_studio import QApplication, FF, Studio, EXPRESS, BALANCED, MAXIMUM, inspect_video
from studio_media import verify_export


def main():
    app = QApplication([])
    window = Studio()
    window.show()

    def wait(ready):
        deadline = time.monotonic()+180
        while not ready():
            app.processEvents()
            if time.monotonic() > deadline:
                raise TimeoutError(window.status.text())
            time.sleep(.01)

    full = "--full-hd" in sys.argv
    size = "1920x1080" if full else "160x96"
    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        source = folder/"test modes.mp4"
        subprocess.run([FF,"-v","error","-f","lavfi","-i",
                        f"testsrc2=size={size}:rate=30:duration=1",
                        "-f","lavfi","-i","sine=frequency=440:duration=1",
                        "-c:v","libx264","-preset","veryfast","-crf","16",
                        "-c:a","aac",str(source)],check=True)
        window.add_files([source])
        window.short.setChecked(True)
        window.resolution.setCurrentIndex(2)
        window.model.setCurrentIndex(2)
        wait(window.go.isEnabled)
        if full:
            assert window.cuda, "Full HD timing requires CUDA"
        for mode in (EXPRESS,BALANCED,MAXIMUM):
            window.mode.setCurrentIndex(mode)
            assert window.model.isHidden() == (mode==EXPRESS)
            previous = window.result
            window.estimate.click()
            wait(lambda: not window.running)
            estimate = window.status.text()
            assert "≈" in estimate, (estimate,window.log[-500:])
            assert window.result == previous and source.exists()
            assert len(list(folder.glob("*.mkv"))) == mode
            start = time.monotonic()
            window.go.click()
            wait(lambda: not window.running)
            elapsed = time.monotonic()-start
            assert window.success == 1, window.queue.item(0).toolTip()
            verify_export(source, window.result)
            print(window.mode.currentText(),estimate,round(elapsed,2),flush=True)

        window.mode.setCurrentIndex(EXPRESS)
        window.short.setChecked(False)
        window.save_bounds(200,800)
        wait(window.go.isEnabled)
        window.resolution.setCurrentIndex(1 if full else 3)
        window.go.click()
        wait(lambda: not window.running)
        assert window.success == 1, window.queue.item(0).toolTip()
        w,h,_,seconds,_ = inspect_video(window.result)
        assert (w,h) == ((3840,2160) if full else (1280,720))
        assert abs(seconds-.6)<.15 and source.exists()
        window.close()


if __name__ == "__main__":
    main()
