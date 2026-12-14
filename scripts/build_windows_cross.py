import os
import re
import shutil
import subprocess
import urllib.request
import zipfile

os.environ["DEBIAN_FRONTEND"] = "noninteractive"

STAGE = os.environ.get("WIN_STAGE_DIR", "/tmp/win_stage/scash-p2pool-0.4.2")
shutil.rmtree(STAGE, ignore_errors=True)
shutil.copytree(
    ".", STAGE,
    ignore=shutil.ignore_patterns(".git", ".github", "dist", "data", "__pycache__", "*.pyc", "*.pyo"),
)

_apt = ["apt-get"] if hasattr(os, "geteuid") and os.geteuid() == 0 else ["sudo", "apt-get"]
subprocess.check_call(_apt + ["update"])
subprocess.check_call(_apt + [
    "install", "-y", "--no-install-recommends",
    "mingw-w64", "cmake", "make", "git", "curl", "ca-certificates", "p7zip-full",
])

# 1. Bundle Scash Core 30.4.0 Windows binaries (from emoimouto/scash or SCASH_WINDOWS_ZIP)
node_dir = os.path.join(STAGE, "node")
shutil.rmtree(node_dir, ignore_errors=True)
os.makedirs(node_dir, exist_ok=True)
scash_dl = "/tmp/scash_win_dl"
scash_ex = "/tmp/scash_win_ex"
shutil.rmtree(scash_dl, ignore_errors=True)
shutil.rmtree(scash_ex, ignore_errors=True)
os.makedirs(scash_dl, exist_ok=True)
os.makedirs(scash_ex, exist_ok=True)

local_zip = os.environ.get("SCASH_WINDOWS_ZIP", "").strip()
if local_zip and os.path.isfile(local_zip):
    zpath = os.path.join(scash_dl, os.path.basename(local_zip))
    shutil.copy2(local_zip, zpath)
else:
    wurl = os.environ.get(
        "SCASH_WINDOWS_URL",
        "https://github.com/emoimouto/scash/releases/download/scash_v2.3.1-mid-world-core-30.4.0/scash-2.3.1-mid-world-core-30.4.0-win64-setup.zip",
    )
    zpath = os.path.join(scash_dl, os.path.basename(wurl))
    print("[DOWNLOAD]", wurl)
    urllib.request.urlretrieve(wurl, zpath)

with zipfile.ZipFile(zpath, "r") as zf:
    zf.extractall(scash_ex)


def find_file(root_dir, target_lower):
    for r, _, fs in os.walk(root_dir):
        for f in fs:
            if f.lower() == target_lower:
                return r
    return None


daemon_dir = find_file(scash_ex, "scashd.exe")
if not daemon_dir:
    for r, _, fs in os.walk(scash_ex):
        for f in fs:
            if f.lower().endswith(".exe") and "setup" in f.lower():
                subprocess.check_call(["7z", "x", os.path.join(r, f), f"-o{scash_ex}/nsis", "-y"])
                daemon_dir = find_file(scash_ex, "scashd.exe")
                break
assert daemon_dir, "Could not locate scashd.exe in Scash Windows archive!"
for f in os.listdir(daemon_dir):
    if f.lower() in ("scashd.exe", "scash-cli.exe") or f.lower().endswith(".dll"):
        shutil.copy2(os.path.join(daemon_dir, f), os.path.join(node_dir, f))
print("[PASS] Bundled Windows node/:", sorted(os.listdir(node_dir)))

# 2. Cross-compile Start-Scash-P2Pool.exe from cpp/launcher/ (embeds emoimouto + 0.4.2.0 RC)
subprocess.check_call([
    "x86_64-w64-mingw32-windres", "cpp/launcher/win_launcher.rc", "-O", "coff", "-o", "/tmp/win_launcher.res"
])
subprocess.check_call([
    "x86_64-w64-mingw32-g++-posix", "-O2", "-std=c++11",
    "-static", "-static-libgcc", "-static-libstdc++",
    "cpp/launcher/win_launcher.cpp", "/tmp/win_launcher.res",
    "-lshell32", "-o", os.path.join(STAGE, "Start-Scash-P2Pool.exe"),
])
print("[PASS] Cross-compiled Start-Scash-P2Pool.exe")

# 3. Cross-compile randomx.dll from emoimouto/RandomX (scash branch) + randomx_version.rc
rx_src = "/tmp/scash-rx-win"
shutil.rmtree(rx_src, ignore_errors=True)
subprocess.check_call(["git", "clone", "--depth", "1", "-b", "scash", "https://github.com/emoimouto/RandomX.git", rx_src])
if os.path.isfile("cpp/scash_miner_bridge.cpp"):
    shutil.copyfile("cpp/scash_miner_bridge.cpp", rx_src + "/src/scash_miner_bridge.cpp")
shutil.copyfile("cpp/launcher/randomx_version.rc", rx_src + "/src/randomx_version.rc")
cm_path = rx_src + "/CMakeLists.txt"
cm = open(cm_path, encoding="utf-8").read()
if os.path.isfile("cpp/scash_miner_bridge.cpp") and "scash_miner_bridge.cpp" not in cm:
    cm = cm.replace("src/randomx.cpp", "src/randomx.cpp\n    src/scash_miner_bridge.cpp")
cm += "\nenable_language(RC)\ntarget_sources(randomx PRIVATE src/randomx_version.rc)\n"
open(cm_path, "w", encoding="utf-8").write(cm)

subprocess.check_call([
    "cmake", "-S", rx_src, "-B", rx_src + "/build",
    "-DCMAKE_SYSTEM_NAME=Windows",
    "-DCMAKE_SYSTEM_PROCESSOR=x86_64",
    "-DCMAKE_C_FLAGS=-D_WIN32_WINNT=0x0601",
    "-DCMAKE_CXX_FLAGS=-D_WIN32_WINNT=0x0601",
    "-DCMAKE_C_COMPILER=x86_64-w64-mingw32-gcc-posix",
    "-DCMAKE_CXX_COMPILER=x86_64-w64-mingw32-g++-posix",
    "-DCMAKE_RC_COMPILER=x86_64-w64-mingw32-windres",
    "-DCMAKE_BUILD_TYPE=Release",
    "-DBUILD_SHARED_LIBS=ON",
    "-DCMAKE_WINDOWS_EXPORT_ALL_SYMBOLS=ON",
    "-DARCH=default",
    "-DCMAKE_SHARED_LINKER_FLAGS=-static-libgcc -static-libstdc++ -Wl,-Bstatic -lwinpthread -Wl,-Bdynamic -Wl,--export-all-symbols",
])
subprocess.check_call(["cmake", "--build", rx_src + "/build", "--config", "Release", "-j", "4"])
rx_dll = None
for r, _, fs in os.walk(rx_src + "/build"):
    for f in fs:
        if f.lower().endswith(".dll") and "randomx" in f.lower():
            rx_dll = os.path.join(r, f)
            break
assert rx_dll, "Failed to cross-compile randomx.dll!"
shutil.copy2(rx_dll, os.path.join(STAGE, "randomx.dll"))
print("[PASS] Cross-compiled randomx.dll")

# 4. Cross-compile xmrigCC (RX_SCASH + 0% donate + MSR) using xmrig-deps/gcc/x64
deps_src = "/tmp/xmrig-deps-win"
xm_src = "/tmp/xmrigCC-win"
shutil.rmtree(deps_src, ignore_errors=True)
shutil.rmtree(xm_src, ignore_errors=True)
subprocess.check_call(["git", "clone", "--depth", "1", "-b", "v5.0", "https://github.com/xmrig/xmrig-deps.git", deps_src])
subprocess.check_call(["git", "clone", "--depth", "1", "https://github.com/Bendr0id/xmrigCC.git", xm_src])
mingw_inc = set()
for _r, _, _fs in os.walk("/usr/x86_64-w64-mingw32/include"):
    _rel = os.path.relpath(_r, "/usr/x86_64-w64-mingw32/include")
    for _f in _fs:
        mingw_inc.add(_f if _rel == "." else (_rel + "/" + _f).replace("\\", "/"))
for _r, _, _fs in os.walk(xm_src + "/src"):
    for _f in _fs:
        if _f.endswith((".c", ".cc", ".cpp", ".h", ".hpp")):
            _fp = os.path.join(_r, _f)
            _txt = open(_fp, encoding="utf-8", errors="replace").read()
            _ntxt = re.sub(
                r'(#\s*include\s*<)([^>]+)(>)',
                lambda m: m.group(1) + (m.group(2).lower() if m.group(2).lower() in mingw_inc else m.group(2)) + m.group(3),
                _txt,
            )
            if _ntxt != _txt:
                open(_fp, "w", encoding="utf-8").write(_ntxt)

donate_h = xm_src + "/src/donate.h"
if os.path.isfile(donate_h):
    dh = open(donate_h, encoding="utf-8", errors="replace").read()
    dh = re.sub(r"(kDefaultDonateLevel\s*=\s*)\d+", r"\g<1>0", dh)
    dh = re.sub(r"(kMinimumDonateLevel\s*=\s*)\d+", r"\g<1>0", dh)
    open(donate_h, "w", encoding="utf-8").write(dh)

pool_cpp = xm_src + "/src/base/net/stratum/Pool.cpp"
pctxt = open(pool_cpp, encoding="utf-8", errors="replace").read()
pctxt, n_p = re.subn(
    r"\(\s*m_algorithm\.id\(\)\s*==\s*Algorithm::RX_SCASH\s*\)",
    "(m_algorithm.id() == Algorithm::RX_SCASH && isNicehash())",
    pctxt,
)
assert n_p >= 1, "Expected Algorithm::RX_SCASH in Pool.cpp!"
open(pool_cpp, "w", encoding="utf-8").write(pctxt)

subprocess.check_call([
    "cmake", "-S", xm_src, "-B", xm_src + "/build",
    "-DCMAKE_SYSTEM_NAME=Windows",
    "-DCMAKE_SYSTEM_PROCESSOR=x86_64",
    "-DCMAKE_C_FLAGS=-D_WIN32_WINNT=0x0601",
    "-DCMAKE_CXX_FLAGS=-D_WIN32_WINNT=0x0601",
    "-DCMAKE_C_COMPILER=x86_64-w64-mingw32-gcc-posix",
    "-DCMAKE_CXX_COMPILER=x86_64-w64-mingw32-g++-posix",
    "-DCMAKE_RC_COMPILER=x86_64-w64-mingw32-windres",
    "-DXMRIG_DEPS=" + deps_src + "/gcc/x64",
    "-DCMAKE_BUILD_TYPE=Release",
    "-DWITH_MSR=ON", "-DWITH_ASM=ON", "-DWITH_HWLOC=ON",
    "-DWITH_RANDOMX=ON", "-DWITH_KAWPOW=ON", "-DWITH_GHOSTRIDER=ON",
    "-DWITH_OPENCL=OFF", "-DWITH_CUDA=OFF", "-DWITH_NVML=OFF", "-DWITH_ADL=OFF",
])
subprocess.check_call(["cmake", "--build", xm_src + "/build", "--config", "Release", "--target", "xmrigDaemon", "xmrigMiner", "-j", "4"])

miner_dir = os.path.join(STAGE, "miner")
os.makedirs(miner_dir, exist_ok=True)
for r, _, fs in os.walk(xm_src + "/build"):
    for f in fs:
        if f.lower() in ("xmrigdaemon.exe", "xmrigminer.exe"):
            shutil.copy2(os.path.join(r, f), os.path.join(miner_dir, f))
urllib.request.urlretrieve(
    "https://raw.githubusercontent.com/xmrig/xmrig/master/bin/WinRing0/WinRing0x64.sys",
    os.path.join(miner_dir, "WinRing0x64.sys"),
)
open(os.path.join(miner_dir, "XMRIG_SCASH_COMMITMENT_V3.flag"), "w", encoding="utf-8").write("NATIVE_CLIENT=1\n")
print("[PASS] Cross-compiled Windows xmrigCC + WinRing0x64.sys")

# 5. Download fresh official Windows PyPy 2.7 runtime (packages installed natively via WSL interop next)
rt_dir = os.path.join(STAGE, "runtime")
os.makedirs(rt_dir, exist_ok=True)
pypy_zip = "/tmp/pypy27_win64.zip"
urllib.request.urlretrieve("https://downloads.python.org/pypy/pypy2.7-v7.3.17-win64.zip", pypy_zip)
shutil.rmtree("/tmp/pypy_win_ex", ignore_errors=True)
with zipfile.ZipFile(pypy_zip, "r") as zf:
    zf.extractall("/tmp/pypy_win_ex")
sub = os.listdir("/tmp/pypy_win_ex")[0]
shutil.move(os.path.join("/tmp/pypy_win_ex", sub), os.path.join(rt_dir, "pypy2"))
print("[PASS] Staged Windows release at:", STAGE)
