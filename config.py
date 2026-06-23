import os

# ─── PPE Model Classes (EXACT — DO NOT MODIFY) ───────────────────────────────
PPE_CLASSES = {0: "apron", 1: "gloves", 2: "hairnet", 3: "mask"}
REQUIRED_PPE  = {"mask", "apron", "gloves", "hairnet"}

# ─── Pretrained Model Classes ────────────────────────────────────────────────
PRETRAINED_CLASSES = {"person": 0, "mobile": 67}

# ─── Box Colors (BGR for OpenCV) ─────────────────────────────────────────────
# GREEN  → all PPE items + compliant person
# RED    → person missing any PPE
# ORANGE → mobile phone
BOX_COLORS = {
    "mask":             (0, 255, 0),    # GREEN
    "apron":            (0, 255, 0),    # GREEN
    "gloves":           (0, 255, 0),    # GREEN
    "hairnet":          (0, 255, 0),    # GREEN
    "person_safe":      (0, 255, 0),    # GREEN
    "person_violation": (0, 0, 255),    # RED
    "mobile":           (0, 165, 255),  # ORANGE
}

# ─── Model Paths ─────────────────────────────────────────────────────────────
_BASE = os.path.dirname(os.path.abspath(__file__))
PPE_MODEL_PATH        = os.path.join(_BASE, "model", "best_ppe.pt")
PRETRAINED_MODEL_PATH = os.path.join(_BASE, "model", "yolo26n.pt")
PHONE_MODEL_PATH      = os.path.join(_BASE, "model", "damo_phone.pt")

# ─── Confidence Thresholds (LOWERED for better detection) ────────────────────
CONF_PPE    = 0.6      # increased to reduce false positives
CONF_PERSON = 0.25     # was 0.4 – catches people even when not fully visible
CONF_MOBILE = 0.25     # was 0.4 – catches phones even from distance

# ─── Alert Cooldown ──────────────────────────────────────────────────────────
ALERT_COOLDOWN = 2.0   # seconds between same-type alerts per slot

# ─── Risk Scoring ────────────────────────────────────────────────────────────
RISK_WEIGHTS = {
    "No mask":               40,
    "No gloves":             30,
    "No hairnet":            20,
    "No apron":              10,
    "Mobile phone in kitchen": 50,
}
MAX_RISK = 100

# ─── PPE / Person Overlap ────────────────────────────────────────────────────
PPE_OVERLAP_THRESHOLD = 0.15   # min ratio of PPE box inside person box

# ─── Video Processing ────────────────────────────────────────────────────────
TARGET_FPS    = 20
FRAME_WIDTH   = 640
FRAME_HEIGHT  = 480
NUM_CAM_SLOTS = 4

# ─── File Handling ───────────────────────────────────────────────────────────
UPLOAD_FOLDER      = "uploads"
LOG_FOLDER         = "logs"
MAX_CONTENT_LENGTH = 500 * 1024 * 1024   # 500 MB
ALLOWED_EXTENSIONS = {"mp4", "avi", "mov", "mkv"}
MAX_LOG_ENTRIES    = 500