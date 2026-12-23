"""Headless PySide6 smoke tests (runs under QT_QPA_PLATFORM=offscreen)."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QApplication

from skydive.config import SkydiveConfig
from skydive.events import (
    AnnotationItem,
    AssistantState,
    ConfirmationRequest,
    TranscriptEntry,
)
from skydive.ui.annotations import AnnotationOverlay
from skydive.ui.confirm_dialog import ConfirmationCard
from skydive.ui.hud import SkydiveHUD
from skydive.ui.settings_dialog import SettingsDialog


def _ensure_app() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app  # type: ignore[return-value]


def test_hud_and_confirmation_card_headless() -> None:
    app = _ensure_app()
    hud = SkydiveHUD()
    hud.set_state(AssistantState.LISTENING)
    hud.set_session_active(True)
    hud.set_audio_level(0.75, is_output=False)
    hud.set_active_tasks_count(2)
    hud.append_transcript(TranscriptEntry(role="user", text="Test command"))
    hud.append_transcript(TranscriptEntry(role="assistant", text="Working on it"))
    app.processEvents()

    card = ConfirmationCard()
    decisions = []
    card.decision_made.connect(lambda rid, ok: decisions.append((rid, ok)))
    req = ConfirmationRequest(
        request_id="req-1",
        tool_name="run_codex_task",
        title="Approve Codex?",
        summary="codex: run pytest",
        risk_reason="May edit workspace files",
    )
    card.present(req, 500, 120)
    card._on_approve()
    assert decisions == [("req-1", True)]

    card.close()
    hud.close()


def test_annotation_overlay_renders_all_kinds() -> None:
    app = _ensure_app()
    overlay = AnnotationOverlay()
    overlay.setGeometry(0, 0, 800, 600)

    overlay.add_annotation(
        AnnotationItem(id="a1", kind="box", x=100, y=100, x2=400, y2=300, label="Menu")
    )
    overlay.add_annotation(
        AnnotationItem(id="a2", kind="arrow", x=500, y=500, x2=300, y2=200, label="Here")
    )
    overlay.add_annotation(
        AnnotationItem(id="a3", kind="callout", x=700, y=200, label="Tip")
    )
    overlay.add_cursor_ripple(450, 450, "click")
    assert overlay.active_count == 4

    # Render directly onto a pixmap to verify paintEvent runs without exceptions
    pm = QPixmap(overlay.size())
    overlay.render(pm)
    assert not pm.isNull()

    overlay.clear_annotations("a1")
    assert overlay.active_count == 3
    overlay.clear_annotations(None)
    assert overlay.active_count == 0
    app.processEvents()
    overlay.close()


def test_settings_dialog_apply() -> None:
    _ensure_app()
    cfg = SkydiveConfig()
    dlg = SettingsDialog(cfg)
    dlg._model.setCurrentText("gemini-4-live")
    dlg._approval.setCurrentText("ask_all")
    dlg._dry_run.setChecked(True)
    updated = dlg.apply_to_config()
    assert updated.model == "gemini-4-live"
    assert updated.approval_policy == "ask_all"
    assert updated.dry_run is True
    dlg.close()


def test_skydive_app_demo_e2e() -> None:
    import time
    from skydive.ui.app import SkydiveApp

    app_qt = _ensure_app()
    cfg = SkydiveConfig(demo_mode=True, dry_run=True)
    skydive_app = SkydiveApp(config=cfg, enable_tray=False)
    try:
        skydive_app._toggle_session()
        skydive_app._on_text_submitted("draw box Demo Target")

        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline and skydive_app.overlay.active_count == 0:
            app_qt.processEvents()
            time.sleep(0.02)

        assert skydive_app.overlay.active_count == 1
        assert "Demo Target" in skydive_app.hud._transcript.toPlainText()
    finally:
        skydive_app.shutdown()
