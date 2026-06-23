# Kitchen Hygiene AI Dashboard

Real-time multi-camera PPE compliance monitoring system for food service kitchens.

## Models

| Model | File | Purpose |
|---|---|---|
| Custom PPE | `model/best_ppe.pt` | Detects mask, apron, gloves, hairnet |
| Pretrained | `model/yolov8n.pt` | Detects persons + mobile phones (auto-downloads) |

## Box Colors

| Color | Meaning |
|---|---|
| 🟢 GREEN | PPE item detected / fully compliant person |
| 🔴 RED | Person missing required PPE |
| 🟠 ORANGE | Mobile phone in kitchen |

## Required PPE (all 4 must be present per person)

- Mask (class 0)
- Apron (class 1)
- Gloves (class 2)
- Hairnet (class 3)

## Risk Weights

| Violation | Points |
|---|---|
| No mask | 40 |
| No gloves | 30 |
| No hairnet | 20 |
| No apron | 10 |
| Mobile phone | 50 |
| **Maximum** | **100** |

---

## Setup (one time)

```bash
# 1. Enter project folder
cd kitchen_hygiene_dashboard

# 2. Create virtual environment (recommended)
python -m venv venv
source venv/bin/activate        # Linux/Mac
venv\Scripts\activate.bat       # Windows

# 3. Install dependencies
pip install -r requirements.txt
```

## Place your model

```
kitchen_hygiene_dashboard/
└── model/
    └── best_ppe.pt   ← place your custom model here
```

`yolov8n.pt` downloads automatically on first run.

## Run

```bash
python app.py
```

Open **http://localhost:5000** in your browser.

---

## Camera Slots

The dashboard supports **4 simultaneous camera streams**.

Each camera cell (CAM 1–4) has its own controls:
- **📷** — Start webcam (slot 0 → webcam 0, slot 1 → webcam 1, etc.)
- **📁** — Upload a video file to that slot
- **⏸** — Pause/resume processing
- **⏹** — Stop stream
- **📷** — Screenshot

You can also drag-and-drop video files directly onto any camera cell.

---

## Features

- Real-time detection at 15–20 FPS per camera
- PPE compliance check per person (IoU-based overlap)
- Live risk score (0–100)
- Alert deduplication (2 second cooldown per violation type per camera)
- Daily CSV logs saved to `logs/`
- CSV export from dashboard
- Sound alerts (Web Audio API — no files needed)
- 3 live charts: compliance trend, violations by type, per-camera violations
- Screenshot per camera

---

## Troubleshooting

**"best_ppe.pt not found"** — Place your model file in `model/best_ppe.pt` and restart.

**Webcam not opening** — Use `localhost` (not `127.0.0.1`). Grant browser permissions.

**Low FPS** — Lower confidence threshold with the CONF slider, or reduce `TARGET_FPS` in `config.py`.

**Port in use** — Change `port=5000` in the last line of `app.py`.

**Multiple webcams not working** — The system maps slot 0→cam0, slot 1→cam1, etc. Your OS must recognize each camera with its own index.
