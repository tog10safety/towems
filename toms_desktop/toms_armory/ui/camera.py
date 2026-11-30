"""Live borrower-verification camera for the armory main body.

The camera is mounted outside the service window. It is deliberately manual:
the armorer starts it when a person arrives, and it is released as soon as the
dashboard is left so the device is never held open in the background.
"""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QColor, QPalette
from PySide6.QtMultimedia import QCamera, QMediaCaptureSession, QMediaDevices
from PySide6.QtMultimediaWidgets import QVideoWidget
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QSizePolicy,
    QStackedLayout,
    QToolButton,
    QVBoxLayout,
)

from .icons import toolbar_icon
from .widgets import badge, button, label


class CameraPanel(QFrame):
    """A framed live feed with device selection and a safe offline state."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Panel")
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self._devices = []
        self._devices_loaded = False
        self._stopping = False
        self.camera: QCamera | None = None
        self.session: QMediaCaptureSession | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(8)

        header = QHBoxLayout()
        header.setSpacing(8)
        header.addWidget(label("BORROWER VERIFICATION", "SectionTitle"))
        header.addStretch(1)
        self.live_badge = badge("IDLE")
        header.addWidget(self.live_badge)
        layout.addLayout(header)

        self.frame = QFrame()
        self.frame.setObjectName("CameraFrame")
        self.frame.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        frame_layout = QVBoxLayout(self.frame)
        frame_layout.setContentsMargins(1, 1, 1, 1)
        frame_layout.setSpacing(0)

        self.video = QVideoWidget()
        self.video.setMinimumHeight(150)
        self.video.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        palette = self.video.palette()
        palette.setColor(QPalette.Window, QColor("#050806"))
        self.video.setPalette(palette)
        self.video.setAutoFillBackground(True)

        self.placeholder = label(
            "NO LIVE FEED\nPress START to view the service window.",
            "CameraPlaceholder",
            wrap=True,
        )
        self.placeholder.setAlignment(Qt.AlignCenter)
        self.placeholder.setAttribute(Qt.WA_TransparentForMouseEvents, True)

        self.video_stack = QStackedLayout()
        self.video_stack.setStackingMode(QStackedLayout.StackAll)
        self.video_stack.addWidget(self.video)
        self.video_stack.addWidget(self.placeholder)
        frame_layout.addLayout(self.video_stack, 1)
        layout.addWidget(self.frame, 1)

        controls = QHBoxLayout()
        controls.setSpacing(6)
        self.device = QComboBox()
        self.device.setMinimumWidth(100)
        controls.addWidget(self.device, 1)

        self.refresh = QToolButton()
        self.refresh.setObjectName("MiniTool")
        self.refresh.setIcon(toolbar_icon("sync", 48))
        self.refresh.setIconSize(QSize(16, 16))
        self.refresh.setFixedSize(28, 28)
        self.refresh.setToolTip("Refresh the camera list")
        self.refresh.setCursor(Qt.PointingHandCursor)
        self.refresh.clicked.connect(self.refresh_devices)
        controls.addWidget(self.refresh)

        self.toggle = button("START", primary=True)
        self.toggle.setToolTip("Start the service-window camera")
        self.toggle.clicked.connect(self._toggle)
        controls.addWidget(self.toggle)
        layout.addLayout(controls)

        self.status = label("Camera not started.", "Muted", wrap=True)
        layout.addWidget(self.status)

    @property
    def is_live(self) -> bool:
        return self.camera is not None

    # -- devices ------------------------------------------------------------

    def _load_devices(self) -> None:
        try:
            devices = list(QMediaDevices.videoInputs())
        except Exception:
            devices = []
        current = self.device.currentText()
        self._devices = devices
        self._devices_loaded = True
        self.device.blockSignals(True)
        self.device.clear()
        for device in devices:
            self.device.addItem(device.description().strip() or "Camera")
        self.device.blockSignals(False)

        if not devices:
            self.device.addItem("No camera detected")
            self.device.setEnabled(False)
            self.toggle.setEnabled(False)
            self._set_live("OFFLINE", "warn")
            self.status.setText(
                "No camera detected. Connect the service-window camera and "
                "press the refresh button."
            )
            return

        self.device.setEnabled(True)
        self.toggle.setEnabled(True)
        if current:
            index = self.device.findText(current)
            if index >= 0:
                self.device.setCurrentIndex(index)
        self._set_live("IDLE")
        self.status.setText(
            f"{self.device.currentText()} detected. Press START to view the window."
        )

    def refresh_devices(self) -> None:
        self.stop()
        self._devices_loaded = False
        self._load_devices()

    def showEvent(self, event):  # noqa: N802
        super().showEvent(event)
        if not self._devices_loaded:
            self._load_devices()

    # -- camera -------------------------------------------------------------

    def _toggle(self) -> None:
        if self.camera is not None:
            self.stop()
        else:
            self.start()

    def start(self) -> None:
        if self.camera is not None:
            return
        if not self._devices_loaded:
            self._load_devices()
        if not self._devices:
            return
        index = self.device.currentIndex()
        if index < 0 or index >= len(self._devices):
            index = 0
        device = self._devices[index]
        self.status.setText(f"Starting {self.device.currentText()}…")
        self.live_badge.setText("STARTING")
        self.live_badge.setObjectName("BadgeWarn")
        self._polish_badge()
        try:
            self.camera = QCamera(device, self)
            self.session = QMediaCaptureSession(self)
            self.session.setCamera(self.camera)
            self.session.setVideoOutput(self.video)
            self.camera.errorOccurred.connect(self._on_error)
            self.camera.activeChanged.connect(self._on_active_changed)
            self.placeholder.hide()
            self.toggle.setText("STOP")
            self.toggle.setToolTip("Stop the service-window camera")
            self.camera.start()
        except Exception as exc:
            self._release_camera()
            self._set_live("ERROR", "danger")
            self.status.setText(f"Camera could not start: {exc}")

    def stop(self) -> None:
        was_active = self.camera is not None
        self._release_camera()
        if was_active:
            self.placeholder.show()
            self.toggle.setText("START")
            self.toggle.setToolTip("Start the service-window camera")
            self._set_live("IDLE" if self._devices else "OFFLINE", None if self._devices else "warn")
            self.status.setText(
                "Camera stopped. Press START to view the window."
                if self._devices
                else "No camera detected."
            )

    def _release_camera(self) -> None:
        self._stopping = True
        camera, session = self.camera, self.session
        self.camera = None
        self.session = None
        if camera is not None:
            try:
                camera.activeChanged.disconnect(self._on_active_changed)
            except (RuntimeError, TypeError):
                pass
            try:
                camera.errorOccurred.disconnect(self._on_error)
            except (RuntimeError, TypeError):
                pass
            try:
                camera.stop()
            except RuntimeError:
                pass
        if session is not None:
            try:
                session.setCamera(None)
            except RuntimeError:
                pass
            session.deleteLater()
        if camera is not None:
            camera.deleteLater()
        self._stopping = False

    def _on_active_changed(self, active: bool) -> None:
        if self._stopping:
            return
        if active:
            self.placeholder.hide()
            self._set_live("LIVE", "ok")
            self.status.setText(f"Live · {self.device.currentText()}")
            self.toggle.setText("STOP")
            self.toggle.setToolTip("Stop the service-window camera")
        else:
            self.placeholder.show()
            self.toggle.setText("START")
            self.toggle.setToolTip("Start the service-window camera")
            self._set_live("IDLE")

    def _on_error(self, error, message: str) -> None:
        if self._stopping:
            return
        self._set_live("ERROR", "danger")
        self.status.setText(
            f"Camera error: {message or error}. Check the camera cable and "
            "Windows camera privacy settings."
        )
        self.placeholder.show()
        self.toggle.setText("START")
        self._release_camera()

    def _set_live(self, text: str, kind: str | None = None) -> None:
        self.live_badge.setText(text)
        self.live_badge.setObjectName(
            {"ok": "BadgeOk", "warn": "BadgeWarn", "danger": "BadgeDanger"}.get(
                kind or "", "Badge"
            )
        )
        self._polish_badge()

    def _polish_badge(self) -> None:
        self.live_badge.style().unpolish(self.live_badge)
        self.live_badge.style().polish(self.live_badge)
