import serial, time, sys

PORT = "COM5"
BAUD = 115200
SECONDS = 150
OUT = r"C:\Users\Administrator\Desktop\fr_layout\.workbuddy\tmp\bench_dense_600ms.txt"

ser = serial.Serial(PORT, BAUD, timeout=1)
# toggle RTS to reset the board so we capture from boot
ser.setDTR(False)
ser.setRTS(True)
time.sleep(0.1)
ser.setRTS(False)
ser.reset_input_buffer()

end = time.time() + SECONDS
with open(OUT, "w", encoding="utf-8", errors="replace") as f:
    while time.time() < end:
        data = ser.read(4096)
        if data:
            text = data.decode("utf-8", errors="replace")
            f.write(text)
            f.flush()
            sys.stdout.write(text)
            sys.stdout.flush()
ser.close()
print("\n--- capture finished ---")
