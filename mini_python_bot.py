"""Mini Python bot demo: heartbeat + command reply. Run: python mini_python_bot.py"""
import time
print("MINI_PYTHON_BOT_START", flush=True)
for cmd in ["ping", "status", "hello"]:
    print(f"cmd={cmd} reply={'pong' if cmd=='ping' else 'ok' if cmd=='status' else 'hello Isabella'}", flush=True)
for i in range(1, 6):
    print(f"MINI_PYTHON_HEARTBEAT {i}", flush=True); time.sleep(0.5)
print("MINI_PYTHON_BOT_PASS", flush=True)
