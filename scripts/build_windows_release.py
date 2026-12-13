import base64
import os
import re
import shutil
import subprocess
import urllib.request
import zipfile

repo = os.environ.get("GITHUB_REPOSITORY", "emoimouto/Scash-peer-to-peer-mining-pool")
is_dispatch = os.environ.get("GITHUB_EVENT_NAME") == "workflow_dispatch"

# 1. Bundle official Scash 2.3.1 (Mid-World Core 30.4.0) Windows x64 daemon (scashd.exe + scash-cli.exe) from emoimouto/scash!
os.makedirs("./node", exist_ok=True)
if not os.path.isfile("./node/scashd.exe"):
    dl_dir = "C:/scash_core30_dl"
    ex_dir = "C:/scash_core30_ex"
    shutil.rmtree(dl_dir, ignore_errors=True)
    shutil.rmtree(ex_dir, ignore_errors=True)
    os.makedirs(dl_dir, exist_ok=True)
    os.makedirs(ex_dir, exist_ok=True)

    rc = subprocess.call(
        [
            "gh", "release", "download", "scash_v2.3.1-mid-world-core-30.4.0",
            "--repo", "emoimouto/scash",
            "--pattern", "*win64*",
            "-D", dl_dir,
        ]
    )
    if rc != 0:
        subprocess.check_call(
            [
                "gh", "release", "download",
                "--repo", "emoimouto/scash",
                "--pattern", "*win64*",
                "-D", dl_dir,
            ]
        )

    for fn in os.listdir(dl_dir):
        if fn.lower().endswith(".zip"):
            with zipfile.ZipFile(os.path.join(dl_dir, fn), "r") as zf:
                zf.extractall(ex_dir)

    def _find_scashd(search_root):
        for r, _, fs in os.walk(search_root):
            for f in fs:
                if f.lower() == "scashd.exe":
                    return r
        return None

    daemon_dir = _find_scashd(ex_dir)

    if not daemon_dir:
        exes = []
        for search_d in (dl_dir, ex_dir):
            for r, _, fs in os.walk(search_d):
                for f in fs:
                    if f.lower().endswith(".exe") and "setup" in f.lower():
                        exes.append(os.path.join(r, f))
        if exes:
            setup_exe = exes[0]
            seven_z = "C:/Program Files/7-Zip/7z.exe" if os.path.isfile("C:/Program Files/7-Zip/7z.exe") else "7z"
            subprocess.call([seven_z, "x", setup_exe, "-o" + ex_dir + "/nsis7z", "-y"])
            daemon_dir = _find_scashd(ex_dir)
            if not daemon_dir:
                nsis_inst = "C:\\scash_core30_inst"
                shutil.rmtree(nsis_inst, ignore_errors=True)
                subprocess.check_call([setup_exe, "/S", "/D=" + nsis_inst])
                daemon_dir = _find_scashd(nsis_inst)

    if not daemon_dir:
        raise SystemExit("Could not locate scashd.exe in emoimouto/scash Core 30.4.0 release assets!")

    for fn in os.listdir(daemon_dir):
        fl = fn.lower()
        if fl in ("scashd.exe", "scash-cli.exe") or fl.endswith(".dll"):
            shutil.copy2(os.path.join(daemon_dir, fn), os.path.join("./node", fn))

    shutil.rmtree(dl_dir, ignore_errors=True)
    shutil.rmtree(ex_dir, ignore_errors=True)

ver_out = subprocess.check_output(["./node/scashd.exe", "--version"]).decode("utf-8", "replace")
print("[PASS] Bundled Windows Scash Core 30.4.0 node verified:", ver_out.splitlines()[0])

# 2. Compile native Start-Scash-P2Pool.exe with VERSIONINFO CompanyName = magicalgirlsunite + UAC Auto-Elevation
launcher_build = "../launcher-build"
shutil.rmtree(launcher_build, ignore_errors=True)
subprocess.check_call(["cmake", "-S", "cpp/launcher", "-B", launcher_build, "-A", "x64"])
subprocess.check_call(["cmake", "--build", launcher_build, "--config", "Release"])

found_exe = None
for root, _, files in os.walk(launcher_build):
    for fn in files:
        if fn.lower() == "start-scash-p2pool.exe":
            found_exe = os.path.join(root, fn)
            break
if not found_exe:
    raise SystemExit("Failed to locate compiled Start-Scash-P2Pool.exe")
shutil.copy2(found_exe, "./Start-Scash-P2Pool.exe")

# 3. Reuse verified randomx.dll (magicalgirlsunite) & PyPy 2.7; compile xmrigCC fresh with -DWITH_MSR=ON + WinRing0x64.sys!
reused_rx_pypy = False
reused_miner = False
if True:
    for tag in ("v0.4.2", "v0.3.10", "v0.3.9", "v0.3.8", "v0.3.7", "v0.3.6", "v0.3.5", "v0.3.4", "v0.3.3", "v0.3.2", "v0.3.1", "v0.3.0", "v0.2.0", "v0.2.0-beta.8", "v0.2.0-beta.7", "v0.2.0-beta.6"):
        dl_dir = "C:/s_dl_" + tag.replace(".", "_")
        shutil.rmtree(dl_dir, ignore_errors=True)
        os.makedirs(dl_dir, exist_ok=True)
        rc = subprocess.call(
            [
                "gh", "release", "download", tag,
                "--pattern", "scash-p2pool-*-win64.zip",
                "--repo", repo, "-D", dl_dir,
            ]
        )
        if rc != 0:
            rc = subprocess.call(
                [
                    "gh", "release", "download", tag,
                    "--pattern", "Scash-P2Pool-*-Windows-x64.zip",
                    "--repo", repo, "-D", dl_dir,
                ]
            )
        if rc == 0:
            zips = [
                os.path.join(dl_dir, f)
                for f in os.listdir(dl_dir)
                if f.endswith(("-win64.zip", "-Windows-x64.zip")) and "nodeonly" not in f.lower()
            ]
            if zips:
                ex_dir = dl_dir + "/x"
                os.makedirs(ex_dir, exist_ok=True)
                with zipfile.ZipFile(zips[0], "r") as zf:
                    zf.extractall(ex_dir)
                roots = [os.path.join(ex_dir, d) for d in os.listdir(ex_dir)]
                src_root = roots[0] if roots else ex_dir
                rx_dll = os.path.join(src_root, "randomx.dll")
                m_dir = os.path.join(src_root, "miner")
                rt_dir = os.path.join(src_root, "runtime", "pypy2")
                if os.path.exists(rx_dll) and os.path.exists(os.path.join(rt_dir, "pypy.exe")):
                    shutil.copy2(rx_dll, "./randomx.dll")
                    os.makedirs("./runtime", exist_ok=True)
                    if os.path.exists("./runtime/pypy2"):
                        shutil.rmtree("./runtime/pypy2", ignore_errors=True)
                    shutil.copytree(rt_dir, "./runtime/pypy2")
                    reused_rx_pypy = True
                    print("[FAST-REUSE] Reused verified randomx.dll and PyPy 2.7 from", tag)
                    if (
                        tag in ("v0.4.2", "v0.3.10", "v0.3.9", "v0.3.8", "v0.3.7", "v0.3.6", "v0.3.5", "v0.3.4", "v0.3.3", "v0.3.2", "v0.3.1", "v0.3.0", "v0.2.0", "v0.2.0-beta.8", "v0.2.0-beta.7", "v0.2.0-beta.6")
                        and os.path.isfile(os.path.join(m_dir, "XMRIG_SCASH_COMMITMENT_V3.flag"))
                        and os.path.isfile(os.path.join(m_dir, "WinRing0x64.sys"))
                        and os.path.isfile(os.path.join(m_dir, "xmrigDaemon.exe"))
                        and os.path.isfile(os.path.join(m_dir, "xmrigMiner.exe"))
                    ):
                        os.makedirs("./miner", exist_ok=True)
                        for fn in ("xmrigDaemon.exe", "xmrigMiner.exe", "WinRing0x64.sys", "XMRIG_SCASH_COMMITMENT_V3.flag"):
                            shutil.copy2(os.path.join(m_dir, fn), os.path.join("./miner", fn))
                        reused_miner = True
                        print("[FAST-REUSE] Reused MSR-enabled xmrigCC + WinRing0x64.sys from", tag)
                    shutil.rmtree(dl_dir, ignore_errors=True)
                    break
        shutil.rmtree(dl_dir, ignore_errors=True)

if not reused_rx_pypy:
    rx_src = "../scash-rx"
    shutil.rmtree(rx_src, ignore_errors=True)
    subprocess.check_call(
        ["git", "clone", "--depth", "1", "-b", "scash", "https://github.com/emoimouto/RandomX.git", rx_src]
    )
    shutil.copyfile("cpp/scash_miner_bridge.cpp", rx_src + "/src/scash_miner_bridge.cpp")
    shutil.copyfile("cpp/launcher/randomx_version.rc", rx_src + "/src/randomx_version.rc")
    cm_path = rx_src + "/CMakeLists.txt"
    cm = open(cm_path, encoding="utf-8").read()
    if "scash_miner_bridge.cpp" not in cm:
        cm = cm.replace("src/randomx.cpp", "src/randomx.cpp\n    src/scash_miner_bridge.cpp")
        cm += (
            "\nenable_language(RC)\n"
            "target_sources(randomx PRIVATE src/randomx_version.rc)\n"
            "find_package(Threads REQUIRED)\n"
            "target_link_libraries(randomx PUBLIC Threads::Threads)\n"
        )
        open(cm_path, "w", encoding="utf-8").write(cm)
    subprocess.check_call(
        [
            "cmake", "-S", rx_src, "-B", rx_src + "/build", "-A", "x64",
            "-DBUILD_SHARED_LIBS=ON", "-DCMAKE_WINDOWS_EXPORT_ALL_SYMBOLS=ON", "-DARCH=default",
        ]
    )
    subprocess.check_call(["cmake", "--build", rx_src + "/build", "--config", "Release", "--parallel", "4"])
    for root, _, files in os.walk(rx_src + "/build"):
        for fn in files:
            if fn.lower().endswith(".dll") and "randomx" in fn.lower():
                shutil.copy2(os.path.join(root, fn), "./randomx.dll")
                break

    os.makedirs("runtime", exist_ok=True)
    if os.path.exists("runtime/pypy2"):
        shutil.rmtree("runtime/pypy2", ignore_errors=True)
    pypy_url = "https://downloads.python.org/pypy/pypy2.7-v7.3.17-win64.zip"
    urllib.request.urlretrieve(pypy_url, "runtime/pypy_dl.zip")
    os.makedirs("runtime/_extract", exist_ok=True)
    with zipfile.ZipFile("runtime/pypy_dl.zip", "r") as zf:
        zf.extractall("runtime/_extract")
    subdirs = [os.path.join("runtime/_extract", d) for d in os.listdir("runtime/_extract")]
    shutil.move(subdirs[0], "runtime/pypy2")
    shutil.rmtree("runtime/_extract", ignore_errors=True)
    os.remove("runtime/pypy_dl.zip")
    pypy_bin = os.path.abspath("runtime/pypy2/pypy.exe")
    subprocess.check_call([pypy_bin, "-m", "ensurepip"])
    subprocess.check_call(
        [pypy_bin, "-m", "pip", "install", "--no-warn-script-location", "setuptools<45", "wheel<0.38", "typing==3.10.0.0", "incremental==21.3.0", "constantly==15.1.0"]
    )
    subprocess.check_call(
        [
            pypy_bin, "-m", "pip", "install", "--no-warn-script-location", "--no-build-isolation",
            "six==1.16.0", "attrs==21.4.0", "Automat==20.2.0", "idna==2.10",
            "hyperlink==20.0.1", "PyHamcrest==1.10.1", "zope.interface==5.5.2",
            "Twisted==20.3.0", "certifi==2021.10.8",
        ]
    )


def _slim_pypy_runtime(rt_root="./runtime/pypy2"):
    """Strips ~6,200 unused tcl/tzdata (Glace_Bay), test, idlelib, pip/wheel/setuptools, and duplicate .pyc files!"""
    if not os.path.isdir(rt_root):
        return
    before_n = sum(len(fs) for _, _, fs in os.walk(rt_root))

    for rel_dir in (
        "tcl", "tk", "include",
        "lib_pypy/_tkinter", "lib_pypy/pypy_test",
        "lib-python/2.7/test", "lib-python/2.7/idlelib", "lib-python/2.7/lib-tk",
        "lib-python/2.7/ensurepip", "lib-python/2.7/lib2to3", "lib-python/2.7/pydoc_data",
        "lib-python/2.7/msilib", "lib-python/2.7/turtledemo", "lib-python/2.7/bsddb", "lib-python/2.7/hotshot",
        "lib-python/2.7/plat-mac", "lib-python/2.7/plat-irix5", "lib-python/2.7/plat-irix6",
        "lib-python/2.7/plat-sunos5", "lib-python/2.7/plat-riscos", "lib-python/2.7/plat-os2emx",
        "lib-python/2.7/plat-beos5", "lib-python/2.7/plat-atheos", "lib-python/2.7/plat-aix4",
        "lib-python/2.7/plat-next3", "lib-python/2.7/plat-unixware7",
        "lib-python/2.7/bsddb/test", "lib-python/2.7/ctypes/test", "lib-python/2.7/distutils/tests",
        "lib-python/2.7/email/test", "lib-python/2.7/json/tests", "lib-python/2.7/sqlite3/test",
        "lib-python/2.7/unittest/test",
    ):
        p = os.path.join(rt_root, rel_dir)
        if os.path.exists(p):
            shutil.rmtree(p, ignore_errors=True)

    for fn in os.listdir(rt_root):
        fl = fn.lower()
        if fl.startswith(("tcl8", "tk8")) and fl.endswith((".dll", ".so", ".lib")):
            try:
                os.remove(os.path.join(rt_root, fn))
            except Exception:
                pass

    for sp_rel in ("site-packages", "lib/pypy2.7/site-packages"):
        sp_dir = os.path.join(rt_root, sp_rel)
        if not os.path.isdir(sp_dir):
            continue
        for entry in os.listdir(sp_dir):
            el = entry.lower()
            if el.startswith("pkg_resources"):
                continue
            if el in ("pip", "wheel", "setuptools", "easy_install.py", "easy_install.pyc") or el.startswith(
                ("pip-", "wheel-", "setuptools-")
            ):
                ep = os.path.join(sp_dir, entry)
                if os.path.isdir(ep):
                    shutil.rmtree(ep, ignore_errors=True)
                else:
                    try:
                        os.remove(ep)
                    except Exception:
                        pass

        for r, ds, fs in os.walk(sp_dir, topdown=False):
            bn = os.path.basename(r).lower()
            rel_sp = os.path.relpath(r, sp_dir).replace("\\", "/")
            if rel_sp == "twisted/test":
                for f in fs:
                    if f not in ("__init__.py", "proto_helpers.py"):
                        try:
                            os.remove(os.path.join(r, f))
                        except Exception:
                            pass
                for d in ds:
                    shutil.rmtree(os.path.join(r, d), ignore_errors=True)
            elif bn in ("test", "tests") and not rel_sp.startswith("pkg_resources"):
                shutil.rmtree(r, ignore_errors=True)

    for r, ds, fs in os.walk(rt_root, topdown=False):
        for d in ds:
            if d == "__pycache__":
                shutil.rmtree(os.path.join(r, d), ignore_errors=True)
        for f in fs:
            if f.endswith((".pyc", ".pyo", ".pdb")):
                fp = os.path.join(r, f)
                if f.endswith((".pyc", ".pyo")) and not os.path.isfile(os.path.splitext(fp)[0] + ".py"):
                    continue
                try:
                    os.remove(fp)
                except Exception:
                    pass

    after_n = sum(len(fs) for _, _, fs in os.walk(rt_root))
    print(f"[SLIM-PYPY] Pruned {rt_root} from {before_n} -> {after_n} files!")

_slim_pypy_runtime("./runtime/pypy2")

if not reused_miner:
    shutil.rmtree("../xmrig-deps", ignore_errors=True)
    subprocess.check_call(["git", "clone", "--depth", "1", "https://github.com/xmrig/xmrig-deps.git", "../xmrig-deps"])
    deps_dir = None
    for cand in ("../xmrig-deps/msvc2022/x64", "../xmrig-deps/msvc2019/x64"):
        if os.path.isdir(cand):
            deps_dir = os.path.abspath(cand).replace("\\", "/")
            break
    built_xmrig_ok = False
    for xm_repo_url in ("https://github.com/Bendr0id/xmrigCC.git",):
        try:
            shutil.rmtree("../xmrigCC", ignore_errors=True)
            subprocess.check_call(["git", "clone", "--depth", "1", xm_repo_url, "../xmrigCC"])
            donate_h = "../xmrigCC/src/donate.h"
            if os.path.isfile(donate_h):
                dh_txt = open(donate_h, encoding="utf-8", errors="replace").read()
                dh_txt = re.sub(r"(kDefaultDonateLevel\s*=\s*)\d+", r"\g<1>0", dh_txt)
                dh_txt = re.sub(r"(kMinimumDonateLevel\s*=\s*)\d+", r"\g<1>0", dh_txt)
                open(donate_h, "w", encoding="utf-8").write(dh_txt)
            pool_cpp = os.path.join("../xmrigCC", "src/base/net/stratum/Pool.cpp")
            assert os.path.isfile(pool_cpp), "Missing Pool.cpp in cloned xmrigCC!"
            pctxt = open(pool_cpp, encoding="utf-8", errors="replace").read()
            pctxt, n_p = re.subn(
                r"\(\s*m_algorithm\.id\(\)\s*==\s*Algorithm::RX_SCASH\s*\)",
                "(m_algorithm.id() == Algorithm::RX_SCASH && isNicehash())",
                pctxt,
            )
            assert n_p >= 1, "Expected m_algorithm.id() == Algorithm::RX_SCASH in Pool.cpp!"
            open(pool_cpp, "w", encoding="utf-8").write(pctxt)
            print("[PATCHED] Building RX_SCASH native XMRig from:", xm_repo_url)
            subprocess.check_call(
                [
                    "cmake", "-S", "../xmrigCC", "-B", "../xmrigCC/build", "-A", "x64",
                    "-DXMRIG_DEPS=" + deps_dir, "-DCMAKE_BUILD_TYPE=Release",
                    "-DWITH_MSR=ON", "-DWITH_ASM=ON", "-DWITH_HWLOC=ON", "-DWITH_RANDOMX=ON", "-DWITH_KAWPOW=ON",
                    "-DWITH_GHOSTRIDER=ON", "-DWITH_OPENCL=OFF", "-DWITH_CUDA=OFF",
                    "-DWITH_NVML=OFF", "-DWITH_ADL=OFF",
                ]
            )
            subprocess.check_call(["cmake", "--build", "../xmrigCC/build", "--config", "Release", "--parallel", "4"])
            built_xmrig_ok = True
            break
        except Exception as _xm_err:
            print("[WARN] Primary xmrigCC build fallback triggered:", _xm_err)
    assert built_xmrig_ok, "Failed to compile xmrigCC on Windows!"
    os.makedirs("./miner", exist_ok=True)
    for search_root in ("../xmrigCC/build", "../xmrigCC"):
        for root, _, files in os.walk(search_root):
            for fn in files:
                fl = fn.lower()
                if fl in ("xmrigminer.exe", "xmrigdaemon.exe") and search_root == "../xmrigCC/build":
                    shutil.copy2(os.path.join(root, fn), os.path.join("./miner", fn))
                elif fl == "winring0x64.sys":
                    shutil.copy2(os.path.join(root, fn), "./miner/WinRing0x64.sys")

    if not os.path.isfile("./miner/WinRing0x64.sys"):
        urllib.request.urlretrieve(
            "https://raw.githubusercontent.com/xmrig/xmrig/master/bin/WinRing0/WinRing0x64.sys",
            "./miner/WinRing0x64.sys",
        )
    open("./miner/XMRIG_SCASH_COMMITMENT_V3.flag", "w", encoding="utf-8").write("NATIVE_CLIENT=1\n")

assert os.path.isfile("./miner/xmrigDaemon.exe"), "Missing ./miner/xmrigDaemon.exe!"
assert os.path.isfile("./miner/xmrigMiner.exe"), "Missing ./miner/xmrigMiner.exe!"
assert os.path.isfile("./miner/WinRing0x64.sys") and os.path.getsize("./miner/WinRing0x64.sys") > 5000, "Missing or empty ./miner/WinRing0x64.sys!"
print("[PASS] Verified ./miner/xmrigDaemon.exe, ./miner/xmrigMiner.exe (WITH_MSR=ON), and ./miner/WinRing0x64.sys (" + str(os.path.getsize("./miner/WinRing0x64.sys")) + " bytes)")

pfx_b64 = os.environ.get("WINDOWS_PFX_BASE64", "").strip()
if pfx_b64:
    pfx_path = "../codesign_cert.pfx"
    with open(pfx_path, "wb") as pf:
        pf.write(base64.b64decode(pfx_b64))
    pfx_pass = os.environ.get("WINDOWS_PFX_PASSWORD", "")
    sign_cmd = ["signtool", "sign", "/f", pfx_path, "/fd", "SHA256", "/tr", "http://timestamp.digicert.com", "/td", "SHA256"]
    if pfx_pass:
        sign_cmd.extend(["/p", pfx_pass])
    sign_cmd.extend(["./Start-Scash-P2Pool.exe", "./randomx.dll"])
    subprocess.check_call(sign_cmd)
    os.remove(pfx_path)

# 4. Verify VERSIONINFO CompanyName == magicalgirlsunite + Unit Suite + REAL Scash Core 30.4.0 + P2Pool + xmrigDaemon (MSR=ON) Integration!
ps_verify = (
    "$c1 = (Get-Item '.\\Start-Scash-P2Pool.exe').VersionInfo.CompanyName; "
    "$c2 = (Get-Item '.\\randomx.dll').VersionInfo.CompanyName; "
    "Write-Host 'Start-Scash-P2Pool.exe CompanyName:' $c1; "
    "Write-Host 'randomx.dll CompanyName:' $c2; "
    "if ($c1 -ne 'magicalgirlsunite' -or $c2 -ne 'magicalgirlsunite') { exit 1 }"
)
subprocess.check_call(["powershell", "-NoProfile", "-Command", ps_verify])
subprocess.check_call(["./Start-Scash-P2Pool.exe", "--self-test"])
subprocess.check_call(["./miner/xmrigDaemon.exe", "--version"])
subprocess.check_call(["./miner/xmrigMiner.exe", "--version"])
subprocess.check_call(["python", "tests/test_scash_p2pool_stack.py"])
subprocess.check_call(["python", "tests/test_live_integration.py"])
for _tf in ("./miner/wallet_config.json", "./miner/config.json", "./miner/node_bootstrap_addr.txt", "./miner/p2pool_blocks_ledger.json"):
    if os.path.exists(_tf):
        os.remove(_tf)
_slim_pypy_runtime("./runtime/pypy2")
for _pr, _pds, _pfs in os.walk("."):
    for _pfn in _pfs:
        if _pfn.endswith((".pyc", ".pyo")):
            _fp = os.path.join(_pr, _pfn)
            if "runtime" in _pr.replace("\\", "/").split("/") and not os.path.isfile(os.path.splitext(_fp)[0] + ".py"):
                continue
            os.remove(_fp)

# 5. Build BOTH Full Windows x64 Zip (includes xmrigDaemon.exe + xmrigMiner.exe + WinRing0x64.sys) AND NodeOnly Windows x64 Zip!
os.makedirs("dist", exist_ok=True)
full_zip_path = "dist/scash-p2pool-0.4.2-win64.zip"
node_zip_path = "dist/scash-p2pool-0.4.2-win64-nodeonly.zip"

with zipfile.ZipFile(full_zip_path, "w", zipfile.ZIP_DEFLATED) as zf_full, zipfile.ZipFile(
    node_zip_path, "w", zipfile.ZIP_DEFLATED
) as zf_node:
    for r, _, fs in os.walk("."):
        parts = r.replace("\\", "/").split("/")
        if ".git" in parts or "dist" in parts:
            continue
        for fn in fs:
            full_p = os.path.join(r, fn)
            rel_p = os.path.relpath(full_p, ".")
            arc_full = os.path.join("scash-p2pool-0.4.2", rel_p)
            zf_full.write(full_p, arc_full)
            is_miner_bin = ("miner" in parts) and fn.lower().endswith((".exe", ".sys", ".flag"))
            if not is_miner_bin:
                arc_node = os.path.join("scash-p2pool-0.4.2-nodeonly", rel_p)
                zf_node.write(full_p, arc_node)
    zf_node.writestr(
        "scash-p2pool-0.4.2-nodeonly/miner/README-NODEONLY.txt",
        "Scash P2Pool - NodeOnly Edition (Publisher: magicalgirlsunite)\r\n"
        "===============================================================\r\n\r\n"
        "This NodeOnly package includes the Scash 2.3.1 (Core 30.4.0) blockchain node,\r\n"
        "P2Pool sharechain node, and QtKawaii Web Dashboard, WITHOUT the built-in\r\n"
        "CPU miner files (xmrigDaemon.exe, xmrigMiner.exe, and WinRing0x64.sys).\r\n\r\n"
        "- Want effortless 1-click CPU mining included? Download the regular\r\n"
        "  scash-p2pool-0.4.2-win64.zip package instead!\r\n"
        "- Want to use your own separate mining program with this NodeOnly package?\r\n"
        "  Point your miner at: stratum+tcp://127.0.0.1:8345\r\n"
        "  Username: your scash1... wallet address   |   Password: x\r\n",
    )

print("[PASS] Built BOTH Windows v0.4.2 packages:", full_zip_path, "(with MSR + WinRing0x64.sys) and", node_zip_path)

with zipfile.ZipFile(full_zip_path, "r") as _zchk:
    _names = _zchk.namelist()
    print("[PASS] Slimmed Windows zip total entries:", len(_names))
    assert len(_names) < 2500, f"Expected slimmed Windows zip (<2500 entries, down from 7122), got {len(_names)}!"
    assert not any("Glace_Bay" in nm or "/tcl/" in nm.replace("\\", "/") for nm in _names), "Unused tcl/tzdata leaked into zip!"
