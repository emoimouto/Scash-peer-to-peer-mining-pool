#!/usr/bin/env python
"""
Sovereign Full-Stack Launcher for Scash P2Pool (QtKawaii Edition v0.4.2).
Publisher: magicalgirlsunite | Community: emoimouto
Compatible with BOTH PyPy 2.7 (bundled runtime) and Python 3.x!
- Wraps stdout/stderr safely on PyPy 2.7 so Unicode strings from Scash Core 30.4.0
  (e.g. u"Loading block index\u2026") NEVER raise UnicodeEncodeError on cp437!
- Includes Win32 Job Object (JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE) + ConsoleCtrlHandler
  and Linux PR_SET_PDEATHSIG + SIGHUP/SIGTERM handlers for zero-orphan shutdown.
"""
from __future__ import print_function
import argparse
import atexit
import base64
import codecs
import ctypes
import json
import os
import platform
import re
import signal
import socket
import subprocess
import sys
import threading
import time
import webbrowser
import zlib

# Register cp65001 -> utf-8 alias so PyPy 2.7 on Windows UTF-8 consoles never raises LookupError
try:
    codecs.register(lambda n: codecs.lookup("utf-8") if n.lower().replace("-", "").replace("_", "") in ("cp65001", "65001") else None)
except Exception:
    pass


def ascii_safe(val):
    if val is None:
        return ""
    try:
        u = val.decode("utf-8", "replace") if isinstance(val, bytes) else val
        if not isinstance(u, str) and sys.version_info[0] < 3:
            # Python 2 unicode
            u = (
                u.replace(u"\u2026", u"...")
                .replace(u"\u2014", u"--")
                .replace(u"\u2013", u"-")
                .replace(u"\u2022", u"*")
                .replace(u"\u2018", u"'")
                .replace(u"\u2019", u"'")
                .replace(u"\u201c", u'"')
                .replace(u"\u201d", u'"')
            )
            return u.encode("ascii", "replace")
        if sys.version_info[0] >= 3 and isinstance(u, str):
            return (
                u.replace("\u2026", "...")
                .replace("\u2014", "--")
                .replace("\u2013", "-")
                .replace("\u2022", "*")
            )
        return str(u)
    except Exception:
        try:
            return repr(val)
        except Exception:
            return ""


def _native_str(val):
    if val is None:
        return ""
    if isinstance(val, str):
        return val
    try:
        if sys.version_info[0] < 3:
            fs_enc = sys.getfilesystemencoding() or "utf-8"
            return val.encode(fs_enc, "replace")
        return val.decode("utf-8", "replace") if isinstance(val, bytes) else str(val)
    except Exception:
        return ascii_safe(val)


class _SafeConsoleStream(object):
    """Prevents PyPy 2.7 cp437/cp1252 UnicodeEncodeError on any print() call."""
    def __init__(self, inner):
        self._inner = inner

    def write(self, data):
        if sys.version_info[0] < 3:
            try:
                if not isinstance(data, bytes):
                    data = (
                        data.replace(u"\u2026", u"...")
                        .replace(u"\u2014", u"--")
                        .replace(u"\u2013", u"-")
                        .replace(u"\u2022", u"*")
                    )
                    enc = getattr(self._inner, "encoding", None) or "ascii"
                    data = data.encode(enc, "replace")
            except Exception:
                try:
                    data = data.encode("ascii", "replace")
                except Exception:
                    pass
        else:
            if isinstance(data, str):
                try:
                    enc = getattr(self._inner, "encoding", None) or "utf-8"
                    data.encode(enc)
                except Exception:
                    data = ascii_safe(data).encode(enc, "replace").decode(enc, "replace")
        return self._inner.write(data)

    def flush(self):
        try:
            return self._inner.flush()
        except Exception:
            pass

    def __getattr__(self, attr):
        return getattr(self._inner, attr)


if not isinstance(sys.stdout, _SafeConsoleStream):
    sys.stdout = _SafeConsoleStream(sys.stdout)
if not isinstance(sys.stderr, _SafeConsoleStream):
    sys.stderr = _SafeConsoleStream(sys.stderr)

try:
    import urllib.request as urllib_req
    import urllib.error as urllib_err
    from http.server import BaseHTTPRequestHandler, HTTPServer
    from urllib.parse import urlparse, parse_qs
except ImportError:
    import urllib2 as urllib_req
    import urllib2 as urllib_err
    from BaseHTTPServer import BaseHTTPRequestHandler, HTTPServer
    from urlparse import urlparse, parse_qs

ROOT_DIR = os.path.abspath(os.path.dirname(__file__))
sys.path.insert(0, ROOT_DIR)
from p2pool import scash_nodes
from p2pool import xmrig_manager

_NO_PROXY_OPENER = urllib_req.build_opener(urllib_req.ProxyHandler({}))

_WIN_JOB_HANDLE = None
_WIN_CTRL_HANDLER = None

# Pre-rendered 80x21 24-bit TrueColor ANSI QtKawaii Wallet Terminal Header (WGL4/CP437 safe)
KAWAII_ANSI_HIRES_ZB64 = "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"
KAWAII_ANSI_BANNER_ZB64 = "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"

KAWAII_ASCII_FALLBACK = """+------------------------------------------------------------------------------+
| [Scash] Scash P2Pool - peer2peer-pool (QtKawaii v0.4.2)          Scash 2.3.1 |
| [ > Overview ]  [ Stratum :8345 ]  [ P2Pool :8344 ]  [ Scash RPC :8342 ]     |
+------------------------------------------------------------------------------+
|  * SCASH PEER-TO-PEER MINING POOL (Sovereign Node + Sharechain + CPU Miner)  |
|  +------------------------------------------------------------------------+  |
|  | Core  : Scash v2.3.1                | UI   : http://127.0.0.1:8345/    |  |
|  | Algo  : rx/scash (0% Pool Fee)      | Mine : stratum+tcp://127.0.0.1   |  |
|  | Team  : magicalgirlsunite           | Repo : emoimouto     |  |
|  +------------------------------------------------------------------------+  |
+------------------------------------------------------------------------------+"""


class _IO_COUNTERS(ctypes.Structure):
    _fields_ = [
        ("ReadOperationCount", ctypes.c_uint64),
        ("WriteOperationCount", ctypes.c_uint64),
        ("OtherOperationCount", ctypes.c_uint64),
        ("ReadTransferCount", ctypes.c_uint64),
        ("WriteTransferCount", ctypes.c_uint64),
        ("OtherTransferCount", ctypes.c_uint64),
    ]


class _JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", ctypes.c_int64),
        ("PerJobUserTimeLimit", ctypes.c_int64),
        ("LimitFlags", ctypes.c_uint32),
        ("MinimumWorkingSetSize", ctypes.c_size_t),
        ("MaximumWorkingSetSize", ctypes.c_size_t),
        ("ActiveProcessLimit", ctypes.c_uint32),
        ("Affinity", ctypes.c_size_t),
        ("PriorityClass", ctypes.c_uint32),
        ("SchedulingClass", ctypes.c_uint32),
    ]


class _JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("BasicLimitInformation", _JOBOBJECT_BASIC_LIMIT_INFORMATION),
        ("IoInfo", _IO_COUNTERS),
        ("ProcessMemoryLimit", ctypes.c_size_t),
        ("JobMemoryLimit", ctypes.c_size_t),
        ("PeakProcessMemoryUsed", ctypes.c_size_t),
        ("PeakJobMemoryUsed", ctypes.c_size_t),
    ]


def setup_win32_kill_on_close_job():
    global _WIN_JOB_HANDLE
    if platform.system() != "Windows":
        return None
    if _WIN_JOB_HANDLE is not None:
        return _WIN_JOB_HANDLE
    try:
        k32 = ctypes.windll.kernel32
        k32.CreateJobObjectW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p]
        k32.CreateJobObjectW.restype = ctypes.c_void_p
        k32.SetHandleInformation.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32]
        k32.SetHandleInformation.restype = ctypes.c_int
        k32.SetInformationJobObject.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32]
        k32.SetInformationJobObject.restype = ctypes.c_int
        k32.AssignProcessToJobObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        k32.AssignProcessToJobObject.restype = ctypes.c_int
        k32.GetCurrentProcess.argtypes = []
        k32.GetCurrentProcess.restype = ctypes.c_void_p

        h_job = k32.CreateJobObjectW(None, None)
        if not h_job:
            return None
        HANDLE_FLAG_INHERIT = 0x00000001
        k32.SetHandleInformation(h_job, HANDLE_FLAG_INHERIT, 0)

        info = _JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
        JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000
        info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        JobObjectExtendedLimitInformation = 9
        if not k32.SetInformationJobObject(h_job, JobObjectExtendedLimitInformation, ctypes.byref(info), ctypes.sizeof(info)):
            return None

        k32.AssignProcessToJobObject(h_job, k32.GetCurrentProcess())
        _WIN_JOB_HANDLE = h_job
        return h_job
    except Exception:
        return None


def assign_popen_to_win32_job(proc):
    if platform.system() != "Windows" or _WIN_JOB_HANDLE is None or proc is None:
        return
    try:
        k32 = ctypes.windll.kernel32
        h_proc = getattr(proc, "_handle", None)
        if h_proc:
            k32.AssignProcessToJobObject(ctypes.c_void_p(_WIN_JOB_HANDLE), ctypes.c_void_p(int(h_proc)))
    except Exception:
        pass


def _make_linux_pdeathsig_preexec():
    if not platform.system().startswith("Linux"):
        return None

    def _preexec():
        try:
            libc = ctypes.CDLL("libc.so.6")
            PR_SET_PDEATHSIG = 1
            libc.prctl(PR_SET_PDEATHSIG, int(signal.SIGTERM), 0, 0, 0)
        except Exception:
            pass

    return _preexec


class _COORD(ctypes.Structure):
    _fields_ = [("X", ctypes.c_short), ("Y", ctypes.c_short)]


class _SMALL_RECT(ctypes.Structure):
    _fields_ = [("Left", ctypes.c_short), ("Top", ctypes.c_short), ("Right", ctypes.c_short), ("Bottom", ctypes.c_short)]


class _CONSOLE_SCREEN_BUFFER_INFO(ctypes.Structure):
    _fields_ = [
        ("dwSize", _COORD),
        ("dwCursorPosition", _COORD),
        ("wAttributes", ctypes.c_uint16),
        ("srWindow", _SMALL_RECT),
        ("dwMaximumWindowSize", _COORD),
    ]


def _ensure_wide_console_and_get_cols(target_cols=128, target_rows=42):
    cols = 80
    if platform.system() == "Windows":
        try:
            k32 = ctypes.windll.kernel32
            # Disable Windows Console QuickEdit Mode (0x0040) so clicking inside the terminal never pauses P2Pool in 'Select ...' mode!
            h_in = k32.GetStdHandle(-10)
            m_in = ctypes.c_uint32(0)
            if h_in and h_in != -1 and k32.GetConsoleMode(h_in, ctypes.byref(m_in)):
                k32.SetConsoleMode(h_in, ctypes.c_uint32((int(m_in.value) & ~0x0040) | 0x0080))
            h_out = k32.GetStdHandle(-11)
            csbi = _CONSOLE_SCREEN_BUFFER_INFO()
            if h_out and h_out != -1 and k32.GetConsoleScreenBufferInfo(h_out, ctypes.byref(csbi)):
                cur_w = int(csbi.srWindow.Right - csbi.srWindow.Left + 1)
                cur_h = int(csbi.srWindow.Bottom - csbi.srWindow.Top + 1)
                max_w = int(csbi.dwMaximumWindowSize.X) or target_cols
                max_h = int(csbi.dwMaximumWindowSize.Y) or target_rows
                want_w = min(target_cols, max_w - 2) if max_w > 84 else target_cols
                want_h = min(target_rows, max_h - 2) if max_h > 28 else target_rows
                if cur_w < 124 and want_w >= 124:
                    new_buf = _COORD(max(int(csbi.dwSize.X), want_w), max(int(csbi.dwSize.Y), want_h, 300))
                    k32.SetConsoleScreenBufferSize(h_out, new_buf)
                    rect = _SMALL_RECT(0, 0, want_w - 1, max(cur_h, want_h) - 1)
                    k32.SetConsoleWindowInfo(h_out, 1, ctypes.byref(rect))
                if k32.GetConsoleScreenBufferInfo(h_out, ctypes.byref(csbi)):
                    cols = int(csbi.srWindow.Right - csbi.srWindow.Left + 1)
        except Exception:
            pass
        if cols < 124 and os.environ.get("WT_SESSION"):
            try:
                os.write(1, b"\x1b[8;42;128t")
                cols = 128
            except Exception:
                pass
        return cols

    try:
        import fcntl, struct, termios
        if hasattr(sys.stdout, "isatty") and sys.stdout.isatty():
            rc = struct.unpack("hh", fcntl.ioctl(1, termios.TIOCGWINSZ, b"1234"))
            cols = int(rc[1]) or 80
            if cols < 124 and "xterm" in os.environ.get("TERM", "").lower():
                os.write(1, b"\x1b[8;42;128t")
                time.sleep(0.08)
                rc2 = struct.unpack("hh", fcntl.ioctl(1, termios.TIOCGWINSZ, b"1234"))
                if int(rc2[1]) >= 124:
                    cols = int(rc2[1])
    except Exception:
        try:
            cols = int(os.environ.get("COLUMNS", "80"))
        except Exception:
            cols = 80
    return cols


def _posix_terminal_supports_truecolor(env=None):
    """
    Returns True ONLY when the POSIX terminal emulator is verified to support 24-bit SGR TrueColor
    (`\x1b[38;2;R;G;Bm` / `\x1b[48;2;R;G;Bm`). Prevents non-TrueColor terminals (`rxvt`, plain
    `xterm`, `TERM=linux`, unconfigured `tmux`/`screen`, or basic SSH clients) from misparsing RGB
    channel bytes like `41` as legacy SGR `41` (bright red background)!
    """
    e = os.environ if env is None else env
    if e.get("NO_COLOR") or e.get("SCASH_ASCII_BANNER") == "1":
        return False
    term = (e.get("TERM") or "").strip().lower()
    cterm = (e.get("COLORTERM") or "").strip().lower()
    if not term or term in ("dumb", "linux", "vt100", "vt102", "vt220", "ansi", "cons25", "cygwin"):
        return False
    if "rxvt" in term:
        return cterm in ("truecolor", "24bit")
    if cterm in ("truecolor", "24bit"):
        return True
    # Inside screen/tmux without explicit COLORTERM=truecolor/24bit, 24-bit SGR degrades unpredictably
    if e.get("STY") or e.get("TMUX") or term.startswith(("screen", "tmux")):
        return False
    if term.endswith(("-direct", "-truecolor")) or term in (
        "xterm-kitty", "wezterm", "alacritty", "foot", "foot-extra", "xterm-ghostty", "contour"
    ):
        return True
    if e.get("KITTY_WINDOW_ID") or e.get("WEZTERM_EXECUTABLE") or e.get("KONSOLE_VERSION") or e.get("WT_SESSION"):
        return True
    try:
        if int(e.get("VTE_VERSION") or "0") >= 3600:
            return True
    except Exception:
        pass
    return False


def print_kawaii_terminal_banner(force_ascii=False):
    if force_ascii or os.environ.get("NO_COLOR") or os.environ.get("SCASH_ASCII_BANNER") == "1" or os.environ.get("TERM") == "dumb":
        print(KAWAII_ASCII_FALLBACK)
        return False

    is_win = platform.system() == "Windows"
    if (not is_win) and (not _posix_terminal_supports_truecolor()):
        print(KAWAII_ASCII_FALLBACK)
        return False

    term_cols = _ensure_wide_console_and_get_cols(128, 42)
    chosen_b64 = KAWAII_ANSI_HIRES_ZB64 if term_cols >= 124 else KAWAII_ANSI_BANNER_ZB64

    try:
        raw_utf8 = zlib.decompress(base64.b64decode(chosen_b64.encode("ascii")))
        u_banner = raw_utf8.decode("utf-8")
    except Exception:
        print(KAWAII_ASCII_FALLBACK)
        return False

    if is_win:
        try:
            k32 = ctypes.windll.kernel32
            h_out = k32.GetStdHandle(-11)  # STD_OUTPUT_HANDLE
            mode = ctypes.c_uint32(0)
            if h_out and h_out != -1 and k32.GetConsoleMode(h_out, ctypes.byref(mode)):
                ENABLE_VIRTUAL_TERMINAL_PROCESSING = 0x0004
                if k32.SetConsoleMode(h_out, mode.value | ENABLE_VIRTUAL_TERMINAL_PROCESSING):
                    written = ctypes.c_uint32(0)
                    k32.WriteConsoleW(h_out, ctypes.c_wchar_p(u_banner), len(u_banner), ctypes.byref(written), None)
                    return True
        except Exception:
            pass
        if os.environ.get("WT_SESSION") or os.environ.get("TERM_PROGRAM") or os.environ.get("COLORTERM", "").lower() in ("truecolor", "24bit"):
            try:
                os.write(1, raw_utf8)
                return True
            except Exception:
                pass
        print(KAWAII_ASCII_FALLBACK)
        return False

    try:
        if hasattr(sys.stdout, "isatty") and sys.stdout.isatty():
            os.write(1, raw_utf8)
            return True
    except Exception:
        pass

    print(KAWAII_ASCII_FALLBACK)
    return False


def is_port_open(host, port, timeout=1.2):
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(timeout)
    try:
        s.connect((host, int(port)))
        s.close()
        return True
    except Exception:
        return False


def jsonrpc_call(host, port, user, password, method, params=None, timeout=5.0):
    url = "http://%s:%d/" % (host, int(port))
    payload = json.dumps({
        "jsonrpc": "1.0",
        "id": "scash-launcher",
        "method": method,
        "params": params or [],
    }).encode("utf-8")
    auth_raw = ("%s:%s" % (user, password)).encode("utf-8")
    auth_hdr = "Basic " + base64.b64encode(auth_raw).decode("ascii")
    req = urllib_req.Request(url, payload, {
        "Content-Type": "application/json",
        "Authorization": auth_hdr,
    })
    try:
        resp = _NO_PROXY_OPENER.open(req, timeout=timeout)
        body = json.loads(resp.read().decode("utf-8", "replace"))
        if body.get("error") is not None:
            return False, None, body.get("error")
        return True, body.get("result"), None
    except urllib_err.HTTPError as e:
        try:
            err_body = json.loads(e.read().decode("utf-8", "replace"))
            err_obj = err_body.get("error") or {"code": e.code, "message": ascii_safe(e)}
            return False, None, err_obj
        except Exception:
            return False, None, {"code": e.code, "message": ascii_safe(e)}
    except Exception as e:
        return False, None, {"code": -999, "message": ascii_safe(e)}


def is_mainnet_node_synced(bc_info, net_info=None, peer_info=None, allow_unsynced=False):
    if not isinstance(bc_info, dict):
        return False
    if allow_unsynced:
        return True
    chain = bc_info.get("chain", "scash")
    blks = int(bc_info.get("blocks", 0))
    hdrs = int(bc_info.get("headers", 0))
    ibd = bool(bc_info.get("initialblockdownload", True))
    peers = int((net_info or {}).get("connections", 0)) if isinstance(net_info, dict) else 0

    if chain in ("scash", "main"):
        if hdrs <= 0 or blks <= 0:
            return False
        if ibd:
            return False
        if blks < hdrs - 1:
            return False
        if peers <= 0:
            return False
        if isinstance(peer_info, list) and peer_info:
            max_peer_h = 0
            for p_obj in peer_info:
                if isinstance(p_obj, dict):
                    for hk in ("synced_headers", "synced_blocks", "startingheight"):
                        try:
                            hv = int(p_obj.get(hk) or 0)
                            if hv > max_peer_h:
                                max_peer_h = hv
                        except Exception:
                            pass
            if max_peer_h > 0 and blks < (max_peer_h - 1):
                return False
        return True

    return (not ibd) and blks >= hdrs


def open_dashboard_browser(url):
    if platform.system().startswith("Linux"):
        disp = os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")
        if not disp:
            return False
        devnull = open(os.devnull, "wb")
        sudo_user = os.environ.get("SUDO_USER", "").strip()
        try:
            if hasattr(os, "geteuid") and os.geteuid() == 0 and sudo_user and sudo_user != "root":
                subprocess.Popen(["sudo", "-u", sudo_user, "xdg-open", url], stdout=devnull, stderr=devnull)
                return True
            subprocess.Popen(["xdg-open", url], stdout=devnull, stderr=devnull)
            return True
        except Exception:
            pass
    try:
        webbrowser.open(url)
        return True
    except Exception:
        return False


def probe_working_credentials(host, port, datadirs, conf_user, conf_pass, rpc_timeout=12.0):
    candidates = [(conf_user, conf_pass)]
    for dd in datadirs:
        cu, cp = scash_nodes.read_cookie_credentials(dd)
        if cu and cp and (cu, cp) not in candidates:
            candidates.insert(0, (cu, cp))
        fu, fp = scash_nodes.read_conf_credentials(dd)
        if fu and fp and (fu, fp) not in candidates:
            candidates.append((fu, fp))
    last_err = {"code": -999, "message": "RPC unreachable"}
    for u, pw in candidates:
        ok, res, err = jsonrpc_call(host, port, u, pw, "getblockchaininfo", timeout=rpc_timeout)
        if ok or (err and err.get("code") not in (401, 403, -999)):
            return u, pw, ok, res, err
        if err:
            last_err = err
            # If scashd accepted TCP on :8342 and timed out holding cs_main (RandomX header presync),
            # do not pile up duplicate timed-out RPC calls with fallback credentials!
            if err.get("code") == -999 and "timed out" in ascii_safe(err.get("message", "")).lower():
                return u, pw, False, None, err
    return conf_user, conf_pass, False, None, last_err


_PRESYNC_RE = re.compile(r"(Pre-synchronizing|Synchronizing) blockheaders,\s*height:\s*(\d+)\s*\(\~?([0-9.]+)%\)")
_UPDATETIP_RE = re.compile(r"UpdateTip:\s*new best=\S+\s+height=(\d+)")


def _read_scash_debug_log_sync_hint(datadir, peers=0):
    """
    Reads the tail (last 24 KB) of `<datadir>/scash/debug.log` or `<datadir>/debug.log`
    so first-time 0-block syncs display real-time Bitcoin Core 30.4 `Pre-synchronizing blockheaders`
    height & `%` while `getblockchaininfo` still reports `headers: 0` or waits on `cs_main`!
    Returns `(status_msg, est_headers, est_pct)` or `(None, 0, 0.0)`.
    """
    if not datadir:
        return None, 0, 0.0
    cands = []
    for rel in (os.path.join("scash", "debug.log"), "debug.log"):
        p = os.path.join(datadir, rel)
        if os.path.isfile(p):
            try:
                cands.append((os.path.getmtime(p), p))
            except Exception:
                cands.append((0.0, p))
    if not cands:
        return None, 0, 0.0
    cands.sort(reverse=True)
    log_p = cands[0][1]
    try:
        fh = open(log_p, "rb")
        try:
            fh.seek(0, 2)
            sz = fh.tell()
            fh.seek(max(0, sz - 65536), 0)
            tail_txt = fh.read().decode("utf-8", "replace")
        finally:
            fh.close()
        lines = tail_txt.splitlines()
        best_pre = None
        best_sync = None
        latest_tip = None
        for ln in lines:
            m_pre = _PRESYNC_RE.search(ln)
            if m_pre:
                kind = m_pre.group(1)
                h_int = int(m_pre.group(2))
                pct_f = float(m_pre.group(3))
                if kind.startswith("Pre-"):
                    if best_pre is None or h_int >= best_pre[0]:
                        best_pre = (h_int, pct_f, "Pre-synchronizing")
                else:
                    if best_sync is None or h_int >= best_sync[0]:
                        best_sync = (h_int, pct_f, "Synchronizing")
            m_tip = _UPDATETIP_RE.search(ln)
            if m_tip:
                latest_tip = int(m_tip.group(1))
        peer_sfx = (" | Peers: %d" % int(peers)) if int(peers) > 0 else ""
        if latest_tip is not None and latest_tip > 0:
            return (
                "Validating Scash blocks at height %s...%s" % ("{:,}".format(latest_tip), peer_sfx),
                latest_tip,
                0.0,
            )
        chosen = best_sync if best_sync is not None else best_pre
        if chosen is not None:
            h_int, pct_f, stage_lbl = chosen
            return (
                "%s Scash RandomX block headers: height %s (~%.1f%%)%s" % (stage_lbl, "{:,}".format(h_int), pct_f, peer_sfx),
                h_int,
                pct_f,
            )
        if latest_tip is not None:
            return (
                "Validating Scash blocks at height %s...%s" % ("{:,}".format(latest_tip), peer_sfx),
                latest_tip,
                0.0,
            )
    except Exception:
        pass
    return None, 0, 0.0


def _find_linux_listening_socket_owners(ports=(8344, 8345), proc_root="/proc"):
    """
    Inspects /proc/net/tcp and /proc/net/tcp6 for TCP_LISTEN ('0A') sockets on `ports`,
    returning (listener_pids, has_privileged_listener) so stale P2Pool listeners are found
    even if started under a custom script name or an earlier `sudo` session!
    """
    my_pid = os.getpid()
    my_ppid = os.getppid() if hasattr(os, "getppid") else -1
    my_uid = os.geteuid() if hasattr(os, "geteuid") else -1
    want_ports = set(int(p) for p in ports)
    inodes_to_uid = {}
    priv_held = False

    for net_fn in ("net/tcp", "net/tcp6"):
        p_net = os.path.join(proc_root, net_fn)
        if not os.path.isfile(p_net):
            continue
        try:
            lines = open(p_net, "r").read().splitlines()[1:]
        except Exception:
            continue
        for ln in lines:
            cols = ln.split()
            if len(cols) < 10 or cols[3] != "0A":
                continue
            try:
                loc_port = int(cols[1].rsplit(":", 1)[1], 16)
            except Exception:
                continue
            if loc_port not in want_ports:
                continue
            try:
                s_uid = int(cols[7])
            except Exception:
                s_uid = -1
            inode = cols[9]
            if inode and inode != "0":
                inodes_to_uid[inode] = s_uid
            if my_uid > 0 and s_uid != -1 and s_uid != my_uid:
                priv_held = True

    owner_pids = []
    if inodes_to_uid:
        want_targets = set("socket:[%s]" % ino for ino in inodes_to_uid.keys())
        try:
            for entry in os.listdir(proc_root):
                if not entry.isdigit():
                    continue
                pid = int(entry)
                if pid in (my_pid, my_ppid, 1):
                    continue
                fd_dir = os.path.join(proc_root, entry, "fd")
                try:
                    fds = os.listdir(fd_dir)
                except Exception:
                    continue
                for fd_n in fds:
                    try:
                        lnk = os.readlink(os.path.join(fd_dir, fd_n))
                        if lnk in want_targets:
                            if pid not in owner_pids:
                                owner_pids.append(pid)
                            break
                    except Exception:
                        continue
        except Exception:
            pass
    return owner_pids, priv_held


def _has_exec_in_path(bin_name):
    for d in os.environ.get("PATH", "").split(os.pathsep):
        if d:
            cand = os.path.join(d, bin_name)
            if os.path.isfile(cand) and os.access(cand, os.X_OK):
                return True
    return False


def _is_scash_qt_running():
    if platform.system() == "Windows":
        try:
            CREATE_NO_WINDOW = 0x08000000
            out = subprocess.check_output(
                ["tasklist", "/FI", "IMAGENAME eq scash-qt.exe", "/NH"],
                creationflags=CREATE_NO_WINDOW,
            ).decode("utf-8", "replace").lower()
            return "scash-qt.exe" in out
        except Exception:
            return False
    try:
        for entry in os.listdir("/proc"):
            if not entry.isdigit():
                continue
            raw_cmd = open("/proc/%s/cmdline" % entry, "rb").read()
            parts = [x.decode("utf-8", "replace") for x in raw_cmd.split(b"\x00") if x]
            if parts and os.path.basename(parts[0]).lower() == "scash-qt":
                return True
    except Exception:
        pass
    return False


def _cleanup_stale_linux_processes(rpc_port, all_datadirs, conf_user, conf_pass):
    my_pid = os.getpid()
    my_ppid = os.getppid() if hasattr(os, "getppid") else -1
    my_uid = os.geteuid() if hasattr(os, "geteuid") else -1
    stale_launcher_pids = []
    stale_miner_pids = []
    stale_scashd_pids = []
    any_scash_core_pids = {}
    root_p2pool_pids = []
    try:
        for entry in os.listdir("/proc"):
            if not entry.isdigit():
                continue
            pid = int(entry)
            if pid in (my_pid, my_ppid, 1):
                continue
            try:
                raw_cmd = open("/proc/%d/cmdline" % pid, "rb").read()
                parts = [p.decode("utf-8", "replace") for p in raw_cmd.split(b"\x00") if p]
                if not parts:
                    continue
                joined = " ".join(parts)
                low = joined.lower()
                bn0 = os.path.basename(parts[0]).lower()
                p_uid = -1
                try:
                    for st_ln in open("/proc/%d/status" % pid, "r").read().splitlines():
                        if st_ln.startswith("Uid:"):
                            p_uid = int(st_ln.split()[1])
                            break
                except Exception:
                    pass
                if bn0 in ("scashd", "scash-qt"):
                    any_scash_core_pids[pid] = bn0
                if ("start_scash_p2pool.py" in low or "run_p2pool.py" in low) and "grep" not in bn0 and "sudo" not in bn0:
                    stale_launcher_pids.append(pid)
                    if my_uid > 0 and p_uid != -1 and p_uid != my_uid:
                        root_p2pool_pids.append(pid)
                elif bn0 in ("xmrigminer", "xmrigdaemon") and ("p2pool" in low or "127.0.0.1:8345" in low or "--daemonized" in low):
                    stale_miner_pids.append(pid)
                elif bn0 == "scashd" and ("scash-p2pool" in low or "/node/scashd" in low or "node_data" in low):
                    stale_scashd_pids.append(pid)
            except Exception:
                continue
    except Exception:
        return

    sock_8344_pids, priv_8344 = _find_linux_listening_socket_owners((8344,))
    sock_8345_pids, priv_8345 = _find_linux_listening_socket_owners((8345,))
    priv_sock = priv_8344 or priv_8345
    qt_holding_8344 = False
    for spid in sock_8344_pids + sock_8345_pids:
        core_kind = any_scash_core_pids.get(spid)
        if core_kind == "scash-qt":
            qt_holding_8344 = True
        elif core_kind == "scashd":
            # Headless scashd started with an older scash.conf is holding 127.0.0.1:8344=onion!
            if spid not in stale_scashd_pids:
                stale_scashd_pids.append(spid)
        elif spid not in stale_launcher_pids and spid not in stale_scashd_pids:
            stale_launcher_pids.append(spid)

    port_busy_initial = is_port_open("127.0.0.1", 8344, timeout=0.25) or is_port_open("127.0.0.1", 8345, timeout=0.25)
    if not (stale_launcher_pids or stale_miner_pids or stale_scashd_pids or priv_sock or port_busy_initial):
        return

    if stale_launcher_pids or stale_miner_pids:
        print("[1/3] Stopping leftover background P2Pool process from previous Linux session...")
        for pid in stale_launcher_pids + stale_miner_pids:
            try:
                os.kill(pid, signal.SIGTERM)
            except Exception:
                pass

    if stale_scashd_pids:
        print("[1/3] Stopping previous local scashd cleanly so updated scash.conf releases port 8344...")
        u, pw, ok, _, err = probe_working_credentials("127.0.0.1", rpc_port, all_datadirs, conf_user, conf_pass, rpc_timeout=3.0)
        if ok or (err and err.get("code") != -999):
            jsonrpc_call("127.0.0.1", rpc_port, u, pw, "stop", timeout=3.0)
        for pid in stale_scashd_pids:
            try:
                os.kill(pid, signal.SIGTERM)
            except Exception:
                pass
        for _ in range(25):
            if not any(os.path.exists("/proc/%d" % p) for p in stale_scashd_pids):
                break
            time.sleep(0.4)

    for _ in range(8):
        if not any(os.path.exists("/proc/%d" % p) for p in (stale_launcher_pids + stale_miner_pids)):
            break
        time.sleep(0.25)

    for pid in stale_launcher_pids + stale_miner_pids:
        if os.path.exists("/proc/%d" % pid):
            try:
                os.kill(pid, getattr(signal, "SIGKILL", 9))
            except Exception:
                pass

    if qt_holding_8344 and is_port_open("127.0.0.1", 8344, timeout=0.2):
        print("[1/3] Notice: Open Scash-Qt Wallet is holding port 8344 (Bitcoin Core 30.4 default 8343+1 Tor onion bind).")
        print("      scash.conf has been updated (bind=0.0.0.0:8343, listenonion=0).")
        print("      Please close & reopen Scash-Qt Wallet once so P2Pool can listen on port 8344!")
        return

    if _has_exec_in_path("fuser") and not any_scash_core_pids and (
        is_port_open("127.0.0.1", 8344, timeout=0.2) or is_port_open("127.0.0.1", 8345, timeout=0.2)
    ):
        devnull = open(os.devnull, "wb")
        try:
            subprocess.call(["fuser", "-k", "8344/tcp", "8345/tcp"], stdout=devnull, stderr=devnull)
        except Exception:
            pass
        finally:
            devnull.close()

    for _ in range(12):
        if (not is_port_open("127.0.0.1", 8345, timeout=0.2)) and (not is_port_open("127.0.0.1", 8344, timeout=0.2)):
            break
        time.sleep(0.25)

    # If port 8344 or 8345 is STILL held by an older root/sudo session, clear it via sudo (stopping root scashd cleanly first)!
    if is_port_open("127.0.0.1", 8344, timeout=0.25) or is_port_open("127.0.0.1", 8345, timeout=0.25):
        u_r, pw_r, ok_r, _, err_r = probe_working_credentials("127.0.0.1", rpc_port, all_datadirs, conf_user, conf_pass, rpc_timeout=2.5)
        if ok_r or (err_r and err_r.get("code") != -999):
            jsonrpc_call("127.0.0.1", rpc_port, u_r, pw_r, "stop", timeout=2.5)
            for _ in range(15):
                if not is_port_open("127.0.0.1", 8344, timeout=0.25):
                    break
                time.sleep(0.3)
        if (is_port_open("127.0.0.1", 8344, timeout=0.25) or is_port_open("127.0.0.1", 8345, timeout=0.25)) and my_uid > 0 and _has_exec_in_path("sudo"):
            sudo_clean_sh = "pkill -9 -f 'run_p2pool.py|start_scash_p2pool.py' 2>/dev/null || true; fuser -k 8345/tcp 2>/dev/null || true"
            if not _is_scash_qt_running():
                sudo_clean_sh += "; fuser -k 8344/tcp 2>/dev/null || true"
            devnull2 = open(os.devnull, "wb")
            try:
                subprocess.call(["sudo", "-n", "sh", "-c", sudo_clean_sh], stdout=devnull2, stderr=devnull2)
            except Exception:
                pass
            finally:
                devnull2.close()
            time.sleep(0.4)
            is_ci = bool(os.environ.get("CI") or os.environ.get("GITHUB_ACTIONS"))
            is_tty = bool(hasattr(sys.stdin, "isatty") and sys.stdin.isatty() and hasattr(sys.stdout, "isatty") and sys.stdout.isatty())
            if (is_port_open("127.0.0.1", 8344, timeout=0.25) or is_port_open("127.0.0.1", 8345, timeout=0.25)) and is_tty and not is_ci:
                print("[1/3] Port 8344 is held by an older root/sudo session%s." % ((" (PID %s)" % ",".join(str(x) for x in root_p2pool_pids)) if root_p2pool_pids else ""))
                print("      Enter your Linux sudo password once to free port 8344 cleanly:")
                try:
                    subprocess.call(["sudo", "sh", "-c", sudo_clean_sh])
                except Exception:
                    pass
                for _ in range(10):
                    if not is_port_open("127.0.0.1", 8344, timeout=0.25):
                        break
                    time.sleep(0.25)

    if is_port_open("127.0.0.1", 8344, timeout=0.25):
        print("[Notice] Port 8344 is still in use! Check with: sudo ss -tulpn | grep 8344")

def cleanup_stale_p2pool_processes(rpc_port, all_datadirs, conf_user, conf_pass, primary_datadir):
    if platform.system() != "Windows":
        _cleanup_stale_linux_processes(rpc_port, all_datadirs, conf_user, conf_pass)
        return
    try:
        ps_cmd = (
            "Get-Process scashd,xmrigMiner,xmrigDaemon -ErrorAction SilentlyContinue | "
            "Select-Object Id,ProcessName,Path | ConvertTo-Json -Compress"
        )
        CREATE_NO_WINDOW = 0x08000000
        raw = subprocess.check_output(
            ["powershell", "-NoProfile", "-Command", ps_cmd],
            creationflags=CREATE_NO_WINDOW,
        ).decode("utf-8", "replace").strip()
        if not raw:
            return
        parsed = json.loads(raw)
        procs = parsed if isinstance(parsed, list) else [parsed]
        stale_pids = []
        has_stale_scashd = False
        for item in procs:
            if not isinstance(item, dict):
                continue
            pid = item.get("Id")
            pname = (item.get("ProcessName") or "").lower()
            ppath = (item.get("Path") or "").lower()
            if pname in ("xmrigminer", "xmrigdaemon"):
                if "p2pool" in ppath or not ppath:
                    stale_pids.append((pid, pname))
            elif pname == "scashd":
                if ("p2pool" in ppath) or ("\\node\\scashd.exe" in ppath):
                    has_stale_scashd = True
                    stale_pids.append((pid, pname))

        if not has_stale_scashd and any((x.get("ProcessName") or "").lower() == "scashd" for x in procs if isinstance(x, dict)):
            u, pw, ok, info, _ = probe_working_credentials("127.0.0.1", rpc_port, all_datadirs, conf_user, conf_pass)
            if ok and isinstance(info, dict) and int(info.get("blocks", 0)) == 0 and scash_nodes._has_blocks_dir(primary_datadir):
                has_stale_scashd = True
                for item in procs:
                    if isinstance(item, dict) and (item.get("ProcessName") or "").lower() == "scashd":
                        stale_pids.append((item.get("Id"), "scashd"))

        if not stale_pids:
            return

        print("[1/3] Detected leftover background process from previous P2Pool session -- stopping cleanly...")
        if has_stale_scashd:
            u, pw, ok, _, err = probe_working_credentials("127.0.0.1", rpc_port, all_datadirs, conf_user, conf_pass)
            if ok or (err and err.get("code") != -999):
                jsonrpc_call("127.0.0.1", rpc_port, u, pw, "stop", timeout=2.5)
                for _ in range(12):
                    if not is_port_open("127.0.0.1", rpc_port, timeout=0.4):
                        break
                    time.sleep(0.4)

        for pid, _ in stale_pids:
            if pid:
                subprocess.call(
                    ["taskkill", "/F", "/PID", str(pid)],
                    stdout=open(os.devnull, "wb"),
                    stderr=open(os.devnull, "wb"),
                    creationflags=CREATE_NO_WINDOW,
                )
        time.sleep(0.5)
    except Exception:
        pass


def find_scashd_binary(custom_bin=None):
    if custom_bin and os.path.isfile(custom_bin):
        return os.path.abspath(custom_bin)
    is_win = platform.system() == "Windows"
    daemon_names = ["scashd.exe"] if is_win else ["scashd"]
    search_dirs = [
        os.path.join(ROOT_DIR, "node"),
        os.path.join(ROOT_DIR, "bin"),
        ROOT_DIR,
    ]
    if is_win:
        for env_k in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
            base = os.environ.get(env_k, "")
            if base:
                search_dirs.append(os.path.join(base, "Scash", "daemon"))
                search_dirs.append(os.path.join(base, "Scash"))
    else:
        search_dirs.extend([
            os.path.expanduser("~/.local/bin"),
            "/usr/local/bin",
            "/usr/bin",
        ])
    for p in os.environ.get("PATH", "").split(os.pathsep):
        if p:
            search_dirs.append(p)

    for name in daemon_names:
        for d in search_dirs:
            cand = os.path.join(d, name)
            if os.path.isfile(cand):
                return os.path.abspath(cand)
    return None


def _deprioritize_background_process(proc_obj, pin_bg_cores=True):
    """Lowers background node/P2Pool priority and pins to trailing logical threads on 6+ thread CPUs so XMRig L3 scratchpads stay hot."""
    if proc_obj is None:
        return
    pid = getattr(proc_obj, "pid", None)
    if not pid:
        return
    try:
        import multiprocessing
        ncpu = int(multiprocessing.cpu_count() or 0)
    except Exception:
        ncpu = 0
    if platform.system() == "Windows":
        try:
            PROCESS_SET_INFORMATION = 0x0200
            BELOW_NORMAL_PRIORITY_CLASS = 0x00004000
            h_proc = ctypes.windll.kernel32.OpenProcess(PROCESS_SET_INFORMATION, False, int(pid))
            if h_proc:
                try:
                    ctypes.windll.kernel32.SetPriorityClass(h_proc, BELOW_NORMAL_PRIORITY_CLASS)
                    if pin_bg_cores and ncpu >= 6 and ncpu <= 64:
                        mask = (1 << (ncpu - 1)) | (1 << (ncpu - 2))
                        ctypes.windll.kernel32.SetProcessAffinityMask(h_proc, ctypes.c_size_t(mask))
                finally:
                    ctypes.windll.kernel32.CloseHandle(h_proc)
        except Exception:
            pass
    else:
        try:
            if hasattr(os, "setpriority") and hasattr(os, "PRIO_PROCESS"):
                os.setpriority(os.PRIO_PROCESS, int(pid), 10)
        except Exception:
            pass
        try:
            if pin_bg_cores and ncpu >= 6 and hasattr(os, "sched_setaffinity"):
                os.sched_setaffinity(int(pid), set([ncpu - 2, ncpu - 1]))
        except Exception:
            pass


def _lower_win32_process_priority(proc_obj):
    _deprioritize_background_process(proc_obj, pin_bg_cores=True)


def ensure_windows_p2p_firewall_rule(p2p_port=8344):
    """When elevated on Windows, allow inbound TCP/UDP :8344 so P2Pool LAN & mesh peers connect cleanly."""
    if platform.system() != "Windows":
        return
    try:
        if not ctypes.windll.shell32.IsUserAnAdmin():
            return
        CREATE_NO_WINDOW = 0x08000000
        devnull = open(os.devnull, "wb")
        for proto in ("TCP", "UDP"):
            rule_name = "Scash P2Pool P2P %s %d" % (proto, int(p2p_port))
            chk = subprocess.call(
                ["netsh", "advfirewall", "firewall", "show", "rule", "name=%s" % rule_name],
                stdout=devnull,
                stderr=devnull,
                creationflags=CREATE_NO_WINDOW,
            )
            if chk != 0:
                subprocess.call(
                    [
                        "netsh", "advfirewall", "firewall", "add", "rule",
                        "name=%s" % rule_name,
                        "dir=in", "action=allow",
                        "protocol=%s" % proto,
                        "localport=%d" % int(p2p_port),
                        "profile=any",
                    ],
                    stdout=devnull,
                    stderr=devnull,
                    creationflags=CREATE_NO_WINDOW,
                )
    except Exception:
        pass


def _datadir_conf_has_bind(datadir):
    if not datadir:
        return False
    cp = os.path.join(datadir, "scash.conf")
    if not os.path.isfile(cp):
        return False
    try:
        for raw in open(cp, "r").read().splitlines():
            s = raw.strip().lower()
            if s and not s.startswith("#") and (s.startswith("bind=") or s.startswith("whitebind=")):
                return True
    except Exception:
        pass
    return False


def start_bundled_scashd(scashd_bin, datadir, rpc_port=8342, p2p_port=None):
    eff_p2p = int(p2p_port) if p2p_port is not None else 8343
    eff_rpc = int(rpc_port)
    cmd = [
        scashd_bin,
        "-datadir=%s" % datadir,
        "-chain=scash",
        "-server=1",
        "-listen=1",
        "-listenonion=0",
        "-dnsseed=1",
        "-rpcport=%d" % eff_rpc,
        "-rpcbind=127.0.0.1",
        "-rpcallowip=127.0.0.1",
        "-port=%d" % eff_p2p,
        "-par=1",
    ]
    # Pass -bind=0.0.0.0:<eff_p2p> ONLY when scash.conf does not already set bind=
    # (prevents Core 30.4.0 from auto-binding 127.0.0.1:(port+1)=8344 for Tor onion
    # while never triggering CheckBindingConflicts duplicate -bind error!).
    if not _datadir_conf_has_bind(datadir):
        cmd.append("-bind=0.0.0.0:%d" % eff_p2p)
    if os.environ.get("SCASH_CI_OFFLINE_SCASHD") == "1":
        cmd.extend(["-connect=0", "-dnsseed=0"])
    else:
        blk0_sz = 0
        for rel_b in (os.path.join("scash", "blocks", "blk00000.dat"), os.path.join("blocks", "blk00000.dat")):
            bp = os.path.join(datadir, rel_b)
            if os.path.isfile(bp):
                try:
                    blk0_sz = max(blk0_sz, os.path.getsize(bp))
                except Exception:
                    pass
        if blk0_sz < 1048576:
            has_mc = False
            conf_p = os.path.join(datadir, "scash.conf")
            if os.path.isfile(conf_p):
                try:
                    has_mc = "maxconnections=" in open(conf_p, "r").read().lower()
                except Exception:
                    pass
            if not has_mc:
                cmd.append("-maxconnections=2")
            for peer in scash_nodes.DEFAULT_SCASH_ADDNODES[:4]:
                cmd.append("-addnode=%s" % peer)
        else:
            for peer in scash_nodes.DEFAULT_SCASH_ADDNODES[:8]:
                cmd.append("-addnode=%s" % peer)
    if platform.system() != "Windows":
        cmd.append("-daemon=0")
    kwargs = {}
    if platform.system() == "Windows":
        CREATE_NO_WINDOW = 0x08000000
        kwargs["creationflags"] = CREATE_NO_WINDOW
    else:
        preexec = _make_linux_pdeathsig_preexec()
        if preexec is not None:
            kwargs["preexec_fn"] = preexec
    devnull = open(os.devnull, "wb")
    kwargs["stdout"] = devnull
    kwargs["stderr"] = devnull
    proc = subprocess.Popen(cmd, **kwargs)
    assign_popen_to_win32_job(proc)
    return proc


def kick_peer_connections(host, port, user, pw):
    extra_scash_peers = []
    for rel_j in (
        os.path.join("data", "scash", "lan_scash_peers.json"),
        os.path.join("data", "scash", "p2pool_verified_peers.json"),
    ):
        jp = os.path.join(ROOT_DIR, rel_j)
        if os.path.isfile(jp):
            try:
                arr = json.loads(open(jp, "r").read())
                if isinstance(arr, list):
                    for ent in arr[:16]:
                        ip_s = ""
                        if isinstance(ent, dict):
                            ip_s = ascii_safe(ent.get("ip", "")).strip()
                        elif isinstance(ent, (str, type(u""))):
                            ip_s = ascii_safe(ent).strip().split(":")[0]
                        if ip_s and not ip_s.startswith("127."):
                            cand = "%s:8343" % ip_s
                            if cand not in extra_scash_peers:
                                extra_scash_peers.append(cand)
            except Exception:
                pass
    for peer in extra_scash_peers + list(scash_nodes.DEFAULT_SCASH_ADDNODES):
        jsonrpc_call(host, port, user, pw, "addnode", [peer, "add"], timeout=1.5)
        jsonrpc_call(host, port, user, pw, "addnode", [peer, "onetry"], timeout=1.5)


class _ReusableHTTPServer(HTTPServer):
    allow_reuse_address = True


def make_sync_handler(sync_state, ctrl):
    web_static_dir = os.path.join(ROOT_DIR, "web-static")

    class SyncHTTPHandler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            return

        def _send_json(self, obj, code=200):
            data = json.dumps(obj).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "close")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            parsed = urlparse(self.path)
            path = parsed.path
            qs = parse_qs(parsed.query)

            if path == "/":
                self.send_response(302)
                self.send_header("Location", "/static/")
                self.send_header("Connection", "close")
                self.end_headers()
                return

            if path == "/node_sync_status":
                self._send_json(sync_state)
                return

            if path == "/local_stats":
                self._send_json({"syncing": True, "p2pool_ready": False}, code=503)
                return

            if path == "/miner_status":
                st = ctrl.get_status()
                st["node_syncing"] = True
                self._send_json(st)
                return

            if path == "/miner_start":
                w = qs.get("wallet", [None])[0]
                t = qs.get("threads", [None])[0]
                wk = qs.get("worker", [None])[0]
                lp = qs.get("large_pages", [None])[0]
                ctrl.save_wallet_settings(w if w is not None else ctrl.wallet, threads=t, worker=wk, large_pages=lp)
                st = ctrl.get_status()
                st["running"] = False
                st["queued_after_sync"] = True
                st["node_syncing"] = True
                self._send_json(st)
                return

            if path == "/miner_stop":
                self._send_json(ctrl.stop_mining())
                return

            if path == "/nodes_list":
                self._send_json({
                    "addnodes": scash_nodes.DEFAULT_SCASH_ADDNODES,
                    "dns_seeds": scash_nodes.DEFAULT_DNS_SEEDS,
                })
                return

            if path == "/pool_telemetry":
                self._send_json({
                    "ok": True,
                    "syncing": True,
                    "version": "0.4.2",
                    "hashrates": {
                        "local_live_hs": 0.0, "local_10s_hs": 0.0, "local_60s_hs": 0.0, "local_30m_hs": 0.0,
                        "pool_live_hs": 0.0, "pool_10s_hs": 0.0, "pool_60s_hs": 0.0, "pool_30m_hs": 0.0,
                    },
                    "ledger": {
                        "wallet": ctrl.wallet or "",
                        "miner_scash_7d": 0.0, "miner_scash_30d": 0.0, "miner_scash_all_time": 0.0,
                        "miner_blocks_paid": 0, "pool_blocks_7d": 0, "pool_blocks_30d": 0,
                        "pool_blocks_all_time": 0, "pool_scash_all_time": 0.0,
                        "backfill_scanning": True, "recent_blocks": [],
                    },
                    "market": {
                        "ok": False,
                        "weighted_price_usd": None,
                        "block_value_usd": None,
                        "total_liquidity_usd": 0.0,
                        "total_volume_24h_usd": 0.0,
                        "exchanges": [
                            {"key": "ourbit", "name": "Ourbit", "pair": "SCASH/USDT", "price_usd": None, "weight_pct": 0.0, "url": "https://www.ourbit.com/exchange/SCASH_USDT"},
                            {"key": "nonkyc", "name": "NonKYC", "pair": "SCASH/USDT", "price_usd": None, "weight_pct": 0.0, "url": "https://nonkyc.io/market/SCASH_USDT"},
                            {"key": "nestex", "name": "NestEx", "pair": "SCASH/USDT", "price_usd": None, "weight_pct": 0.0, "url": "https://trade.nestex.one/spot/SCASH"},
                        ],
                        "reference_links": [
                            {"name": "Ourbit", "url": "https://www.ourbit.com/exchange/SCASH_USDT"},
                            {"name": "NonKYC", "url": "https://nonkyc.io/market/SCASH_USDT"},
                            {"name": "NestEx", "url": "https://trade.nestex.one/spot/SCASH"},
                            {"name": "CoinGecko", "url": "https://www.coingecko.com/en/coins/satoshi-cash-network"},
                        ],
                    },
                    "explorers": {
                        "active_key": "scash_network",
                        "active_name": "explorer.scash.network",
                        "active_url": "https://explorer.scash.network/",
                        "checked_at": 0,
                        "items": [
                            {"key": "scash_network", "name": "explorer.scash.network", "short": "scash.network", "home_url": "https://explorer.scash.network/", "block_tpl": "https://explorer.scash.network/block/{id}/20/1", "address_tpl": "https://explorer.scash.network/address/{id}/20/1", "online": True},
                            {"key": "scash_tv", "name": "scash.tv", "short": "scash.tv", "home_url": "https://scash.tv/", "block_tpl": "https://scash.tv/block/{id}", "address_tpl": "https://scash.tv/address/{id}", "online": True},
                            {"key": "local_node", "name": "Local Scash Node", "short": "Local Coinbase", "home_url": "/local_explorer", "block_tpl": "/local_explorer?block={id}", "address_tpl": "/local_explorer?address={id}", "online": True},
                        ],
                    },
                })
                return

            if path in ("/explorer_go", "/local_explorer"):
                qtype = (qs.get("type", [None])[0] or ("address" if qs.get("address") else "block")).strip().lower()
                qid = (qs.get("id", [None])[0] or qs.get("block", [None])[0] or qs.get("address", [None])[0] or "").strip()
                if qtype == "address" and qid:
                    qid = qid.split(".")[0]
                    dest_u = "https://explorer.scash.network/address/%s/20/1" % qid
                elif qid and len(qid) == 64:
                    dest_u = "https://explorer.scash.network/block/%s/20/1" % qid
                else:
                    dest_u = "https://explorer.scash.network/"
                self.send_response(302)
                self.send_header("Location", dest_u)
                self.end_headers()
                return

            if path.startswith("/static"):
                rel = path[len("/static"):].lstrip("/") or "index.html"
                fp = os.path.abspath(os.path.join(web_static_dir, rel))
                if fp.startswith(os.path.abspath(web_static_dir)) and os.path.isfile(fp):
                    ext = os.path.splitext(fp)[1].lower()
                    ctype = "text/html; charset=utf-8"
                    if ext == ".js":
                        ctype = "application/javascript"
                    elif ext == ".css":
                        ctype = "text/css"
                    elif ext == ".svg":
                        ctype = "image/svg+xml"
                    elif ext == ".png":
                        ctype = "image/png"
                    elif ext == ".webp":
                        ctype = "image/webp"
                    raw = open(fp, "rb").read()
                    self.send_response(200)
                    self.send_header("Content-Type", ctype)
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("Connection", "close")
                    self.send_header("Content-Length", str(len(raw)))
                    self.end_headers()
                    self.wfile.write(raw)
                    return

            self.send_response(404)
            self.send_header("Connection", "close")
            self.end_headers()

    return SyncHTTPHandler


def main():
    global _WIN_CTRL_HANDLER
    parser = argparse.ArgumentParser(description="One-Click Scash Node + P2Pool + Launcher")
    parser.add_argument("--wallet", default=None, help="Optional scash1... wallet address")
    parser.add_argument("--threads", type=int, default=None, help="CPU threads for local mining")
    parser.add_argument("--peer", action="append", default=[], help="Additional P2Pool peer address (host:8344)")
    parser.add_argument("--scashd-bin", default=None, help="Custom path to scashd binary")
    parser.add_argument("--datadir", default=None, help="Custom Scash Core data directory")
    parser.add_argument("--no-browser", action="store_true", help="Do not auto-open browser")
    parser.add_argument("--no-banner", action="store_true", help="Skip QtKawaii terminal header")
    parser.add_argument("--allow-unsynced", action="store_true", help="Start P2Pool without waiting for Mainnet block sync")
    args, unknown = parser.parse_known_args()

    setup_win32_kill_on_close_job()

    if not args.no_banner:
        print_kawaii_terminal_banner()
        print("")

    ctrl = xmrig_manager.GLOBAL_XMRIG
    if args.wallet:
        ctrl.save_wallet_settings(args.wallet, threads=args.threads)
    elif args.threads:
        ctrl.save_wallet_settings(ctrl.wallet, threads=args.threads)

    primary_datadir = args.datadir or scash_nodes.get_scash_datadir()
    conf_path, rpc_user, rpc_pass, rpc_port = scash_nodes.configure_scash_conf(custom_datadir=primary_datadir)
    print("[1/3] Configured scash.conf with active Scash peers:", ascii_safe(conf_path))

    active_datadir = primary_datadir
    all_datadirs = scash_nodes.get_candidate_datadirs(primary_datadir)
    spawned_proc = [None]
    p2pool_proc = [None]
    active_creds = [rpc_user, rpc_pass, rpc_port]
    shutting_down = [False]

    def _graceful_shutdown_all():
        if shutting_down[0]:
            return
        shutting_down[0] = True
        try:
            _NO_PROXY_OPENER.open("http://127.0.0.1:8345/miner_stop", timeout=0.8).read()
        except Exception:
            pass
        try:
            ctrl.stop_mining()
        except Exception:
            pass
        if p2pool_proc[0] is not None and p2pool_proc[0].poll() is None:
            try:
                p2pool_proc[0].terminate()
            except Exception:
                pass
        if spawned_proc[0] is not None and spawned_proc[0].poll() is None:
            try:
                print("\n[Shutdown] Stopping bundled Scash 2.3.1 node cleanly...")
            except Exception:
                pass
            jsonrpc_call("127.0.0.1", active_creds[2], active_creds[0], active_creds[1], "stop", timeout=2.0)
            for _ in range(15):
                if spawned_proc[0].poll() is not None:
                    break
                time.sleep(0.2)
            if spawned_proc[0].poll() is None:
                try:
                    spawned_proc[0].terminate()
                except Exception:
                    pass

    atexit.register(_graceful_shutdown_all)

    if platform.system() == "Windows":
        try:
            CTRL_HANDLER_FUNC = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_uint32)

            def _win_ctrl_cb(ctrl_type):
                if ctrl_type in (0, 1, 2, 5, 6):
                    _graceful_shutdown_all()
                    if ctrl_type in (2, 5, 6):
                        os._exit(0)
                    return 1
                return 0

            _WIN_CTRL_HANDLER = CTRL_HANDLER_FUNC(_win_ctrl_cb)
            ctypes.windll.kernel32.SetConsoleCtrlHandler(_WIN_CTRL_HANDLER, 1)
        except Exception:
            pass
    else:
        def _posix_sig_handler(signum, frame):
            _graceful_shutdown_all()
            sys.exit(0)

        for sig_name in ("SIGINT", "SIGTERM", "SIGHUP"):
            sig_val = getattr(signal, sig_name, None)
            if sig_val is not None:
                try:
                    signal.signal(sig_val, _posix_sig_handler)
                except Exception:
                    pass

    cleanup_stale_p2pool_processes(rpc_port, all_datadirs, rpc_user, rpc_pass, primary_datadir)

    u, pw, ok, info, err = probe_working_credentials(
        "127.0.0.1", rpc_port, all_datadirs, rpc_user, rpc_pass, rpc_timeout=12.0
    )
    if (not ok) and (not err or err.get("code") == -999) and is_port_open("127.0.0.1", rpc_port, timeout=1.0):
        print("[1/3] Local Scash node on 127.0.0.1:%d is busy verifying headers -- waiting for RPC..." % rpc_port)
        u, pw, ok, info, err = probe_working_credentials(
            "127.0.0.1", rpc_port, all_datadirs, rpc_user, rpc_pass, rpc_timeout=20.0
        )
    need_spawn_scashd = not (ok or (err and err.get("code") != -999))
    if not need_spawn_scashd:
        active_creds[0], active_creds[1] = u, pw
        if is_port_open("127.0.0.1", 8344, timeout=0.25):
            if (not _is_scash_qt_running()) and find_scashd_binary(args.scashd_bin):
                print("[1/3] Local scashd is holding port 8344 (Core 30.4 default 8343+1 onion bind) -- restarting scashd cleanly...")
                jsonrpc_call("127.0.0.1", rpc_port, u, pw, "stop", timeout=3.0)
                for _ in range(30):
                    if (not is_port_open("127.0.0.1", rpc_port, timeout=0.3)) and (not is_port_open("127.0.0.1", 8344, timeout=0.3)):
                        break
                    time.sleep(0.4)
                need_spawn_scashd = True
            else:
                print("[1/3] Notice: Open Scash-Qt Wallet is holding port 8344 (Core 30.4 default 8343+1 onion bind).")
                print("      scash.conf has been updated (bind=0.0.0.0:8343, listenonion=0) -- restart Scash-Qt once to free :8344!")
        if not need_spawn_scashd:
            print("[1/3] Connected to running local Scash node on 127.0.0.1:%d." % rpc_port)
    if need_spawn_scashd:
        scashd_bin = find_scashd_binary(args.scashd_bin)
        if not scashd_bin:
            print("[ERROR] Bundled scashd binary not found and 127.0.0.1:%d is offline." % rpc_port)
            sys.exit(1)

        print("[1/3] Spinning up bundled local Scash 2.3.1 node (%s)..." % ascii_safe(os.path.basename(scashd_bin)))
        proc = start_bundled_scashd(scashd_bin, active_datadir, active_creds[2])
        spawned_proc[0] = proc

        connected = False
        used_fallback = False
        for _ in range(120):
            if shutting_down[0]:
                sys.exit(0)
            if proc.poll() is not None and not used_fallback:
                used_fallback = True
                fallback_dd = os.path.join(ROOT_DIR, "node_data")
                print("[1/3] Notice: %s is currently locked by an open Scash-Qt Wallet window." % ascii_safe(primary_datadir))
                print("      Tip: Restart Scash-Qt Wallet once (or close it before launching P2Pool)")
                print("      to share your existing synced Scash blocks immediately without re-syncing!")
                print("      Spinning up dedicated P2Pool Scash node in:", ascii_safe(fallback_dd))
                active_datadir = fallback_dd
                _, rpc_user, rpc_pass, rpc_port = scash_nodes.configure_scash_conf(custom_datadir=active_datadir)
                active_creds = [rpc_user, rpc_pass, rpc_port]
                proc = start_bundled_scashd(scashd_bin, active_datadir, active_creds[2])
                spawned_proc[0] = proc
                time.sleep(1.5)
            u, pw, ok, info, err = probe_working_credentials(
                "127.0.0.1", active_creds[2], [active_datadir] + all_datadirs, active_creds[0], active_creds[1]
            )
            if ok or (err and err.get("code") != -999):
                active_creds[0], active_creds[1] = u, pw
                connected = True
                break
            time.sleep(0.5)

        if not connected:
            print("[ERROR] Local Scash node did not open RPC port 127.0.0.1:%d." % active_creds[2])
            print("        Check debug.log in:", ascii_safe(active_datadir))
            sys.exit(1)

    ui_url = "http://127.0.0.1:8345/static/"
    browser_opened = [False]

    _, init_bc, _ = jsonrpc_call("127.0.0.1", active_creds[2], active_creds[0], active_creds[1], "getblockchaininfo", timeout=4.0)
    _, init_net, _ = jsonrpc_call("127.0.0.1", active_creds[2], active_creds[0], active_creds[1], "getnetworkinfo", timeout=4.0)
    _, init_peers, _ = jsonrpc_call("127.0.0.1", active_creds[2], active_creds[0], active_creds[1], "getpeerinfo", timeout=4.0)
    already_synced = is_mainnet_node_synced(init_bc, init_net, peer_info=init_peers, allow_unsynced=args.allow_unsynced)
    if already_synced:
        gbt_ok, gbt_res, _ = jsonrpc_call(
            "127.0.0.1", active_creds[2], active_creds[0], active_creds[1],
            "getblocktemplate", [{"mode": "template", "rules": ["segwit"]}], timeout=5.0
        )
        already_synced = bool(gbt_ok and isinstance(gbt_res, dict))

    if not already_synced:
        sync_state = {
            "syncing": True,
            "p2pool_ready": False,
            "blocks": 0,
            "headers": 0,
            "progress_pct": 0.0,
            "connections": 0,
            "datadir": active_datadir,
            "status_text": "Connecting to Scash Mainnet peers on :8343...",
        }
        sync_srv = None
        try:
            sync_srv = _ReusableHTTPServer(("127.0.0.1", 8345), make_sync_handler(sync_state, ctrl))
            srv_thread = threading.Thread(target=sync_srv.serve_forever)
            srv_thread.daemon = True
            srv_thread.start()
            print("[2/3] QtKawaii Sync Dashboard live at:", ui_url)
        except Exception as e:
            print("[2/3] Note: Port 8345 already active:", ascii_safe(e))
        if (not args.no_browser) and (not browser_opened[0]) and is_port_open("127.0.0.1", 8345, timeout=1.0):
            if open_dashboard_browser(ui_url):
                browser_opened[0] = True

        print("      Waiting for local Scash node to finish syncing before starting P2Pool sharechain...")
        last_kick = 0.0
        synced_height = 0
        while not shutting_down[0]:
            u, pw, bc_ok, bc_info, bc_err = probe_working_credentials(
                "127.0.0.1", active_creds[2], [active_datadir] + all_datadirs, active_creds[0], active_creds[1], rpc_timeout=15.0
            )
            active_creds[0], active_creds[1] = u, pw
            _, net_info, _ = jsonrpc_call(
                "127.0.0.1", active_creds[2], u, pw, "getnetworkinfo", timeout=8.0
            )
            peers = int((net_info or {}).get("connections", 0)) if isinstance(net_info, dict) else 0
            subver = ascii_safe((net_info or {}).get("subversion", "/Scash:30.4.0/")) if isinstance(net_info, dict) else "/Scash:30.4.0/"

            if peers == 0 and (time.time() - last_kick) >= 15.0:
                last_kick = time.time()
                t_kick = threading.Thread(target=kick_peer_connections, args=("127.0.0.1", active_creds[2], u, pw))
                t_kick.daemon = True
                t_kick.start()

            if bc_ok and isinstance(bc_info, dict):
                blks = int(bc_info.get("blocks", 0))
                hdrs = int(bc_info.get("headers", 0))
                pct = round((100.0 * blks / hdrs), 1) if hdrs > 0 else 0.0
                if hdrs == 0:
                    dbg_msg, _, _ = _read_scash_debug_log_sync_hint(active_datadir, peers=peers)
                    if dbg_msg:
                        msg = dbg_msg
                    elif peers == 0:
                        msg = "Connecting to Scash Mainnet peers on :8343... (Peers: 0 - discovering network headers)"
                    else:
                        msg = "Connected to %d Scash peer(s) - pre-synchronizing RandomX block headers..." % peers
                elif peers <= 0 and blks >= max(1, hdrs - 1):
                    msg = "Connecting to Scash peers on :8343 to verify latest block tip (#%d, Peers: 0)..." % blks
                else:
                    msg = "Syncing Scash blockchain: %d / %d blocks (%.1f%%) | Peers: %d" % (blks, hdrs, pct, peers)
                peer_info_now = None
                if peers > 0:
                    _, peer_info_now, _ = jsonrpc_call("127.0.0.1", active_creds[2], u, pw, "getpeerinfo", timeout=4.0)
                sync_state.update({
                    "syncing": True,
                    "p2pool_ready": False,
                    "blocks": blks,
                    "headers": hdrs,
                    "progress_pct": pct,
                    "connections": peers,
                    "subversion": subver,
                    "bestblockhash": bc_info.get("bestblockhash", ""),
                    "datadir": active_datadir,
                    "status_text": msg,
                })
                print("      [Scash Node]", ascii_safe(msg))
                if is_mainnet_node_synced(bc_info, net_info, peer_info=peer_info_now, allow_unsynced=args.allow_unsynced):
                    gbt_ok2, gbt_res2, _ = jsonrpc_call(
                        "127.0.0.1", active_creds[2], u, pw,
                        "getblocktemplate", [{"mode": "template", "rules": ["segwit"]}], timeout=5.0
                    )
                    if gbt_ok2 and isinstance(gbt_res2, dict):
                        synced_height = blks
                        break
            else:
                prev_hdrs = int(sync_state.get("headers", 0))
                prev_blks = int(sync_state.get("blocks", 0))
                eff_peers = peers if peers > 0 else int(sync_state.get("connections", 0))
                dbg_msg, _, _ = _read_scash_debug_log_sync_hint(active_datadir, peers=eff_peers)
                raw_warm = (bc_err or {}).get("message", "Starting Scash node...")
                is_rpc_timeout = "timed out" in ascii_safe(raw_warm).lower()
                rpc_alive = is_port_open("127.0.0.1", active_creds[2], timeout=0.8)
                if dbg_msg and rpc_alive:
                    sync_state.update({
                        "syncing": True,
                        "p2pool_ready": False,
                        "connections": eff_peers,
                        "subversion": subver,
                        "datadir": active_datadir,
                        "status_text": dbg_msg,
                    })
                    print("      [Scash Node]", ascii_safe(dbg_msg))
                elif prev_hdrs > 0 and rpc_alive:
                    busy_msg = "Verifying RandomX block headers... (%d / %d blocks, headers: %d | Peers: %d)" % (prev_blks, prev_hdrs, prev_hdrs, eff_peers)
                    sync_state["connections"] = eff_peers
                    sync_state["status_text"] = busy_msg
                    print("      [Scash Node]", busy_msg)
                elif is_rpc_timeout and rpc_alive:
                    if eff_peers > 0:
                        busy_msg = "Verifying initial Scash RandomX block headers from %d peer(s) (CPU busy, first-time presync takes ~3-10 min)..." % eff_peers
                    else:
                        busy_msg = "Initializing Scash 2.3.1 RandomX header verifier..."
                    sync_state.update({
                        "syncing": True,
                        "p2pool_ready": False,
                        "connections": eff_peers,
                        "subversion": subver,
                        "datadir": active_datadir,
                        "status_text": busy_msg,
                    })
                    print("      [Scash Node]", busy_msg)
                else:
                    warm_msg = ascii_safe(raw_warm)
                    sync_state.update({
                        "syncing": True,
                        "p2pool_ready": False,
                        "connections": eff_peers,
                        "datadir": active_datadir,
                        "status_text": "Scash node warming up: %s" % warm_msg,
                    })
                    print("      [Scash Node] Warming up:", warm_msg)

            for _ in range(10):
                if shutting_down[0]:
                    break
                time.sleep(0.5)

        if sync_srv is not None:
            sync_srv.shutdown()
            sync_srv.server_close()
            for _ in range(15):
                if not is_port_open("127.0.0.1", 8345, timeout=0.25):
                    break
                time.sleep(0.2)
        if shutting_down[0]:
            sys.exit(0)
        print("[2/3] Local Scash node is synced at block #%d and serving SegWit block templates!" % synced_height)
    else:
        print("[2/3] Local Scash node is already synced at block #%d!" % int((init_bc or {}).get("blocks", 0)))

    if spawned_proc[0] is not None:
        _deprioritize_background_process(spawned_proc[0], pin_bg_cores=True)

    ctrl._load_saved_wallet()
    # Internal fallback address ONLY for run_p2pool.py's required -a flag if user hasn't saved their own wallet yet
    node_fallback_wallet = ctrl.wallet
    if not node_fallback_wallet:
        from p2pool.bitcoin import bech32_scash as _fb_b32
        _fb_file = os.path.join(ROOT_DIR, "miner", "node_bootstrap_addr.txt")
        if os.path.isfile(_fb_file):
            try:
                node_fallback_wallet = open(_fb_file, "r").read().strip()
            except Exception:
                node_fallback_wallet = ""
        if not (node_fallback_wallet and node_fallback_wallet.startswith("scash1") and len(node_fallback_wallet) >= 40):
            node_fallback_wallet = _fb_b32.encode_scash_address(os.urandom(20), "scash")
            try:
                if not os.path.isdir(os.path.dirname(_fb_file)):
                    os.makedirs(os.path.dirname(_fb_file))
                open(_fb_file, "w").write(node_fallback_wallet + "\n")
            except Exception:
                pass

    def _post_p2pool_ready():
        for _ in range(45):
            if shutting_down[0]:
                return
            if is_port_open("127.0.0.1", 8345):
                if (not args.no_browser) and (not browser_opened[0]):
                    open_dashboard_browser(ui_url)
                    browser_opened[0] = True
                if ctrl.wallet and ctrl.wallet.lower().startswith(("scash1", "tcash1")) and len(ctrl.wallet) >= 26:
                    # Wait for initial P2Pool sharechain download/verification so XMRig doesn't mine genesis-diff stales!
                    last_wait_log = 0.0
                    for _w_idx in range(75):
                        if shutting_down[0]:
                            return
                        try:
                            raw_tel = _NO_PROXY_OPENER.open("http://127.0.0.1:8345/pool_telemetry", timeout=3.0).read()
                            tel_obj = json.loads(raw_tel.decode("utf-8", "replace")) or {}
                            sc_st = tel_obj.get("sharechain_sync") or {}
                            if not sc_st.get("syncing"):
                                break
                            now_lg = time.time()
                            if (now_lg - last_wait_log) >= 5.0:
                                print("[3/3] %s (holding XMRig start so startup shares aren't orphaned)" % ascii_safe(sc_st.get("status_text") or "Syncing P2Pool sharechain..."))
                                last_wait_log = now_lg
                        except Exception:
                            break
                        time.sleep(1.0)
                    try:
                        start_url = "http://127.0.0.1:8345/miner_start?wallet=%s" % ctrl.wallet
                        if getattr(ctrl, "custom_threads", False):
                            start_url += "&threads=%d" % int(ctrl.threads)
                        _NO_PROXY_OPENER.open(start_url, timeout=5.0).read()
                        print("[3/3] Sharechain ready! Auto-started local XMRig worker on 127.0.0.1:8345 for:", ascii_safe(ctrl.wallet))
                    except Exception as e:
                        print("[3/3] Note: Start worker from Web UI (%s)" % ascii_safe(e))
                break
            time.sleep(1.0)

    t_ready = threading.Thread(target=_post_p2pool_ready)
    t_ready.daemon = True
    t_ready.start()

    ensure_windows_p2p_firewall_rule(8344)
    print("[3/3] Launching Scash P2Pool Sharechain Node on :8344 (P2P) & :8345 (Stratum + QtKawaii UI)...")
    # Verify native RandomX PoW engine against Scash Genesis Block #0 before starting P2Pool!
    os.environ["SCASH_REQUIRE_NATIVE_RANDOMX"] = "1"
    from p2pool.bitcoin import scash_randomx as _srx_chk
    import binascii as _b_chk, struct as _st_chk
    _ml0 = _b_chk.unhexlify("2f7b90fafd8247ee73d213d49699fcfe12a37c608f1d9d1c06f10e43cb6426c6")[::-1]
    _gh0 = _st_chk.pack("<I32s32sIII", 1, b"\x00" * 32, _ml0, 1708650456, 0x1e0fffff, 20076863)
    _rxh0, _ = _srx_chk.calculate_scash_hash_and_cm_bytes(_gh0)
    assert _b_chk.hexlify(_rxh0[::-1]).decode("ascii") == "33c450e0152826e3a8948b01464cf9182344a1544b3ddcf6153dd04b62938d01", "RandomX Genesis self-test mismatch!"
    print("[2/3] Verified native RandomX v1.2.1 PoW engine (Genesis hash match OK)!")

    # One-time cleanup on Linux to purge any stale corrupt shares.0 created by older non-static librandomx builds
    if platform.system() != "Windows":
        _scash_share_dir = os.path.join(ROOT_DIR, "data", "scash")
        _rx_ok_flag = os.path.join(_scash_share_dir, "LINUX_RX_VERIFIED_V2.flag")
        if os.path.isdir(_scash_share_dir) and not os.path.isfile(_rx_ok_flag):
            for _sfn in os.listdir(_scash_share_dir):
                if _sfn.startswith("shares.") or _sfn == "addrs":
                    try:
                        os.remove(os.path.join(_scash_share_dir, _sfn))
                    except Exception:
                        pass
        try:
            if not os.path.isdir(_scash_share_dir): os.makedirs(_scash_share_dir)
            open(_rx_ok_flag, "w").write("1\n")
        except Exception:
            pass

    p2pool_env = dict(os.environ)
    p2pool_env["SCASH_REQUIRE_NATIVE_RANDOMX"] = "1"
    p2pool_env["SCASH_ACTIVE_DATADIR"] = _native_str(active_datadir)
    p2pool_env["SCASH_RPC_PORT"] = str(active_creds[2])
    p2pool_env["SCASH_RPC_USER"] = _native_str(active_creds[0])
    p2pool_env["SCASH_RPC_PASS"] = _native_str(active_creds[1])

    p2pool_cmd = [
        sys.executable,
        os.path.join(ROOT_DIR, "run_p2pool.py"),
        "--net", "scash",
        "--disable-upnp",
        "--bitcoind-address", "127.0.0.1",
        "--bitcoind-rpc-port", str(active_creds[2]),
        "--bitcoind-p2p-port", "8343",
        "--give-author", "0",
        "-a", node_fallback_wallet,
    ]
    for peer in args.peer:
        p2pool_cmd.extend(["-n", peer])
    p2pool_cmd.extend(unknown)
    p2pool_cmd.extend([_native_str(active_creds[0]), _native_str(active_creds[1])])

    p2p_kwargs = {"env": p2pool_env}
    if platform.system() != "Windows":
        preexec = _make_linux_pdeathsig_preexec()
        if preexec is not None:
            p2p_kwargs["preexec_fn"] = preexec

    p2pool_proc[0] = subprocess.Popen(p2pool_cmd, **p2p_kwargs)
    assign_popen_to_win32_job(p2pool_proc[0])
    # Never restrict p2pool_proc[0] CPU affinity (child xmrigMiner inherits parent affinity mask!)
    # On Windows, xmrig_manager explicitly passes NORMAL_PRIORITY_CLASS so XMRig overrides BELOW_NORMAL cleanly.
    if platform.system() == "Windows":
        _deprioritize_background_process(p2pool_proc[0], pin_bg_cores=False)

    try:
        while p2pool_proc[0].poll() is None:
            time.sleep(0.4)
        rc = p2pool_proc[0].returncode
    except KeyboardInterrupt:
        _graceful_shutdown_all()
        rc = 0
    finally:
        _graceful_shutdown_all()

    sys.exit(rc if rc is not None else 0)


if __name__ == "__main__":
    main()
