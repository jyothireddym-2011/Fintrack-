Put the YuNet face-detection model in this folder as:

    face_detection.onnx

Download face_detection_yunet_2023mar.onnx from the OpenCV Zoo (opencv/opencv_zoo, models/face_detection_yunet)
and rename it to face_detection.onnx. To keep it somewhere else, set YUNET_PATH.

Without this file (or without OpenCV / torch) the server still runs and skips the face check;
FACE_MODE=1 makes it refuse to start instead.
