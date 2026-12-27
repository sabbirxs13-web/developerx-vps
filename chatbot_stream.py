"""DeveloperX streaming chatbot demo — no API key needed.
Run: python chatbot_stream.py   (demo mode, streams word-by-word)
Interactive: python chatbot_stream.py --chat
"""
import sys, time

def reply(prompt):
    p = prompt.lower()
    if "hello" in p or "hi" in p: return "Hello Isabella! Ami DeveloperX streaming chatbot, token token kore reply dicchi."
    if "python" in p: return "Python bot cholche, streaming output flush hocche prottek word-e."
    if "vps" in p: return "DeveloperX VPS panel theke ami run hocchi, terminal-e live stream dekhte paccho."
    return f"Tumi bolle: {prompt} — ami bujhechi, streaming reply sesh."

def stream(text, delay=0.06):
    for w in text.split():
        print(w, end=" ", flush=True); time.sleep(delay)
    print(flush=True)

if __name__ == "__main__":
    print("STREAM_CHATBOT_START", flush=True)
    if "--chat" in sys.argv:
        for line in sys.stdin:
            if line.strip().lower() in ("exit", "quit"): break
            stream(reply(line.strip()))
    else:
        for q in ["hello", "python bot kemon chole?", "vps status ki?"]:
            print("You:", q, flush=True); print("Bot:", end=" ", flush=True); stream(reply(q))
    print("STREAM_CHATBOT_PASS", flush=True)
