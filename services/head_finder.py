"""Find the top of the head (hair, turban, cap) so the crop does not cut it.

Model: OpenCV Zoo human_segmentation_pphumanseg_2023mar.onnx (Apache 2.0). It
marks which pixels belong to a person and runs on the CPU through OpenCV;
photos never leave the machine.
"""
import os
import threading

import cv2 as cv
import numpy as np

MODEL = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'models', 'human_segmentation_pphumanseg_2023mar.onnx')
SIZE = (192, 192)
HEAD_ROOM = 0.04      # space kept above the head, as a share of the crop height
ENOUGH_ROOM = 0.02    # with at least this much space the crop is left alone

_local = threading.local()  # a network must not be shared between threads


def _person_mask(rgb):
    if not hasattr(_local, 'net'):
        _local.net = cv.dnn.readNet(MODEL)
    _local.net.setInput(cv.dnn.blobFromImage(cv.resize(rgb, SIZE), 1 / 127.5, SIZE, (127.5,) * 3))
    background, person = _local.net.forward()[0]
    return cv.resize(person - background, (rgb.shape[1], rgb.shape[0])) > 0


def find_head_top(rgb, bbox):
    """Row of the top of the head, or None when it cannot be told."""
    x, y, w, h = bbox
    columns = _person_mask(rgb)[:, max(0, int(x + 0.25 * w)):int(x + 0.75 * w)]
    is_person = columns.mean(axis=1) > 0.3
    row = min(max(0, int(y + 0.3 * h)), len(is_person) - 1)
    if not is_person[row]:
        return None
    while row > 0 and is_person[row - 1]:
        row -= 1
    return row


def keep_head(rgb, bbox, box, aspect):
    """Return the crop box, zoomed out just enough to show the whole head.

    The bottom edge stays in place where the photo allows it. The box is
    returned unchanged when the head already fits. aspect is width / height.
    """
    left, top, right, bottom = box
    height = bottom - top
    if top <= 0:
        return box
    head = find_head_top(rgb, bbox)
    if head is None or head - top >= ENOUGH_ROOM * height:
        return box
    img_h, img_w = rgb.shape[:2]
    new_h = min((bottom - head) / (1 - HEAD_ROOM), img_h, img_w / aspect)
    new_w = new_h * aspect
    new_top = max(0, min(head - HEAD_ROOM * new_h, img_h - new_h))
    new_left = max(0, min(bbox[0] + bbox[2] / 2 - new_w / 2, img_w - new_w))
    return tuple(int(round(v)) for v in (new_left, new_top, new_left + new_w, new_top + new_h))
