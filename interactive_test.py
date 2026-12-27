"""DeveloperX interactive input test — Log Terminal-er input box diye answer dao.
Run korle keyword chaibe; niche input box-e likhe Enter chap dao.
"""
import sys

print("INTERACTIVE_TEST_START", flush=True)
try:
    keyword = input("সার্চ কীওয়ার্ড: ").strip() or "sad life bangla"
except EOFError:
    keyword = "sad life bangla"
    print("(input pai ni, default keyword nilam)", flush=True)
print(f"Keyword peyechi: {keyword}", flush=True)
try:
    name = input("Tomar naam ki? ").strip() or "Isabella"
except EOFError:
    name = "Isabella"
print(f"Hello {name}! Keyword: {keyword}", flush=True)
print("INTERACTIVE_PASS", flush=True)
