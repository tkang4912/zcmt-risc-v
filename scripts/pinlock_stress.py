#!/usr/bin/env python3
"""Stress: RTS-reset the board repeatedly, feed 150 PINs each round,
capture full panic dump if the crash reproduces without flashing."""
import sys, time
import serial

PORT, BAUD = "COM5", 115200
WRONG = ["0000","1111","9999","1234","0001","9998","5555","0002"]
CORRECT = "2468"
ROUNDS = int(sys.argv[1]) if len(sys.argv) > 1 else 12
PINS = 150

def feed(ser, limit):
    got = 0
    while got < limit:
        m = got % 10
        pin = "LOCK" if m == 9 else (CORRECT if m == 8 else WRONG[m])
        ser.write((pin + "\n").encode())
        resp = ser.readline()
        n = 0
        while resp != b"" and not (resp.startswith(b"OK") or
                                   resp.startswith(b"NO") or
                                   resp.startswith(b"RELOCK")):
            resp = ser.readline()
            n += 1
            if n > 60:
                return False, got
        if resp == b"":
            return False, got
        got += 1
    return True, got

def main():
    crashes = 0
    for r in range(ROUNDS):
        ser = serial.Serial(PORT, BAUD, timeout=6)
        ser.setDTR(False)
        ser.setRTS(True); time.sleep(0.1); ser.setRTS(False)
        ser.reset_input_buffer()
        # wait for ready (up to 15s); require ROM banner = fresh boot
        line = b""
        banner = False
        t0 = time.time()
        while time.time() - t0 < 15:
            line = ser.readline()
            if b"ESP-ROM:" in line:
                banner = True
            if b"ready" in line:
                break
        if b"ready" not in line:
            print(f"round {r}: no ready, raw: {line!r}")
            ser.close(); continue
        if not banner:
            print(f"round {r}: !! ready WITHOUT ROM banner (stale output)")
        ok, got = feed(ser, PINS)
        if not ok:
            crashes += 1
            print(f"round {r}: FEED STOPPED after {got} pins, dumping:")
            ser.timeout = 2
            tail = b""
            while True:
                d = ser.readline()
                if not d:
                    break
                tail += d
            print(tail.decode(errors="replace").replace("\r", ""))
        else:
            print(f"round {r}: clean ({got} pins)")
        ser.close()
    print(f"== stress done: {crashes} crashes / {ROUNDS} rounds ==")

if __name__ == "__main__":
    main()
