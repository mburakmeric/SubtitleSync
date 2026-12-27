from __future__ import annotations

import sys
import threading
from pathlib import Path

from PySide6.QtCore import QLocale, Qt, QThread, Signal
from PySide6.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout,
    QHBoxLayout, QLabel, QLineEdit, QPushButton, QFileDialog, QComboBox,
    QProgressBar, QFrame, QGridLayout, QMessageBox, QTableWidget, QTableWidgetItem,
    QHeaderView, QAbstractItemView)
from engine import (find_ffmpeg, probe_video, extract_levels, fit_alignment,
                    Cancelled, NoUsableAudio, timestamp)
from edition_check import detect_edition_mismatch
from subtitle_formats import EXTENSIONS, load_subtitle

SUBTITLE_FILTER = "Subtitles (" + " ".join(f"*{ext}" for ext in EXTENSIONS) + ")"
STYLE = """
QMainWindow, QWidget { background: #12171f; color: #e7ecf4; font-family: 'Segoe UI'; font-size: 13px; }
QFrame#panel { background: #19212c; border: 1px solid #303d4e; border-radius: 12px; }
QFrame#panel QLabel { background: transparent; }
QLabel#title { font-size: 28px; font-weight: 700; }
QLabel#muted { color: #a5b3c4; }
QLabel#section { color: #dbe6f6; font-size: 15px; font-weight: 600; }
QLabel#metric { color: #67e2cf; font-size: 24px; font-weight: 700; }
QLineEdit, QComboBox { background: #111822; border: 1px solid #3a4a5f; border-radius: 7px; min-height: 20px; padding: 7px 10px; selection-background-color: #337c92; }
QComboBox QAbstractItemView { background: #19212c; color: #e7ecf4; selection-background-color: #337c92; }
QPushButton { background: #27384b; color: #e7ecf4; border: 1px solid #40556e; border-radius: 7px; min-height: 20px; padding: 7px 17px; font-weight: 600; }
QPushButton:hover { background: #344e66; }
QPushButton#primary { background: #69e1c9; color: #102b2d; border: 0; }
QPushButton#primary:hover { background: #8eefdb; }
QPushButton:disabled, QPushButton#primary:disabled { background: #242b35; color: #657487; border: 1px solid #303b47; }
QProgressBar { background: #111822; border: 1px solid #354354; border-radius: 6px; text-align: center; height: 19px; }
QProgressBar::chunk { background: #327b8f; border-radius: 5px; }
QTableWidget { background: #121923; alternate-background-color: #192330; color: #e7ecf4; border: 1px solid #364458; border-radius: 7px; gridline-color: #303b47; }
QHeaderView::section { background: #27374a; color: #d1deeb; border: none; padding: 7px; }
QToolTip { background: #243449; color: #fff; padding: 5px; }
"""

class Worker(QThread):
    progress = Signal(float, str)
    completed = Signal(object, object)
    failed = Signal(object)
    stopped = Signal()
    def __init__(self, video, subtitle, track, duration, ffmpeg):
        super().__init__()
        self.args = (video, subtitle, track, duration, ffmpeg)
        self.cancel = threading.Event()
    def run(self):
        try:
            video, subtitle, track, duration, ffmpeg = self.args
            sub = load_subtitle(subtitle)
            levels = extract_levels(video,track,duration,ffmpeg,self.progress.emit,self.cancel)
            self.progress.emit(.85,"Calculating subtitle timing…")
            result = fit_alignment(levels,sub,cancel=self.cancel)
            self.progress.emit(.95,"Checking for a cut mismatch…")
            mismatch = detect_edition_mismatch(levels, result, cancel=self.cancel)
            if self.cancel.is_set(): raise Cancelled()
            self.progress.emit(1.0,"Complete")
            self.completed.emit(result, mismatch)
        except Cancelled: self.stopped.emit()
        except Exception as ex: self.failed.emit(ex)

def label(txt, name=None):
    l=QLabel(txt)
    if name: l.setObjectName(name)
    return l

def panel():
    f=QFrame(); f.setObjectName("panel")
    v=QVBoxLayout(f); v.setContentsMargins(20,16,20,16); v.setSpacing(11)
    return f,v

class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Subtitle Sync")
        self.resize(960,760)
        self.setMinimumSize(760,680)
        self.setAcceptDrops(True)
        self.video=None; self.subtitle=None; self.tracks=[]; self.duration=0
        self.result=None; self.worker=None; self.mismatch=None
        self.ffmpeg,self.ffprobe=find_ffmpeg()
        root=QWidget(); self.setCentralWidget(root)
        layout=QVBoxLayout(root); layout.setContentsMargins(26,22,26,22); layout.setSpacing(15)
        layout.addWidget(label("Subtitle Sync","title"))
        layout.addWidget(label("Sync subtitles to the video’s audio.","muted"))
        f,v=panel(); layout.addWidget(f)
        v.addWidget(label("Files","section"))
        grid=QGridLayout(); grid.setVerticalSpacing(9); grid.setHorizontalSpacing(10); v.addLayout(grid)
        self.video_edit=QLineEdit(); self.video_edit.setReadOnly(True); self.video_edit.setPlaceholderText("Choose a video or drop it here")
        self.video_btn=QPushButton("Choose video"); self.video_btn.clicked.connect(self.pick_video)
        self.sub_edit=QLineEdit(); self.sub_edit.setReadOnly(True); self.sub_edit.setPlaceholderText("Choose a subtitle file or drop it here")
        self.sub_btn=QPushButton("Choose subtitle"); self.sub_btn.clicked.connect(self.pick_sub)
        self.track_combo=QComboBox(); self.track_combo.setPlaceholderText("Choose a video first")
        self.track_combo.currentIndexChanged.connect(self.reset_result)
        grid.addWidget(label("Video"),0,0); grid.addWidget(self.video_edit,0,1); grid.addWidget(self.video_btn,0,2)
        grid.addWidget(label("Subtitle"),1,0); grid.addWidget(self.sub_edit,1,1); grid.addWidget(self.sub_btn,1,2)
        grid.addWidget(label("Audio track"),2,0); grid.addWidget(self.track_combo,2,1,1,2)
        grid.setColumnStretch(1,1)
        self.video_info=label("","muted"); v.addWidget(self.video_info)
        controls=QHBoxLayout(); self.start_btn=QPushButton("Auto-sync"); self.start_btn.setObjectName("primary"); self.start_btn.clicked.connect(self.start); self.start_btn.setEnabled(False)
        self.cancel_btn=QPushButton("Cancel"); self.cancel_btn.setEnabled(False); self.cancel_btn.clicked.connect(self.cancel)
        controls.addWidget(self.start_btn,1); controls.addWidget(self.cancel_btn); v.addLayout(controls)
        self.progress=QProgressBar(); self.progress.setRange(0,100); self.progress.setValue(0); v.addWidget(self.progress)
        self.status=label("Ready","muted"); self.status.setWordWrap(True); v.addWidget(self.status)
        f2,v2=panel(); layout.addWidget(f2,1)
        v2.addWidget(label("Sync result","section"))
        metrics=QGridLayout(); metrics.setHorizontalSpacing(28); v2.addLayout(metrics)
        self.delay=label("—","metric"); self.drift=label("—","metric"); self.match=label("—","metric")
        for i,(title,value) in enumerate([("Initial offset",self.delay),("Drift per hour",self.drift),("Variation across sections",self.match)]):
            metrics.addWidget(label(title,"muted"),0,i); metrics.addWidget(value,1,i)
        self.table=QTableWidget(0,4); self.table.setHorizontalHeaderLabels(["Subtitle","Original start","Adjusted start","Export status"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().setVisible(False); self.table.setAlternatingRowColors(True)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        v2.addWidget(self.table,1)
        self.quality=label("Adjusted timestamps appear here after analysis.","muted"); self.quality.setWordWrap(True); v2.addWidget(self.quality)
        self.bounds_warning = label("", "muted")
        self.bounds_warning.setWordWrap(True)
        self.bounds_warning.hide()
        v2.addWidget(self.bounds_warning)
        self.save_btn=QPushButton("Save synchronized subtitles"); self.save_btn.setObjectName("primary"); self.save_btn.setEnabled(False); self.save_btn.clicked.connect(self.save); v2.addWidget(self.save_btn)

    def pick_video(self):
        path,_=QFileDialog.getOpenFileName(self,"Choose video",str(self.video.parent if self.video else Path.home()),"Video (*.mkv *.mp4 *.avi *.mov *.m4v *.ts *.m2ts *.webm);;All files (*)")
        if path: self.set_video(path)

    def set_video(self,path):
        try: duration,tracks=probe_video(path,self.ffprobe)
        except Exception as e: QMessageBox.warning(self,"Could not open video",str(e)); return
        self.video=Path(path); self.duration=duration; self.tracks=tracks
        self.video_edit.setText(str(self.video)); self.video_edit.setToolTip(str(self.video))
        self.track_combo.clear()
        for track in tracks: self.track_combo.addItem(track.label)
        original=next((i for i,t in enumerate(tracks) if any(w in t.title.lower() for w in ("original","orijinal","original audio"))),None)
        default=next((i for i,t in enumerate(tracks) if t.default),0)
        self.track_combo.setCurrentIndex(original if original is not None else default)
        self.video_info.setText(f"{timestamp(duration).split(',')[0]} · {len(tracks)} audio {'track' if len(tracks) == 1 else 'tracks'}")
        self.reset_result()

    def pick_sub(self):
        path,_=QFileDialog.getOpenFileName(self,"Choose subtitle",str(self.video.parent if self.video else Path.home()),SUBTITLE_FILTER)
        if path: self.set_sub(path)

    def set_sub(self,path):
        try: subtitle = load_subtitle(path)
        except Exception as e: QMessageBox.warning(self,"Could not open subtitle",str(e)); return
        self.subtitle=subtitle.path; self.sub_edit.setText(str(self.subtitle)); self.sub_edit.setToolTip(str(self.subtitle))
        self.reset_result()

    def reset_result(self):
        self.result=None; self.mismatch=None; self.save_btn.setEnabled(False); self.table.setRowCount(0)
        self.bounds_warning.hide()
        for l in (self.delay,self.drift,self.match): l.setText("—")
        self.quality.setText("Adjusted timestamps appear here after analysis.")
        self.progress.setValue(0); self.status.setText("Ready")
        self.start_btn.setEnabled(bool(self.video and self.subtitle))

    def busy(self, state):
        for w in (self.video_btn,self.sub_btn,self.track_combo): w.setEnabled(not state)
        self.start_btn.setEnabled(not state and bool(self.video and self.subtitle))
        self.cancel_btn.setEnabled(state)

    def start(self):
        self.reset_result(); self.busy(True)
        self.worker=Worker(self.video,self.subtitle,self.tracks[self.track_combo.currentIndex()],self.duration,self.ffmpeg)
        self.worker.progress.connect(self.on_progress)
        self.worker.completed.connect(self.done)
        self.worker.failed.connect(self.error)
        self.worker.stopped.connect(self.stopped)
        self.worker.start()

    def on_progress(self,value,msg):
        self.progress.setValue(round(value*100)); self.status.setText(msg)

    def cancel(self):
        if self.worker and self.worker.isRunning():
            self.worker.cancel.set(); self.cancel_btn.setEnabled(False); self.status.setText("Cancelling…")

    def stopped(self): self.busy(False); self.status.setText("Cancelled")

    def error(self, exc):
        self.busy(False)
        title = "No usable audio" if isinstance(exc, NoUsableAudio) else "Analysis failed"
        self.status.setText(title)
        QMessageBox.warning(self, title, str(exc))

    def done(self,r,mismatch):
        self.result=r; self.mismatch=mismatch; self.busy(False)
        self.delay.setText(f"{r.offset:+.2f} s")
        self.drift.setText(f"{(r.rate-1)*3600:+.2f} s")
        self.match.setText(f"{r.residual*1000:.0f} ms" if r.residual==r.residual else "—")
        reliable=len(r.blocks)>=3 and r.score>=.10 and r.residual==r.residual and r.residual<.8
        self.quality.setText(("Found a consistent match." if reliable else "Weak match. Check the result in your video player before saving.") + f" · {len(r.blocks)} {'section' if len(r.blocks) == 1 else 'sections'} · Match score {r.score:.3f}")
        if mismatch:
            self.status.setText("Possible cut mismatch")
            self.quality.setText(
                "The video and subtitles may be from different cuts, such as the theatrical cut and the director’s cut. "
                f"The timing offset changes by about {abs(mismatch.jump):.1f} s between "
                f"{timestamp(mismatch.before)} and {timestamp(mismatch.after)}. "
                "A single adjustment cannot align both sections."
            )
        starts, ends, affected = r.subtitle.adjusted_times(r.rate, r.offset, self.duration)
        visible = ends > starts
        count = len(starts)
        indices = sorted({0, count//4, count//2, 3*count//4, count-1}
                         | set(affected.nonzero()[0]))
        self.table.setRowCount(len(indices))
        for row,i in enumerate(indices):
            adjusted = timestamp(starts[i]) if visible[i] else "—"
            status = "Omitted" if not visible[i] else "Trimmed" if affected[i] else "—"
            for col, value in enumerate((str(i+1), timestamp(r.subtitle.starts[i]), adjusted, status)):
                self.table.setItem(row, col, QTableWidgetItem(value))
        if affected.any():
            self.bounds_warning.setText(
                "Some cues fall outside the video. Review the export status in the table."
                if visible.any() else "No adjusted subtitle cues overlap the video."
            )
            self.bounds_warning.show()
        self.save_btn.setEnabled(bool(visible.any()))

    def save(self):
        if not self.result: return
        starts, ends, affected = self.result.subtitle.adjusted_times(
            self.result.rate, self.result.offset, self.duration,
        )
        visible = ends > starts
        if not visible.any():
            return
        if affected.any() and QMessageBox.warning(
            self, "Subtitle timing outside the video",
            f"Export will trim {int((affected & visible).sum())} cues and "
            f"omit {int((~visible).sum())} cues. Save the current result?",
            QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        ) != QMessageBox.StandardButton.Save:
            return
        if self.mismatch and QMessageBox.warning(
            self, "Possible cut mismatch",
            "Some sections may still be out of sync. Save the current result anyway?",
            QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        ) != QMessageBox.StandardButton.Save:
            return
        subtitle = self.result.subtitle
        path = self.video.with_suffix(subtitle.path.suffix.lower())
        try:
            targets = subtitle.output_paths(path)
            sources = (*subtitle.source_paths(), self.video)
            if any(target.resolve() == source.resolve() or
                   (target.exists() and source.exists() and target.samefile(source))
                   for target in targets for source in sources):
                QMessageBox.warning(
                    self, "Source file is protected",
                    f"{path.name} is in use as a source file. To save, rename or move the source subtitle "
                    "and select it again.",
                )
                return
            existing = ", ".join(target.name for target in targets if target.exists())
            if existing and QMessageBox.question(
                self, "File already exists", f"Replace {existing}?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            ) != QMessageBox.StandardButton.Yes:
                return
            subtitle.write(path,self.result.rate,self.result.offset,duration=self.duration)
            self.status.setText("Saved to " + " and ".join(str(target) for target in targets))
        except Exception as e: QMessageBox.warning(self,"Could not save subtitle",str(e))

    def dragEnterEvent(self,event):
        if not (self.worker and self.worker.isRunning()) and event.mimeData().hasUrls(): event.acceptProposedAction()
    def dropEvent(self,event):
        for url in event.mimeData().urls():
            p=Path(url.toLocalFile())
            if p.suffix.lower() in EXTENSIONS: self.set_sub(p)
            elif p.is_file(): self.set_video(p)
        event.acceptProposedAction()

    def closeEvent(self,event):
        if self.worker and self.worker.isRunning():
            self.cancel(); self.worker.wait()
        event.accept()

def main():
    QLocale.setDefault(QLocale(QLocale.Language.English))
    QApplication.setAttribute(Qt.ApplicationAttribute.AA_DontUseNativeDialogs)
    app=QApplication(sys.argv); app.setStyle("Fusion"); app.setStyleSheet(STYLE)
    try: window=MainWindow()
    except Exception as e:
        QMessageBox.critical(None,"Startup error",str(e)); return 1
    window.show(); return app.exec()

if __name__=="__main__": sys.exit(main())


