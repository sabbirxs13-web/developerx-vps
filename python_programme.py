"""DeveloperX sample Python programme — run_python.bat diye chalao."""
import time

print("PYTHON_PROGRAMME_START", flush=True)
for step in ["step 1: hello Isabella", "step 2: hisab 2+3=5", "step 3: loop cholche"]:
    print(step, flush=True)
    time.sleep(0.6)
for i in range(1, 4):
    print(f"heartbeat {i}", flush=True)
    time.sleep(0.5)
print("PYTHON_PROGRAMME_PASS", flush=True)
