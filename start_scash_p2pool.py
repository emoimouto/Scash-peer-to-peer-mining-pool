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
| [Scash] Scash P2Pool - peer2peer-pool (QtKawaii v0.4.2)          Core 30.4.0 |
| [ > Overview ]  [ Stratum :8345 ]  [ P2Pool :8344 ]  [ Scash RPC :8342 ]     |
+------------------------------------------------------------------------------+
|  * SCASH PEER-TO-PEER MINING POOL (Sovereign Node + Sharechain + CPU Miner)  |
|  +------------------------------------------------------------------------+  |
|  | Core  : Scash 2.3.1 (Core 30.4.0)   | UI   : http://127.0.0.1:8345/    |  |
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
            fh.seek(max(0, sz - 24576), 0)
            tail_txt = fh.read().decode("utf-8", "replace")
        finally:
            fh.close()
        lines = tail_txt.splitlines()
        for ln in reversed(lines):
            m_pre = _PRESYNC_RE.search(ln)
            if m_pre:
                kind = m_pre.group(1)
                h_int = int(m_pre.group(2))
                pct_f = float(m_pre.group(3))
                h_fmt = "{:,}".format(h_int)
                stage_lbl = "Pre-synchronizing" if kind.startswith("Pre-") else "Synchronizing"
                peer_sfx = (" | Peers: %d" % int(peers)) if int(peers) > 0 else ""
                return (
                    "%s Scash RandomX block headers: height %s (~%.1f%%)%s" % (stage_lbl, h_fmt, pct_f, peer_sfx),
                    h_int,
                    pct_f,
                )
            m_tip = _UPDATETIP_RE.search(ln)
            if m_tip:
                h_int = int(m_tip.group(1))
                peer_sfx = (" | Peers: %d" % int(peers)) if int(peers) > 0 else ""
                return (
                    "Validating Scash blocks at height %s...%s" % ("{:,}".format(h_int), peer_sfx),
                    h_int,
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
                print("\n[Shutdown] Stopping bundled Scash Core 30.4 node cleanly...")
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

        print("[1/3] Spinning up bundled local Scash Core 30.4 node (%s)..." % ascii_safe(os.path.basename(scashd_bin)))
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
                        busy_msg = "Initializing Scash Core 30.4 RandomX header verifier..."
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
