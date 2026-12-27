import os, sys, time, platform
from pathlib import Path

print("TEST_BOT_START", flush=True)
print("python", sys.version.split()[0], flush=True)
print("platform", platform.system(), platform.release(), flush=True)
print("cwd", os.getcwd(), flush=True)
Path("test_bot_heartbeat.txt").write_text("alive\n", encoding="utf-8")
for i in range(1, 31):
    print(f"TEST_BOT_HEARTBEAT {i}", flush=True)
    time.sleep(1)
print("TEST_BOT_DONE", flush=True)
