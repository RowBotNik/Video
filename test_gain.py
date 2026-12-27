"""Quality guard tests on synthetic sources. No files are recycled."""
import os
from pathlib import Path
import subprocess
import tempfile
from unittest.mock import patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"

from PySide6.QtCore import QTimer
from rve_studio import ANALYSIS, QApplication, FF, QMessageBox, Studio
from studio_media import low_gain
from test_studio import wait


def choose(text):
    def click():
        box = QApplication.activeModalWidget()
        if isinstance(box, QMessageBox):
            for button in box.buttons():
                if button.text() == text:
                    button.click()
                    return
            box.reject()
    QTimer.singleShot(50, click)


def main():
    app = QApplication([])
    w = Studio()
    w.show()
    with tempfile.TemporaryDirectory() as folder:
        paths = []
        for name, effect in [("net", "null"), ("flou", "gblur=sigma=3"),
                             ("bruit", "noise=alls=42:allf=t")]:
            path = Path(folder)/(name+".mp4")
            subprocess.run([FF, "-v", "error", "-f", "lavfi", "-i",
                            "testsrc2=size=1280x720:rate=12:duration=1", "-vf", effect,
                            "-c:v", "libx264", "-preset", "veryfast", "-crf", "16", str(path)], check=True)
            paths.append(path)
        w.model.setCurrentIndex(2)
        w.add_files(paths)
        assert not w.go.isEnabled()
        wait(app, w, w.go.isEnabled)
        assert not any(w.gain_warning(item) for item in w.items())  # 720p to 1080p
        w.resolution.setCurrentIndex(3)
        assert [bool(w.gain_warning(item)) for item in w.items()] == [True, False, False]
        assert "Gain faible" in w.queue.item(0).text()
        info = w.queue.item(0).data(ANALYSIS)
        assert not low_gain({}, (1280,720))
        assert not low_gain(dict(info, bpp=.01), (1280,720))
        assert not low_gain(dict(info, clean=1), (1280,720))
        assert low_gain(dict(info, bpp=0), (1280,720))
        w.model.setCurrentIndex(0)
        rows = [0,1,2]
        choose("Retour")
        assert w.review_gain(rows) == []
        choose("Convertir quand même")
        assert w.review_gain([0]) == [0]
        choose("Tout convertir")
        assert w.review_gain(rows) == rows
        choose("Traiter les autres (2)")
        assert w.review_gain(rows) == [1,2]
        w.short.setChecked(True)
        assert w.review_gain(rows) == rows
        w.short.setChecked(False)
        w.trash.setChecked(True)
        w.cuda = True  # stop at confirmation, before starting the backend
        with patch.object(w, "review_gain", return_value=[1,2]), patch.object(QMessageBox, "exec", return_value=0):
            w.start()
            assert not w.running and set(w.to_recycle) == {1,2}
        assert all(path.exists() for path in paths)
        w.save_bounds(0, 60)
        assert not w.go.isEnabled()
        wait(app, w, w.go.isEnabled)
        assert not w.gain_warning(w.queue.item(0))
        w.close()
        print("Gain OK")


if __name__ == "__main__":
    main()
