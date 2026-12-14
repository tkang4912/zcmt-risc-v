#!/usr/bin/env python3
"""PinLock host: reset board, feed a 1000-PIN session for EACH phase the
device announces ([PL-B1] then 3x [PL-B2@...]), print all summary lines."""
import sys, time
import serial

PORT, BAUD = "COM5", 115200
PINS_OK = 1000
WRONG = ["0000","1111","9999","1234","0001","9998","5555","0002"]
CORRECT = "2468"

def feed_session(ser):
    """send 1000 PINs, consuming one response line each"""
    for i in range(PINS_OK):
        m = i % 10
        pin = "LOCK" if m == 9 else (CORRECT if m == 8 else WRONG[m])
        ser.write((pin + "\n").encode())
        resp = ser.readline()
        n = 0
        while resp != b"" and not (resp.startswith(b"OK") or
                                   resp.startswith(b"NO") or
                                   resp.startswith(b"RELOCK")):
            resp = ser.readline()
            n += 1
            if n > 60:          # crash dump: keep reading the whole panic
                return False, resp
        if resp == b"":
            return False, b"timeout"
    return True, b""

def main():
    ser = serial.Serial(PORT, BAUD, timeout=8)
    ser.setDTR(False)
    ser.setRTS(True); time.sleep(0.1); ser.setRTS(False)
    ser.reset_input_buffer()

    summaries = []
    buf = b""
    while True:
        line = ser.readline()
        if not line:
            print("no more data"); break
        buf += line
        if b"done" in line:
            break
        if b"ready" in line:
            sys.stdout.write(line.decode(errors="replace"))
            sys.stdout.flush()
            ok, err = feed_session(ser)
            if not ok:
                print(f"\nfeed failed: {err}"); break

    print("---- summaries ----")
    for seg in buf.split(b"\n"):
        if b"pins=" in seg or b"done" in seg:
            print(seg.decode(errors="replace").replace("\r", ""))
    ser.close()
    return 0

if __name__ == "__main__":
    sys.exit(main())
