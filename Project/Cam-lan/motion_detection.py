"""Небольшая модель переднего плана и сравнение кадров без классификации объектов и загрузки моделей."""
import math
import time

import cv2
import numpy as np

from motion_overlay import compact_bounds


class MotionDetector:
    MAX_WIDTH = 640

    def __init__(self):
        self.reset()

    def reset(self):
        self.background = None
        self.previous = None
        self.updated_at = None
        self.boxes = []
        self.active_at = None

    def _seed(self, gray, now):
        self.background = cv2.createBackgroundSubtractorMOG2(
            history=300, varThreshold=32, detectShadows=False)
        self.background.apply(gray, learningRate=1)
        self.previous = gray
        self.updated_at = now
        self.boxes = []
        self.active_at = None

    def observe(self, frame, minimum_area, now=None):
        now = time.monotonic() if now is None else now
        height, width = frame.shape[:2]
        factor = min(1.0, self.MAX_WIDTH / width)
        sw, sh = max(1, round(width * factor)), max(1, round(height * factor))
        small = cv2.resize(frame, (sw, sh), interpolation=cv2.INTER_AREA) if factor < 1 else frame
        gray = cv2.GaussianBlur(cv2.cvtColor(small, cv2.COLOR_BGR2GRAY), (5, 5), 0)
        if self.previous is None or self.previous.shape != gray.shape:
            self._seed(gray, now)
            return []

        delta = cv2.absdiff(gray, self.previous)
        # Изменение автоматической экспозиции или освещения не должно запускать запись всего кадра.
        shift = gray[::4, ::4].astype(np.int16) - self.previous[::4, ::4].astype(np.int16)
        median = float(np.median(shift))
        uniform = abs(median) > 12 and np.mean(np.abs(shift - median) < 9) > .80
        if uniform:
            self._seed(gray, now)
            return []

        elapsed = max(.001, now - self.updated_at)
        foreground = self.background.apply(gray, learningRate=min(.04, elapsed / 30))
        self.updated_at = now
        self.previous = gray
        # По одному серому изображению нельзя считать тёмные машины тенью.
        foreground = cv2.threshold(foreground, 200, 255, cv2.THRESH_BINARY)[1]
        foreground = cv2.morphologyEx(foreground, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
        foreground = cv2.morphologyEx(foreground, cv2.MORPH_CLOSE, np.ones((7, 7), np.uint8),
                                     borderType=cv2.BORDER_REPLICATE)
        changed = cv2.threshold(delta, 18, 255, cv2.THRESH_BINARY)[1]
        changed = cv2.morphologyEx(changed, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
        minimum = max(9.0, float(minimum_area) * (sw / width) * (sh / height))
        contours = cv2.findContours(foreground, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0]
        # Сначала объединяем части, а потом проверяем их общую площадь.
        # По отдельности можно отсечь колёса, ноги и края частично видимых объектов.
        contours = [c for c in contours if cv2.contourArea(c) >= max(4, minimum * .03)]
        accepted = []
        for x, y, w, h in compact_bounds(contours, sw, sh):
            edge = x == 0 or y == 0 or x + w >= sw or y + h >= sh
            area = cv2.countNonZero(foreground[y:y+h, x:x+w])
            required = max(9, minimum * (.35 if edge else 1))
            if area < required:
                continue
            pixels = cv2.countNonZero(changed[y:y+h, x:x+w])
            if pixels < max(6, required * .035):
                continue
            left, top = max(0, math.floor(x * width / sw)), max(0, math.floor(y * height / sh))
            right = min(width, math.ceil((x+w) * width / sw))
            bottom = min(height, math.ceil((y+h) * height / sh))
            accepted.append((left, top, right-left, bottom-top))
        if accepted:
            self.boxes = accepted
            self.active_at = now
        elif self.active_at is None or now - self.active_at > .20:
            self.boxes = []
        return list(self.boxes)
