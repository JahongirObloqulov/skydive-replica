# Skydive Replica (Gemini Live Desktop Co-Pilot)

OpenAI **Skydive** g‘oyasidan ilhomlanib yaratilgan **cross-platform** (Windows, macOS, Linux) real vaqtli ovozli va ekranni ko‘ruvchi desktop yordamchisi. **Gemini Live API** (`gemini-live-1`), **PySide6** suzuvchi overlay, **pyautogui** kompyuter boshqaruvi va **Codex CLI / terminal** integratsiyasiga asoslangan.

## Asosiy imkoniyatlar

- **Real vaqt ovoz + matn muloqoti:** 16 kHz PCM mikrofon oqimi va 24 kHz PCM ovozli javob, **barge-in** (gapini bo‘lib to‘xtatish), jonli transkripsiya va `Ctrl+D` orqali ovoz/matn o‘rtasida tezkor almashish.
- **Jonli ekran oqimi (Live Vision):** `mss` orqali 1 FPS JPEG ekran oqimi, o‘zgarmagan kadrlarni avtomatik filtrlab o‘tish va `0..1000` normallashtirilgan koordinata tizimi (ko‘p monitorli tizimlarni qo‘llab-quvvatlaydi).
- **Shaffof ekran annotatsiyalari:** bosishlarga xalaqit bermaydigan (click-through) overlay — `box` (belgilash ramkasi), `arrow` (yo‘naltiruvchi strelka), `callout` (eslatma) va AI bosgan joyda animatsiyali `ripple` kursor to‘lqini.
- **Kompyuterni boshqarish va xavfsizlik:**
  - `click`, `move_mouse`, `drag`, `type_text` (o‘zbekcha/Unicode matnlarni ham qo‘llaydi), `press_key`, `hotkey`, `scroll`.
  - **`Esc × 2` favqulodda to‘xtatish (kill switch)** va foydalanuvchi sichqonchani qimirlatganda boshqaruvni darhol topshirish.
  - **Xavfsizlik tasdiqlash kartasi:** xavfli terminal buyruqlari, `Cmd+Q` / `Alt+F4` tugmalari va Codex vazifalari oldidan ekranda **Approve / Reject** kartasi chiqadi (`ask_risky`, `ask_all`, `auto`).
  - **Action Speed** (`deliberate`, `balanced`, `fast`) va **Dry-run** (sichqonchani qimirlatmasdan sinash) rejimlari.
- **Codex CLI & Terminal integratsiyasi:** `run_codex_task` (`codex exec`) va `run_terminal_command` orqali dasturlash vazifalarini fonda ishga tushirish, holatini so‘rash (`list_background_tasks`, `get_task_output`) va bekor qilish (`cancel_task`).
- **Uzluksiz sessiya:** Gemini Live `session_resumption` va `context_window_compression` orqali 2 daqiqalik audio+video cheklovidan keyin ham avtomatik qayta ulanadi.

---

## O‘rnatish (Installation)

Python **3.11+** talab qilinadi.

```bash
cd skydive-replica
python3 -m venv .venv

# macOS / Linux:
source .venv/bin/activate
# Windows (PowerShell):
# .venv\Scripts\Activate.ps1

pip install -e ".[dev]"
```

Google AI Studio’dan Gemini API kalitini oling va `.env` fayliga yozing (yoki ilovadagi **⚙ Settings** oynasidan kiriting):

```bash
cp .env.example .env
# .env ichida GEMINI_API_KEY=... ni to'ldiring
```

---

## Ishga tushirish

```bash
# Oddiy ishga tushirish (Gemini Live API bilan)
python -m skydive
# yoki o'rnatilgan buyruq bilan:
skydive

# API kalitsiz oflayn Demo rejimda sinab ko'rish (overlay, xavfsizlik, terminal)
skydive --demo --dry-run

# Sichqonchani qimirlatmasdan faqat vizual ko'rsatish bilan (Dry-run)
skydive --dry-run --workspace /path/to/your/project
```

### Klaviatura yorliqlari

| Yorliq | Vazifasi |
| --- | --- |
| `Ctrl + Space` | Skydive suzuvchi panelini istalgan ilovadan ochish / yashirish (sozlamalarda o‘zgartirish mumkin) |
| `Ctrl + D` | Ovozli va matnli rejim o‘rtasida almashish |
| `Esc` × 2 (1 soniya ichida) | Barcha faol amallar va Codex vazifalarini darhol to‘xtatish |

---

## Operatsion tizim ruxsatlari

- **macOS:** `System Settings > Privacy & Security` bo‘limida terminal/Python ilovangizga **Screen Recording**, **Accessibility** va **Microphone** ruxsatlarini bering.
- **Windows:** mikrofon ruxsati yoqilgan bo‘lishi kerak (`Settings > Privacy & security > Microphone`).
- **Linux:** `X11` tavsiya etiladi (`pyautogui` va `pynput` Wayland’da cheklangan bo‘lishi mumkin). PortAudio (`sudo apt-get install libportaudio2`) ovoz uchun kerak bo‘ladi.

---

## Loyiha tuzilmasi

```text
skydive/
├── __main__.py          # CLI ishga tushirgich (--demo, --dry-run, --model, --workspace)
├── config.py            # ~/.skydive-replica/config.json va .env sozlamalari
├── events.py            # State, AnnotationItem, ConfirmationRequest modellari
├── screen/capture.py    # mss 1-FPS JPEG oqim + 0..1000 koordinata konvertatsiyasi
├── audio/stream.py      # 16kHz mic / 24kHz speaker PCM oqim + barge-in flush
├── control/
│   ├── computer.py      # pyautogui boshqaruvchisi + Unicode matn kiritish + speed profiles
│   └── safety.py        # SafetyPolicy, Esc×2 EmergencyStop, UserInputMonitor, ConfirmationGate
├── codex/runner.py      # Terminal va OpenAI Codex CLI (codex exec) background runner
├── live/
│   ├── tools.py         # 16 ta Gemini Live FunctionDeclaration va ToolDispatcher
│   └── client.py        # Gemini Live WebSocket engine + session resumption + demo mode
└── ui/
    ├── hud.py           # Suzuvchi top-center pill HUD + live transcript drawer
    ├── annotations.py   # Click-through ekran chizma qatlami (box, arrow, callout, ripple)
    ├── confirm_dialog.py# Xavfsizlik tasdiqlash kartasi (Approve / Reject)
    ├── settings_dialog.py# 3 bo'limli sozlamalar oynasi
    ├── waveform.py      # Real vaqt audio to'lqin vidjeti
    └── app.py           # PySide6 + asyncio orkestratori, System Tray va Global Hotkey
```

## Testlarni ishga tushirish

```bash
QT_QPA_PLATFORM=offscreen pytest -v
```
