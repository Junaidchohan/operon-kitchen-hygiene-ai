"""
app.py — Kitchen Hygiene AI Dashboard backend.
4-camera slot architecture with real-time Socket.IO updates.
"""

# Use threading instead of eventlet for Windows compatibility
import threading
import time
import os
import csv
import io as _io
from datetime import datetime
from collections import defaultdict

import cv2
import numpy as np
from flask import Flask, render_template, Response, request, jsonify, make_response
from flask_socketio import SocketIO, emit

from config import (
    PPE_CLASSES, REQUIRED_PPE, RISK_WEIGHTS, MAX_RISK, ALERT_COOLDOWN,
    CONF_PPE, CONF_PERSON, CONF_MOBILE, TARGET_FPS, FRAME_WIDTH, FRAME_HEIGHT,
    NUM_CAM_SLOTS, UPLOAD_FOLDER, LOG_FOLDER, MAX_CONTENT_LENGTH,
    ALLOWED_EXTENSIONS, MAX_LOG_ENTRIES,
)

# ─── App Setup ────────────────────────────────────────────────────────────────
app = Flask(__name__)
app.config["SECRET_KEY"]         = "kitchen_hygiene_ai_2024"
app.config["MAX_CONTENT_LENGTH"] = MAX_CONTENT_LENGTH

# Use threading mode (no eventlet greenlet issues on Windows)
socketio = SocketIO(
    app,
    async_mode="threading",
    cors_allowed_origins="*",
    logger=False,
    engineio_logger=False,
    ping_timeout=60,
    ping_interval=25,
)

os.makedirs(UPLOAD_FOLDER, exist_ok=True)
os.makedirs(LOG_FOLDER,    exist_ok=True)

# ─── Detector Init ────────────────────────────────────────────────────────────
detector    = None
model_errors = []

try:
    from detector import KitchenDetector
    detector     = KitchenDetector()
    model_errors = detector.errors if hasattr(detector, 'errors') else []
except Exception as _exc:
    model_errors = [str(_exc)]
    print(f"[App] Detector init error: {_exc}")

# ─── No-Signal Frame Generator ────────────────────────────────────────────────
def _make_no_signal_jpeg(slot_id: int) -> bytes:
    f = np.zeros((FRAME_HEIGHT, FRAME_WIDTH, 3), dtype=np.uint8)
    f[:] = (14, 14, 20)
    cv2.putText(f, f"CAM {slot_id + 1}", (FRAME_WIDTH // 2 - 90, FRAME_HEIGHT // 2 - 30),
                cv2.FONT_HERSHEY_SIMPLEX, 2.2, (35, 40, 45), 3, cv2.LINE_AA)
    cv2.putText(f, "NO SIGNAL", (FRAME_WIDTH // 2 - 100, FRAME_HEIGHT // 2 + 35),
                cv2.FONT_HERSHEY_SIMPLEX, 1.4, (28, 32, 38), 2, cv2.LINE_AA)
    _, jpeg = cv2.imencode(".jpg", f, [cv2.IMWRITE_JPEG_QUALITY, 70])
    return jpeg.tobytes()

_NO_SIGNAL = [_make_no_signal_jpeg(i) for i in range(NUM_CAM_SLOTS)]

# ─── Global State ─────────────────────────────────────────────────────────────
def _new_slot(i: int) -> dict:
    return {
        "slot_id":   i,
        "running":   False,
        "paused":    False,
        "source":    None,
        "cap":       None,
        "frame_buf": None,
        "fps":       0.0,
        "stats": {
            "workers":    0,
            "violations": 0,
            "compliance": 100.0,
            "risk":       0,
        },
    }

_slots      = [_new_slot(i) for i in range(NUM_CAM_SLOTS)]
_slot_locks = [threading.Lock() for _ in range(NUM_CAM_SLOTS)]

_confidence      = CONF_PPE
_last_alert      = {}               # {f"{slot}:{type}": timestamp}
_detection_log   = []               # in-memory log (capped)
_log_lock        = threading.Lock()
_viol_counts     = defaultdict(int) # cumulative violation type counts
_compliance_hist = []               # [(timestamp_str, compliance_pct), …]


# ─── Helpers ──────────────────────────────────────────────────────────────────
def _calc_stats(person_violations: list, mobiles: list) -> dict:
    workers    = len(person_violations)
    violating  = sum(1 for pv in person_violations if pv["is_violating"])
    compliance = round((1 - violating / max(workers, 1)) * 100, 1) if workers else 100.0

    active_vtypes = set()
    for pv in person_violations:
        active_vtypes.update(pv["violations"])
    if mobiles:
        active_vtypes.add("Mobile phone in kitchen")

    risk = min(sum(RISK_WEIGHTS.get(v, 0) for v in active_vtypes), MAX_RISK)

    return {
        "workers":           workers,
        "violations":        violating + (1 if mobiles else 0),
        "compliance":        compliance,
        "risk":              risk,
        "active_vtypes":     list(active_vtypes),
    }


def _write_csv(entry: dict):
    path   = os.path.join(LOG_FOLDER, f"violations_{datetime.now().strftime('%Y%m%d')}.csv")
    exists = os.path.exists(path)
    try:
        with open(path, "a", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=["timestamp", "cam", "type", "confidence"])
            if not exists:
                w.writeheader()
            w.writerow({
                "timestamp":  entry["time"],
                "cam":        entry["cam"],
                "type":       entry["type"],
                "confidence": entry.get("confidence", ""),
            })
    except Exception as exc:
        print(f"[App] CSV write error: {exc}")


def _add_log(entry: dict):
    with _log_lock:
        _detection_log.insert(0, entry)
        if len(_detection_log) > MAX_LOG_ENTRIES:
            _detection_log.pop()
    _write_csv(entry)


def _emit_global_stats():
    total_workers    = sum(s["stats"]["workers"]    for s in _slots)
    total_violations = sum(s["stats"]["violations"] for s in _slots)
    active_slots     = [s for s in _slots if s["running"]]

    if active_slots:
        avg_compliance = round(
            sum(s["stats"]["compliance"] for s in active_slots) / len(active_slots), 1
        )
        max_risk = max(s["stats"]["risk"] for s in active_slots)
        fps      = max(s["fps"] for s in active_slots)
    else:
        avg_compliance, max_risk, fps = 100.0, 0, 0.0

    ts = datetime.now().strftime("%H:%M:%S")
    _compliance_hist.append({"t": ts, "v": avg_compliance})
    if len(_compliance_hist) > 300:
        _compliance_hist.pop(0)

    socketio.emit("stats", {
        "workers":     total_workers,
        "violations":  total_violations,
        "compliance":  avg_compliance,
        "risk":        max_risk,
        "fps":         fps,
        "viol_counts": dict(_viol_counts),
        "per_slot":    [
            {
                "slot_id": s["slot_id"],
                "active":  s["running"],
                "paused":  s["paused"],
                "fps":     s["fps"],
                "stats":   s["stats"],
            }
            for s in _slots
        ],
    })


# ─── Processing Loop ──────────────────────────────────────────────────────────
def _process_slot(slot_id: int):
    slot       = _slots[slot_id]
    lock       = _slot_locks[slot_id]
    fps_cnt    = 0
    fps_timer  = time.time()

    while slot["running"]:
        if slot["paused"]:
            time.sleep(0.05)
            continue

        cap = slot["cap"]
        if cap is None or not cap.isOpened():
            time.sleep(0.1)
            continue

        ret, frame = cap.read()
        if not ret:
            if slot["source"] != "webcam":
                cap.set(cv2.CAP_PROP_POS_FRAMES, 0)   # loop video
            else:
                time.sleep(0.01)
            continue

        frame = cv2.resize(frame, (FRAME_WIDTH, FRAME_HEIGHT))
        ts    = datetime.now().strftime("%H:%M:%S")

        # ── Detection ──────────────────────────────────────────────────────
        conf = _confidence
        if detector:
            persons, mobiles = detector.detect_person_mobile(frame)
            ppe_dets  = detector.detect_ppe(frame, persons, conf_override=conf)
            pv_list   = detector.check_violations(persons, ppe_dets)
            annotated = detector.draw_boxes(frame.copy(), ppe_dets, pv_list, mobiles)
        else:
            ppe_dets, persons, mobiles, pv_list = [], [], [], []
            annotated = frame.copy()
            cv2.putText(annotated, "MODELS NOT LOADED — see setup guide",
                        (10, 36), cv2.FONT_HERSHEY_SIMPLEX, 0.65, (0, 0, 255), 2)

        # ── Stats ──────────────────────────────────────────────────────────
        stats = _calc_stats(pv_list, mobiles)
        with lock:
            slot["stats"] = stats

        # ── FPS ────────────────────────────────────────────────────────────
        fps_cnt += 1
        elapsed  = time.time() - fps_timer
        if elapsed >= 1.0:
            slot["fps"] = round(fps_cnt / elapsed, 1)
            fps_cnt     = 0
            fps_timer   = time.time()

        # ── Alerts ─────────────────────────────────────────────────────────
        for pv in pv_list:
            for vtype in pv["violations"]:
                key  = f"{slot_id}:{vtype}"
                now  = time.time()
                if now - _last_alert.get(key, 0) >= ALERT_COOLDOWN:
                    _last_alert[key] = now
                    alert = {
                        "time":       ts,
                        "slot_id":    slot_id,
                        "cam":        f"CAM {slot_id + 1}",
                        "type":       vtype,
                        "message":    f"{vtype} — CAM {slot_id + 1}",
                        "confidence": round(pv["person_conf"], 2),
                        "severity":   "high" if "mask" in vtype or "gloves" in vtype else "medium",
                    }
                    socketio.emit("alert", alert)
                    _add_log(alert)
                    _viol_counts[vtype] += 1

        if mobiles:
            key = f"{slot_id}:Mobile"
            now = time.time()
            if now - _last_alert.get(key, 0) >= ALERT_COOLDOWN:
                _last_alert[key] = now
                alert = {
                    "time":       ts,
                    "slot_id":    slot_id,
                    "cam":        f"CAM {slot_id + 1}",
                    "type":       "Mobile phone in kitchen",
                    "message":    f"Mobile phone — CAM {slot_id + 1}",
                    "confidence": round(mobiles[0]["confidence"], 2),
                    "severity":   "high",
                }
                socketio.emit("alert", alert)
                _add_log(alert)
                _viol_counts["Mobile phone in kitchen"] += 1

        # ── Encode frame ───────────────────────────────────────────────────
        _, jpeg = cv2.imencode(".jpg", annotated, [cv2.IMWRITE_JPEG_QUALITY, 82])
        with lock:
            slot["frame_buf"] = jpeg.tobytes()

        _emit_global_stats()
        time.sleep(1.0 / TARGET_FPS)


# ─── Stream Management ────────────────────────────────────────────────────────
def _stop_slot(slot_id: int):
    slot = _slots[slot_id]
    slot["running"] = False
    time.sleep(0.3)
    if slot["cap"]:
        try:
            slot["cap"].release()
        except Exception:
            pass
        slot["cap"] = None
    slot["frame_buf"] = None
    slot["source"]    = None
    slot["fps"]       = 0.0
    slot["stats"]     = {"workers": 0, "violations": 0, "compliance": 100.0, "risk": 0}


def _start_slot(slot_id: int, source_str: str):
    _stop_slot(slot_id)
    time.sleep(0.2)

    if source_str == "webcam":
        cap = cv2.VideoCapture(slot_id)   # slot 0→cam0, slot 1→cam1, etc.
    else:
        cap = cv2.VideoCapture(source_str)

    if not cap.isOpened():
        label = "webcam" if source_str == "webcam" else "video file"
        socketio.emit("slot_error", {
            "slot_id": slot_id,
            "message": f"Could not open {label} for CAM {slot_id + 1}",
        })
        return

    slot = _slots[slot_id]
    slot["cap"]     = cap
    slot["source"]  = source_str
    slot["running"] = True
    slot["paused"]  = False
    threading.Thread(target=_process_slot, args=(slot_id,), daemon=True).start()
    socketio.emit("slot_started", {"slot_id": slot_id, "source": source_str})


# ─── Routes ───────────────────────────────────────────────────────────────────
@app.route("/")
def index():
    return render_template(
        "index.html",
        ppe_loaded=(detector is not None and hasattr(detector, 'ppe_model') and detector.ppe_model is not None),
        pretrained_loaded=(detector is not None and hasattr(detector, 'pretrained_model') and detector.pretrained_model is not None),
        model_errors=model_errors,
        num_slots=NUM_CAM_SLOTS,
    )


@app.route("/video_feed/<int:slot_id>")
def video_feed(slot_id: int):
    if slot_id < 0 or slot_id >= NUM_CAM_SLOTS:
        return "", 404

    def generate():
        while True:
            with _slot_locks[slot_id]:
                frame = _slots[slot_id]["frame_buf"]
            payload = frame if frame else _NO_SIGNAL[slot_id]
            yield b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + payload + b"\r\n"
            time.sleep(1.0 / 25)

    return Response(generate(), mimetype="multipart/x-mixed-replace; boundary=frame")


@app.route("/upload", methods=["POST"])
def upload_video():
    slot_id = int(request.form.get("slot_id", 0))
    if "video" not in request.files:
        return jsonify({"error": "No file field 'video'"}), 400
    f   = request.files["video"]
    ext = f.filename.rsplit(".", 1)[-1].lower() if "." in f.filename else ""
    if ext not in ALLOWED_EXTENSIONS:
        return jsonify({"error": f"Unsupported type. Allowed: {', '.join(sorted(ALLOWED_EXTENSIONS))}"}), 400
    fname = f"upload_s{slot_id}_{int(time.time())}.{ext}"
    fpath = os.path.join(UPLOAD_FOLDER, fname)
    f.save(fpath)
    threading.Thread(target=_start_slot, args=(slot_id, fpath), daemon=True).start()
    return jsonify({"success": True, "filename": fname, "slot_id": slot_id})


@app.route("/violations/export")
def export_violations():
    with _log_lock:
        rows = list(_detection_log)
    si = _io.StringIO()
    w  = csv.DictWriter(si, fieldnames=["time", "cam", "type", "confidence"])
    w.writeheader()
    w.writerows(rows)
    output = make_response(si.getvalue())
    output.headers["Content-Disposition"] = (
        f"attachment; filename=violations_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"
    )
    output.headers["Content-Type"] = "text/csv"
    return output


@app.route("/get_log")
def get_log():
    with _log_lock:
        return jsonify(list(_detection_log))


@app.route("/get_compliance_history")
def get_compliance_history():
    return jsonify(list(_compliance_hist[-72:]))  # last 72 data points


# ─── Socket.IO Events ─────────────────────────────────────────────────────────
@socketio.on("connect")
def on_connect():
    emit("connected", {
        "ppe_loaded":        detector is not None and hasattr(detector, 'ppe_model') and detector.ppe_model is not None,
        "pretrained_loaded": detector is not None and hasattr(detector, 'pretrained_model') and detector.pretrained_model is not None,
        "model_errors":      model_errors,
        "num_slots":         NUM_CAM_SLOTS,
        "slot_states": [
            {"slot_id": s["slot_id"], "active": s["running"]} for s in _slots
        ],
    })


@socketio.on("start_webcam")
def on_start_webcam(data):
    slot_id = int(data.get("slot_id", 0))
    threading.Thread(target=_start_slot, args=(slot_id, "webcam"), daemon=True).start()


@socketio.on("stop_slot")
def on_stop_slot(data):
    slot_id = int(data.get("slot_id", 0))
    threading.Thread(target=_stop_slot, args=(slot_id,), daemon=True).start()
    emit("slot_stopped", {"slot_id": slot_id})


@socketio.on("toggle_pause")
def on_toggle_pause(data):
    slot_id = int(data.get("slot_id", 0))
    _slots[slot_id]["paused"] = not _slots[slot_id]["paused"]
    emit("pause_state", {"slot_id": slot_id, "paused": _slots[slot_id]["paused"]})


@socketio.on("set_confidence")
def on_confidence(data):
    global _confidence
    val         = max(0.1, min(0.99, float(data.get("value", CONF_PPE))))
    _confidence = val


@socketio.on("reset_dashboard")
def on_reset():
    global _viol_counts
    with _log_lock:
        _detection_log.clear()
    _viol_counts = defaultdict(int)
    _compliance_hist.clear()
    _last_alert.clear()
    emit("dashboard_reset", {})


@socketio.on("clear_log")
def on_clear_log():
    with _log_lock:
        _detection_log.clear()
    emit("log_cleared", {})


# ─── Entry Point ──────────────────────────────────────────────────────────────
if __name__ == "__main__":
    print("\n" + "=" * 60)
    print("  KITCHEN HYGIENE AI DASHBOARD")
    print(f"  PPE model:       {'LOADED ✓' if detector and hasattr(detector, 'ppe_model') and detector.ppe_model else 'NOT FOUND ✗'}")
    print(f"  Pretrained model:{'LOADED ✓' if detector and hasattr(detector, 'pretrained_model') and detector.pretrained_model else 'ERROR ✗'}")
    print("  URL: http://localhost:5001")
    print("=" * 60 + "\n")
    # Use port 5001 to avoid conflict, debug=True for Windows stability
    socketio.run(app, host="0.0.0.0", port=5001, debug=True)