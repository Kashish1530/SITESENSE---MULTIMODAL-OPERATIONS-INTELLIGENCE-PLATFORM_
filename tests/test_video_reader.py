"""
tests/test_video_reader.py
Unit tests for VideoReader module (Feature 2.3: Video Reader & Stream Handler).
"""

import pytest
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src")))
from video_reader import VideoReader

SAMPLE_VIDEO = "data/sample_videos/warehouse1.mp4"

def test_video_reader_metadata():
    reader = VideoReader(SAMPLE_VIDEO)
    meta = reader.get_metadata()
    
    assert meta["video_name"] == "warehouse1.mp4"
    assert meta["fps"] > 0
    assert meta["width"] > 0
    assert meta["height"] > 0
    assert meta["total_frames"] > 0
    assert meta["duration_seconds"] > 0
    assert meta["end_of_stream"] is False
    reader.release()

def test_video_reader_frames_generator_and_eos():
    max_frames = 15
    reader = VideoReader(SAMPLE_VIDEO, max_frames=max_frames)
    
    frames_read = 0
    for idx, ts, frame in reader.frames():
        assert idx == frames_read
        assert ts >= 0.0
        assert frame is not None
        assert frame.shape[0] == reader.height
        assert frame.shape[1] == reader.width
        frames_read += 1

    assert frames_read == max_frames
    reader.release()

def test_video_reader_invalid_file():
    with pytest.raises(FileNotFoundError):
        VideoReader("non_existent_video_file.mp4")

def test_metadata_csv_export(tmp_path):
    csv_file = str(tmp_path / "metadata_test.csv")
    reader = VideoReader(SAMPLE_VIDEO, max_frames=5)
    # Drain generator
    list(reader.frames())
    reader.export_metadata_csv(csv_file)
    
    assert os.path.exists(csv_file)
    with open(csv_file, "r") as f:
        content = f.read()
        assert "warehouse1.mp4" in content
        assert "total_frames" in content


def test_video_reader_handles_midstream_dropped_frames_and_eos(monkeypatch):
    import cv2
    import numpy as np

    class _DroppedFrameCapture:
        def __init__(self, _path):
            self.idx = 0
            self.total = 10

        def isOpened(self):
            return True

        def get(self, prop):
            if prop == cv2.CAP_PROP_FPS:
                return 10.0
            if prop == cv2.CAP_PROP_FRAME_COUNT:
                return self.total
            if prop == cv2.CAP_PROP_FRAME_WIDTH:
                return 64
            if prop == cv2.CAP_PROP_FRAME_HEIGHT:
                return 64
            if prop == cv2.CAP_PROP_POS_MSEC:
                return self.idx * 100.0
            return 0

        def read(self):
            if self.idx >= self.total:
                return False, None
            cur = self.idx
            self.idx += 1
            if cur in (2, 6):
                return False, None
            return True, np.zeros((64, 64, 3), dtype=np.uint8)

        def release(self):
            pass

    monkeypatch.setattr(cv2, "VideoCapture", _DroppedFrameCapture)
    with VideoReader(SAMPLE_VIDEO) as reader:
        frames = list(reader.frames())
        meta = reader.get_metadata()

    assert len(frames) == 8
    assert meta["frames_decoded"] == 8
    assert meta["dropped_frames"] >= 2
    assert meta["end_of_stream"] is True


def test_bytetrack_engine_unique_person_count_avoids_duplicates(monkeypatch):
    from tracker import ByteTrackEngine

    class _Val:
        def __init__(self, v):
            self._v = v

        def item(self):
            return self._v

        def tolist(self):
            return list(self._v)

    class _FakeBoxes:
        def __init__(self, ids, clss):
            self.id = [_Val(i) for i in ids]
            self.cls = [_Val(c) for c in clss]
            self.conf = [_Val(0.9) for _ in ids]
            self.xyxy = [_Val([10, 10, 50, 90]) for _ in ids]

        def __len__(self):
            return len(self.id)

    class _FakeResult:
        def __init__(self, boxes):
            self.boxes = boxes

    class _FakeYOLO:
        names = {0: "person", 1: "safety_helmet"}

        def __init__(self, _weights):
            pass

        def track(self, _frame, **_kwargs):
            # 3 persistent persons + 1 helmet across frames
            return [_FakeResult(_FakeBoxes([101, 102, 103, 201], [0, 0, 0, 1]))]

    import tracker as tracker_mod
    import numpy as np

    monkeypatch.setattr(tracker_mod, "YOLO", _FakeYOLO)
    engine = ByteTrackEngine(model_weights="dummy.pt")
    frame = np.zeros((64, 64, 3), dtype=np.uint8)
    for _ in range(50):
        engine.process_frame(frame)

    assert engine.frames_processed == 50
    assert engine.get_unique_person_count() == 3
    assert engine.get_total_unique_objects() == 4

