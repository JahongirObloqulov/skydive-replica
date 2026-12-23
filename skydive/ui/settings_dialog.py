"""Settings dialog for Gemini Live API, safety policy, speed, and Codex workspace."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLineEdit,
    QPushButton,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from skydive.config import AVAILABLE_MODELS, AVAILABLE_VOICES, SkydiveConfig


class SettingsDialog(QDialog):
    """Modal dialog to configure Skydive Replica settings."""

    def __init__(self, config: SkydiveConfig, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._config = config
        self.setWindowTitle("Skydive Replica — Settings")
        self.setMinimumWidth(480)

        root = QVBoxLayout(self)
        tabs = QTabWidget(self)
        root.addWidget(tabs)

        # --- Tab 1: Gemini Live ---
        live_tab = QWidget(self)
        live_form = QFormLayout(live_tab)

        api_row = QHBoxLayout()
        self._api_key = QLineEdit(config.api_key, live_tab)
        self._api_key.setEchoMode(QLineEdit.EchoMode.Password)
        self._api_key.setPlaceholderText("Uses GEMINI_API_KEY env var if left blank")
        show_btn = QPushButton("Show", live_tab)
        show_btn.setCheckable(True)
        show_btn.toggled.connect(
            lambda checked: self._api_key.setEchoMode(
                QLineEdit.EchoMode.Normal if checked else QLineEdit.EchoMode.Password
            )
        )
        api_row.addWidget(self._api_key, 1)
        api_row.addWidget(show_btn)
        live_form.addRow("Gemini API Key:", api_row)

        self._model = QComboBox(live_tab)
        self._model.setEditable(True)
        self._model.addItems(AVAILABLE_MODELS)
        self._model.setCurrentText(config.model)
        live_form.addRow("Live Model:", self._model)

        self._voice = QComboBox(live_tab)
        self._voice.setEditable(True)
        self._voice.addItems(AVAILABLE_VOICES)
        self._voice.setCurrentText(config.voice)
        live_form.addRow("Voice:", self._voice)

        self._lang = QLineEdit(config.language_code, live_tab)
        self._lang.setPlaceholderText("Auto (or BCP-47 e.g. en-US, ru-RU)")
        live_form.addRow("Language Code:", self._lang)

        self._fps = QDoubleSpinBox(live_tab)
        self._fps.setRange(0.2, 2.0)
        self._fps.setSingleStep(0.2)
        self._fps.setValue(config.screen_fps)
        live_form.addRow("Screen FPS:", self._fps)

        self._proactive = QCheckBox("Proactive video reactions (higher token use)", live_tab)
        self._proactive.setChecked(config.proactive_video)
        live_form.addRow("", self._proactive)

        tabs.addTab(live_tab, "Gemini Live")

        # --- Tab 2: Control & Safety ---
        safety_tab = QWidget(self)
        safety_form = QFormLayout(safety_tab)

        self._speed = QComboBox(safety_tab)
        self._speed.addItems(["deliberate", "balanced", "fast"])
        self._speed.setCurrentText(config.action_speed)
        safety_form.addRow("Action Speed:", self._speed)

        self._approval = QComboBox(safety_tab)
        self._approval.addItems(["ask_risky", "ask_all", "auto"])
        self._approval.setCurrentText(config.approval_policy)
        safety_form.addRow("Approval Policy:", self._approval)

        self._hotkey = QLineEdit(config.hotkey_toggle, safety_tab)
        self._hotkey.setPlaceholderText("<ctrl>+<space>")
        safety_form.addRow("Toggle Hotkey:", self._hotkey)

        self._dry_run = QCheckBox(
            "Dry-run mode (visualize ripples without moving real mouse/keyboard)", safety_tab
        )
        self._dry_run.setChecked(config.dry_run)
        safety_form.addRow("", self._dry_run)

        self._demo_mode = QCheckBox(
            "Demo mode (offline command simulator, no Gemini API key needed)", safety_tab
        )
        self._demo_mode.setChecked(config.demo_mode)
        safety_form.addRow("", self._demo_mode)

        tabs.addTab(safety_tab, "Control & Safety")

        # --- Tab 3: Codex & Instructions ---
        codex_tab = QWidget(self)
        codex_form = QFormLayout(codex_tab)

        ws_row = QHBoxLayout()
        self._workspace = QLineEdit(config.workspace_dir, codex_tab)
        browse_btn = QPushButton("Browse...", codex_tab)
        browse_btn.clicked.connect(self._pick_workspace)
        ws_row.addWidget(self._workspace, 1)
        ws_row.addWidget(browse_btn)
        codex_form.addRow("Workspace Folder:", ws_row)

        self._codex_bin = QLineEdit(config.codex_binary, codex_tab)
        codex_form.addRow("Codex CLI Binary:", self._codex_bin)

        self._instructions = QTextEdit(codex_tab)
        self._instructions.setPlainText(config.custom_instructions)
        self._instructions.setPlaceholderText(
            "e.g. Always reply in Uzbek. Prefer VS Code and pytest."
        )
        self._instructions.setMinimumHeight(110)
        codex_form.addRow("Custom Instructions:", self._instructions)

        tabs.addTab(codex_tab, "Codex & Prompts")

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

    def _pick_workspace(self) -> None:
        chosen = QFileDialog.getExistingDirectory(
            self, "Select Workspace Directory", self._workspace.text()
        )
        if chosen:
            self._workspace.setText(chosen)

    def apply_to_config(self) -> SkydiveConfig:
        self._config.api_key = self._api_key.text().strip()
        self._config.model = self._model.currentText().strip() or "gemini-live-1"
        self._config.voice = self._voice.currentText().strip() or "Kore"
        self._config.language_code = self._lang.text().strip()
        self._config.screen_fps = float(self._fps.value())
        self._config.proactive_video = self._proactive.isChecked()
        self._config.action_speed = self._speed.currentText()  # type: ignore[assignment]
        self._config.approval_policy = self._approval.currentText()  # type: ignore[assignment]
        self._config.hotkey_toggle = self._hotkey.text().strip() or "<ctrl>+<space>"
        self._config.dry_run = self._dry_run.isChecked()
        self._config.demo_mode = self._demo_mode.isChecked()
        self._config.workspace_dir = self._workspace.text().strip() or self._config.workspace_dir
        self._config.codex_binary = self._codex_bin.text().strip() or "codex"
        self._config.custom_instructions = self._instructions.toPlainText().strip()
        return self._config
