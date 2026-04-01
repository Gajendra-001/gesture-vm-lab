from ultralytics import YOLO
import cv2
import subprocess

model = YOLO("yolov8n.pt")

cap = cv2.VideoCapture(0)

triggered = False

while True:
    ret, frame = cap.read()
    if not ret:
        break

    results = model(frame, verbose=False)

    for r in results:
        if len(r.boxes) > 0 and not triggered:
            print("Object detected → Creating VM 🚀")

            # CALL YOUR VM SCRIPT HERE
            subprocess.Popen(["bash", "/home/gajendra/vm.sh"])

            triggered = True

    cv2.imshow("VM Trigger Cam", frame)

    if cv2.waitKey(1) & 0xFF == ord('q'):
        break

cap.release()
cv2.destroyAllWindows()
