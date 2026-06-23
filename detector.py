"""
detector.py — Dual-model kitchen hygiene detection.

Model 1 : best_ppe.pt  — PPE items (mask, apron, gloves, hairnet)
Model 2 : yolov8n.pt   — Persons (class 0) + Mobile phones (class 67)
"""

import os
import cv2
import torch
from ultralytics.nn.tasks import DetectionModel
import concurrent.futures
from config import (
    PPE_CLASSES, REQUIRED_PPE, BOX_COLORS,
    PPE_MODEL_PATH, PRETRAINED_MODEL_PATH, PHONE_MODEL_PATH,
    CONF_PPE, CONF_PERSON, CONF_MOBILE,
    PPE_OVERLAP_THRESHOLD,
)

# Allow loading of YOLO model weights (safe because they come from official sources)
torch.serialization.add_safe_globals([DetectionModel])


class KitchenDetector:
    def __init__(self):
        self.ppe_model        = None
        self.pretrained_model = None
        self.phone_model      = None
        self.errors           = []
        self._load_models()

    # ─── Model Loading ────────────────────────────────────────────────────────
    def _load_models(self):
        from ultralytics import YOLO

        # PPE model (custom)
        if os.path.exists(PPE_MODEL_PATH):
            try:
                self.ppe_model = YOLO(PPE_MODEL_PATH, task='detect')
                print(f"[Detector] ✓ PPE model loaded — {PPE_MODEL_PATH}")
            except Exception as exc:
                msg = f"PPE model load error: {exc}"
                self.errors.append(msg)
                print(f"[Detector] ✗ {msg}")
        else:
            msg = f"best_ppe.pt not found at {PPE_MODEL_PATH}. Place it in model/ and restart."
            self.errors.append(msg)
            print(f"[Detector] ✗ {msg}")

        # Pretrained YOLO26n (auto-downloads to model/ on first run)
        # Use explicit path or let YOLO download; add safe globals to avoid weights_only error
        try:
            model_path = PRETRAINED_MODEL_PATH if os.path.exists(PRETRAINED_MODEL_PATH) else "yolo26n.pt"
            self.pretrained_model = YOLO(model_path, task='detect')
            print("[Detector] ✓ Pretrained YOLO26n ready")
        except Exception as exc:
            msg = f"Pretrained model error: {exc}"
            self.errors.append(msg)
            print(f"[Detector] ✗ {msg}")

        # Phone model
        if os.path.exists(PHONE_MODEL_PATH):
            try:
                self.phone_model = YOLO(PHONE_MODEL_PATH, task='detect')
                print(f"[Detector] ✓ Phone model loaded — {PHONE_MODEL_PATH}")
            except Exception as exc:
                msg = f"Phone model error: {exc}"
                self.errors.append(msg)
                print(f"[Detector] ✗ {msg}")
                self.phone_model = None
        else:
            self.phone_model = None
            print(f"[Detector] ℹ Phone model not found at {PHONE_MODEL_PATH}, will use YOLO for phones.")


    # ─── PPE Detection ────────────────────────────────────────────────────────
    def detect_ppe(self, frame, persons: list, conf_override: float = None) -> list:
        """Returns list of {label, confidence, bbox} for PPE items using person crops."""
        if self.ppe_model is None or not persons:
            return []
        conf = conf_override if conf_override is not None else CONF_PPE
        
        crops = []
        person_boxes = []
        for p in persons:
            x1, y1, x2, y2 = p["bbox"]
            h, w = frame.shape[:2]
            cx1 = max(0, x1)
            cy1 = max(0, y1)
            cx2 = min(w, x2)
            cy2 = min(h, y2)
            if cx2 > cx1 and cy2 > cy1:
                crops.append(frame[cy1:cy2, cx1:cx2])
                person_boxes.append([cx1, cy1, cx2, cy2])
                
        if not crops:
            return []
            
        results = self.ppe_model(crops, conf=conf, verbose=False)
        detections = []
        for i, result in enumerate(results):
            if result.boxes is None:
                continue
            px1, py1, px2, py2 = person_boxes[i]
            pw = px2 - px1
            ph = py2 - py1
            
            for box in result.boxes:
                cls_id = int(box.cls[0].item())
                conf_v = float(box.conf[0].item())
                label  = PPE_CLASSES.get(cls_id, "unknown")
                
                if label == "mask":
                    nx1, ny1, nx2, ny2 = px1, py1, px2, py1 + int(0.25 * ph)
                elif label == "hairnet":
                    nx1, ny1, nx2, ny2 = px1, py1, px2, py1 + int(0.15 * ph)
                elif label == "apron":
                    nx1, ny1, nx2, ny2 = px1, py1 + int(0.30 * ph), px2, py1 + int(0.60 * ph)
                elif label == "gloves":
                    nx1, ny1, nx2, ny2 = px1, py1 + int(0.70 * ph), px2, py2
                else:
                    nx1, ny1, nx2, ny2 = px1, py1, px2, py2
                    
                detections.append({
                    "label":      label,
                    "confidence": round(conf_v, 3),
                    "bbox":       [nx1, ny1, nx2, ny2],
                })
        return detections

    # ─── Person + Mobile Detection ────────────────────────────────────────────
    def detect_person_mobile(self, frame) -> tuple:
        """Returns (persons, mobiles) — each item is {label, confidence, bbox}."""
        if self.pretrained_model is None:
            return [], []

        persons, mobiles = [], []

        def run_pretrained():
            threshold = min(CONF_PERSON, CONF_MOBILE)
            return self.pretrained_model(frame, conf=threshold, classes=[0, 67], verbose=False)

        def run_phone():
            if self.phone_model is not None:
                return self.phone_model(frame, conf=CONF_MOBILE, verbose=False)
            return None

        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as executor:
            future_pretrained = executor.submit(run_pretrained)
            future_phone = executor.submit(run_phone)
            
            results = future_pretrained.result()
            phone_results = future_phone.result()

        for result in results:
            if result.boxes is None:
                continue
            for box in result.boxes:
                cls_id = int(box.cls[0].item())
                conf_v = float(box.conf[0].item())
                x1, y1, x2, y2 = map(int, box.xyxy[0].tolist())
                det = {
                    "label":      "person" if cls_id == 0 else "mobile",
                    "confidence": round(conf_v, 3),
                    "bbox":       [x1, y1, x2, y2],
                }
                if cls_id == 0 and conf_v >= CONF_PERSON:
                    persons.append(det)
                elif cls_id == 67 and conf_v >= CONF_MOBILE and phone_results is None:
                    mobiles.append(det)

        if phone_results is not None:
            for result in phone_results:
                if result.boxes is None:
                    continue
                for box in result.boxes:
                    conf_v = float(box.conf[0].item())
                    x1, y1, x2, y2 = map(int, box.xyxy[0].tolist())
                    det = {
                        "label": "mobile",
                        "confidence": round(conf_v, 3),
                        "bbox": [x1, y1, x2, y2],
                    }
                    mobiles.append(det)

        return persons, mobiles

    # ─── Violation Checking ───────────────────────────────────────────────────
    def check_violations(self, persons: list, ppe_detections: list) -> list:
        """
        For each detected person, determine which required PPE items are present
        (using bounding-box overlap) and which are missing.

        Returns list of per-person dicts:
            {person_bbox, person_conf, present_ppe, missing_ppe,
             violations, is_violating}
        """
        result = []
        for person in persons:
            present_ppe = set()
            for ppe in ppe_detections:
                if self._overlap_ratio(ppe["bbox"], person["bbox"]) >= PPE_OVERLAP_THRESHOLD:
                    present_ppe.add(ppe["label"])

            missing    = REQUIRED_PPE - present_ppe
            violations = [f"No {item}" for item in sorted(missing)]

            result.append({
                "person_bbox":  person["bbox"],
                "person_conf":  person["confidence"],
                "present_ppe":  present_ppe,
                "missing_ppe":  missing,
                "violations":   violations,
                "is_violating": len(missing) > 0,
            })
        return result

    # ─── Drawing ─────────────────────────────────────────────────────────────
    def draw_boxes(
        self,
        frame,
        ppe_detections: list,
        person_violations: list,
        mobile_detections: list,
    ):
        """
        Draw annotated boxes on frame:
          GREEN  → all PPE items + fully compliant persons
          RED    → persons missing any PPE
          ORANGE → mobile phones
        No other colours are used.
        """
        font       = cv2.FONT_HERSHEY_SIMPLEX
        font_scale = 0.50
        thickness  = 2

        # PPE boxes — GREEN
        for ppe in ppe_detections:
            x1, y1, x2, y2 = ppe["bbox"]
            color = BOX_COLORS.get(ppe["label"], (0, 255, 0))
            cv2.rectangle(frame, (x1, y1), (x2, y2), color, thickness)
            self._put_label(frame, f"{ppe['label']} {ppe['confidence']:.2f}",
                            (x1, y1), color, font, font_scale, thickness)

        # Person boxes — RED (violation) or GREEN (safe)
        for pv in person_violations:
            x1, y1, x2, y2 = pv["person_bbox"]
            color = (BOX_COLORS["person_violation"]
                     if pv["is_violating"] else BOX_COLORS["person_safe"])
            cv2.rectangle(frame, (x1, y1), (x2, y2), color, thickness)
            label_txt = (", ".join(pv["violations"])
                         if pv["is_violating"] else "✓ COMPLIANT")
            self._put_label(frame, label_txt, (x1, y1), color, font, font_scale, thickness)

        # Mobile boxes — ORANGE
        for mob in mobile_detections:
            x1, y1, x2, y2 = mob["bbox"]
            color = BOX_COLORS["mobile"]
            cv2.rectangle(frame, (x1, y1), (x2, y2), color, thickness)
            self._put_label(frame, f"PHONE {mob['confidence']:.2f}",
                            (x1, y1), color, font, font_scale, thickness)

        return frame

    # ─── Helpers ─────────────────────────────────────────────────────────────
    def _put_label(self, frame, text, pos, color, font, scale, thickness):
        x, y = pos
        (tw, th), _ = cv2.getTextSize(text, font, scale, thickness)
        y0   = max(0, y - th - 8)
        x1   = min(frame.shape[1], x + tw + 6)
        cv2.rectangle(frame, (x, y0), (x1, y), color, cv2.FILLED)
        cv2.putText(frame, text, (x + 3, y - 4),
                    font, scale, (0, 0, 0), thickness, cv2.LINE_AA)

    def _overlap_ratio(self, boxA: list, boxB: list) -> float:
        """Fraction of boxA's area that lies inside boxB."""
        ix1 = max(boxA[0], boxB[0])
        iy1 = max(boxA[1], boxB[1])
        ix2 = min(boxA[2], boxB[2])
        iy2 = min(boxA[3], boxB[3])
        if ix2 <= ix1 or iy2 <= iy1:
            return 0.0
        inter  = (ix2 - ix1) * (iy2 - iy1)
        area_a = max(1, (boxA[2] - boxA[0]) * (boxA[3] - boxA[1]))
        return inter / area_a