"""DeveloperX Video Downloader — dx-seed-video-downloader-v1
Facebook / Instagram / YouTube / TikTok public video link dao, download hoye
Downloads/ folder-e jabe. Log Terminal-er niche input box-e link likhe Enter.
Private/login video hole nijer cookies.txt file ei folder-e rekhe abar run koro.
"""
import os
import sys

try:
    from yt_dlp import YoutubeDL
    from yt_dlp.utils import DownloadError
except ImportError:
    print("yt-dlp install nai! Terminal-e chalao: pip install yt-dlp", flush=True)
    print("DOWNLOAD_FAIL", flush=True)
    sys.exit(1)

BASE = os.getcwd()
DOWNLOAD_DIR = os.path.join(BASE, "Downloads")
os.makedirs(DOWNLOAD_DIR, exist_ok=True)

_last_pct = [-1]


def progress_hook(d):
    if d.get("status") == "downloading":
        total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
        done = d.get("downloaded_bytes") or 0
        if total:
            pct = int(done * 100 / total)
            if pct != _last_pct[0] and pct % 5 == 0:
                _last_pct[0] = pct
                print(f"Downloading... {pct}% ({done // 1024} KB / {total // 1024} KB)", flush=True)
    elif d.get("status") == "finished":
        print("Download sesh, ekhon merge/convert hocche (ffmpeg)...", flush=True)


def download(url, quality):
    _last_pct[0] = -1
    if quality in ("720", "720p"):
        fmt = "bestvideo[height<=720][ext=mp4]+bestaudio[ext=m4a]/best[height<=720]/best"
    elif quality in ("480", "480p"):
        fmt = "bestvideo[height<=480][ext=mp4]+bestaudio[ext=m4a]/best[height<=480]/best"
    elif quality in ("audio", "mp3"):
        fmt = "bestaudio/best"
    else:  # best
        fmt = "bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best"

    opts = {
        "format": fmt,
        "outtmpl": os.path.join(DOWNLOAD_DIR, "%(title).80s [%(id)s].%(ext)s"),
        "merge_output_format": "mp4",
        "progress_hooks": [progress_hook],
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "restrictfilenames": False,
    }
    if quality in ("audio", "mp3"):
        opts["postprocessors"] = [{
            "key": "FFmpegExtractAudio",
            "preferredcodec": "mp3",
            "preferredquality": "192",
        }]
        opts.pop("merge_output_format", None)

    for cookie_path in (os.path.join(BASE, "cookies.txt"),
                        os.path.join(os.path.dirname(os.path.abspath(__file__)), "cookies.txt")):
        if os.path.exists(cookie_path):
            opts["cookiefile"] = cookie_path
            print("cookies.txt peyechi, login session diye try korchi...", flush=True)
            break

    with YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=True)
        saved = ydl.prepare_filename(info)
        if quality in ("audio", "mp3"):
            saved = os.path.splitext(saved)[0] + ".mp3"
        elif not os.path.exists(saved):
            saved = os.path.splitext(saved)[0] + ".mp4"
    return info, saved


def main():
    print("=" * 56, flush=True)
    print(" DeveloperX Video Downloader", flush=True)
    print(" Facebook / Instagram / YouTube / TikTok public video", flush=True)
    print("=" * 56, flush=True)
    while True:
        try:
            url = input("\nVideo link dao (Facebook/Instagram/YouTube/TikTok): ").strip()
        except EOFError:
            print("\nInput pai ni, bondho korchi.", flush=True)
            return
        if not url or url.lower() in ("q", "quit", "exit"):
            print("Bye! Downloads folder-e video gula ache.", flush=True)
            return
        if not url.startswith(("http://", "https://")):
            print("Eta thik link mone hocche na, http diye shuru link dao.", flush=True)
            continue
        try:
            quality = input("Quality (best/720/480/audio) [best]: ").strip().lower() or "best"
        except EOFError:
            quality = "best"
        print(f"Download shuru: {url}  (quality: {quality})", flush=True)
        try:
            info, saved = download(url, quality)
        except DownloadError as e:
            msg = str(e)
            print(f"\nDownload hoyni: {msg[:300]}", flush=True)
            low = msg.lower()
            if any(k in low for k in ("login required", "private video", "sign in", "age-restricted", "log in")):
                print("Mone hocche video-ta private ba login lagbe. Public video hole hobe.", flush=True)
                print("Nijer account-er cookies.txt file ei folder-e rekhe abar run korle login video-o hote pare.", flush=True)
            elif "unsupported url" in low:
                print("Ei link support kore na, video-r direct link dao.", flush=True)
            else:
                print("Link-ta thik ache kina check kore abar try koro.", flush=True)
            print("DOWNLOAD_FAIL", flush=True)
        except Exception as e:
            print(f"\nProblem hoyeche: {e}", flush=True)
            print("DOWNLOAD_FAIL", flush=True)
        else:
            title = (info or {}).get("title", "video")
            size = os.path.getsize(saved) if os.path.exists(saved) else 0
            print(f"\n✅ Download hoye geche: {title}", flush=True)
            print(f"Saved: Downloads/{os.path.basename(saved)} ({size // 1024} KB)", flush=True)
            print("DOWNLOAD_PASS", flush=True)
        try:
            again = input("\nAro ekta link diba? (link dao, ba Enter/q = sesh): ").strip()
        except EOFError:
            return
        if not again or again.lower() in ("q", "quit", "exit"):
            print("Bye! Downloads folder-e video gula ache.", flush=True)
            return
        # again-e link dile loop-er mathay na giye sorasori setai download hobe:
        # tai input-ta porer round-er jonno rekhe dilam
        _pending.append(again)


_pending = []

if __name__ == "__main__":
    # _pending thakle main loop seta age nibe — simple kore main() abar daki na,
    # borong input override kori
    _real_input = input

    def input(prompt=""):  # noqa: A001 - iccha kore shadow
        if _pending and "Video link" in prompt:
            link = _pending.pop(0)
            print(prompt + link, flush=True)
            return link
        return _real_input(prompt)

    main()
