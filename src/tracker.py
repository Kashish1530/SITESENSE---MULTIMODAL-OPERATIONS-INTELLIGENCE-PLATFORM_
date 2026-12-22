import os
import numpy as np
import torch
from ultralytics import YOLO
from typing import List, Dict, Set, Optional

_DEFAULT_TRACKER_CFG = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "config",
    "bytetrack_sitesense.yaml",
)


class ByteTrackEngine:
    def __init__(
        self,
        model_weights: str = "models/best.pt",
        conf: float = 0.15,
        iou: float = 0.45,
        tracker_cfg: Optional[str] = None,
    ):
        """
        model_weights: Trained YOLO model path (e.g. 'models/best.pt')
        conf: Detection confidence floor passed to ByteTrack (0.15 enables second-stage
              recovery against track_low_thresh=0.10 in bytetrack_sitesense.yaml).
        """
        self.model = YOLO(model_weights)
        self.conf = conf
        self.iou = iou
        self.tracker_cfg = (
            tracker_cfg
            if tracker_cfg is not None
            else (_DEFAULT_TRACKER_CFG if os.path.exists(_DEFAULT_TRACKER_CFG) else "bytetrack.yaml")
        )
        self.frames_processed: int = 0
        self.track_history: Dict[int, List[List[int]]] = {}
        # Persistent unique track registry across entire video session (Feature 2.3)
        self.unique_tracks_by_class: Dict[int, Set[int]] = {}
        self.all_unique_tracks: Set[int] = set()
        self.unique_person_tracks: Set[int] = set()

    def process_frame(self, frame: np.ndarray) -> List[Dict]:
        """
        Runs YOLO + ByteTrack association on a single frame.
        Returns tracked objects with persistent track IDs.
        Uses exact 16-class taxonomy directly from trained model.
        """
        self.frames_processed += 1
        with torch.inference_mode():
            results = self.model.track(
                frame,
                persist=True,
                tracker=self.tracker_cfg,
                conf=self.conf,
                iou=self.iou,
                verbose=False
            )
            
            tracked_objects = []
            if results[0].boxes is not None and results[0].boxes.id is not None:
                boxes = results[0].boxes
                for i in range(len(boxes)):
                    track_id = int(boxes.id[i].item())
                    class_id = int(boxes.cls[i].item())
                    conf = float(boxes.conf[i].item())
                    x1, y1, x2, y2 = [int(v) for v in boxes.xyxy[i].tolist()]
                    
                    # Maintain trajectory (capped to 30 points to avoid memory bloat)
                    if track_id not in self.track_history:
                        self.track_history[track_id] = []
                    self.track_history[track_id].append([(x1 + x2) // 2, y2])
                    if len(self.track_history[track_id]) > 30:
                        self.track_history[track_id] = self.track_history[track_id][-30:]
                    
                    # Register unique entities (avoids duplicate counting across 3+ minute videos)
                    self.all_unique_tracks.add(track_id)
                    if class_id not in self.unique_tracks_by_class:
                        self.unique_tracks_by_class[class_id] = set()
                    self.unique_tracks_by_class[class_id].add(track_id)

                    class_name = self.model.names.get(class_id, str(class_id))
                    if class_id == 0 or str(class_name).strip().lower() == "person":
                        self.unique_person_tracks.add(track_id)
                    tracked_objects.append({
                        "track_id": track_id,
                        "class_id": class_id,
                        "class_name": class_name,
                        "confidence": conf,
                        "bbox": [x1, y1, x2, y2]
                    })
            
            del results
            return tracked_objects

    def update(self, frame: np.ndarray) -> List[Dict]:
        """Convenience alias for process_frame."""
        return self.process_frame(frame)

    def get_unique_person_count(self) -> int:
        """Returns the distinct number of unique individuals tracked."""
        if self.unique_person_tracks:
            return len(self.unique_person_tracks)
        return len(self.unique_tracks_by_class.get(0, set()))

    def get_unique_counts_by_class(self) -> Dict[int, int]:
        """Returns unique track count for each detected class ID."""
        return {cls_id: len(tracks) for cls_id, tracks in self.unique_tracks_by_class.items()}

    def get_total_unique_objects(self) -> int:
        """Returns total distinct track IDs observed across the session."""
        return len(self.all_unique_tracks)

    def reset(self):
        """Resets tracking state for a new video feed."""
        self.frames_processed = 0
        self.track_history.clear()
        self.unique_tracks_by_class.clear()
        self.all_unique_tracks.clear()
        self.unique_person_tracks.clear()

