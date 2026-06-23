from ultralytics import YOLO
import torch
from ultralytics.nn.tasks import DetectionModel

torch.serialization.add_safe_globals([DetectionModel])

model = YOLO("model/best_ppe.pt")
print("Model class names:", model.names)