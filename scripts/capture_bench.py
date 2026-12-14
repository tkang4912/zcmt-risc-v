import serial, time, sys

# usage: python capture_bench.py [seconds] [outfile]
PORT = "COM5"
BAUD = 115200
SECONDS = int(sys.argv[1]) if len(sys.argv) > 1 else 60
OUT = sys.argv[2] if len(sys.argv) > 2 else r"C:\Users\Administrator\Desktop\zcmt_p4\logs\capture.txt"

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
