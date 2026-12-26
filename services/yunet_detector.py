"""YuNet face detection (used when FACE_DETECTOR=yunet).

Model: OpenCV Zoo face_detection_yunet_2023mar.onnx (MIT licence). It runs on
the CPU through OpenCV; photos never leave the machine.
"""
import os
import threading

import cv2 as cv
import numpy as np

MODEL = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'models', 'face_detection_yunet_2023mar.onnx')

MAX_SIDE = 640            # larger photos are scaled down for detection only
MIN_SCORE = 0.6           # below this YuNet does not report a face
SURE_SCORE = 0.8          # below this a person should look at the photo
SECOND_FACE_AREA = 0.5    # a second face this large (vs the first): group photo
MAX_CUT = 0.08            # share of the face allowed outside the photo
MAX_TILT = 30             # degrees between the eyes
SIDEWAYS_GAIN = 0.08      # score gained by turning the photo: it is sideways

# YuNet boxes are taller than Haar boxes, and the crop settings are tuned for
# Haar. These map a YuNet box to the matching Haar box (medians over 1400
# PEDICON 2027 photos where both detectors found the same face).
BOX_SIZE, BOX_TOP, BOX_SHIFT = 0.956, 0.021, 0.001

_local = threading.local()  # a detector must not be shared between threads


def _find_faces(img):
    if not hasattr(_local, 'net'):
        _local.net = cv.FaceDetectorYN.create(MODEL, '', (320, 320), MIN_SCORE, 0.3, 50)
    h, w = img.shape[:2]
    scale = min(1.0, MAX_SIDE / max(h, w))
    if scale < 1:
        img = cv.resize(img, (max(1, int(w * scale)), max(1, int(h * scale))))
    _local.net.setInputSize((img.shape[1], img.shape[0]))
    found = _local.net.detect(img)[1]
    if found is None:
        return []
    faces = [np.append(f[:14] / scale, f[14]) for f in found]
    return sorted(faces, key=lambda f: -f[2] * f[3])


def _best_score(img):
    return max((float(f[14]) for f in _find_faces(img)), default=0.0)


def detect_face_yunet(image_path):
    img = cv.imread(image_path)
    if img is None:
        return {'status': 'INVALID_IMAGE'}
    faces = _find_faces(img)
    if not faces:
        return {'status': 'NO_FACE'}
    face = faces[0]
    if len(faces) > 1 and faces[1][2] * faces[1][3] > SECOND_FACE_AREA * face[2] * face[3]:
        return {'status': 'MULTIPLE_FACES'}

    x, y, w, h = (float(v) for v in face[:4])
    score = float(face[14])
    img_h, img_w = img.shape[:2]
    tilt = abs(np.degrees(np.arctan2(face[7] - face[5], face[6] - face[4])))
    is_cut = max(-x, x + w - img_w) / w > MAX_CUT or -y / h > MAX_CUT
    turned = max(_best_score(cv.rotate(img, r))
                 for r in (cv.ROTATE_90_CLOCKWISE, cv.ROTATE_90_COUNTERCLOCKWISE))
    if score < SURE_SCORE or tilt > MAX_TILT or is_cut or turned - score > SIDEWAYS_GAIN:
        return {'status': 'LOW_CONFIDENCE', 'confidence': score}

    size = BOX_SIZE * h
    center_x = x + w / 2 + BOX_SHIFT * h
    return {'status': 'OK', 'confidence': score,
            'bbox': (int(center_x - size / 2), int(y + BOX_TOP * h), int(size), int(size))}
