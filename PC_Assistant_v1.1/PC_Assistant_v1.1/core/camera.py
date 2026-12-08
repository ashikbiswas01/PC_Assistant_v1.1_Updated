"""
JARVIS AI V5 - Webcam Controller
"""

import cv2
from datetime import datetime
from pathlib import Path


class CameraController:

    def __init__(self):
        self.cap = None
        self.is_open = False
        self.save_dir = Path("data/photos")
        self.save_dir.mkdir(parents=True, exist_ok=True)

    def open_camera(self):
        if self.is_open:
            return {
                "success": True,
                "action": "open_camera",
                "message": "Camera is already open.",
                "handled": True
            }

        self.cap = cv2.VideoCapture(0)

        if not self.cap.isOpened():
            return {
                "success": False,
                "action": "open_camera",
                "message": "Sorry Ashik, I couldn't access the camera.",
                "handled": True
            }

        self.is_open = True

        while self.is_open:
            ret, frame = self.cap.read()
            if not ret:
                break

            cv2.imshow("JARVIS Camera - Press Q to close", frame)

            if cv2.waitKey(1) & 0xFF == ord('q'):
                break

        self.close_camera()
        return {
            "success": True,
            "action": "open_camera",
            "message": "Camera closed.",
            "handled": True
        }

    def take_photo(self):
        temp_cap = cv2.VideoCapture(0)

        if not temp_cap.isOpened():
            return {
                "success": False,
                "action": "take_photo",
                "message": "Camera not available.",
                "handled": True
            }

        ret, frame = temp_cap.read()
        temp_cap.release()

        if not ret:
            return {
                "success": False,
                "action": "take_photo",
                "message": "Failed to capture image.",
                "handled": True
            }

        filename = self.save_dir / f"jarvis_{datetime.now().strftime('%Y%m%d_%H%M%S')}.jpg"
        cv2.imwrite(str(filename), frame)

        return {
            "success": True,
            "action": "take_photo",
            "message": f"Photo saved as {filename.name}",
            "path": str(filename),
            "handled": True
        }

    def close_camera(self):
        if self.cap:
            self.cap.release()
        cv2.destroyAllWindows()
        self.is_open = False

        return {
            "success": True,
            "action": "close_camera",
            "message": "Camera closed.",
            "handled": True
        }