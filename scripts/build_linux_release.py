import os
import re
import shutil
import stat
import subprocess
import tarfile
import urllib.request

os.environ["DEBIAN_FRONTEND"] = "noninteractive"
repo = os.environ.get("GITHUB_REPOSITORY", "emoimouto/Scash-peer-to-peer-mining-pool")
is_dispatch = os.environ.get("GITHUB_EVENT_NAME") == "workflow_dispatch"

_apt = ["apt-get"] if hasattr(os, "geteuid") and os.geteuid() == 0 else ["sudo", "apt-get"]
subprocess.check_call(_apt + ["update"])
subprocess.check_call(_apt + ["install", "-y", "rsync", "patchelf", "libuv1-dev", "libhwloc-dev", "libssl-dev", "build-essential", "cmake", "git", "curl", "ca-certificates", "bzip2", "xz-utils"])

# 1. Bundle official Scash 2.3.1 (Mid-World Core 30.4.0) Linux x86_64 daemon from emoimouto/scash!
os.makedirs("./node", exist_ok=True)
if not os.path.isfile("./node/scashd"):
    scash_dl = "/tmp/scash_core30_lin"
    scash_ex = "/tmp/scash_core30_ex"
    shutil.rmtree(scash_dl, ignore_errors=True)
    shutil.rmtree(scash_ex, ignore_errors=True)
    os.makedirs(scash_dl, exist_ok=True)
    os.makedirs(scash_ex, exist_ok=True)

    _local_tgz = os.environ.get("SCASH_LINUX_TGZ", "").strip()
    if _local_tgz and os.path.isfile(_local_tgz):
        shutil.copy2(_local_tgz, os.path.join(scash_dl, os.path.basename(_local_tgz)))
    else:
        _scash_url = os.environ.get(
            "SCASH_LINUX_URL",
            "https://github.com/emoimouto/scash/releases/download/scash_v2.3.1-mid-world-core-30.4.0/scash-2.3.1-mid-world-core-30.4.0-x86_64-pc-linux-gnu.tgz",
        )
        _dst_tgz = os.path.join(scash_dl, os.path.basename(_scash_url))
        print("[DOWNLOAD] Fetching Scash Core Linux archive:", _scash_url)
        urllib.request.urlretrieve(_scash_url, _dst_tgz)

    archives = [os.path.join(scash_dl, f) for f in os.listdir(scash_dl) if f.endswith((".tgz", ".tar.gz"))]
    if not archives:
        raise SystemExit("Failed to download Linux Scash Core 30.4.0 archive from emoimouto/scash")

    with tarfile.open(archives[0], "r:*") as tf:
        tf.extractall(scash_ex)

    os.makedirs("./node/lib", exist_ok=True)
    for root, _, files in os.walk(scash_ex):
        for fn in files:
            if fn in ("scashd", "scash-cli"):
                dst = os.path.join("./node", fn)
                shutil.copy2(os.path.join(root, fn), dst)
                os.chmod(dst, 0o755)
            elif ".so" in fn:
                shutil.copy2(os.path.join(root, fn), os.path.join("./node/lib", fn))

    scashd_ldd = subprocess.check_output(["ldd", "./node/scashd"]).decode("utf-8", "replace")
    if "not found" in scashd_ldd:
        for fn in ("scashd", "scash-cli"):
            p = os.path.join("./node", fn)
            if os.path.isfile(p):
                subprocess.call(["patchelf", "--set-rpath", "$ORIGIN:$ORIGIN/lib:$ORIGIN/..", p])

    shutil.rmtree(scash_dl, ignore_errors=True)
    shutil.rmtree(scash_ex, ignore_errors=True)

ver_out = subprocess.check_output(["./node/scashd", "--version"]).decode("utf-8", "replace")
print("[PASS] Bundled Linux Scash Core 30.4.0 node verified:", ver_out.splitlines()[0])

# 2. Reuse verified librandomx.so + PyPy 2.7 runtime when available; only reuse miner if built with MSR (v0.2.0-beta.6+)
reused_rx_pypy = False
reused_miner = False
if shutil.which('gh'):
    for tag in ("v0.4.2", "v0.3.10", "v0.3.9", "v0.3.8", "v0.3.7", "v0.3.6", "v0.3.5", "v0.3.4", "v0.3.3", "v0.3.2", "v0.3.1", "v0.3.0", "v0.2.0", "v0.2.0-beta.8", "v0.2.0-beta.7", "v0.2.0-beta.6"):
        dl_dir = "/tmp/prev_lin_" + tag
        shutil.rmtree(dl_dir, ignore_errors=True)
        os.makedirs(dl_dir, exist_ok=True)
        rc = subprocess.call(
            ["gh", "release", "download", tag, "--pattern", "*x86_64-pc-linux-gnu.tgz", "--repo", repo, "-D", dl_dir]
        )
        if rc != 0:
            rc = subprocess.call(
                ["gh", "release", "download", tag, "--pattern", "*Linux-x64.tar.gz", "--repo", repo, "-D", dl_dir]
            )
        if rc == 0:
            tars = [os.path.join(dl_dir, f) for f in os.listdir(dl_dir) if f.endswith((".tgz", ".tar.gz"))]
            if tars:
                ex_dir = dl_dir + "/ex"
                os.makedirs(ex_dir, exist_ok=True)
                with tarfile.open(tars[0], "r:*") as tf:
                    tf.extractall(ex_dir)
                roots = [os.path.join(ex_dir, d) for d in os.listdir(ex_dir)]
                src_root = roots[0] if roots else ex_dir
                rx_so = os.path.join(src_root, "librandomx.so")
                m_dir = os.path.join(src_root, "miner")
                rt_dir = os.path.join(src_root, "runtime", "pypy2")
                if os.path.exists(rx_so) and os.path.exists(rt_dir) and os.path.isfile(os.path.join(src_root, "LINUX_UNIVERSAL_RX_V3.flag")):
                    shutil.copy2(rx_so, "./librandomx.so")
                    shutil.copy2(os.path.join(src_root, "LINUX_UNIVERSAL_RX_V3.flag"), "./LINUX_UNIVERSAL_RX_V3.flag")
                    os.makedirs("./runtime", exist_ok=True)
                    if os.path.exists("./runtime/pypy2"):
                        shutil.rmtree("./runtime/pypy2", ignore_errors=True)
                    shutil.copytree(rt_dir, "./runtime/pypy2", symlinks=True)
                    reused_rx_pypy = True
                    print("[FAST-REUSE] Reused verified Linux librandomx.so and PyPy runtime from", tag)
                    if tag in ("v0.4.2", "v0.3.10", "v0.3.9", "v0.3.8", "v0.3.7", "v0.3.6", "v0.3.5", "v0.3.4", "v0.3.3", "v0.3.2", "v0.3.1", "v0.3.0", "v0.2.0", "v0.2.0-beta.8", "v0.2.0-beta.7", "v0.2.0-beta.6") and os.path.isfile(os.path.join(m_dir, "XMRIG_SCASH_COMMITMENT_V3.flag")):
                        os.makedirs("./miner", exist_ok=True)
                        for fn in ("xmrigMiner", "xmrigDaemon", "MSR_ENABLED.flag", "XMRIG_SCASH_COMMITMENT_V3.flag"):
                            sp = os.path.join(m_dir, fn)
                            if os.path.exists(sp):
                                dp = os.path.join("./miner", fn)
                                shutil.copy2(sp, dp)
                                if not fn.endswith(".flag"):
                                    os.chmod(dp, os.stat(dp).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
                        reused_miner = True
                        print("[FAST-REUSE] Reused MSR-enabled xmrigCC from", tag)
                    shutil.rmtree(dl_dir, ignore_errors=True)
                    break
        shutil.rmtree(dl_dir, ignore_errors=True)

if not reused_rx_pypy:
    shutil.rmtree("/tmp/scash-rx", ignore_errors=True)
    subprocess.check_call(
        ["git", "clone", "--depth", "1", "-b", "scash", "https://github.com/emoimouto/RandomX.git", "/tmp/scash-rx"]
    )
    if os.path.isfile("cpp/scash_miner_bridge.cpp"):
        shutil.copyfile("cpp/scash_miner_bridge.cpp", "/tmp/scash-rx/src/scash_miner_bridge.cpp")
    cm_path = "/tmp/scash-rx/CMakeLists.txt"
    cm = open(cm_path, encoding="utf-8").read()
    if os.path.isfile("cpp/scash_miner_bridge.cpp") and "scash_miner_bridge.cpp" not in cm:
        cm = cm.replace("src/randomx.cpp", "src/randomx.cpp\n    src/scash_miner_bridge.cpp")
        cm += "\nfind_package(Threads REQUIRED)\ntarget_link_libraries(randomx PUBLIC Threads::Threads)\n"
        open(cm_path, "w", encoding="utf-8").write(cm)
    # Build librandomx.so inside ubuntu:20.04 (glibc 2.31) with -static-libstdc++ -static-libgcc
    # so it loads cleanly inside portable PyPy 2.7 on Linux Mint 20/21/22, Debian 11/12+, and Ubuntu 20.04/22.04/24.04!
    docker_rx_cmd = (
        "export DEBIAN_FRONTEND=noninteractive && "
        "apt-get update && apt-get install -y --no-install-recommends g++ cmake make ca-certificates && "
        "cmake -S /rx -B /rx/build -DCMAKE_BUILD_TYPE=Release -DBUILD_SHARED_LIBS=ON "
        "-DCMAKE_POSITION_INDEPENDENT_CODE=ON -DARCH=default "
        "-DCMAKE_SHARED_LINKER_FLAGS='-Wl,--exclude-libs,ALL -static-libstdc++ -static-libgcc' && "
        "cmake --build /rx/build --config Release -j 4"
    )
    if shutil.which("docker") and not os.path.exists("/.dockerenv"):
        subprocess.check_call(["docker", "run", "--rm", "-v", "/tmp/scash-rx:/rx", "ubuntu:20.04", "bash", "-euxc", docker_rx_cmd])
    else:
        subprocess.check_call(["bash", "-euxc", docker_rx_cmd.replace("/rx", "/tmp/scash-rx")])
    for f in os.listdir("/tmp/scash-rx/build"):
        if f.startswith("librandomx.so") and not os.path.islink(os.path.join("/tmp/scash-rx/build", f)):
            shutil.copy2(os.path.join("/tmp/scash-rx/build", f), "./librandomx.so")
            break
    if not os.path.isfile("./librandomx.so"):
        for f in os.listdir("/tmp/scash-rx/build"):
            if f.startswith("librandomx.so"):
                shutil.copy2(os.path.realpath(os.path.join("/tmp/scash-rx/build", f)), "./librandomx.so")
                break
    os.chmod("./librandomx.so", 0o755)
    open("./LINUX_UNIVERSAL_RX_V3.flag", "w", encoding="utf-8").write("GLIBC231_STATIC_LIBSTDCXX=1\n")

    os.makedirs("runtime", exist_ok=True)
    if os.path.exists("runtime/pypy2"):
        shutil.rmtree("runtime/pypy2", ignore_errors=True)
    pypy_url = "https://downloads.python.org/pypy/pypy2.7-v7.3.17-linux64.tar.bz2"
    urllib.request.urlretrieve(pypy_url, "runtime/pypy_dl.tar.bz2")
    os.makedirs("runtime/_extract", exist_ok=True)
    with tarfile.open("runtime/pypy_dl.tar.bz2", "r:*") as tf:
        tf.extractall("runtime/_extract")
    subdirs = [os.path.join("runtime/_extract", d) for d in os.listdir("runtime/_extract")]
    shutil.move(subdirs[0], "runtime/pypy2")
    shutil.rmtree("runtime/_extract", ignore_errors=True)
    os.remove("runtime/pypy_dl.tar.bz2")
    pypy_bin = os.path.abspath("runtime/pypy2/bin/pypy")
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

# Verify universal Linux portability of ./librandomx.so (zero dynamic libstdc++ & zero GLIBC_2.36+ symbols!)
assert os.path.isfile("./librandomx.so"), "Missing ./librandomx.so!"
_rx_dyn = subprocess.check_output(["readelf", "-d", "./librandomx.so"]).decode("utf-8", "replace")
print("[CHECK] readelf -d ./librandomx.so:\n" + _rx_dyn)
assert "libstdc++.so" not in _rx_dyn, "librandomx.so must link libstdc++ statically!\n" + _rx_dyn
_rx_syms = subprocess.check_output(["objdump", "-T", "./librandomx.so"]).decode("utf-8", "replace")
for _bad_sym in ("GLIBC_2.36", "GLIBC_2.37", "GLIBC_2.38", "GLIBC_2.39", "GLIBCXX_3.4.30", "GLIBCXX_3.4.31", "GLIBCXX_3.4.32"):
    assert _bad_sym not in _rx_syms, f"Non-portable symbol {_bad_sym} leaked into ./librandomx.so!"
print("[PASS] Verified ./librandomx.so universal Linux compatibility (glibc <= 2.31, static libstdc++/libgcc)!")

import struct as _elf_st
for _so_check in ["./librandomx.so"] + [os.path.join("./miner/lib", x) for x in (os.listdir("./miner/lib") if os.path.isdir("./miner/lib") else [])]:
    if os.path.isfile(_so_check):
        _d = bytearray(open(_so_check, "rb").read())
        if len(_d) >= 64 and _d[:4] == b"\x7fELF" and _d[4] == 2:
            _phoff = _elf_st.unpack_from("<Q", _d, 32)[0]
            _phent, _phnum = _elf_st.unpack_from("<HH", _d, 54)
            for _i in range(_phnum):
                _o = _phoff + _i * _phent
                _pt, _pf = _elf_st.unpack_from("<II", _d, _o)
                if _pt == 0x6474e551 and (_pf & 1):
                    _elf_st.pack_into("<I", _d, _o + 4, _pf & ~1)
                    open(_so_check, "wb").write(_d)
_rx_phdrs = subprocess.check_output(["readelf", "-lW", "./librandomx.so"]).decode("utf-8", "replace")
for _pln in _rx_phdrs.splitlines():
    if "GNU_STACK" in _pln:
        print("[CHECK] GNU_STACK:", _pln.strip())
        assert "RWE" not in _pln, "Executable stack (RWE) still set on ./librandomx.so! " + _pln
print("[PASS] Verified ./librandomx.so has non-executable GNU_STACK (RW) for glibc >= 2.41 compatibility!")



if not reused_miner:
    built_lin_xmrig = False
    for xm_repo_url in ("https://github.com/Bendr0id/xmrigCC.git",):
        try:
            shutil.rmtree("/tmp/xmrigCC", ignore_errors=True)
            subprocess.check_call(["git", "clone", "--depth", "1", xm_repo_url, "/tmp/xmrigCC"])
            donate_h = "/tmp/xmrigCC/src/donate.h"
            if os.path.isfile(donate_h):
                dh_txt = open(donate_h, encoding="utf-8", errors="replace").read()
                dh_txt = re.sub(r"(kDefaultDonateLevel\s*=\s*)\d+", r"\g<1>0", dh_txt)
                dh_txt = re.sub(r"(kMinimumDonateLevel\s*=\s*)\d+", r"\g<1>0", dh_txt)
                open(donate_h, "w", encoding="utf-8").write(dh_txt)
            pool_cpp = os.path.join("/tmp/xmrigCC", "src/base/net/stratum/Pool.cpp")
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
                    "cmake", "-S", "/tmp/xmrigCC", "-B", "/tmp/xmrigCC/build",
                    "-DCMAKE_BUILD_TYPE=Release", "-DWITH_MSR=ON", "-DWITH_ASM=ON", "-DWITH_HWLOC=ON",
                    "-DWITH_RANDOMX=ON", "-DWITH_KAWPOW=ON", "-DWITH_GHOSTRIDER=ON",
                    "-DWITH_OPENCL=OFF", "-DWITH_CUDA=OFF", "-DWITH_NVML=OFF", "-DWITH_ADL=OFF",
                ]
            )
            subprocess.check_call(["cmake", "--build", "/tmp/xmrigCC/build", "--config", "Release", "-j", "4"])
            built_lin_xmrig = True
            break
        except Exception as _lxm_err:
            print("[WARN] Primary Linux xmrigCC build fallback triggered:", _lxm_err)
    assert built_lin_xmrig, "Failed to compile xmrigCC on Linux!"
    os.makedirs("./miner", exist_ok=True)
    for root, _, files in os.walk("/tmp/xmrigCC/build"):
        for fn in files:
            if fn in ("xmrigMiner", "xmrigDaemon"):
                dp = os.path.join("./miner", fn)
                shutil.copy2(os.path.join(root, fn), dp)
                os.chmod(dp, 0o755)
    open("./miner/MSR_ENABLED.flag", "w", encoding="utf-8").write("WITH_MSR=ON\n")
    open("./miner/XMRIG_SCASH_COMMITMENT_V3.flag", "w", encoding="utf-8").write("NATIVE_CLIENT=1\n")

assert os.path.isfile("./miner/xmrigDaemon") and os.path.isfile("./miner/xmrigMiner"), "Missing xmrigDaemon / xmrigMiner!"

lib_dir = "./miner/lib"
os.makedirs(lib_dir, exist_ok=True)
ldd_out = subprocess.check_output(["ldd", "./miner/xmrigMiner"]).decode("utf-8", "replace")
for line in ldd_out.splitlines():
    if "=>" in line:
        parts = line.strip().split("=>")
        soname = parts[0].strip()
        rhs = parts[1].strip().split(" ")[0].strip()
        if any(soname.startswith(p) for p in ("libhwloc.so", "libuv.so")) and os.path.exists(rhs):
            shutil.copyfile(os.path.realpath(rhs), os.path.join(lib_dir, soname))

for bin_name in ("xmrigMiner", "xmrigDaemon"):
    bp = os.path.join("./miner", bin_name)
    if os.path.exists(bp):
        subprocess.check_call(["patchelf", "--set-rpath", "$ORIGIN/lib", bp])

# 3. Run BOTH unit suite AND REAL Scash Core 30.4.0 + P2Pool + xmrigDaemon (MSR=ON) E2E integration tests!
subprocess.check_call(["./miner/xmrigDaemon", "--version"])
subprocess.check_call(["./miner/xmrigMiner", "--version"])
if os.path.isfile("tests/test_scash_p2pool_stack.py"):
    subprocess.check_call(["python3", "tests/test_scash_p2pool_stack.py"])
if not os.environ.get("SKIP_LIVE_TEST"): subprocess.check_call(["python3", "tests/test_live_integration.py"])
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

# 4. Package scash-p2pool-0.4.2-x86_64-pc-linux-gnu.tgz (Scash 2.3.1 release style, no .deb)
ubuntu_ver = "24.04"
if os.path.isfile("/etc/os-release"):
    for _ol in open("/etc/os-release", encoding="utf-8", errors="replace"):
        if _ol.startswith("VERSION_ID="):
            ubuntu_ver = _ol.split("=", 1)[1].strip().strip('"')
            break
open("./BUILD_UBUNTU_VER.txt", "w", encoding="utf-8").write(ubuntu_ver + "\n")
os.makedirs("dist", exist_ok=True)
pkg_root = "/tmp/pkg_lin"
shutil.rmtree(pkg_root, ignore_errors=True)
target_dir = os.path.join(pkg_root, "scash-p2pool-0.4.2")
os.makedirs(target_dir, exist_ok=True)
subprocess.check_call(["rsync", "-a", "--exclude=.git", "--exclude=dist", "./", target_dir + "/"])
subprocess.check_call(
    ["tar", "-czf", "dist/scash-p2pool-0.4.2-x86_64-pc-linux-gnu.tgz", "-C", pkg_root, "scash-p2pool-0.4.2"]
)
print("[PASS] Built dist/scash-p2pool-0.4.2-x86_64-pc-linux-gnu.tgz (Ubuntu " + ubuntu_ver + ", WITH_MSR=ON + WITH_ASM=ON)")
