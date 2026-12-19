"""Everything that differs between Windows, macOS and Linux lives here, so the rest of EIDOL doesn't care.

Supported homes: Windows 10/11 (Intel / AMD Ryzen), macOS (Apple Silicon or Intel), Linux.
Phones and iPads connect to the home over Wi-Fi (see server.py).
"""
import os
import platform as _pf
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

IS_WIN = sys.platform == "win32"
IS_MAC = sys.platform == "darwin"
IS_LINUX = sys.platform.startswith("linux")
NO_WINDOW = 0x08000000 if IS_WIN else 0          # CREATE_NO_WINDOW: no console flashes on Windows

ENV = dict(os.environ)
if not IS_WIN:
    ENV["PATH"] = "/opt/homebrew/bin:/usr/local/bin:" + ENV.get("PATH", "/usr/bin:/bin")


def run(cmd, timeout=20, **kw) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=ENV,
                          creationflags=NO_WINDOW, encoding="utf-8", errors="replace", **kw)


def ps(script: str, timeout=20) -> str:
    """Run a PowerShell snippet (Windows)."""
    r = run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", script],
            timeout=timeout)
    return (r.stdout or "").strip()


def osa(script: str, timeout=20) -> str:
    r = run(["osascript", "-e", script], timeout=timeout)
    return ((r.stdout or "") + (r.stderr or "")).strip()


def ps_str(s: str) -> str:
    return "'" + str(s).replace("'", "''") + "'"


def osa_str(s: str) -> str:
    return '"' + str(s).replace("\\", "\\\\").replace('"', '\\"') + '"'


# ---------------------------------------------------------------- describing the machine
def os_label() -> str:
    if IS_WIN:
        rel = _pf.release()
        try:
            if int(_pf.version().split(".")[-1]) >= 22000:
                rel = "11"
        except ValueError:
            pass
        return f"Windows {rel}"
    if IS_MAC:
        return f"macOS {_pf.mac_ver()[0]}"
    try:
        for line in Path("/etc/os-release").read_text(encoding="utf-8").splitlines():
            if line.startswith("PRETTY_NAME="):
                return line.split("=", 1)[1].strip('"')
    except OSError:
        pass
    return "Linux"


def shell_name() -> str:
    return "PowerShell" if IS_WIN else ("zsh" if os.path.exists("/bin/zsh") else "bash")


def ram_gb() -> int:
    try:
        import psutil
        return int(psutil.virtual_memory().total / (1 << 30) + 0.5)
    except Exception:  # noqa: BLE001
        return 16


def nvidia_gpu() -> str:
    exe = shutil.which("nvidia-smi")
    if not exe:
        return ""
    try:
        return run([exe, "--query-gpu=name,memory.total", "--format=csv,noheader"], timeout=10).stdout.strip()
    except Exception:  # noqa: BLE001
        return ""


# ---------------------------------------------------------------- terminal
def shell(command: str, cwd: Path, timeout: int) -> subprocess.CompletedProcess:
    if IS_WIN:
        cmd = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", command]
    else:
        cmd = ["/bin/zsh" if os.path.exists("/bin/zsh") else "/bin/bash", "-c", command]
    return run(cmd, timeout=timeout, cwd=cwd)


SAFE_UNIX = {"ls", "pwd", "cat", "head", "tail", "wc", "date", "cal", "whoami", "uname", "sw_vers", "uptime", "df",
             "du", "which", "echo", "mdfind", "mdls", "pmset", "file", "stat", "grep", "rg", "tree", "system_profiler",
             "ifconfig", "hostname", "ps", "free", "lsb_release", "nvidia-smi"}
SAFE_WIN = {"dir", "type", "get-childitem", "ls", "gci", "get-content", "cat", "gc", "get-date", "date", "get-process",
            "ps", "get-location", "pwd", "hostname", "whoami", "ipconfig", "systeminfo", "where", "where.exe",
            "get-computerinfo", "get-volume", "nvidia-smi", "echo", "write-output", "tree", "select-string"}
SAFE_GIT = {"status", "log", "diff", "branch", "remote", "show"}


SENSITIVE = re.compile(r"(\.ssh|id_rsa|id_ed25519|\.aws|\.gnupg|\.env\b|credentials|password|passwd|secret|token|"
                       r"keychain|\.kube|wallet|cookies|login data|local state|\.netrc|\.git-credentials|"
                       r"eidol[/\\]data|devices\.json|body_token|tls[/\\]key)", re.I)


def is_sensitive(text: str) -> bool:
    """Paths/commands touching secrets always need your approval, even 'read-only' ones."""
    return bool(SENSITIVE.search(text or ""))


def command_is_safe(command: str) -> bool:
    """Read-only commands run without asking. Anything else needs your approval."""
    if is_sensitive(command):
        return False
    if any(ch in command for ch in ";&|><`$\n"):
        return False
    parts = command.strip().split()
    if not parts:
        return False
    first = parts[0].lower()
    if first == "git":
        return len(parts) > 1 and parts[1].lower() in SAFE_GIT
    return first in (SAFE_WIN if IS_WIN else SAFE_UNIX)


# ---------------------------------------------------------------- what are you doing right now?
PRIVATE = re.compile(r"(bank|password|login|sign in|otp|incognito|inprivate|private browsing)", re.I)

if IS_WIN:
    import ctypes
    from ctypes import wintypes

    class _LASTINPUTINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]


def idle_seconds() -> float:
    """Seconds since the last keyboard/mouse input."""
    try:
        if IS_WIN:
            lii = _LASTINPUTINFO()
            lii.cbSize = ctypes.sizeof(lii)
            ctypes.windll.user32.GetLastInputInfo(ctypes.byref(lii))
            return max(0.0, (ctypes.windll.kernel32.GetTickCount() - lii.dwTime) / 1000.0)
        if IS_MAC:
            m = re.search(r'"HIDIdleTime" = (\d+)', run(["ioreg", "-c", "IOHIDSystem"], timeout=3).stdout)
            return int(m.group(1)) / 1e9 if m else 0.0
        if shutil.which("xprintidle"):
            return int(run(["xprintidle"], timeout=3).stdout.strip() or 0) / 1000.0
    except Exception:  # noqa: BLE001
        pass
    return 0.0


MAC_BROWSERS = {
    "Google Chrome": 'tell application "Google Chrome" to get title of active tab of front window',
    "Arc": 'tell application "Arc" to get title of active tab of front window',
    "Brave Browser": 'tell application "Brave Browser" to get title of active tab of front window',
    "Safari": 'tell application "Safari" to get name of front document',
}
WIN_APP_NAMES = {"chrome": "Google Chrome", "msedge": "Microsoft Edge", "firefox": "Firefox", "code": "VS Code",
                 "explorer": "File Explorer", "spotify": "Spotify", "whatsapp": "WhatsApp", "winword": "Word",
                 "excel": "Excel", "powerpnt": "PowerPoint", "windowsterminal": "Terminal", "discord": "Discord",
                 "brave": "Brave", "notepad": "Notepad", "teams": "Teams", "ms-teams": "Teams"}


def active_window() -> tuple[str, str]:
    """(app name, window/page title) of what's in front right now."""
    app, title = "", ""
    try:
        if IS_WIN:
            import psutil
            u32 = ctypes.windll.user32
            hwnd = u32.GetForegroundWindow()
            n = u32.GetWindowTextLengthW(hwnd)
            buf = ctypes.create_unicode_buffer(n + 1)
            u32.GetWindowTextW(hwnd, buf, n + 1)
            title = buf.value
            pid = wintypes.DWORD()
            u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            exe = psutil.Process(pid.value).name().rsplit(".", 1)[0]
            app = WIN_APP_NAMES.get(exe.lower(), exe)
            # "Page title - Google Chrome" -> keep the page part
            for suffix in (" - Google Chrome", " - Microsoft​ Edge", " - Microsoft Edge", " — Mozilla Firefox",
                           " - Brave", " - Visual Studio Code"):
                title = title.replace(suffix, "")
        elif IS_MAC:
            app = osa('tell application "System Events" to get name of first application process whose frontmost is true',
                      timeout=3)
            if app in MAC_BROWSERS:
                title = osa(MAC_BROWSERS[app], timeout=3)
        elif shutil.which("xdotool"):
            title = run(["xdotool", "getactivewindow", "getwindowname"], timeout=3).stdout.strip()
            pid = run(["xdotool", "getactivewindow", "getwindowpid"], timeout=3).stdout.strip()
            if pid:
                import psutil
                app = psutil.Process(int(pid)).name()
    except Exception:  # noqa: BLE001
        pass
    if PRIVATE.search(title):
        title = "(private page)"
    return app.strip(), title.strip()[:140]


# ---------------------------------------------------------------- voice out (offline, built into the OS)
def speak_command(text: str, voice: str = "", rate: int = 185) -> list[str] | None:
    if IS_MAC:
        return ["say", "-r", str(rate)] + (["-v", voice] if voice else []) + [text]
    if IS_WIN:
        r = max(-10, min(10, round((rate - 185) / 15)))
        sel = f"try {{ $s.SelectVoice({ps_str(voice)}) }} catch {{}};" if voice else ""
        script = (f"Add-Type -AssemblyName System.Speech; $s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
                  f"{sel} $s.Rate = {r}; $s.Speak({ps_str(text)})")
        return ["powershell", "-NoProfile", "-NonInteractive", "-Command", script]
    for exe in ("spd-say", "espeak-ng", "espeak"):
        if shutil.which(exe):
            return [exe, "-w", text] if exe == "spd-say" else [exe, text]
    return None


# ---------------------------------------------------------------- apps, volume, notifications
def open_app(name: str) -> str:
    try:
        if IS_MAC:
            r = run(["open", "-a", name])
            return "" if r.returncode == 0 else r.stderr.strip()
        if IS_WIN:
            # Start menu apps, apps on PATH, registered apps ("chrome", "spotify", "code")
            out = ps(f"try {{ Start-Process {ps_str(name)} -ErrorAction Stop; 'ok' }} catch {{ "
                     f"$a = Get-StartApps | Where-Object {{ $_.Name -like {ps_str('*' + name + '*')} }} | Select-Object -First 1; "
                     f"if ($a) {{ Start-Process ('shell:AppsFolder\\' + $a.AppID); 'ok' }} else {{ 'not found' }} }}")
            return "" if out.endswith("ok") else f"couldn't find an app called {name}"
        exe = shutil.which(name.lower()) or shutil.which(name.lower().replace(" ", "-"))
        if exe:
            subprocess.Popen([exe], start_new_session=True)
            return ""
        r = run(["gtk-launch", name.lower()])
        return "" if r.returncode == 0 else f"couldn't find {name}"
    except Exception as e:  # noqa: BLE001
        return str(e)


def quit_app(name: str) -> str:
    if IS_MAC:
        osa(f"tell application {osa_str(name)} to quit")
        return ""
    import psutil
    n = 0
    for p in psutil.process_iter(["name"]):
        pname = (p.info["name"] or "").lower()
        if name.lower().replace(" ", "") in pname.replace(" ", ""):
            try:
                p.terminate()
                n += 1
            except Exception:  # noqa: BLE001
                pass
    return "" if n else f"{name} doesn't seem to be running"


def set_volume(level: int) -> str:
    level = max(0, min(100, int(level)))
    try:
        if IS_MAC:
            osa(f"set volume output volume {level}")
        elif IS_WIN:
            from ctypes import POINTER, cast

            from comtypes import CLSCTX_ALL
            from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume
            dev = AudioUtilities.GetSpeakers()
            vol = cast(dev.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None), POINTER(IAudioEndpointVolume))
            vol.SetMasterVolumeLevelScalar(level / 100, None)
        elif shutil.which("pactl"):
            run(["pactl", "set-sink-volume", "@DEFAULT_SINK@", f"{level}%"])
        else:
            run(["amixer", "-q", "sset", "Master", f"{level}%"])
        return ""
    except Exception as e:  # noqa: BLE001
        return f"couldn't change volume: {e}"


def notify(title: str, message: str):
    try:
        if IS_MAC:
            osa(f"display notification {osa_str(message)} with title {osa_str(title)}")
        elif IS_WIN:
            ps("Add-Type -AssemblyName System.Windows.Forms; $n = New-Object System.Windows.Forms.NotifyIcon; "
               "$n.Icon = [System.Drawing.SystemIcons]::Information; $n.Visible = $true; "
               f"$n.ShowBalloonTip(8000, {ps_str(title)}, {ps_str(message)}, 'Info'); Start-Sleep -Seconds 8; $n.Dispose()",
               timeout=15)
        elif shutil.which("notify-send"):
            run(["notify-send", title, message])
    except Exception:  # noqa: BLE001
        pass


# ---------------------------------------------------------------- eyes
def screenshot_jpeg(max_side: int = 1280) -> bytes | None:
    try:
        import io

        import mss
        from PIL import Image
        with mss.mss() as m:
            shot = m.grab(m.monitors[1])
            img = Image.frombytes("RGB", shot.size, shot.rgb)
    except Exception:  # noqa: BLE001
        if not IS_MAC:
            return None
        tmp = Path(tempfile.gettempdir()) / "eidol_screen.png"
        run(["screencapture", "-x", str(tmp)])
        if not tmp.exists():
            return None
        import io

        from PIL import Image
        img = Image.open(tmp).convert("RGB")
        tmp.unlink(missing_ok=True)
    img.thumbnail((max_side, max_side))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=70)
    return buf.getvalue()


def image_jpeg(path: Path, max_side: int = 1280) -> bytes:
    import io

    from PIL import Image
    img = Image.open(path).convert("RGB")
    img.thumbnail((max_side, max_side))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=75)
    return buf.getvalue()


# ---------------------------------------------------------------- files
SKIP_DIRS = {"node_modules", ".git", "Library", "AppData", "__pycache__", ".venv", "venv", "$Recycle.Bin", ".cache",
             "site-packages", "Windows", "Program Files", "Program Files (x86)", ".Trash"}


def find_files(query: str, folder: Path, limit: int = 25, seconds: float = 12) -> list[str]:
    if IS_MAC:
        r = run(["mdfind", "-onlyin", str(folder), "-name", query])
        hits = [l for l in r.stdout.splitlines() if "/Library/" not in l]
        if hits:
            return hits[:limit]
    q, out, t0 = query.lower(), [], time.time()
    for root, dirs, files in os.walk(folder):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith(".")]
        for name in files + dirs:
            if q in name.lower():
                out.append(str(Path(root) / name))
                if len(out) >= limit:
                    return out
        if time.time() - t0 > seconds:
            break
    return out


def open_path(p: Path):
    if IS_WIN:
        os.startfile(str(p))  # noqa: S606
    elif IS_MAC:
        run(["open", str(p)])
    else:
        run(["xdg-open", str(p)])


def doc_text(p: Path) -> str:
    """Text from PDF / Word files, on any OS."""
    suf = p.suffix.lower()
    try:
        if suf == ".pdf":
            from pypdf import PdfReader
            return "\n".join((pg.extract_text() or "") for pg in PdfReader(str(p)).pages[:200])
        if suf == ".docx":
            import docx
            return "\n".join(par.text for par in docx.Document(str(p)).paragraphs)
        if IS_MAC and suf in (".doc", ".rtf", ".pages"):
            return run(["textutil", "-convert", "txt", "-stdout", str(p)]).stdout
    except Exception as e:  # noqa: BLE001
        return f"(couldn't read {p.name}: {e})"
    return ""
