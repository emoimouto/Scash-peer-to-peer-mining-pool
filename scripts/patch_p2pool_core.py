"""
Patches legacy P2Pool core files in-place for v0.4.2 (Scash 2.3.1 / Mid-World Core 30.4.0):
1. p2pool/__init__.py:
   - Dual Python 2.7 + Python 3.x module setting `__version__ = 'v0.4.2-scash-kawaii'` and `DEBUG = False`.
   - Wraps stdout/stderr safely on PyPy 2.7 so Unicode characters never trigger cp437 UnicodeEncodeError.
   - Delegates `http://` calls directly to Twisted's native `getPage` while handling `https://` via stdlib `urllib2` + `ssl`.
2. p2pool/bitcoin/helper.py:
   - Handles Bitcoin Core 19–30.4.0 dict-typed `blockchaininfo['softforks']` and defaults `use_getblocktemplate=True`.
3. p2pool/bitcoin/data.py:
   - Multi-arity P2Pool Bech32 + P2WPKH hooks.
4. p2pool/work.py:
   - Accepts activated Scash Core 30.4.0 BIP9/BIP145 `getblocktemplate` rules (`'csv'`, `'!segwit'`, `'taproot'`, `'bip34'`, `'bip65'`, `'bip66'`).
5. p2pool/bitcoin/stratum.py:
   - Initializes `LineBasedPeer.connectionMade(self)` inside `StratumProtocol.connectionMade` and packs `x['bits'].bits` cleanly.
6. p2pool/util/jsonrpc.py:
   - Wraps module-level `HTTPProxy` lambda with `_ScashBitcoindProxy`, intercepting `rpc_help` locally to avoid `./rpc/util.cpp:803`.
7. p2pool/web.py:
   - Replaces `_ScashMinerControlResource` so `/node_sync_status` queries live Scash Core 30.4.0 RPC (`blocks`, `headers`, `connections`, `mempool`, `datadir`) and `/miner_start` forwards `large_pages`.
"""
import os
import re
import shutil as _clean_shutil

# 0. Purge accidental nested directories (e.g. p2pool/p2pool from cp -a dir existing_dir)
#    which caused Python 2.7 implicit relative imports inside p2pool/main.py to load stale modules!
for _nested in ('p2pool/p2pool', 'cpp/launcher/launcher'):
    if os.path.exists(_nested):
        _clean_shutil.rmtree(_nested, ignore_errors=True)
        print('Removed stale nested directory:', _nested)

# 1. Write clean Python 2.7 + Python 3.x dual-compatible p2pool/__init__.py with cp437 Unicode safety
init_path = "p2pool/__init__.py"
init_clean = '''import codecs
import sys

__version__ = 'v0.4.2-scash-kawaii'
DEBUG = False

try:
    codecs.register(lambda n: codecs.lookup('utf-8') if n.lower().replace('-', '').replace('_', '') in ('cp65001', '65001') else None)
except Exception:
    pass

if sys.version_info[0] < 3:
    class _P2PoolSafeStream(object):
        def __init__(self, inner):
            self._inner = inner
        def write(self, data):
            try:
                if not isinstance(data, bytes):
                    data = (
                        data.replace(u'\\u2026', u'...')
                        .replace(u'\\u2014', u'--')
                        .replace(u'\\u2013', u'-')
                        .replace(u'\\u2022', u'*')
                    )
                    enc = getattr(self._inner, 'encoding', None) or 'ascii'
                    data = data.encode(enc, 'replace')
            except Exception:
                try:
                    data = data.encode('ascii', 'replace')
                except Exception:
                    pass
            rv = self._inner.write(data)
            if b'\\n' in data:
                try:
                    self._inner.flush()
                except Exception:
                    pass
            return rv
        def flush(self):
            try:
                return self._inner.flush()
            except Exception:
                pass
        def __getattr__(self, attr):
            return getattr(self._inner, attr)

    if not hasattr(sys.stdout, '_inner'):
        sys.stdout = _P2PoolSafeStream(sys.stdout)
    if not hasattr(sys.stderr, '_inner'):
        sys.stderr = _P2PoolSafeStream(sys.stderr)

    try:
        import ssl as _stdlib_ssl
        import urllib2 as _stdlib_urllib2
        from twisted.internet import threads as _tw_threads
        from twisted.web import client as _tw_client

        _orig_tw_getPage = _tw_client.getPage

        def _scash_fetch_bytes(url, method='GET', postdata=None, headers=None, timeout=10):
            u = url.decode('utf-8') if isinstance(url, bytes) else str(url)
            hdrs = {'User-Agent': 'Scash-P2Pool/0.4.2'}
            if headers:
                for hk, hv in headers.items():
                    ks = hk.decode('utf-8') if isinstance(hk, bytes) else str(hk)
                    if isinstance(hv, (list, tuple)):
                        hv = hv[0] if hv else ''
                    vs = hv.decode('utf-8') if isinstance(hv, bytes) else str(hv)
                    hdrs[ks] = vs
            req = _stdlib_urllib2.Request(u, data=postdata, headers=hdrs)
            if method and method.upper() != ('POST' if postdata is not None else 'GET'):
                req.get_method = lambda: method.upper()
            if u.lower().startswith('https://') and hasattr(_stdlib_ssl, '_create_unverified_context'):
                ctx = _stdlib_ssl._create_unverified_context()
                return _stdlib_urllib2.urlopen(req, timeout=timeout, context=ctx).read()
            return _stdlib_urllib2.urlopen(req, timeout=timeout).read()

        def _scash_safe_getPage(url, contextFactory=None, *args, **kwargs):
            u = url.decode('utf-8') if isinstance(url, bytes) else str(url)
            if not u.lower().startswith('https://'):
                return _orig_tw_getPage(url, contextFactory=contextFactory, *args, **kwargs)
            timeout = kwargs.get('timeout', 10)
            method = kwargs.get('method', 'GET')
            postdata = kwargs.get('postdata', None)
            headers = kwargs.get('headers', None)
            return _tw_threads.deferToThread(_scash_fetch_bytes, u, method, postdata, headers, timeout)

        _tw_client.getPage = _scash_safe_getPage

        if hasattr(_tw_client, 'HTTPPageGetter'):
            _orig_301 = _tw_client.HTTPPageGetter.handleStatus_301

            def _safe_redirect(self):
                l = self.headers.get('location')
                if l and l[0].lower().startswith('https://'):
                    target_u = l[0]
                    d = _tw_threads.deferToThread(_scash_fetch_bytes, target_u, 'GET', None, None, 10)
                    d.addCallbacks(lambda body: self.factory.page(body), lambda f: self.factory.noPage(f))
                    self.quietLoss = 1
                    self.transport.loseConnection()
                    return
                return _orig_301(self)

            _tw_client.HTTPPageGetter.handleStatus_301 = _safe_redirect
            _tw_client.HTTPPageGetter.handleStatus_302 = _safe_redirect
            _tw_client.HTTPPageGetter.handleStatus_303 = _safe_redirect
            if hasattr(_tw_client.HTTPPageGetter, 'handleStatus_307'):
                _tw_client.HTTPPageGetter.handleStatus_307 = _safe_redirect
    except Exception:
        pass
'''
os.makedirs("p2pool", exist_ok=True)
with open(init_path, "w", encoding="utf-8") as f:
    f.write(init_clean)
print("Wrote dual Py2/Py3 Unicode-safe:", init_path)

# 2. Patch p2pool/bitcoin/helper.py for Bitcoin Core 30.4.0 dict-typed `softforks` and default use_getblocktemplate=True
helper_path = "p2pool/bitcoin/helper.py"
if os.path.exists(helper_path):
    htxt = open(helper_path, "r", encoding="utf-8", errors="replace").read()
    old_sf = "softforks_supported = set(item['id'] for item in blockchaininfo.get('softforks', []))"
    new_sf = "softforks_supported = set(blockchaininfo.get('softforks', {}).keys()) if isinstance(blockchaininfo.get('softforks'), dict) else set(item['id'] for item in blockchaininfo.get('softforks', []) if isinstance(item, dict) and 'id' in item)"
    if old_sf in htxt:
        htxt = htxt.replace(old_sf, new_sf)
    htxt = htxt.replace("dict(mode='template')", "dict(mode='template', rules=['segwit'])")
    htxt = htxt.replace("use_getblocktemplate=False", "use_getblocktemplate=True")
    with open(helper_path, "w", encoding="utf-8") as f:
        f.write(htxt)
    print("Patched:", helper_path)

# 2b. Make p2pool/bitcoin/bech32_scash.py encode_scash_address dual Py2/Py3 bytes-safe
b32_path = "p2pool/bitcoin/bech32_scash.py"
if os.path.exists(b32_path):
    b32txt = open(b32_path, "r", encoding="utf-8", errors="replace").read()
    b32txt = b32txt.replace(
        "[ord(c) for c in pubkey_hash_bytes]",
        "[c if isinstance(c, int) else ord(c) for c in pubkey_hash_bytes]",
    )
    with open(b32_path, "w", encoding="utf-8") as f:
        f.write(b32txt)
    print("Patched dual Py2/Py3 bytes iteration in:", b32_path)

# 3. Cleanly replace Bech32 & P2WPKH hooks at bottom of p2pool/bitcoin/data.py
bdata_path = "p2pool/bitcoin/data.py"
if os.path.exists(bdata_path):
    btxt = open(bdata_path, "r", encoding="utf-8", errors="replace").read()
    for marker in (
        "\n# --- Scash Bech32 & P2WPKH Address Hooks ---",
        "\nfrom p2pool.bitcoin import bech32_scash",
        "\nif 'address_to_script2' in globals()",
    ):
        if marker in btxt:
            btxt = btxt.split(marker, 1)[0]

    bech32_clean_hooks = """
# --- Scash Bech32 & P2WPKH Address Hooks ---
from p2pool.bitcoin import bech32_scash as _b32_scash

def _strip_scash_worker_suffix(address):
    if not address:
        return address
    s = address.strip()
    for _sep in ('.', '+', '/', ':', '_', ' ', '-'):
        if _sep in s:
            s = s.split(_sep, 1)[0]
    return s

_orig_address_to_pubkey_hash = address_to_pubkey_hash
def address_to_pubkey_hash(address, net, *extra):
    cand_net = extra[-1] if extra else net
    clean_addr = _strip_scash_worker_suffix(address)
    hrp = getattr(cand_net, 'HUMAN_READABLE_PART', None)
    if hrp and clean_addr and clean_addr.lower().startswith(hrp + '1'):
        witver, witprog = _b32_scash.decode_scash_address(clean_addr, hrp)
        if witprog is not None:
            return pack.IntType(160).unpack(witprog)
    return _orig_address_to_pubkey_hash(clean_addr, net, *extra)

_orig_pubkey_hash_to_address = pubkey_hash_to_address
def pubkey_hash_to_address(pubkey_hash, net, *extra):
    cand_net = extra[-1] if extra else net
    hrp = getattr(cand_net, 'HUMAN_READABLE_PART', None)
    if hrp:
        return _b32_scash.encode_scash_address(pack.IntType(160).pack(pubkey_hash), hrp)
    return _orig_pubkey_hash_to_address(pubkey_hash, net, *extra)

if 'pubkey_hash_to_script2' in globals():
    _orig_pubkey_hash_to_script2 = pubkey_hash_to_script2
    def pubkey_hash_to_script2(pubkey_hash, *extra):
        return '\\x00\\x14' + pack.IntType(160).pack(pubkey_hash)

if 'script2_to_address' in globals():
    _orig_script2_to_address = script2_to_address
    def script2_to_address(script2, net, *extra):
        cand_net = extra[-1] if extra else net
        hrp = getattr(cand_net, 'HUMAN_READABLE_PART', None) or (cand_net if isinstance(cand_net, (str, type(u''))) else None)
        if hrp and isinstance(script2, (bytes, str)) and len(script2) == 22 and script2[:2] == '\\x00\\x14':
            return _b32_scash.encode_scash_address(script2[2:], hrp)
        return _orig_script2_to_address(script2, net, *extra)

def address_to_script2(address, net, *extra):
    cand_net = extra[-1] if extra else net
    clean_addr = _strip_scash_worker_suffix(address)
    hrp = getattr(cand_net, 'HUMAN_READABLE_PART', None)
    if hrp and clean_addr and clean_addr.lower().startswith(hrp + '1'):
        witver, witprog = _b32_scash.decode_scash_address(clean_addr, hrp)
        if witprog is not None:
            return '\\x00\\x14' + witprog
    return pubkey_hash_to_script2(address_to_pubkey_hash(clean_addr, cand_net))
"""
    btxt = btxt.rstrip() + "\n" + bech32_clean_hooks
    with open(bdata_path, "w", encoding="utf-8") as f:
        f.write(btxt)
    print("Patched:", bdata_path)


# 3b. Keep historical sharechain consensus DONATION_SCRIPT in p2pool/data.py while setting 0.0% pool fee in p2pool/main.py & p2pool/work.py!
pdata_path = "p2pool/data.py"
if os.path.exists(pdata_path):
    pdtxt = open(pdata_path, "r", encoding="utf-8", errors="replace").read()
    pdtxt, n_don = re.subn(
        r"^DONATION_SCRIPT\s*=\s*[^\n]+",
        "DONATION_SCRIPT = '0014c2cee763fa09c5a1dd1b2153a61f66cdc61ea943'.decode('hex')  # legacy sharechain consensus script (0% fee in v0.4.2)",
        pdtxt,
        flags=re.M,
    )
    if n_don == 0:
        raise SystemExit("Expected DONATION_SCRIPT in p2pool/data.py!")
    pdtxt = re.sub(
        r"^COMBINED_DONATION_SCRIPT\s*=\s*[^\n]+",
        "COMBINED_DONATION_SCRIPT = '0014c2cee763fa09c5a1dd1b2153a61f66cdc61ea943'.decode('hex')",
        pdtxt,
        flags=re.M,
    )
    if "DONATION_SCRIPT[1:-1]" in pdtxt:
        pdtxt = pdtxt.replace("bitcoin_data.pubkey_to_pubkey_hash(DONATION_SCRIPT[1:-1])", "pack.IntType(160).unpack(DONATION_SCRIPT[2:])")
    pdtxt = pdtxt.replace(
        "('extra_data', pack.FixedStrType(0))",
        "('extra_data', pack.VarStrType())",
    ).replace(
        "('extra_data', pack.VarStringType())",
        "('extra_data', pack.VarStrType())",
    )
    pdtxt = pdtxt.replace(
        "assert not self.hash_link['extra_data'], repr(self.hash_link['extra_data'])",
        "assert len(self.hash_link['extra_data']) <= 64, repr(self.hash_link['extra_data'])",
    )
    if "hash_link_type" in pdtxt:
        assert "('extra_data', pack.VarStrType())" in pdtxt, "Expected VarStrType extra_data in p2pool/data.py!"
        assert "assert not self.hash_link['extra_data']" not in pdtxt, "Stale extra_data empty assert still in p2pool/data.py!"
    # Prevent 1-hour `timestamp_cutoff` deadlock in OkayTracker.think when local node already has shares (`best is not None`)!
    pdtxt = pdtxt.replace(
        "timestamp_cutoff = min(int(time.time()), best_share.timestamp) - 3600",
        "timestamp_cutoff = min(int(time.time()), best_share.timestamp) - 24*60*60",
    )

    pdtxt = re.split(
        r"\n?# --- Scash (?:v[0-9A-Za-z._-]+ )?Multi-Day Uptime Safe Pool Hashrate & Score Guard ---",
        pdtxt,
        maxsplit=1,
    )[0].rstrip()
    pdata_guard_tail = """
# --- Scash Multi-Day Uptime Safe Pool Hashrate & Score Guard ---
def _scash_flush_tracker_caches(_tr_obj):
    for _cand in (_tr_obj, getattr(_tr_obj, 'verified', None), getattr(_tr_obj, 'subset_of', None)):
        if _cand is None:
            continue
        _dts = getattr(_cand, '_delta_trackers', None)
        if isinstance(_dts, dict):
            for _dt in list(_dts.values()):
                if hasattr(_dt, 'deltas') and isinstance(_dt.deltas, dict):
                    _dt.deltas.clear()
        _dt1 = getattr(_cand, '_delta_tracker', None)
        if _dt1 is not None and hasattr(_dt1, 'deltas') and isinstance(_dt1.deltas, dict):
            _dt1.deltas.clear()
        for _sk_attr in ('get_nth_parent_hash', 'get_cumulative_weights'):
            _sk = getattr(_cand, _sk_attr, None)
            if _sk is not None:
                if hasattr(_sk, 'skips') and isinstance(_sk.skips, dict):
                    _sk.skips.clear()
                if hasattr(_sk, 'deltas') and isinstance(_sk.deltas, dict):
                    _sk.deltas.clear()

if 'get_pool_attempts_per_second' in globals():
    _orig_scash_get_pool_aps = getattr(get_pool_attempts_per_second, '_scash_orig_fn', get_pool_attempts_per_second)
    def get_pool_attempts_per_second(tracker, previous_share_hash, dist, min_work=False, integer=False):
        if previous_share_hash is None or previous_share_hash not in tracker.items:
            return 0 if integer else 0.0
        if dist < 2:
            dist = 2
        try:
            return _orig_scash_get_pool_aps(tracker, previous_share_hash, dist, min_work, integer)
        except (AssertionError, KeyError, ZeroDivisionError):
            _scash_flush_tracker_caches(tracker)
            try:
                _avail_h = int(tracker.get_height(previous_share_hash))
                if _avail_h >= 2:
                    return _orig_scash_get_pool_aps(tracker, previous_share_hash, min(int(dist), _avail_h), min_work, integer)
            except Exception:
                pass
            near = tracker.items[previous_share_hash]
            cur_h = previous_share_hash
            work_acc = 0
            steps = 0
            target_steps = max(1, int(dist) - 1)
            while steps < target_steps and cur_h in tracker.items:
                sh = tracker.items[cur_h]
                work_acc += bitcoin_data.target_to_average_attempts(sh.max_target if min_work else sh.target)
                nxt_h = sh.previous_hash
                steps += 1
                if nxt_h is None or nxt_h not in tracker.items:
                    cur_h = sh.hash
                    break
                cur_h = nxt_h
            far = tracker.items.get(cur_h, near)
            dt = near.timestamp - far.timestamp
            if dt <= 0:
                dt = 1
            if integer:
                return work_acc // dt
            return work_acc / dt
    get_pool_attempts_per_second._scash_orig_fn = _orig_scash_get_pool_aps

if 'OkayTracker' in globals() and hasattr(OkayTracker, 'score'):
    _orig_scash_okay_score = getattr(OkayTracker, '_scash_orig_score', OkayTracker.score)
    OkayTracker._scash_orig_score = _orig_scash_okay_score
    def _scash_safe_okay_score(self, share_hash, block_rel_height_func):
        try:
            _tip_sh = self.items.get(share_hash) if hasattr(self, 'items') else None
            if _tip_sh is not None and (time.time() - float(_tip_sh.timestamp)) > (24 * 60 * 60):
                return 0, None
        except Exception:
            pass
        try:
            return _orig_scash_okay_score(self, share_hash, block_rel_height_func)
        except (AssertionError, KeyError, ZeroDivisionError):
            _scash_flush_tracker_caches(self)
            try:
                return _orig_scash_okay_score(self, share_hash, block_rel_height_func)
            except Exception:
                head_height = self.verified.get_height(share_hash)
                if head_height < self.net.CHAIN_LENGTH:
                    return head_height, None
                span = self.net.CHAIN_LENGTH * 15 // 16
                end_point = self.verified.get_nth_parent_hash(share_hash, span)
                block_height = max(
                    block_rel_height_func(share.header['previous_block'])
                    for share in self.verified.get_chain(end_point, self.net.CHAIN_LENGTH // 16)
                )
                work_sum = sum(
                    bitcoin_data.target_to_average_attempts(share.target)
                    for share in self.verified.get_chain(share_hash, span)
                )
                denom = (0 - block_height + 1) * self.net.PARENT.BLOCK_PERIOD
                if denom <= 0:
                    denom = self.net.PARENT.BLOCK_PERIOD
                return self.net.CHAIN_LENGTH, work_sum / denom
    OkayTracker.score = _scash_safe_okay_score

import weakref as _scash_pd_weakref
_SCASH_ACTIVE_NODES = _scash_pd_weakref.WeakSet()
_SCASH_LAST_BLK_POKE = {'blk': None, 'ts': 0.0}

if 'BaseShare' in globals() and hasattr(BaseShare, 'should_punish_reason'):
    _orig_scash_spr = getattr(BaseShare, '_scash_orig_spr', BaseShare.should_punish_reason)
    BaseShare._scash_orig_spr = _orig_scash_spr
    def _scash_wrapped_spr(self, previous_block, bits, tracker, known_txs):
        _res = _orig_scash_spr(self, previous_block, bits, tracker, known_txs)
        try:
            if _res[0] > 0 and getattr(self, 'peer_addr', None) is not None:
                _sh_prev = self.header['previous_block']
                if _sh_prev != previous_block and getattr(self, 'header_hash', None) != previous_block:
                    _now_p = time.time()
                    if _SCASH_LAST_BLK_POKE['blk'] != _sh_prev or (_now_p - _SCASH_LAST_BLK_POKE['ts']) >= 1.5:
                        _SCASH_LAST_BLK_POKE['blk'] = _sh_prev
                        _SCASH_LAST_BLK_POKE['ts'] = _now_p
                        from twisted.internet import reactor as _pd_reactor
                        def _poke_nodes(_bhash=_sh_prev):
                            for _nd in list(_SCASH_ACTIVE_NODES):
                                try:
                                    _fac = getattr(_nd, 'factory', None)
                                    if _fac is not None and hasattr(_fac, 'new_block'):
                                        _fac.new_block.happened(_bhash)
                                except Exception:
                                    pass
                        _pd_reactor.callLater(0.0, _poke_nodes)
        except Exception:
            pass
        return _res
    BaseShare.should_punish_reason = _scash_wrapped_spr

def _scash_heal_tracker_indices(_tr_obj):
    try:
        for _owner in (_tr_obj, getattr(_tr_obj, 'verified', None)):
            if _owner is None:
                continue
            _it = getattr(_owner, 'items', {})
            _rev = getattr(_owner, 'reverse', None)
            if isinstance(_rev, dict):
                for _rk in list(_rev.keys()):
                    _vals = _rev.get(_rk)
                    if not _vals:
                        _rev.pop(_rk, None)
                    else:
                        _dead = [x for x in list(_vals) if x not in _it]
                        for _dx in _dead:
                            _vals.discard(_dx)
                        if not _vals:
                            _rev.pop(_rk, None)
            _tails = getattr(_owner, 'tails', None)
            if isinstance(_tails, dict):
                for _tk in list(_tails.keys()):
                    _hset = _tails.get(_tk)
                    if not _hset:
                        _tails.pop(_tk, None)
                    else:
                        _dead_h = [x for x in list(_hset) if x not in _it]
                        for _dh in _dead_h:
                            _hset.discard(_dh)
                        if not _hset:
                            _tails.pop(_tk, None)
            _heads = getattr(_owner, 'heads', None)
            if isinstance(_heads, dict):
                for _hk in list(_heads.keys()):
                    if _hk not in _it:
                        _heads.pop(_hk, None)
        _scash_flush_tracker_caches(_tr_obj)
    except Exception:
        pass

if 'OkayTracker' in globals() and hasattr(OkayTracker, 'think'):
    _orig_scash_okay_think = getattr(OkayTracker, '_scash_orig_think', OkayTracker.think)
    OkayTracker._scash_orig_think = _orig_scash_okay_think
    def _scash_safe_okay_think(self, *args, **kwargs):
        try:
            # Fast pre-guard: remove any empty tail buckets before max() in verified.tails
            for _ow in (self, getattr(self, 'verified', None)):
                _tl = getattr(_ow, 'tails', None)
                if isinstance(_tl, dict):
                    for _tk in list(_tl.keys()):
                        if not _tl.get(_tk):
                            _tl.pop(_tk, None)
            _res = _orig_scash_okay_think(self, *args, **kwargs)
        except (KeyError, ValueError, AssertionError):
            # Heal any dangling reverse/tails/heads pointers and stale delta/skiplist caches after 48h+ pruning
            _scash_heal_tracker_indices(self)
            _res = _orig_scash_okay_think(self, *args, **kwargs)
        try:
            if isinstance(_res, tuple) and len(_res) == 4:
                _best_h, _des_h, _dec_h, _bad_p = _res
                _it2 = getattr(self, 'items', {})
                if _best_h is not None and _best_h not in _it2:
                    _fb_best = None
                    for _entry in reversed(_dec_h or []):
                        _cand_h = _entry[1] if isinstance(_entry, tuple) and len(_entry) >= 2 else None
                        if _cand_h is not None and _cand_h in _it2:
                            _fb_best = _cand_h
                            break
                    if _fb_best is None:
                        _vh = getattr(getattr(self, 'verified', None), 'heads', None)
                        if _vh:
                            for _cand_h in list(_vh):
                                if _cand_h in _it2:
                                    _fb_best = _cand_h
                                    break
                    return (_fb_best, _des_h, _dec_h, _bad_p)
        except Exception:
            pass
        return _res
    OkayTracker.think = _scash_safe_okay_think

if 'get_stale_counts' in globals():
    _orig_scash_gsc_data = getattr(get_stale_counts, '_scash_orig_fn', get_stale_counts)
    def get_stale_counts(tracker, share_hash, lookbehind, rates=False):
        try:
            return _orig_scash_gsc_data(tracker, share_hash, lookbehind, rates=rates)
        except (KeyError, AssertionError, ZeroDivisionError):
            _scash_flush_tracker_caches(tracker)
            res = {}
            if share_hash is None or share_hash not in tracker.items:
                return res
            _oldest_t = tracker.items[share_hash].timestamp
            for _sh in tracker.get_chain(share_hash, max(0, int(lookbehind) - 1)):
                res['good'] = res.get('good', 0) + bitcoin_data.target_to_average_attempts(_sh.target)
                _s = _sh.share_data['stale_info']
                if _s is not None:
                    res[_s] = res.get(_s, 0) + bitcoin_data.target_to_average_attempts(_sh.target)
                _oldest_t = _sh.timestamp
            if rates:
                _dt = max(1, tracker.items[share_hash].timestamp - _oldest_t)
                res = dict((k, v / _dt) for k, v in res.items())
            return res
    get_stale_counts._scash_orig_fn = _orig_scash_gsc_data
"""
    pdtxt = pdtxt.rstrip() + "\n" + pdata_guard_tail

    with open(pdata_path, "w", encoding="utf-8") as f:
        f.write(pdtxt)
    print("Patched sharechain consensus DONATION_SCRIPT in:", pdata_path)

# 3c. Patch p2pool/util/forest.py so 48h+ tail pruning (`> 2 * CHAIN_LENGTH = 11,520` shares)
#     can NEVER crash `AttributeDeltaTracker.get_delta` (`assert self._tracker.is_child_of(ancestor, item)`)
#     or `TrackerSkipList` with stale skip-pointer caches!
forest_path = "p2pool/util/forest.py"
if os.path.exists(forest_path):
    ftxt = open(forest_path, "r", encoding="utf-8", errors="replace").read()
    ftxt = re.split(
        r"\n?# --- Scash (?:v[0-9A-Za-z._-]+ )?Self-Healing Forest Delta & SkipList Guard ---",
        ftxt,
        maxsplit=1,
    )[0].rstrip()
    forest_tail = """
# --- Scash Self-Healing Forest Delta & SkipList Guard ---
def _scash_clear_forest_caches(_tr):
    for _t in (_tr, getattr(_tr, 'subset_of', None)):
        if _t is None:
            continue
        _dts = getattr(_t, '_delta_trackers', None)
        if isinstance(_dts, dict):
            for _d in list(_dts.values()):
                if hasattr(_d, 'deltas') and isinstance(_d.deltas, dict):
                    _d.deltas.clear()
        _dt1 = getattr(_t, '_delta_tracker', None)
        if _dt1 is not None and hasattr(_dt1, 'deltas') and isinstance(_dt1.deltas, dict):
            _dt1.deltas.clear()
        for _sk_attr in ('get_nth_parent_hash', 'get_cumulative_weights'):
            _sk = getattr(_t, _sk_attr, None)
            if _sk is not None:
                if hasattr(_sk, 'skips') and isinstance(_sk.skips, dict):
                    _sk.skips.clear()
                if hasattr(_sk, 'deltas') and isinstance(_sk.deltas, dict):
                    _sk.deltas.clear()

if 'TrackerSkipList' in globals() and hasattr(TrackerSkipList, '__call__'):
    _orig_scash_tsl_call = getattr(TrackerSkipList, '_scash_orig_call', TrackerSkipList.__call__)
    TrackerSkipList._scash_orig_call = _orig_scash_tsl_call
    def _scash_safe_tsl_call(self, start, *args, **kwargs):
        try:
            return _orig_scash_tsl_call(self, start, *args, **kwargs)
        except (AssertionError, KeyError):
            if hasattr(self, 'skips') and isinstance(self.skips, dict):
                self.skips.clear()
            if hasattr(self, 'deltas') and isinstance(self.deltas, dict):
                self.deltas.clear()
            _tr_sl = getattr(self, 'tracker', None)
            _scash_clear_forest_caches(_tr_sl)
            try:
                return _orig_scash_tsl_call(self, start, *args, **kwargs)
            except (AssertionError, KeyError):
                _dsl = globals().get('DistanceSkipList')
                if _tr_sl is not None and hasattr(_tr_sl, 'items'):
                    _items = _tr_sl.items
                    if (_dsl is not None and isinstance(self, _dsl)) or self is getattr(_tr_sl, 'get_nth_parent_hash', None):
                        _n = int(args[0]) if args else 0
                        _cur = start
                        _steps = 0
                        while _steps < _n and _cur in _items:
                            _nxt = getattr(_items[_cur], 'previous_hash', None)
                            if _nxt is None or _nxt not in _items:
                                return _cur
                            _cur = _nxt
                            _steps += 1
                        return _cur
                    if self is getattr(_tr_sl, 'get_cumulative_weights', None) and len(args) >= 2:
                        _max_sh, _des_w = int(args[0]), int(args[1])
                        _wmap = {}
                        _tot_w = 0
                        _don_w = 0
                        _cnt = 0
                        _cur = start
                        while _cnt < _max_sh and _tot_w < _des_w and _cur is not None and _cur in _items:
                            _d_cnt, _d_w, _d_tot, _d_don = self.get_delta(_cur)
                            if _tot_w + _d_tot > _des_w:
                                _rem_w = (_des_w - _tot_w) // 65535
                                _denom = max(1, _d_tot // 65535)
                                for _k, _v in _d_w.items():
                                    _wmap[_k] = _wmap.get(_k, 0) + (_rem_w * _v // _denom)
                                _don_w += (_rem_w * _d_don // _denom)
                                _tot_w = _des_w
                                _cnt += 1
                                break
                            for _k, _v in _d_w.items():
                                _wmap[_k] = _wmap.get(_k, 0) + _v
                            _tot_w += _d_tot
                            _don_w += _d_don
                            _cnt += 1
                            _cur = getattr(_items[_cur], 'previous_hash', None)
                        return _wmap, _tot_w, _don_w
                raise
    TrackerSkipList.__call__ = _scash_safe_tsl_call

if 'AttributeDeltaTracker' in globals() and hasattr(AttributeDeltaTracker, 'get_delta'):
    _orig_scash_adt_get_delta = getattr(AttributeDeltaTracker, '_scash_orig_get_delta', AttributeDeltaTracker.get_delta)
    AttributeDeltaTracker._scash_orig_get_delta = _orig_scash_adt_get_delta
    def _scash_safe_adt_get_delta(self, item, ancestor):
        try:
            return _orig_scash_adt_get_delta(self, item, ancestor)
        except (AssertionError, KeyError):
            if hasattr(self, 'deltas') and isinstance(self.deltas, dict):
                self.deltas.clear()
            _tr = getattr(self, '_tracker', None)
            _scash_clear_forest_caches(_tr)
            try:
                return _orig_scash_adt_get_delta(self, item, ancestor)
            except (AssertionError, KeyError):
                if _tr is not None and hasattr(_tr, 'items') and hasattr(self, 'delta_type'):
                    items_map = _tr.items
                    res = self.delta_type.get_none(item)
                    cur = item
                    max_steps = len(items_map) + 2
                    steps = 0
                    while cur != ancestor and cur in items_map and steps < max_steps:
                        sh = items_map[cur]
                        res = res + self.delta_type(sh)
                        cur = getattr(sh, 'previous_hash', None)
                        steps += 1
                    if cur != ancestor and hasattr(res, 'tail'):
                        try:
                            res.tail = ancestor
                        except Exception:
                            pass
                    return res
                raise
    AttributeDeltaTracker.get_delta = _scash_safe_adt_get_delta

if 'Tracker' in globals() and hasattr(Tracker, 'get_chain'):
    _orig_scash_get_chain = getattr(Tracker, '_scash_orig_get_chain', Tracker.get_chain)
    Tracker._scash_orig_get_chain = _orig_scash_get_chain
    def _scash_safe_get_chain(self, start_hash, length):
        _cur = start_hash
        _rem = int(length) if length is not None else 0
        if _cur is None or _rem <= 0:
            return
        _items = getattr(self, 'items', {})
        if _cur not in _items:
            _scash_clear_forest_caches(self)
            return
        while _rem > 0 and _cur is not None and _cur in _items:
            _item = _items[_cur]
            yield _item
            _cur = getattr(_item, 'previous_hash', None)
            _rem -= 1
    Tracker.get_chain = _scash_safe_get_chain
"""
    ftxt = ftxt.rstrip() + "\n" + forest_tail
    with open(forest_path, "w", encoding="utf-8") as f:
        f.write(ftxt)
    print("Patched self-healing 48h+ delta/skiplist guard in:", forest_path)


# 3d. Patch p2pool/util/math.py so `binomial_conf_interval(x, n, conf)` clamps `0 <= x <= n`
#     and can NEVER crash `status_thread` (`p2pool/main.py:408`) with `AssertionError`!
pmath_path = "p2pool/util/math.py"
if os.path.exists(pmath_path):
    mtxt = open(pmath_path, "r", encoding="utf-8", errors="replace").read()
    mtxt = re.split(
        r"\n?# --- Scash (?:v[0-9A-Za-z._-]+ )?Safe Binomial Confidence Clamp ---",
        mtxt,
        maxsplit=1,
    )[0].rstrip()
    math_tail = """
# --- Scash Safe Binomial Confidence Clamp ---
if 'binomial_conf_interval' in globals():
    _orig_scash_bci = getattr(binomial_conf_interval, '_scash_orig_fn', binomial_conf_interval)
    def binomial_conf_interval(x, n, conf=0.95):
        try:
            n_c = max(0, int(n))
            x_c = min(max(0, int(x)), n_c)
            c_c = min(max(0.0, float(conf)), 0.999999)
            return _orig_scash_bci(x_c, n_c, c_c)
        except Exception:
            return (0.0, 0.0)
    binomial_conf_interval._scash_orig_fn = _orig_scash_bci
"""
    mtxt = mtxt.rstrip() + "\n" + math_tail
    with open(pmath_path, "w", encoding="utf-8") as f:
        f.write(mtxt)
    print("Patched safe binomial_conf_interval clamp in:", pmath_path)

# 3e. Patch p2pool/util/variable.py so PyPy 2.7 generational GC clearing `obj_ref()` to `None`
#     before invoking the weakref finalizer NEVER crashes `clean_tracker` with
#     `AttributeError: 'NoneType' object has no attribute 'forget_item'`!
pvar_path = "p2pool/util/variable.py"
if os.path.exists(pvar_path):
    vtxt = open(pvar_path, "r", encoding="utf-8", errors="replace").read()
    vtxt = re.split(
        r"\n?# --- Scash (?:v[0-9A-Za-z._-]+ )?PyPy Weakref GC Safe Watch Guard ---",
        vtxt,
        maxsplit=1,
    )[0].rstrip()
    var_tail = """
# --- Scash PyPy Weakref GC Safe Watch Guard ---
import weakref as _scash_var_weakref

def _scash_install_safe_watch_weakref(_cls):
    if _cls is None or not hasattr(_cls, 'watch_weakref'):
        return
    _orig_ww = getattr(_cls, '_scash_orig_ww', _cls.watch_weakref)
    _cls._scash_orig_ww = _orig_ww
    def _safe_watch_weakref(self, obj, func):
        _wid_box = [None]
        def _safe_unwatch():
            _wid = _wid_box[0]
            if _wid is not None:
                _wid_box[0] = None
                try:
                    _obs = getattr(self, 'observers', None)
                    if _obs is None or _wid in _obs:
                        self.unwatch(_wid)
                except Exception:
                    pass
        _obj_ref = _scash_var_weakref.ref(obj, lambda _r: _safe_unwatch())
        def _cb(*args):
            _o = _obj_ref()
            if _o is None:
                _safe_unwatch()
                return None
            return func(_o, *args)
        _wid_box[0] = self.watch(_cb)
        return _wid_box[0]
    _cls.watch_weakref = _safe_watch_weakref

for _vcls_name in ('Event', 'Variable'):
    if _vcls_name in globals():
        _scash_install_safe_watch_weakref(globals()[_vcls_name])
"""
    vtxt = vtxt.rstrip() + "\n" + var_tail
    with open(pvar_path, "w", encoding="utf-8") as f:
        f.write(vtxt)
    print("Patched PyPy GC-safe watch_weakref in:", pvar_path)

pmain_path = "p2pool/main.py"
if os.path.exists(pmain_path):
    pmtxt = open(pmain_path, "r", encoding="utf-8", errors="replace").read()
    pmtxt = pmtxt.replace(
        "math.format_binomial_conf(stale_orphan_shares + stale_doa_shares, shares, 0.95)",
        "math.format_binomial_conf(max(0, stale_orphan_shares) + max(0, stale_doa_shares), max(shares, max(0, stale_orphan_shares) + max(0, stale_doa_shares)), 0.95)",
    )
    pmtxt = re.sub(
        r"(--give-author[\s\S]{0,260}?default\s*=\s*)[0-9.]+",
        r"\g<1>0.0",
        pmtxt,
    )
    for _old_fee_msg in (
        "Donating %.1f%% of work towards P2Pool's development. Thank you!",
        "Donating %.1f%% of work towards P2Pool's development. Please donate to encourage further development of P2Pool!",
        "Pool fee: %.1f%% to Scash P2Pool author (magicalgirlsunite - scash1qct8wwcl6p8z6rhgmy9f6v8mxehrpa22ra32vwc). Thank you!",
    ):
        pmtxt = pmtxt.replace(
            _old_fee_msg,
            "Pool fee: %.1f%% (0%% pool fee - 100%% PPLNS direct to miners).",
        )
    pmtxt = re.sub(
        r"try:\s*\n(\s+)addr\s*=\s*yield\s+addr_df\s*\n(\s+)except:\s*\n(\s+)log\.err\(\)",
        r"try:\n\1addr = yield addr_df\n\2except Exception as _dns_e:\n\3if 'DNSLookupError' not in _dns_e.__class__.__name__: log.err()",
        pmtxt,
    )
    with open(pmain_path, "w", encoding="utf-8") as f:
        f.write(pmtxt)
    print("Patched 0% pool fee default in:", pmain_path)

# 4. Patch p2pool/work.py
work_path = "p2pool/work.py"
if os.path.exists(work_path):
    wktxt = open(work_path, "r", encoding="utf-8", errors="replace").read()
    wk_pat = re.compile(
        r"if set\(r\[1:\][^\n]*?bitcoind_work\.value(?:\['rules'\]|\.get\('rules',\s*\[\]\))[^\n]*\):\n(\s*)raise jsonrpc\.Error_for_code\(-12345\)\(u?'unknown rule activated'\)"
    )
    wk_repl = (
        "if set(r[1:] for r in self.node.bitcoind_work.value.get('rules', []) if r.startswith('!')) "
        "- (set(getattr(self.node.net, 'SOFTFORKS_REQUIRED', [])) | set(['segwit', 'csv', 'taproot', 'bip34', 'bip65', 'bip66'])):\n"
        r"\1raise jsonrpc.Error_for_code(-12345)(u'unknown rule activated')"
    )
    if not wk_pat.search(wktxt):
        raise SystemExit("Expected 'unknown rule activated' GBT rule check not found in p2pool/work.py!")
    wktxt = wk_pat.sub(wk_repl, wktxt)
    if "timestamp=self.current_work.value['time']," in wktxt and "height=self.current_work.value['height']," not in wktxt:
        wktxt = wktxt.replace(
            "timestamp=self.current_work.value['time'],",
            "timestamp=self.current_work.value['time'],\n            height=self.current_work.value['height'],",
        )
    wktxt = re.sub(
        r"(^([ \t]*)if pow_hash > target:\n(?:([ \t]+)print [^\n]+\n)+)(?![ \t]*(?:print |return False))",
        r"\1\3return False\n",
        wktxt,
        flags=re.M,
    )
    if "elif header_hash in received_header_hashes:" in wktxt:
        assert re.search(
            r"^([ \t]+)print [^\n]+\n\1return False\n[ \t]*elif header_hash in received_header_hashes:",
            wktxt,
            flags=re.M,
        ), "Indentation mismatch in p2pool/work.py got_response!"
    wktxt = re.sub(
        r"\+\s*self\.current_work\.value\['coinbaseflags'\](?=\))",
        "+ (self.current_work.value['coinbaseflags'] or ['/P2Pool/'])",
        wktxt,
    )
    wktxt = re.sub(r"65535\s*\*\s*self\.donation_percentage\s*/\s*100", "0", wktxt)
    wktxt = re.sub(
        r"def _scash_fmt_hashes\([\s\S]*?(?=^class WorkerBridge\()",
        "",
        wktxt,
        flags=re.M,
    )
    wktxt = re.split(
        r"\n?# --- Scash Safe Stale Counts Guard ---",
        wktxt,
        maxsplit=1,
    )[0].rstrip() + "\n"
    _wk_helper = (
        "def _scash_fmt_hashes(_t):\n"
        "    try:\n"
        "        _h = float(2**256) / max(1.0, float(_t) + 1.0)\n"
        "        if _h >= 1e9: return '%.2fG hashes' % (_h / 1e9,)\n"
        "        if _h >= 1e6: return '%.2fM hashes' % (_h / 1e6,)\n"
        "        if _h >= 1e3: return '%.2fK hashes' % (_h / 1e3,)\n"
        "        return '%d hashes' % max(1, int(round(_h)))\n"
        "    except Exception:\n"
        "        return '? hashes'\n\n"
        "def _scash_maybe_purge_presync(wb_self, cur_share_target):\n"
        "    try:\n"
        "        if getattr(wb_self, '_scash_presync_purged', False):\n"
        "            return\n"
        "        _max_t = getattr(getattr(wb_self.node, 'net', None), 'MAX_TARGET', None)\n"
        "        if not _max_t or cur_share_target >= (_max_t // 4):\n"
        "            return\n"
        "        wb_self._scash_presync_purged = True\n"
        "        _my_sh = getattr(wb_self, 'my_share_hashes', None)\n"
        "        if not _my_sh:\n"
        "            return\n"
        "        _tr = getattr(wb_self.node, 'tracker', None)\n"
        "        _best = getattr(getattr(wb_self.node, 'best_share_var', None), 'value', None)\n"
        "        if _tr is None or _best is None or _best not in _tr.items:\n"
        "            return\n"
        "        _keep = set()\n"
        "        _ch_len = min(int(_tr.get_height(_best)), int(getattr(wb_self.node.net, 'REAL_CHAIN_LENGTH', 5760)))\n"
        "        for _s in _tr.get_chain(_best, _ch_len):\n"
        "            if _s.hash in _my_sh:\n"
        "                _keep.add(_s.hash)\n"
        "        _purged = len(_my_sh) - len(_keep)\n"
        "        if _purged > 0:\n"
        "            _my_sh.clear()\n"
        "            _my_sh.update(_keep)\n"
        "            if hasattr(wb_self, 'my_doa_share_hashes'):\n"
        "                wb_self.my_doa_share_hashes.intersection_update(_keep)\n"
        "            for _co in (wb_self, _tr, getattr(_tr, 'verified', None)):\n"
        "                if _co is None:\n"
        "                    continue\n"
        "                for _dv in list(getattr(_co, '__dict__', {}).values()):\n"
        "                    if hasattr(_dv, 'deltas') and isinstance(_dv.deltas, dict):\n"
        "                        _dv.deltas.clear()\n"
        "                _dts = getattr(_co, '_delta_trackers', None)\n"
        "                if isinstance(_dts, dict):\n"
        "                    for _dt in list(_dts.values()):\n"
        "                        if hasattr(_dt, 'deltas') and isinstance(_dt.deltas, dict):\n"
        "                            _dt.deltas.clear()\n"
        "            if hasattr(wb_self, 'removed_unstales_var') and hasattr(wb_self.removed_unstales_var, 'set'):\n"
        "                wb_self.removed_unstales_var.set((0, 0, 0))\n"
        "            if hasattr(wb_self, 'removed_doa_unstales_var') and hasattr(wb_self.removed_doa_unstales_var, 'set'):\n"
        "                wb_self.removed_doa_unstales_var.set(0)\n"
        "            if not _keep:\n"
        "                if hasattr(wb_self, 'recent_shares_ts_work'):\n"
        "                    del wb_self.recent_shares_ts_work[:]\n"
        "                if hasattr(wb_self, 'local_rate_monitor'):\n"
        "                    wb_self.local_rate_monitor = type(wb_self.local_rate_monitor)(10 * 60)\n"
        "            print '[Scash P2Pool] Sharechain synced! Cleared %d orphaned pre-sync solo shares.' % (_purged,)\n"
        "    except Exception:\n"
        "        pass\n\n"
    )
    assert "class WorkerBridge(" in wktxt, "Expected class WorkerBridge( in p2pool/work.py!"
    wktxt = wktxt.replace("class WorkerBridge(", _wk_helper + "class WorkerBridge(", 1)
    wk_print_pat = re.compile(
        r"([ \t]+)print 'New work for worker! Difficulty: %\.06f Share difficulty: %\.06f Total block value: %\.6f %s including %i transactions' % \(\s*"
        r"bitcoin_data\.target_to_difficulty\(target\),\s*"
        r"bitcoin_data\.target_to_difficulty\(share_info\['bits'\]\.target\),\s*"
        r"self\.current_work\.value\['subsidy'\]\*1e-8, self\.node\.net\.PARENT\.SYMBOL,\s*"
        r"len\(self\.current_work\.value\['transactions'\]\),?\s*\)"
    )
    wk_print_repl = (
        r"\1print 'New work for worker! Worker target: ~%s | Pool share target: ~%s (diff %.06f) | Block value: %.6f %s (%i tx)' % ("
        "_scash_fmt_hashes(target), _scash_fmt_hashes(share_info['bits'].target), "
        "bitcoin_data.target_to_difficulty(share_info['bits'].target), "
        "self.current_work.value['subsidy']*1e-8, self.node.net.PARENT.SYMBOL, "
        "len(self.current_work.value['transactions']))"
    )
    wktxt = wk_print_pat.sub(wk_print_repl, wktxt)
    if "_scash_maybe_purge_presync(self," not in wktxt and "if print_throttle is 0.0:" in wktxt:
        wktxt = wktxt.replace(
            "        if print_throttle is 0.0:",
            "        _scash_maybe_purge_presync(self, share_info['bits'].target)\n        if print_throttle is 0.0:",
            1,
        )
    wk_stale_tail = """
# --- Scash Safe Stale Counts Guard ---
if 'WorkerBridge' in globals() and hasattr(WorkerBridge, 'get_stale_counts'):
    _orig_scash_gsc = getattr(WorkerBridge, '_scash_orig_gsc', WorkerBridge.get_stale_counts)
    def _scash_safe_get_stale_counts(self):
        _res = _orig_scash_gsc(self)
        try:
            if isinstance(_res, tuple) and len(_res) >= 2 and isinstance(_res[0], tuple) and len(_res[0]) == 2:
                _orph = max(0, int(_res[0][0]))
                _doa = max(0, int(_res[0][1]))
                _tot = max(max(0, int(_res[1])), _orph + _doa)
                return ((_orph, _doa), _tot) + _res[2:]
        except Exception:
            pass
        return _res
    WorkerBridge._scash_orig_gsc = _orig_scash_gsc
    WorkerBridge.get_stale_counts = _scash_safe_get_stale_counts

if 'WorkerBridge' in globals() and hasattr(WorkerBridge, 'get_work'):
    _orig_scash_wb_get_work = getattr(WorkerBridge, '_scash_orig_get_work', WorkerBridge.get_work)
    WorkerBridge._scash_orig_get_work = _orig_scash_wb_get_work
    def _scash_safe_wb_get_work(self, *args, **kwargs):
        try:
            _nd = getattr(self, 'node', None)
            _tr = getattr(_nd, 'tracker', None)
            _bsv = getattr(_nd, 'best_share_var', None)
            if _tr is not None and _bsv is not None:
                _bv = _bsv.value
                if _bv is not None and _bv not in _tr.items:
                    try:
                        _nd.set_best_share()
                    except Exception:
                        pass
                    if _bsv.value is not None and _bsv.value not in _tr.items:
                        _vh = getattr(getattr(_tr, 'verified', None), 'heads', None) or getattr(_tr, 'heads', None)
                        _pick = None
                        if _vh:
                            for _ch in list(_vh):
                                if _ch in _tr.items:
                                    _pick = _ch
                                    break
                        _bsv.set(_pick)
        except Exception:
            pass
        return _orig_scash_wb_get_work(self, *args, **kwargs)
    WorkerBridge.get_work = _scash_safe_wb_get_work
"""
    wktxt = wktxt.rstrip() + "\n" + wk_stale_tail
    with open(work_path, "w", encoding="utf-8") as f:
        f.write(wktxt)
    print("Patched:", work_path)

# 5. Write clean dual-protocol p2pool/bitcoin/stratum.py (fixes EthStratum duplicate-job disconnect & 65536x RX_SCASH diff!)
clean_stratum_src = 'import json\nimport os\nimport random\nimport struct\nimport sys\nimport time\nimport traceback\n\nfrom twisted.internet import protocol, reactor\nfrom twisted.python import log\n\nfrom p2pool.bitcoin import data as bitcoin_data, getwork, scash_randomx\nfrom p2pool.util import expiring_dict, jsonrpc, pack\n\n\nclass StratumRPCMiningProvider(object):\n    def __init__(self, wb, other, transport, proto_ref=None):\n        self.wb = wb\n        self.other = other\n        self.transport = transport\n        self.proto_ref = proto_ref\n\n        self.username = None\n        self.handler_map = expiring_dict.ExpiringDict(300)\n        self.extranonce1_bin = struct.pack(\'<I\', random.randrange(1, 2**32))\n        self.extranonce2_size = max(4, self.wb.COINBASE_NONCE_LENGTH - len(self.extranonce1_bin))\n        self._pending_send = None\n        self._last_notify_sig = None\n        self._last_sent_diff = None\n        self._last_xmrig_sig = None\n        self._diag_logged = False\n        self._worker_submit_ts = []\n        self._worker_est_hs = 0.0\n        self.watch_id = self.wb.new_work_event.watch(self._on_new_work)\n\n    def _schedule_send_work(self, delay=0.0):\n        if self._pending_send is not None and self._pending_send.active():\n            if delay == 0.0:\n                self._pending_send.cancel()\n            else:\n                return\n        self._pending_send = reactor.callLater(delay, self._send_work)\n\n    def _on_new_work(self):\n        self._schedule_send_work(0.05)\n\n    def _get_aligned_work(self):\n        req_user = \'\' if self.username is None else self.username\n        pubkey_hash, desired_share_target, desired_pseudoshare_target = self.wb.preprocess_request(req_user)\n        min_hashes = 1024 if os.environ.get(\'SCASH_CI_FAST_DIFF\') == \'1\' else 8192\n        max_pseudo_target = (2**256) // min_hashes - 1\n        est_hr = 0.0\n        try:\n            _wb_hr = self.wb._estimate_local_hash_rate()\n            if _wb_hr is not None and float(_wb_hr) > 0.0:\n                est_hr = float(_wb_hr)\n        except Exception:\n            pass\n        _eff_w_hr = max(est_hr, float(getattr(self, \'_worker_est_hs\', 0.0) or 0.0))\n        if desired_pseudoshare_target is None:\n            eff_pseudo = max_pseudo_target\n            try:\n                if _eff_w_hr > 0.0:\n                    # Target ~1 pseudoshare every 6.0s per worker to minimize PyPy RandomX L3-cache spikes, floored at min_hashes (8192)\n                    auto_t = int(bitcoin_data.average_attempts_to_target(_eff_w_hr * 6.0))\n                    if auto_t < eff_pseudo:\n                        eff_pseudo = auto_t\n            except Exception:\n                pass\n        else:\n            eff_pseudo = min(int(desired_pseudoshare_target), max_pseudo_target)\n        if desired_share_target is None and os.environ.get(\'SCASH_CI_FAST_DIFF\') != \'1\':\n            try:\n                from p2pool import data as _p2p_st_data\n                _node = getattr(self.wb, \'node\', None)\n                _tr = getattr(_node, \'tracker\', None)\n                _net = getattr(_node, \'net\', None)\n                _best = getattr(getattr(_node, \'best_share_var\', None), \'value\', None)\n                if _tr is not None and _best is not None and _best not in _tr.items:\n                    try:\n                        _node.set_best_share()\n                        _best = getattr(getattr(_node, \'best_share_var\', None), \'value\', None)\n                    except Exception:\n                        pass\n                if _tr is not None and _best is not None and _best in _tr.items:\n                    _ch_h = int(_tr.get_height(_best))\n                    _lb = int(getattr(_net, \'TARGET_LOOKBEHIND\', 200))\n                    _real_aps = 0.0\n                    if _ch_h >= 2:\n                        _real_aps = float(_p2p_st_data.get_pool_attempts_per_second(_tr, _best, min(_ch_h, _lb), min_work=False))\n                    _sp = float(getattr(_net, \'SHARE_PERIOD\', 15))\n                    _target_aps = max(_real_aps, _eff_w_hr)\n                    _want_hashes = max(float(min_hashes * 2), _target_aps * _sp)\n                    desired_share_target = int(bitcoin_data.average_attempts_to_target(_want_hashes))\n            except Exception:\n                pass\n        x, got_response = self.wb.get_work(pubkey_hash, desired_share_target, eff_pseudo)\n        # Ensure miner target is NEVER easier than x[\'share_target\'] (`target` in p2pool/work.py)\n        raw_t = int(x.get(\'target\', x[\'share_target\']))\n        eff_target = min(raw_t, max_pseudo_target)\n        return x, got_response, eff_target\n\n    def rpc_subscribe(self, *args):\n        self._schedule_send_work(0.05)\n        return [\n            [\n                ["mining.set_difficulty", "ae6812eb4cd7735a302a8a9dd95cf71f"],\n                ["mining.notify", "ae6812eb4cd7735a302a8a9dd95cf71f"],\n            ],\n            self.extranonce1_bin.encode(\'hex\'),\n            int(self.extranonce2_size),\n        ]\n\n    def rpc_authorize(self, username=\'\', password=\'\', *args):\n        self.username = username\n        self._schedule_send_work(0.01)\n        return True\n\n    def rpc_extranonce_subscribe(self, *args):\n        return True\n\n    def build_xmrig_job(self, force=False):\n        x, got_response, eff_target = self._get_aligned_work()\n        bits_int = x[\'bits\'].bits if hasattr(x[\'bits\'], \'bits\') else int(x[\'bits\'])\n        target64 = min(0xffffffffffffffff, max(1, int(eff_target >> 192)))\n        lp_times = getattr(self.wb.new_work_event, \'times\', 0)\n\n        # CRITICAL: Include lp_times AND coinb1 (which holds all PPLNS outputs + best_share_hash ref_hash!)\n        # NEVER coalesce across new_work_event ticks, or p2pool/work.py marks shares DEAD ON ARRIVAL (on_time=False)!\n        xmrig_sig = (\n            lp_times,\n            x[\'previous_block\'],\n            x[\'coinb1\'],\n            x[\'coinb2\'],\n            tuple(x[\'merkle_link\'][\'branch\']),\n            x[\'version\'],\n            bits_int,\n            x[\'timestamp\'],\n        )\n        if not force and self._last_xmrig_sig == xmrig_sig:\n            return None\n        self._last_xmrig_sig = xmrig_sig\n\n        jobid = "%016x" % random.randrange(2**64)\n        coinb_nonce = struct.pack(\'<Q\', random.randrange(2**64))[:self.wb.COINBASE_NONCE_LENGTH]\n        new_packed_gentx = x[\'coinb1\'] + coinb_nonce + x[\'coinb2\']\n        merkle_root = bitcoin_data.check_merkle_link(bitcoin_data.hash256(new_packed_gentx), x[\'merkle_link\'])\n\n        header_80 = (\n            pack.IntType(32).pack(x[\'version\']) +\n            pack.IntType(256).pack(x[\'previous_block\']) +\n            pack.IntType(256).pack(merkle_root) +\n            pack.IntType(32).pack(x[\'timestamp\']) +\n            pack.IntType(32).pack(bits_int) +\n            pack.IntType(32).pack(0)\n        )\n        # Full 112-byte Scash CBlockHeader (80-byte Bitcoin header + 32 zero bytes for hashRandomX = 224 hex chars)!\n        header_112 = header_80 + (\'\\x00\' * 32)\n        seed_hash_hex = scash_randomx.get_scash_epoch_seed_hex(x[\'timestamp\'])\n        target_hex = struct.pack(\'<Q\', target64).encode(\'hex\')\n\n        self.handler_map[jobid] = (x, got_response, coinb_nonce, merkle_root, header_80, eff_target)\n        return {\n            "blob": header_112.encode(\'hex\'),\n            "job_id": jobid,\n            "target": target_hex,\n            "algo": "rx/scash",\n            "height": x.get(\'height\', 0),\n            "seed_hash": seed_hash_hex,\n        }\n\n    def _send_work(self):\n        self._pending_send = None\n        if self.proto_ref is not None and getattr(self.proto_ref, \'xmrig_mode\', False):\n            try:\n                job_dict = self.build_xmrig_job(force=False)\n                if job_dict is not None:\n                    self.proto_ref.send_json_line({\n                        "jsonrpc": "2.0",\n                        "method": "job",\n                        "params": job_dict,\n                    })\n            except Exception as _sw_err:\n                if \'lost contact with bitcoind\' not in str(_sw_err).lower():\n                    log.err()\n            return\n\n        try:\n            x, got_response, eff_target = self._get_aligned_work()\n        except Exception:\n            log.err()\n            self.transport.loseConnection()\n            return\n\n        bits_int = x[\'bits\'].bits if hasattr(x[\'bits\'], \'bits\') else int(x[\'bits\'])\n        expected_hashes = max((1024.0 if os.environ.get(\'SCASH_CI_FAST_DIFF\') == \'1\' else 8192.0), float(2**256) / max(1.0, float(eff_target)))\n        scash_diff = expected_hashes / 65536.0\n        lp_times = getattr(self.wb.new_work_event, \'times\', 0)\n\n        notify_sig = (\n            lp_times,\n            x[\'previous_block\'],\n            x[\'coinb1\'],\n            x[\'coinb2\'],\n            tuple(x[\'merkle_link\'][\'branch\']),\n            x[\'version\'],\n            bits_int,\n            x[\'timestamp\'],\n        )\n        if (\n            self._last_notify_sig == notify_sig\n            and self._last_sent_diff is not None\n            and abs(scash_diff - self._last_sent_diff) <= 0.05 * self._last_sent_diff\n        ):\n            return\n\n        clean_jobs = True\n        self._last_notify_sig = notify_sig\n        self._last_sent_diff = scash_diff\n\n        jobid = "%016x" % random.randrange(2**64)\n        diff_msg = json.dumps({\n            "id": None,\n            "jsonrpc": "2.0",\n            "method": "mining.set_difficulty",\n            "params": [scash_diff],\n        }) + "\\n"\n        notify_msg = json.dumps({\n            "id": None,\n            "jsonrpc": "2.0",\n            "method": "mining.notify",\n            "params": [\n                jobid,\n                getwork._swap4(pack.IntType(256).pack(x[\'previous_block\'])).encode(\'hex\'),\n                x[\'coinb1\'].encode(\'hex\'),\n                x[\'coinb2\'].encode(\'hex\'),\n                [pack.IntType(256).pack(s).encode(\'hex\') for s in x[\'merkle_link\'][\'branch\']],\n                getwork._swap4(pack.IntType(32).pack(x[\'version\'])).encode(\'hex\'),\n                getwork._swap4(pack.IntType(32).pack(bits_int)).encode(\'hex\'),\n                getwork._swap4(pack.IntType(32).pack(x[\'timestamp\'])).encode(\'hex\'),\n                clean_jobs,\n            ],\n        }) + "\\n"\n        self.transport.write(diff_msg + notify_msg)\n        self.handler_map[jobid] = (x, got_response, eff_target)\n\n    def rpc_submit(self, worker_name, job_id, extranonce2, ntime, nonce):\n        if job_id not in self.handler_map:\n            sys.stderr.write("Couldn\'t link returned work\'s job id with its handler.\\n")\n            return False\n        entry = self.handler_map[job_id]\n        x, got_response = entry[0], entry[1]\n        eff_target = entry[2] if len(entry) > 2 else min((2**256) // (1024 if os.environ.get(\'SCASH_CI_FAST_DIFF\') == \'1\' else 8192) - 1, x.get(\'target\', x[\'share_target\']))\n        raw_en2 = extranonce2.decode(\'hex\')\n        if len(raw_en2) == self.extranonce2_size and (len(self.extranonce1_bin) + len(raw_en2)) == self.wb.COINBASE_NONCE_LENGTH:\n            coinb_nonce = self.extranonce1_bin + raw_en2\n        elif len(raw_en2) == self.wb.COINBASE_NONCE_LENGTH:\n            coinb_nonce = raw_en2\n        else:\n            coinb_nonce = (self.extranonce1_bin + raw_en2)[:self.wb.COINBASE_NONCE_LENGTH].ljust(self.wb.COINBASE_NONCE_LENGTH, \'\\x00\')\n\n        new_packed_gentx = x[\'coinb1\'] + coinb_nonce + x[\'coinb2\']\n        merkle_root = bitcoin_data.check_merkle_link(bitcoin_data.hash256(new_packed_gentx), x[\'merkle_link\'])\n        bits_int = x[\'bits\'].bits if hasattr(x[\'bits\'], \'bits\') else int(x[\'bits\'])\n\n        ntime_padded = ntime.strip()\n        if len(ntime_padded) % 2 != 0:\n            ntime_padded = \'0\' + ntime_padded\n        ntime_padded = ntime_padded.zfill(8)\n\n        nonce_padded = nonce.strip()\n        if nonce_padded.startswith((\'0x\', \'0X\')):\n            nonce_padded = nonce_padded[2:]\n        if len(nonce_padded) % 2 != 0:\n            nonce_padded = \'0\' + nonce_padded\n        nonce_padded = nonce_padded.zfill(8)\n\n        ts_candidates = []\n        for tc in (\n            int(ntime_padded, 16),\n            x[\'timestamp\'],\n            pack.IntType(32).unpack(ntime_padded.decode(\'hex\')),\n        ):\n            if tc not in ts_candidates:\n                ts_candidates.append(tc)\n\n        nonce_candidates = []\n        for nc in (\n            pack.IntType(32).unpack(nonce_padded.decode(\'hex\')),\n            int(nonce_padded, 16),\n        ):\n            if nc not in nonce_candidates:\n                nonce_candidates.append(nc)\n\n        best_pair = (ts_candidates[0], nonce_candidates[0], 0, 2**256)\n        matched = False\n        for tv in ts_candidates:\n            for nv in nonce_candidates:\n                hdr_try = (\n                    pack.IntType(32).pack(x[\'version\']) +\n                    pack.IntType(256).pack(x[\'previous_block\']) +\n                    pack.IntType(256).pack(merkle_root) +\n                    pack.IntType(32).pack(tv) +\n                    pack.IntType(32).pack(bits_int) +\n                    pack.IntType(32).pack(nv)\n                )\n                rxh_try, rxcm_try = scash_randomx.calculate_rx_hash_and_cm_uint256(hdr_try, persist=False)\n                if rxcm_try < best_pair[3]:\n                    best_pair = (tv, nv, rxh_try, rxcm_try)\n                if rxcm_try <= eff_target:\n                    best_pair = (tv, nv, rxh_try, rxcm_try)\n                    matched = True\n                    break\n            if matched:\n                break\n\n        ts_val, nonce_val, rx_hash_int, _ = best_pair\n        header = dict(\n            version=x[\'version\'],\n            previous_block=x[\'previous_block\'],\n            merkle_root=merkle_root,\n            timestamp=ts_val,\n            bits=x[\'bits\'],\n            nonce=nonce_val,\n            rx_hash=rx_hash_int,\n        )\n        return got_response(header, worker_name, coinb_nonce)\n\n    def submit_xmrig_share(self, job_id, nonce_hex, result_hex=\'\'):\n        if job_id not in self.handler_map:\n            self._schedule_send_work(0.0)\n            return False, "Stale or unknown job_id"\n        entry = self.handler_map[job_id]\n        x, got_response, coinb_nonce, merkle_root, header_80_base = entry[0], entry[1], entry[2], entry[3], entry[4]\n        eff_target = entry[5] if len(entry) > 5 else x.get(\'target\', x[\'share_target\'])\n        try:\n            _now_s = time.time()\n            _sub_h = float(2**256) / max(1.0, float(eff_target) + 1.0)\n            self._worker_submit_ts.append((_now_s, _sub_h))\n            self._worker_submit_ts = [(t0, w0) for (t0, w0) in self._worker_submit_ts if (_now_s - t0) <= 60.0][-80:]\n            if len(self._worker_submit_ts) >= 3:\n                _dt_w = max(2.0, _now_s - self._worker_submit_ts[0][0])\n                self._worker_est_hs = sum(w0 for (_, w0) in self._worker_submit_ts) / _dt_w\n        except Exception:\n            pass\n        raw_nonce = nonce_hex.decode(\'hex\')\n        if len(raw_nonce) != 4:\n            return False, "Invalid nonce length"\n\n        cand_a = header_80_base[:76] + raw_nonce\n        rx_hash_a, rx_cm_a = scash_randomx.calculate_rx_hash_and_cm_uint256(cand_a, persist=False)\n        if rx_cm_a <= eff_target:\n            nonce_int = pack.IntType(32).unpack(raw_nonce)\n            rx_hash_int = rx_hash_a\n        else:\n            cand_b = header_80_base[:76] + raw_nonce[::-1]\n            rx_hash_b, rx_cm_b = scash_randomx.calculate_rx_hash_and_cm_uint256(cand_b, persist=False)\n            if rx_cm_b <= eff_target:\n                nonce_int = pack.IntType(32).unpack(raw_nonce[::-1])\n                rx_hash_int = rx_hash_b\n            else:\n                sys.stderr.write(\n                    "[XMRIG-SUBMIT-DIAG] rx_cm > eff_target: job=%s nonce=%s xmrig_res=%s cm_a=%x cm_b=%x target=%x\\n"\n                    % (job_id, nonce_hex, result_hex, rx_cm_a, rx_cm_b, eff_target)\n                )\n                sys.stderr.flush()\n                return False, "Low difficulty share"\n\n        header = dict(\n            version=x[\'version\'],\n            previous_block=x[\'previous_block\'],\n            merkle_root=merkle_root,\n            timestamp=x[\'timestamp\'],\n            bits=x[\'bits\'],\n            nonce=nonce_int,\n            rx_hash=rx_hash_int,\n        )\n        try:\n            on_time_ok = got_response(header, \'\' if self.username is None else self.username, coinb_nonce)\n            sys.stdout.flush()\n            if not on_time_ok:\n                # Share had valid PoW (recorded in P2Pool rate monitor), but arrived during a new_work_event transition;\n                # push the latest job immediately and report accurate stale status instead of "Low difficulty share"!\n                self._schedule_send_work(0.0)\n                return False, "Stale share (new work)"\n            return True, None\n        except Exception as e:\n            traceback.print_exc(file=sys.stderr)\n            sys.stderr.flush()\n            return False, repr(e)\n\n    def close(self):\n        if self._pending_send is not None and self._pending_send.active():\n            self._pending_send.cancel()\n            self._pending_send = None\n        try:\n            self.wb.new_work_event.unwatch(self.watch_id)\n        except Exception:\n            pass\n        try:\n            if hasattr(self.handler_map, \'_expire_loop\') and self.handler_map._expire_loop.running:\n                self.handler_map._expire_loop.stop()\n        except Exception:\n            pass\n\n\nclass StratumProtocol(jsonrpc.LineBasedPeer):\n    def connectionMade(self):\n        if hasattr(jsonrpc.LineBasedPeer, \'connectionMade\'):\n            jsonrpc.LineBasedPeer.connectionMade(self)\n        self.xmrig_mode = False\n        self.svc_mining = StratumRPCMiningProvider(self.factory.wb, getattr(self, \'other\', None), self.transport, proto_ref=self)\n\n    def send_json_line(self, payload):\n        self.transport.write(json.dumps(payload) + "\\n")\n\n    def lineReceived(self, line):\n        line_str = line.strip()\n        if not line_str:\n            return\n        try:\n            msg = json.loads(line_str)\n        except Exception:\n            return jsonrpc.LineBasedPeer.lineReceived(self, line)\n\n        method = msg.get(\'method\', \'\')\n        req_id = msg.get(\'id\', 1)\n        params = msg.get(\'params\', {})\n\n        if method == \'mining.subscribe\':\n            plist = params if isinstance(params, list) else []\n            res = self.svc_mining.rpc_subscribe(*plist)\n            self.send_json_line({"id": req_id, "jsonrpc": "2.0", "error": None, "result": res})\n            return\n\n        if method == \'mining.authorize\':\n            plist = params if isinstance(params, list) else []\n            res = self.svc_mining.rpc_authorize(*plist)\n            self.send_json_line({"id": req_id, "jsonrpc": "2.0", "error": None, "result": bool(res)})\n            return\n\n        if method == \'mining.extranonce.subscribe\':\n            self.send_json_line({"id": req_id, "jsonrpc": "2.0", "error": None, "result": True})\n            return\n\n        if method in (\'mining.submit\', \'eth_submitWork\') and isinstance(params, list) and len(params) >= 5:\n            try:\n                ok = bool(self.svc_mining.rpc_submit(params[0], params[1], params[2], params[3], params[4]))\n                if ok:\n                    self.send_json_line({"id": req_id, "jsonrpc": "2.0", "error": None, "result": True})\n                else:\n                    self.svc_mining._schedule_send_work(0.0)\n                    self.send_json_line({"id": req_id, "jsonrpc": "2.0", "error": [21, "Stale or rejected share", None], "result": False})\n            except Exception as e:\n                traceback.print_exc(file=sys.stderr)\n                self.send_json_line({"id": req_id, "jsonrpc": "2.0", "error": [20, repr(e), None], "result": False})\n            return\n\n        if method == \'login\' and isinstance(params, dict):\n            self.xmrig_mode = True\n            if self.svc_mining._pending_send is not None and self.svc_mining._pending_send.active():\n                self.svc_mining._pending_send.cancel()\n                self.svc_mining._pending_send = None\n            self.svc_mining.username = params.get(\'login\', \'\')\n            try:\n                job_dict = self.svc_mining.build_xmrig_job(force=True)\n                self.send_json_line({\n                    "id": req_id,\n                    "jsonrpc": "2.0",\n                    "error": None,\n                    "result": {\n                        "id": "scash-p2pool-session",\n                        "job": job_dict,\n                        "status": "OK",\n                    }\n                })\n            except Exception as e:\n                traceback.print_exc(file=sys.stderr)\n                self.send_json_line({"id": req_id, "jsonrpc": "2.0", "error": {"code": -1, "message": repr(e)}, "result": None})\n            return\n\n        if method == \'submit\' and isinstance(params, dict):\n            ok, err_msg = self.svc_mining.submit_xmrig_share(\n                params.get(\'job_id\', \'\'),\n                params.get(\'nonce\', \'\'),\n                params.get(\'result\', \'\')\n            )\n            if ok:\n                self.send_json_line({"id": req_id, "jsonrpc": "2.0", "error": None, "result": {"status": "OK"}})\n            else:\n                self.send_json_line({"id": req_id, "jsonrpc": "2.0", "error": {"code": -1, "message": err_msg or "Stale share (new work)"}, "result": None})\n            return\n\n        if method == \'keepalived\':\n            self.send_json_line({"id": req_id, "jsonrpc": "2.0", "error": None, "result": {"status": "KEEPALIVED"}})\n            return\n\n        return jsonrpc.LineBasedPeer.lineReceived(self, line)\n\n    def connectionLost(self, reason):\n        if hasattr(self, \'svc_mining\') and self.svc_mining is not None:\n            self.svc_mining.close()\n\n\nclass StratumServerFactory(protocol.ServerFactory):\n    protocol = StratumProtocol\n\n    def __init__(self, wb):\n        self.wb = wb\n'
with open("p2pool/bitcoin/stratum.py", "w", encoding="utf-8") as f:
    f.write(clean_stratum_src)
print("Wrote clean RX_SCASH + Stratum V1:", "p2pool/bitcoin/stratum.py")

# 5b. Patch p2pool/util/expiring_dict.py so PyPy 2.7 tracing GC never hits NoneType.expire()!
exp_path = "p2pool/util/expiring_dict.py"
if os.path.exists(exp_path):
    etxt = open(exp_path, "r", encoding="utf-8", errors="replace").read()
    etxt = etxt.replace(
        "lambda: self_ref().expire()",
        "lambda: (self_ref().expire() if self_ref() is not None else expire_loop.stop())",
    )
    with open(exp_path, "w", encoding="utf-8") as f:
        f.write(etxt)
    print("Patched PyPy GC weakref guard in:", exp_path)

# 6. Patch p2pool/util/jsonrpc.py: wrap module-level `HTTPProxy` lambda!
jrpc_path = "p2pool/util/jsonrpc.py"
if os.path.exists(jrpc_path):
    jtxt = open(jrpc_path, "r", encoding="utf-8", errors="replace").read()
    shim_marker = "# --- Scash Core 30.4.0 HTTPProxy & rpc_help shim ---"
    old_marker = "# --- Scash Core 30.4.0 warnings & rpc_getinfo shim ---"
    for mk in (shim_marker, old_marker):
        if mk in jtxt:
            jtxt = jtxt.split(mk, 1)[0].rstrip()
    if "HTTPProxy" not in jtxt:
        raise SystemExit("Expected HTTPProxy in p2pool/util/jsonrpc.py!")

    core30_shim = """
# --- Scash Core 30.4.0 HTTPProxy & rpc_help shim ---
import sys as _jr_sys
from twisted.internet import defer as _jr_defer

def _jr_str(x):
    if x is None:
        return ''
    if isinstance(x, str):
        return x
    try:
        if _jr_sys.version_info[0] < 3:
            return x.encode('utf-8', 'replace')
        return x.decode('utf-8', 'replace') if isinstance(x, bytes) else str(x)
    except Exception:
        return ''

def _norm_core30_response(obj, method_attr=''):
    if isinstance(obj, dict):
        if isinstance(obj.get('warnings'), list):
            obj = dict(obj)
            obj['warnings'] = '; '.join(_jr_str(x) for x in obj['warnings'])
        if method_attr == 'rpc_validateaddress' and 'ismine' not in obj:
            obj = dict(obj)
            obj.setdefault('ismine', False)
            obj.setdefault('iswatchonly', False)
        if method_attr == 'rpc_getblocktemplate':
            obj = dict(obj)
            cb_aux = dict(obj.get('coinbaseaux') or {})
            if not cb_aux.get('flags'):
                cb_aux['flags'] = '2f5032506f6f6c2f'
            obj['coinbaseaux'] = cb_aux
    return obj

_orig_HTTPProxy = HTTPProxy

class _ScashBitcoindProxy(object):
    def __init__(self, inner):
        self._inner = inner

    def rpc_help(self, *args):
        return _jr_defer.succeed(
            'getblock\\ngetblockchaininfo\\ngetblockhash\\ngetblockheader\\n'
            'getblocktemplate\\ngetinfo\\ngetmininginfo\\ngetnetworkinfo\\n'
            'getpeerinfo\\nsubmitblock\\nvalidateaddress\\n'
        )

    @_jr_defer.inlineCallbacks
    def rpc_getinfo(self):
        try:
            bc = yield self.rpc_getblockchaininfo()
        except Exception:
            bc = yield self.rpc_getblockchaininfo()
        try:
            net = yield self.rpc_getnetworkinfo()
        except Exception:
            net = {}
        w_bc = bc.get('warnings', '')
        w_net = net.get('warnings', '')
        if isinstance(w_bc, list):
            w_bc = '; '.join(_jr_str(x) for x in w_bc)
        if isinstance(w_net, list):
            w_net = '; '.join(_jr_str(x) for x in w_net)
        _jr_defer.returnValue({
            'version': net.get('version', 300400),
            'protocolversion': net.get('protocolversion', 70016),
            'blocks': bc.get('blocks', 0),
            'connections': net.get('connections', 0),
            'difficulty': bc.get('difficulty', 1.0),
            'testnet': bc.get('chain', 'scash') not in ('scash', 'main'),
            'relayfee': net.get('relayfee', 0.00001),
            'errors': w_bc or w_net,
            'warnings': w_bc or w_net,
        })

    def __getattr__(self, attr):
        fn = getattr(self._inner, attr)
        if attr.startswith('rpc_'):
            def _wrapped(*a, **kw):
                if attr == 'rpc_getblocktemplate':
                    if not a:
                        a = ({'mode': 'template', 'rules': ['segwit']},)
                    elif isinstance(a[0], dict) and a[0].get('mode', 'template') == 'template' and 'rules' not in a[0]:
                        d0 = dict(a[0])
                        d0['rules'] = ['segwit']
                        a = (d0,) + a[1:]
                d = fn(*a, **kw)
                d.addCallback(_norm_core30_response, attr)
                return d
            return _wrapped
        return fn

def HTTPProxy(*args, **kwargs):
    return _ScashBitcoindProxy(_orig_HTTPProxy(*args, **kwargs))
"""
    jtxt = jtxt + "\n" + core30_shim
    with open(jrpc_path, "w", encoding="utf-8") as f:
        f.write(jtxt)
    print("Patched:", jrpc_path)

# 7. Patch p2pool/web.py so /node_sync_status returns 100% REAL Scash Core 30.4 RPC telemetry (blocks, peers, mempool, datadir) + MiningPoolStats (/api/pools)
web_path = "p2pool/web.py"
if os.path.exists(web_path):
    wtxt = open(web_path, "r", encoding="utf-8", errors="replace").read()
    marker = "# --- Scash QtKawaii Built-in XMRig & Community Nodes Web Endpoints ---"
    if marker in wtxt:
        wtxt = wtxt.split(marker, 1)[0].rstrip()

    assert "def get_web_root" in wtxt, "Expected def get_web_root in p2pool/web.py!"

    real_web_tail = """
# --- Scash QtKawaii Built-in XMRig & Community Nodes Web Endpoints ---
try:
    import os
    import sys as _w_usys
    import base64 as _w_b64
    def _w_str(v):
        if v is None: return ''
        if isinstance(v, str): return v
        try:
            return v.encode('utf-8', 'replace') if _w_usys.version_info[0] < 3 else (v.decode('utf-8', 'replace') if isinstance(v, bytes) else str(v))
        except Exception: return ''
    import json as _w_json
    import time as _w_time
    import threading as _w_threading
    try:
        import urllib.request as _w_ureq
    except ImportError:
        import urllib2 as _w_ureq
    from twisted.web import resource as _tw_resource
    from p2pool import xmrig_manager as _xmrig_mgr
    from p2pool import scash_nodes as _scash_nodes

    _w_noproxy = _w_ureq.build_opener(_w_ureq.ProxyHandler({}))
    _w_wan_opener = _w_ureq.build_opener()
    _w_wan_unverified = None
    try:
        import ssl as _w_ssl
        try:
            import certifi as _w_certifi
            _w_cctx = _w_ssl.create_default_context(cafile=_w_certifi.where())
            _w_wan_opener = _w_ureq.build_opener(_w_ureq.HTTPSHandler(context=_w_cctx))
        except Exception:
            pass
        if hasattr(_w_ssl, '_create_unverified_context'):
            _w_wan_unverified = _w_ureq.build_opener(_w_ureq.HTTPSHandler(context=_w_ssl._create_unverified_context()))
    except Exception:
        pass

    def _scash_open_url(req_obj, timeout=4.5, is_local=False):
        if is_local:
            return _w_noproxy.open(req_obj, timeout=timeout).read()
        try:
            return _w_wan_opener.open(req_obj, timeout=timeout).read()
        except Exception:
            if _w_wan_unverified is not None:
                return _w_wan_unverified.open(req_obj, timeout=timeout).read()
            raise
    _node_status_cache = {'ts': 0.0, 'data': None, 'refreshing': False}
    _ghpages_started = {'active': False}
    _GHPAGES_INDEX_HTML = _w_b64.b64decode('PCFET0NUWVBFIGh0bWw+PGh0bWwgbGFuZz0iZW4iPjxoZWFkPjxtZXRhIGNoYXJzZXQ9InV0Zi04Ij48bWV0YSBuYW1lPSJ2aWV3cG9ydCIgY29udGVudD0id2lkdGg9ZGV2aWNlLXdpZHRoLGluaXRpYWwtc2NhbGU9MSI+PHRpdGxlPlNjYXNoIFAyUG9vbCDigJQgUHVibGljIE1pbmluZ2NvcmUgLyBNaW5pbmdQb29sU3RhdHMgQVBJPC90aXRsZT48c3R5bGU+Ym9keXtiYWNrZ3JvdW5kOiMxMjEwMWM7Y29sb3I6I2YzZWVmYztmb250LWZhbWlseTpzeXN0ZW0tdWksLWFwcGxlLXN5c3RlbSxzYW5zLXNlcmlmO21heC13aWR0aDo3NjBweDttYXJnaW46NDBweCBhdXRvO3BhZGRpbmc6MCAyMHB4O2xpbmUtaGVpZ2h0OjEuNTV9LmNhcmR7YmFja2dyb3VuZDojMWMxODJiO2JvcmRlcjoxcHggc29saWQgIzM1MmQ1Mjtib3JkZXItcmFkaXVzOjE0cHg7cGFkZGluZzoyMnB4O21hcmdpbjoxOHB4IDB9Y29kZSxwcmV7YmFja2dyb3VuZDojMTAwZDFhO2NvbG9yOiNhNWYzZmM7cGFkZGluZzozcHggN3B4O2JvcmRlci1yYWRpdXM6NnB4O2ZvbnQtc2l6ZToxM3B4O292ZXJmbG93LXg6YXV0b31wcmV7cGFkZGluZzoxNHB4fWF7Y29sb3I6I2MwODRmY308L3N0eWxlPjwvaGVhZD48Ym9keT48aDE+U2Nhc2ggUDJQb29sICg8Y29kZT52MC4zLjU8L2NvZGU+KSDigJQgUHVibGljIFBvb2wgU3RhdHMgQVBJPC9oMT48cD5NaW5pbmdjb3JlLWNvbXBhdGlibGUgcmVhZC1vbmx5IEpTT04gZW5kcG9pbnQgZm9yIDxhIGhyZWY9Imh0dHBzOi8vbWluaW5ncG9vbHN0YXRzLnN0cmVhbS9zYXRvc2hpY2FzaCI+TWluaW5nUG9vbFN0YXRzPC9hPiBhbmQgcG9vbCB0cmFja2Vyczo8L3A+PGRpdiBjbGFzcz0iY2FyZCI+PHA+PHN0cm9uZz5UcmFja2VyIEFQSSBFbmRwb2ludHM6PC9zdHJvbmc+IDxhIGhyZWY9Ii4vYXBpL3Bvb2xzIj48Y29kZT4vYXBpL3Bvb2xzPC9jb2RlPjwvYT4gJm1pZGRvdDsgPGEgaHJlZj0iLi9hcGkvcG9vbHMuanNvbiI+PGNvZGU+L2FwaS9wb29scy5qc29uPC9jb2RlPjwvYT4gJm1pZGRvdDsgPGEgaHJlZj0iaHR0cHM6Ly9naXRodWIuY29tL1NjYXNoTmV0d29ya0NvbW11bml0eS9TY2FzaC1wZWVyLXRvLXBlZXItbWluaW5nLXBvb2wvcmVsZWFzZXMvbGF0ZXN0Ij5Eb3dubG9hZCBTY2FzaCBQMlBvb2wgdjAuMy41PC9hPjwvcD48cHJlIGlkPSJvdXQiPkxvYWRpbmcgLi9hcGkvcG9vbHMuanNvbiAuLi48L3ByZT48L2Rpdj48c2NyaXB0PmZldGNoKCcuL2FwaS9wb29scy5qc29uJyx7Y2FjaGU6J25vLXN0b3JlJ30pLnRoZW4ocj0+ci5qc29uKCkpLnRoZW4oZD0+e2RvY3VtZW50LmdldEVsZW1lbnRCeUlkKCdvdXQnKS50ZXh0Q29udGVudD1KU09OLnN0cmluZ2lmeShkLG51bGwsMik7fSkuY2F0Y2goZT0+e2RvY3VtZW50LmdldEVsZW1lbnRCeUlkKCdvdXQnKS50ZXh0Q29udGVudD1TdHJpbmcoZSk7fSk7PC9zY3JpcHQ+PC9ib2R5PjwvaHRtbD4K').decode('utf-8')

    def _do_refresh_scashd_node():
        try:
            dd = os.environ.get('SCASH_ACTIVE_DATADIR') or _scash_nodes.get_scash_datadir()
            port = int(os.environ.get('SCASH_RPC_PORT') or 8342)
            u = os.environ.get('SCASH_RPC_USER') or ''
            pw = os.environ.get('SCASH_RPC_PASS') or ''
            if not u or not pw:
                cu, cp = _scash_nodes.read_cookie_credentials(dd)
                if cu and cp:
                    u, pw = cu, cp
                else:
                    fu, fp = _scash_nodes.read_conf_credentials(dd)
                    u, pw = fu or 'scashminer', fp or 'kawaiip2poolpass'

            def _rpc(method):
                url = 'http://127.0.0.1:%d/' % port
                body = _w_json.dumps({'jsonrpc': '1.0', 'id': 'web', 'method': method, 'params': []}).encode('utf-8')
                auth = _w_b64.b64encode(('%s:%s' % (u, pw)).encode('utf-8')).decode('ascii')
                req = _w_ureq.Request(url, body, {'Content-Type': 'application/json', 'Authorization': 'Basic ' + auth})
                raw = _w_noproxy.open(req, timeout=1.8).read().decode('utf-8', 'replace')
                return (_w_json.loads(raw) or {}).get('result') or {}

            out = dict(_node_status_cache['data'] or {})
            out.update({
                'syncing': False,
                'p2pool_ready': True,
                'datadir': dd,
                'status_text': 'Local Scash Core 30.4 Node + P2Pool Active',
            })
            try:
                bc = _rpc('getblockchaininfo')
                net = _rpc('getnetworkinfo')
                mp = _rpc('getmempoolinfo')
                blks = int(bc.get('blocks', 0))
                hdrs = int(bc.get('headers', blks))
                diff_v = float(bc.get('difficulty', 0.0) or 0.0)
                nhps = diff_v * 4294967296.0 / 600.0 if diff_v > 0 else 0.0
                try:
                    mi = _rpc('getmininginfo')
                    if isinstance(mi, dict) and mi.get('networkhashps') is not None:
                        nhps = float(mi.get('networkhashps') or nhps)
                except Exception:
                    pass
                out.update({
                    'blocks': blks,
                    'headers': hdrs,
                    'progress_pct': round((100.0 * blks / hdrs), 2) if hdrs > 0 else 100.0,
                    'chain': bc.get('chain', 'scash'),
                    'bestblockhash': bc.get('bestblockhash', ''),
                    'difficulty': diff_v,
                    'networkhashps': nhps,
                    'connections': int(net.get('connections', 0)),
                    'subversion': net.get('subversion', '/Scash:30.4.0/'),
                    'mempool_txs': int(mp.get('size', 0)),
                    'mempool_bytes': int(mp.get('bytes', 0)),
                })
            except Exception:
                pass
            _node_status_cache['ts'] = _w_time.time()
            _node_status_cache['data'] = out
        finally:
            _node_status_cache['refreshing'] = False
        return _node_status_cache['data']

    def _query_live_scashd_node():
        if _node_status_cache['data'] is None:
            return _do_refresh_scashd_node()
        now = _w_time.time()
        if (now - _node_status_cache['ts']) >= 2.5 and not _node_status_cache['refreshing']:
            _node_status_cache['refreshing'] = True
            _t = _w_threading.Thread(target=_do_refresh_scashd_node)
            _t.daemon = True
            _t.start()
        return _node_status_cache['data']


    # --- v0.4.2 Real 10s/60s/30m Averages + On-Chain P2Pool Block Ledger + Liquidity-Weighted SCASH Market Tracker ---
    import binascii as _w_binascii
    from p2pool.bitcoin import bech32_scash as _w_b32

    _hr_ring_lock = _w_threading.Lock()
    _pool_hr_ring = []
    _stratum_hr_ring = []
    _hr_sampler_started = {'active': False}

    def _ring_push(ring_list, now_ts, val):
        v = max(0.0, float(val or 0.0))
        t_now = float(now_ts)
        if ring_list and (t_now - ring_list[-1][0]) < 1.5:
            ring_list[-1] = (t_now, v)
        else:
            ring_list.append((t_now, v))
        cutoff = t_now - 2100.0
        if len(ring_list) > 40 and ring_list[0][0] < cutoff:
            del ring_list[:-480]
            while ring_list and ring_list[0][0] < cutoff:
                ring_list.pop(0)

    def _ring_avg(ring_list, window_sec, now_ts):
        if not ring_list:
            return 0.0
        cutoff = float(now_ts) - float(window_sec)
        vals = [ x[1] for x in ring_list if x[0] >= cutoff ]
        if not vals:
            return float(ring_list[-1][1])
        return sum(vals) / float(len(vals))

    def _measure_instant_stratum_hs(_wb_ref):
        try:
            _st_mon = getattr(_wb_ref, 'local_rate_monitor', None)
            if _st_mon is None:
                return 0.0
            datums, dt = _st_mon.get_datums_in_last()
            if not datums or not dt or float(dt) <= 0.0:
                return 0.0
            work_sum = 0.0
            from p2pool.bitcoin import data as _b_d2
            for d in datums:
                if isinstance(d, dict) and d.get('work') is not None:
                    work_sum += float(d.get('work') or 0.0)
                elif isinstance(d, dict) and d.get('target') is not None:
                    work_sum += float(_b_d2.target_to_average_attempts(int(d['target'])))
            return max(0.0, work_sum / float(dt))
        except Exception:
            return 0.0

    def _measure_sharechain_rates(_wb_ref, now_ts):
        live_hs = 0.0
        sc_60s_hs = 0.0
        sc_30m_hs = 0.0
        has_sc_30m = False
        try:
            from p2pool import data as _p2p_d2
            _node = getattr(_wb_ref, 'node', None)
            _tracker = getattr(_node, 'tracker', None)
            _net = getattr(_node, 'net', None)
            _best = getattr(getattr(_node, 'best_share_var', None), 'value', None)
            if _best is not None and _tracker is not None and _best in _tracker.items:
                _ch_h = int(_tracker.get_height(_best))
                _real_len = int(getattr(_net, 'REAL_CHAIN_LENGTH', 5760))
                if _ch_h >= 2:
                    _s_tip = _tracker.items[_best]
                    _tip_age = max(0.0, float(now_ts) - float(_s_tip.timestamp))
                    _lb = min(_ch_h, 360, _real_len)
                    if _lb >= 2:
                        live_hs = float(_p2p_d2.get_pool_attempts_per_second(_tracker, _best, _lb))
                    # Measure contiguous active window (up to 60 shares, stopping at any >300s power-outage gap)
                    if _tip_age <= 900.0:
                        _act_n = 1
                        _cur_h = _best
                        _prev_t = float(_s_tip.timestamp)
                        for _ in range(min(_ch_h - 1, 60)):
                            _par_h = _tracker.items[_cur_h].previous_hash
                            if _par_h not in _tracker.items:
                                break
                            _par_t = float(_tracker.items[_par_h].timestamp)
                            if (_prev_t - _par_t) > 900.0:
                                break
                            _act_n += 1
                            _cur_h = _par_h
                            _prev_t = _par_t
                        if _act_n >= 3:
                            _act_hr = float(_p2p_d2.get_pool_attempts_per_second(_tracker, _best, _act_n))
                            # Always adopt the post-gap contiguous window (reflects BOTH increases and miner drops!)
                            live_hs = _act_hr
                            sc_60s_hs = _act_hr
                    elif _tip_age > 900.0:
                        live_hs = 0.0
                    # Strict 30-minute (1800s) sharechain window: only count shares actually mined in the last 30m!
                    if _tip_age <= 1800.0:
                        _cur30 = _best
                        _work30 = 0.0
                        _cnt30 = 0
                        _oldest_t = float(_s_tip.timestamp)
                        for _ in range(min(_ch_h, _real_len, 720)):
                            _sh30 = _tracker.items.get(_cur30)
                            if _sh30 is None:
                                break
                            _st30 = float(_sh30.timestamp)
                            if (float(now_ts) - _st30) > 1800.0:
                                break
                            _work30 += float(2**256) / max(1.0, float(_sh30.target) + 1.0)
                            _cnt30 += 1
                            _oldest_t = _st30
                            _cur30 = getattr(_sh30, 'previous_hash', None)
                            if _cur30 is None:
                                break
                        if _cnt30 >= 2:
                            _span30 = max(60.0, min(1800.0, float(now_ts) - _oldest_t))
                            sc_30m_hs = _work30 / _span30
                            has_sc_30m = True
                elif _ch_h == 1:
                    _s0 = _tracker.items[_best]
                    _att = float(2**256) / max(1.0, float(_s0.target) + 1.0)
                    _dt1 = max(15.0, float(now_ts - _s0.timestamp))
                    live_hs = _att / _dt1
                    if (now_ts - float(_s0.timestamp)) <= 1800.0:
                        sc_30m_hs = _att / max(1800.0, _dt1)
                        has_sc_30m = True
        except Exception:
            pass
        return live_hs, sc_60s_hs, sc_30m_hs, has_sc_30m

    def _sample_hashrate_rings(_wb_ref, now_ts=None):
        t_now = float(now_ts if now_ts is not None else _w_time.time())
        xst = _xmrig_mgr.GLOBAL_XMRIG.get_status() or {}
        xm_live = float(xst.get('hashrate_hs') or 0.0) if xst.get('running') else 0.0
        xm_10 = float(xst.get('hashrate_10s_hs') or xm_live) if xst.get('running') else 0.0
        xm_60 = float(xst.get('hashrate_60s_hs') or xm_10) if xst.get('running') else 0.0
        xm_30m = float(xst.get('hashrate_30m_hs') or xm_60) if xst.get('running') else 0.0

        st_inst = _measure_instant_stratum_hs(_wb_ref)
        sc_live, sc_60, sc_30m, has_sc_30m = _measure_sharechain_rates(_wb_ref, t_now)
        loc_live = max(xm_live, st_inst)

        # Count live P2Pool peers + truly active miners (shares in last 30m) vs 24h PPLNS payout wallets
        # Memoize the 5,760-share chain scan by (best_share_hash, 30s bucket) to avoid PyPy L3-cache churn!
        _p2p_peer_cnt = 0
        _recent_15m_scripts = set()
        _pplns_24h_scripts = set()
        try:
            _nd_m = getattr(_wb_ref, 'node', None)
            _p2pn_m = getattr(_nd_m, 'p2p_node', None)
            if _p2pn_m is not None and getattr(_p2pn_m, 'peers', None) is not None:
                _p2p_peer_cnt = len(_p2pn_m.peers)
            _tr_m = getattr(_nd_m, 'tracker', None)
            _best_m = getattr(getattr(_nd_m, 'best_share_var', None), 'value', None)
            _scan_cache = getattr(_sample_hashrate_rings, '_scan_cache', None)
            _scan_key = (_best_m, int(t_now // 30.0))
            if _scan_cache is not None and _scan_cache[0] == _scan_key:
                _recent_15m_scripts = _scan_cache[1]
                _pplns_24h_scripts = _scan_cache[2]
            elif _best_m is not None and _tr_m is not None and _best_m in _tr_m.items:
                _ch_m = int(_tr_m.get_height(_best_m))
                _net_m = getattr(_nd_m, 'net', None)
                _rl_m = int(getattr(_net_m, 'REAL_CHAIN_LENGTH', 5760))
                for _shm in _tr_m.get_chain(_best_m, min(_ch_m, _rl_m)):
                    _scm = getattr(_shm, 'new_script', None)
                    if _scm:
                        _pplns_24h_scripts.add(_scm)
                        if (t_now - float(getattr(_shm, 'timestamp', 0) or 0)) <= 1800.0:
                            _recent_15m_scripts.add(_scm)
                _sample_hashrate_rings._scan_cache = (_scan_key, _recent_15m_scripts, _pplns_24h_scripts)
        except Exception:
            pass

        # When 0 P2Pool peers are connected, no remote rig can contribute live hashrate right now!
        if _p2p_peer_cnt == 0:
            pool_inst = loc_live
        else:
            pool_inst = max(sc_live, loc_live)

        with _hr_ring_lock:
            _ring_push(_stratum_hr_ring, t_now, st_inst)
            _ring_push(_pool_hr_ring, t_now, pool_inst)
            st_10 = _ring_avg(_stratum_hr_ring, 10.0, t_now)
            st_60 = _ring_avg(_stratum_hr_ring, 60.0, t_now)
            st_30m = _ring_avg(_stratum_hr_ring, 1800.0, t_now)
            p_roll_10 = _ring_avg(_pool_hr_ring, 10.0, t_now)
            p_roll_60 = _ring_avg(_pool_hr_ring, 60.0, t_now)
            p_roll_30m = _ring_avg(_pool_hr_ring, 1800.0, t_now)
            ring_span = (t_now - _pool_hr_ring[0][0]) if len(_pool_hr_ring) >= 2 else 0.0

        local_10s = max(xm_10, st_10)
        local_60s = max(xm_60, st_60)
        local_30m = max(xm_30m, st_30m)

        if _p2p_peer_cnt == 0:
            pool_10s = local_10s
            pool_60s = local_60s
            pool_30m = local_30m if local_30m > 0 else (sc_30m if has_sc_30m else p_roll_30m)
        else:
            pool_10s = max(p_roll_10, local_10s)
            pool_60s = max(p_roll_60, sc_60 if sc_60 > 0 else 0.0, local_60s)
            if has_sc_30m and ring_span < 1500.0:
                pool_30m = max(sc_30m, local_30m)
            else:
                pool_30m = max(p_roll_30m, sc_30m if has_sc_30m else 0.0, local_30m)

        _loc_workers = 1 if (xm_live > 0 or st_inst > 0) else 0
        if _p2p_peer_cnt == 0:
            _active_now = _loc_workers
        else:
            _active_now = max(len(_recent_15m_scripts), _loc_workers)

        return {
            'local_live_hs': round(loc_live, 2),
            'local_10s_hs': round(local_10s, 2),
            'local_60s_hs': round(local_60s, 2),
            'local_30m_hs': round(local_30m, 2),
            'pool_live_hs': round(pool_inst, 2),
            'pool_10s_hs': round(pool_10s, 2),
            'pool_60s_hs': round(pool_60s, 2),
            'pool_30m_hs': round(pool_30m, 2),
            'active_miners_now': int(_active_now),
            'pplns_miners_24h': int(max(len(_pplns_24h_scripts), _active_now)),
        }

    # --- Incremental Local Scashd P2Pool Block & Miner Payout Ledger ---
    _P2POOL_CB_HEX_TAGS = ('2f5032506f6f6c2f', '7363617368703236')  # '/P2Pool/' and 'scashp26'
    _ledger_lock = _w_threading.Lock()
    _ledger_state = {
        'loaded_path': '',
        'chain': '',
        'min_scanned_height': None,
        'max_scanned_height': None,
        'last_tip_hash': '',
        'blocks': {},
        'scanning': False,
        'last_scan_ts': 0.0,
    }
    _ledger_daemon_started = {'active': False}

    def _get_rpc_conn_params():
        dd = os.environ.get('SCASH_ACTIVE_DATADIR') or _scash_nodes.get_scash_datadir()
        port = int(os.environ.get('SCASH_RPC_PORT') or 8342)
        u = os.environ.get('SCASH_RPC_USER') or ''
        pw = os.environ.get('SCASH_RPC_PASS') or ''
        if not u or not pw:
            cu, cp = _scash_nodes.read_cookie_credentials(dd)
            if cu and cp:
                u, pw = cu, cp
            else:
                fu, fp = _scash_nodes.read_conf_credentials(dd)
                u, pw = fu or 'scashminer', fp or 'kawaiip2poolpass'
        return dd, port, u, pw

    def _scashd_rpc_batch(port, u, pw, calls, timeout=6.0):
        url = 'http://127.0.0.1:%d/' % int(port)
        payload = []
        for idx, (m, params) in enumerate(calls):
            payload.append({'jsonrpc': '1.0', 'id': idx, 'method': m, 'params': params})
        body = _w_json.dumps(payload).encode('utf-8')
        auth = _w_b64.b64encode(('%s:%s' % (u, pw)).encode('utf-8')).decode('ascii')
        req = _w_ureq.Request(url, body, {'Content-Type': 'application/json', 'Authorization': 'Basic ' + auth})
        raw = _w_noproxy.open(req, timeout=timeout).read().decode('utf-8', 'replace')
        parsed = _w_json.loads(raw)
        if isinstance(parsed, list):
            by_id = {}
            for item in parsed:
                if isinstance(item, dict) and item.get('id') is not None:
                    by_id[int(item['id'])] = item.get('result')
            return [ by_id.get(i) for i in range(len(calls)) ]
        return []

    def _resolve_ledger_path(dd):
        for cand_dir in (dd, _xmrig_mgr.MINER_DIR):
            if cand_dir and os.path.isdir(cand_dir):
                return os.path.join(cand_dir, 'p2pool_blocks_ledger.json')
        return os.path.join(_xmrig_mgr.MINER_DIR, 'p2pool_blocks_ledger.json')

    def _load_ledger_if_needed(lpath, chain_name):
        with _ledger_lock:
            if _ledger_state['loaded_path'] == lpath and _ledger_state['chain'] == chain_name:
                return
            _ledger_state['loaded_path'] = lpath
            _ledger_state['chain'] = chain_name
            _ledger_state['min_scanned_height'] = None
            _ledger_state['max_scanned_height'] = None
            _ledger_state['blocks'] = {}
            if os.path.isfile(lpath):
                try:
                    raw = open(lpath, 'r').read()
                    obj = _w_json.loads(raw) or {}
                    if obj.get('chain') == chain_name and isinstance(obj.get('blocks'), dict):
                        _ledger_state['min_scanned_height'] = obj.get('min_scanned_height')
                        _ledger_state['max_scanned_height'] = obj.get('max_scanned_height')
                        _ledger_state['blocks'] = obj.get('blocks') or {}
                except Exception:
                    pass

    def _save_ledger_disk():
        with _ledger_lock:
            lpath = _ledger_state['loaded_path']
            if not lpath:
                return
            snap = {
                'version': 1,
                'chain': _ledger_state['chain'],
                'min_scanned_height': _ledger_state['min_scanned_height'],
                'max_scanned_height': _ledger_state['max_scanned_height'],
                'updated_at': int(_w_time.time()),
                'blocks': _ledger_state['blocks'],
            }
        try:
            d = os.path.dirname(lpath)
            if d and not os.path.isdir(d):
                os.makedirs(d)
            tmp_p = lpath + '.tmp'
            with open(tmp_p, 'w') as f:
                f.write(_w_json.dumps(snap, sort_keys=True))
            if os.path.exists(lpath):
                try:
                    os.remove(lpath)
                except Exception:
                    pass
            os.rename(tmp_p, lpath)
        except Exception:
            pass

    def _extract_p2pool_block_record(blk_obj, share_block_hashes=None):
        if not isinstance(blk_obj, dict):
            return None
        bhash = str(blk_obj.get('hash') or '').strip().lower()
        height = int(blk_obj.get('height') or 0)
        btime = int(blk_obj.get('time') or 0)
        txs = blk_obj.get('tx') or []
        if not txs or not isinstance(txs[0], dict):
            return None
        cb_tx = txs[0]
        vins = cb_tx.get('vin') or []
        cb_hex = ''
        for vin in vins:
            if isinstance(vin, dict) and vin.get('coinbase'):
                cb_hex = str(vin.get('coinbase') or '').lower()
                break
        is_p2pool = any(tag in cb_hex for tag in _P2POOL_CB_HEX_TAGS)
        if (not is_p2pool) and share_block_hashes and bhash in share_block_hashes:
            is_p2pool = True
        if not is_p2pool:
            return None

        payouts = {}
        total_reward = 0.0
        for vout in (cb_tx.get('vout') or []):
            if not isinstance(vout, dict):
                continue
            val = float(vout.get('value') or 0.0)
            if val <= 0.0:
                continue
            spk = vout.get('scriptPubKey') or {}
            spk_type = str(spk.get('type') or '').lower()
            spk_hex = str(spk.get('hex') or '').lower()
            if spk_type == 'nulldata' or spk_hex.startswith('6a'):
                continue
            total_reward += val
            addrs = set()
            a1 = spk.get('address')
            if a1:
                addrs.add(str(a1).strip().lower())
            for a_extra in (spk.get('addresses') or []):
                if a_extra:
                    addrs.add(str(a_extra).strip().lower())
            # Decode P2WPKH 0014<20-byte-hash> directly to scash1... so both Mainnet & Regtest match scash1 wallets!
            if len(spk_hex) == 44 and spk_hex.startswith('0014'):
                try:
                    raw20 = _w_binascii.unhexlify(spk_hex[4:])
                    sc_addr = _w_b32.encode_scash_address(raw20, 'scash')
                    if sc_addr:
                        addrs.add(str(sc_addr).strip().lower())
                except Exception:
                    pass
            for ad in addrs:
                payouts[ad] = round(float(payouts.get(ad, 0.0)) + val, 8)
        return {
            'height': height,
            'hash': bhash,
            'ts': btime,
            'reward': round(total_reward, 8),
            'payouts': payouts,
        }

    def _collect_sharechain_solved_hashes(_wb_ref):
        out = set()
        try:
            _node = getattr(_wb_ref, 'node', None)
            _tracker = getattr(_node, 'tracker', None)
            _best = getattr(getattr(_node, 'best_share_var', None), 'value', None)
            if _best is not None and _tracker is not None and _best in _tracker.items:
                _ch_h = int(_tracker.get_height(_best))
                for _sh in _tracker.get_chain(_best, min(_ch_h, 5760)):
                    if getattr(_sh, 'pow_hash', None) is not None and getattr(_sh, 'header', None) is not None:
                        if _sh.pow_hash <= _sh.header['bits'].target:
                            if getattr(_sh, 'header_hash', None) is not None:
                                out.add('%064x' % int(_sh.header_hash))
        except Exception:
            pass
        return out

    def _scan_height_slice(port, u, pw, heights, share_hashes):
        if not heights:
            return
        hashes = _scashd_rpc_batch(port, u, pw, [ ('getblockhash', [int(h)]) for h in heights ], timeout=8.0)
        valid_pairs = []
        for h, bh in zip(heights, hashes):
            if bh and isinstance(bh, (str, type(u''))):
                valid_pairs.append((int(h), str(bh).strip()))
        if not valid_pairs:
            return
        blocks_raw = _scashd_rpc_batch(port, u, pw, [ ('getblock', [bh, 2]) for _, bh in valid_pairs ], timeout=12.0)
        with _ledger_lock:
            for (h, bh), bobj in zip(valid_pairs, blocks_raw):
                h_key = str(h)
                rec = _extract_p2pool_block_record(bobj, share_hashes)
                if rec is not None:
                    _ledger_state['blocks'][h_key] = rec
                elif h_key in _ledger_state['blocks']:
                    # Remove stale/reorged entry if canonical block at height h is no longer a P2Pool block
                    del _ledger_state['blocks'][h_key]

    def _sync_p2pool_ledger_once(_wb_ref=None, max_backfill_blocks=600):
        with _ledger_lock:
            if _ledger_state['scanning']:
                return False
            _ledger_state['scanning'] = True
        try:
            dd, port, u, pw = _get_rpc_conn_params()
            bc_list = _scashd_rpc_batch(port, u, pw, [('getblockchaininfo', [])], timeout=3.0)
            bc = bc_list[0] if bc_list and isinstance(bc_list[0], dict) else None
            if not bc:
                return False
            tip_h = int(bc.get('blocks') or 0)
            if tip_h <= 0:
                return False
            chain_name = str(bc.get('chain') or 'scash')
            prune_h = int(bc.get('pruneheight') or 0) if bc.get('pruned') else 0
            # Scash P2Pool launched around block #153,000 in Nov 2026; scanning back to 140,000 covers 100% of all-time Mainnet history!
            floor_h = max(1, prune_h, 140000 if (chain_name in ('scash', 'main') and tip_h >= 140000) else 1)

            lpath = _resolve_ledger_path(dd)
            _load_ledger_if_needed(lpath, chain_name)
            share_hashes = _collect_sharechain_solved_hashes(_wb_ref)

            with _ledger_lock:
                min_s = _ledger_state['min_scanned_height']
                max_s = _ledger_state['max_scanned_height']

            dirty = False
            batch_sz = 50

            if max_s is None or min_s is None:
                # Scan newest tip blocks first so recent blocks appear immediately!
                low_start = max(floor_h, tip_h - batch_sz + 1)
                _scan_height_slice(port, u, pw, list(range(low_start, tip_h + 1)), share_hashes)
                with _ledger_lock:
                    _ledger_state['min_scanned_height'] = low_start
                    _ledger_state['max_scanned_height'] = tip_h
                    _ledger_state['last_tip_hash'] = str(bc.get('bestblockhash') or '').strip().lower()
                    min_s = low_start
                    max_s = tip_h
                dirty = True
            else:
                tip_bh = str(bc.get('bestblockhash') or '').strip().lower()
                with _ledger_lock:
                    prev_tip_bh = _ledger_state.get('last_tip_hash') or ''
                # Only re-scan 6-block tail over RPC when Scash chain tip height or bestblockhash actually changed!
                if tip_h != int(max_s) or (tip_bh and tip_bh != prev_tip_bh):
                    fwd_start = max(floor_h, int(max_s) - 6)
                    if tip_h >= fwd_start:
                        cur = fwd_start
                        while cur <= tip_h:
                            top_c = min(tip_h, cur + batch_sz - 1)
                            _scan_height_slice(port, u, pw, list(range(cur, top_c + 1)), share_hashes)
                            with _ledger_lock:
                                if _ledger_state['max_scanned_height'] is None or top_c > _ledger_state['max_scanned_height']:
                                    _ledger_state['max_scanned_height'] = top_c
                            cur = top_c + 1
                            dirty = True
                    with _ledger_lock:
                        _ledger_state['last_tip_hash'] = tip_bh

            # Backfill older history down to floor_h in bounded chunks
            backfilled = 0
            while min_s is not None and int(min_s) > floor_h and backfilled < int(max_backfill_blocks):
                hi_b = int(min_s) - 1
                lo_b = max(floor_h, hi_b - batch_sz + 1)
                _scan_height_slice(port, u, pw, list(range(lo_b, hi_b + 1)), share_hashes)
                with _ledger_lock:
                    _ledger_state['min_scanned_height'] = lo_b
                    min_s = lo_b
                backfilled += (hi_b - lo_b + 1)
                dirty = True
                if backfilled < int(max_backfill_blocks) and lo_b > floor_h:
                    _w_time.sleep(0.015)

            with _ledger_lock:
                _ledger_state['last_scan_ts'] = _w_time.time()
            if dirty:
                _save_ledger_disk()
            return True
        except Exception:
            return False
        finally:
            with _ledger_lock:
                _ledger_state['scanning'] = False

    def _summarize_ledger_stats(wallet_addr=None, now_ts=None):
        t_now = float(now_ts if now_ts is not None else _w_time.time())
        cut_7d = t_now - (7.0 * 86400.0)
        cut_30d = t_now - (30.0 * 86400.0)
        w_clean = ''
        if wallet_addr:
            try:
                from p2pool.bitcoin import data as _bd_strip
                w_clean = str(_bd_strip._strip_scash_worker_suffix(wallet_addr) or '').strip().lower()
            except Exception:
                w_clean = str(wallet_addr).strip().split('.')[0].lower()

        with _ledger_lock:
            recs = list(_ledger_state['blocks'].values())
            min_s = _ledger_state['min_scanned_height']
            max_s = _ledger_state['max_scanned_height']
            is_scanning = bool(_ledger_state['scanning'])

        recs.sort(key=lambda r: int(r.get('height') or 0), reverse=True)
        pool_all = len(recs)
        pool_7d = 0
        pool_30d = 0
        pool_scash_all = 0.0
        miner_7d = 0.0
        miner_30d = 0.0
        miner_all = 0.0
        miner_blocks = 0

        for r in recs:
            bts = float(r.get('ts') or 0.0)
            rew = float(r.get('reward') or 0.0)
            pool_scash_all += rew
            if bts >= cut_30d:
                pool_30d += 1
            if bts >= cut_7d:
                pool_7d += 1
            if w_clean:
                pmap = r.get('payouts') or {}
                m_amt = float(pmap.get(w_clean) or 0.0)
                if m_amt > 0.0:
                    miner_all += m_amt
                    miner_blocks += 1
                    if bts >= cut_30d:
                        miner_30d += m_amt
                    if bts >= cut_7d:
                        miner_7d += m_amt

        last_blk = recs[0] if recs else None
        recent_list = [
            {
                'number': int(r.get('height') or 0),
                'hash': str(r.get('hash') or ''),
                'ts': int(r.get('ts') or 0),
                'reward': round(float(r.get('reward') or 0.0), 8),
            }
            for r in recs[:25]
        ]
        return {
            'wallet': w_clean,
            'miner_scash_7d': round(miner_7d, 8),
            'miner_scash_30d': round(miner_30d, 8),
            'miner_scash_all_time': round(miner_all, 8),
            'miner_blocks_paid': int(miner_blocks),
            'pool_blocks_7d': int(pool_7d),
            'pool_blocks_30d': int(pool_30d),
            'pool_blocks_all_time': int(pool_all),
            'pool_scash_all_time': round(pool_scash_all, 8),
            'last_block_height': int(last_blk['height']) if last_blk else None,
            'last_block_hash': str(last_blk['hash']) if last_blk else None,
            'last_block_ts': int(last_blk['ts']) if last_blk else None,
            'min_scanned_height': min_s,
            'max_scanned_height': max_s,
            'backfill_scanning': is_scanning,
            'recent_blocks': recent_list,
        }

    # --- Liquidity-Weighted Multi-Exchange SCASH Price Tracker (Ourbit + NonKYC + NestEx + Auto-Discovered Venues) ---
    _CANONICAL_EXCHANGES = {
        'ourbit': {
            'key': 'ourbit',
            'name': 'Ourbit',
            'pair': 'SCASH/USDT',
            'url': 'https://www.ourbit.com/exchange/SCASH_USDT',
        },
        'nonkyc': {
            'key': 'nonkyc',
            'name': 'NonKYC',
            'pair': 'SCASH/USDT',
            'url': 'https://nonkyc.io/market/SCASH_USDT',
        },
        'nestex': {
            'key': 'nestex',
            'name': 'NestEx',
            'pair': 'SCASH/USDT',
            'url': 'https://trade.nestex.one/spot/SCASH',
        },
    }
    _REFERENCE_MARKET_LINKS = [
        {'name': 'Ourbit', 'url': 'https://www.ourbit.com/exchange/SCASH_USDT'},
        {'name': 'NonKYC', 'url': 'https://nonkyc.io/market/SCASH_USDT'},
        {'name': 'NestEx', 'url': 'https://trade.nestex.one/spot/SCASH'},
        {'name': 'CoinGecko', 'url': 'https://www.coingecko.com/en/coins/satoshi-cash-network'},
    ]
    _market_lock = _w_threading.Lock()
    _market_cache = {
        'ts': 0.0,
        'refreshing': False,
        'data': {
            'ok': False,
            'weighted_price_usd': None,
            'block_value_usd': None,
            'total_liquidity_usd': 0.0,
            'total_volume_24h_usd': 0.0,
            'exchanges': [
                {'key': 'ourbit', 'name': 'Ourbit', 'pair': 'SCASH/USDT', 'price_usd': None, 'depth_usd': 0.0, 'volume_24h_usd': 0.0, 'liquidity_usd': 0.0, 'weight_pct': 0.0, 'url': 'https://www.ourbit.com/exchange/SCASH_USDT'},
                {'key': 'nonkyc', 'name': 'NonKYC', 'pair': 'SCASH/USDT', 'price_usd': None, 'depth_usd': 0.0, 'volume_24h_usd': 0.0, 'liquidity_usd': 0.0, 'weight_pct': 0.0, 'url': 'https://nonkyc.io/market/SCASH_USDT'},
                {'key': 'nestex', 'name': 'NestEx', 'pair': 'SCASH/USDT', 'price_usd': None, 'depth_usd': 0.0, 'volume_24h_usd': 0.0, 'liquidity_usd': 0.0, 'weight_pct': 0.0, 'url': 'https://trade.nestex.one/spot/SCASH'},
            ],
            'reference_links': _REFERENCE_MARKET_LINKS,
            'updated_at': 0,
        },
    }

    def _http_get_json_wan(url, timeout=4.5):
        req = _w_ureq.Request(url, headers={
            'Accept': 'application/json',
            'User-Agent': 'Mozilla/5.0 (compatible; Scash-P2Pool/0.4.2; +https://github.com/emoimouto/Scash-peer-to-peer-mining-pool)',
        })
        raw = _scash_open_url(req, timeout=timeout, is_local=url.startswith('http://127.0.0.1'))
        return _w_json.loads(raw.decode('utf-8', 'replace'))

    def _calc_orderbook_band_usd(bids, asks, ref_price):
        if ref_price <= 0:
            return 0.0
        lo = ref_price * 0.90
        hi = ref_price * 1.10
        band_usd = 0.0
        full_usd = 0.0
        for raw_side, is_bid in ((bids, True), (asks, False)):
            if isinstance(raw_side, dict):
                side_rows = list(raw_side.items())
            elif isinstance(raw_side, (list, tuple)):
                side_rows = list(raw_side)
            else:
                side_rows = []
            for row in side_rows[:80]:
                try:
                    if isinstance(row, dict):
                        p = float(row.get('price') or row.get('rate') or 0.0)
                        q = float(row.get('quantity') or row.get('amount') or row.get('volume') or 0.0)
                    elif isinstance(row, (list, tuple)) and len(row) >= 2:
                        p = float(row[0] or 0.0)
                        q = float(row[1] or 0.0)
                    else:
                        continue
                    if p <= 0 or q <= 0:
                        continue
                    notional = p * q
                    # Guard against extreme spoof orders (> 5x or < 0.2x mid price)
                    if 0.2 * ref_price <= p <= 5.0 * ref_price:
                        full_usd += notional
                    if (is_bid and p >= lo and p <= ref_price * 1.05) or ((not is_bid) and p <= hi and p >= ref_price * 0.95):
                        band_usd += notional
                except Exception:
                    pass
        return band_usd if band_usd > 0 else min(full_usd, 25000.0)

    def _norm_exchange_key(raw_id, raw_name):
        s = ('%s %s' % (raw_id or '', raw_name or '')).strip().lower()
        if 'ourbit' in s:
            return 'ourbit'
        if 'nonkyc' in s or 'non-kyc' in s:
            return 'nonkyc'
        if 'nestex' in s:
            return 'nestex'
        clean = ''.join(ch if ch.isalnum() else '_' for ch in _w_str(raw_id or raw_name or 'exchange').lower()).strip('_')
        return clean or 'exchange'

    def _compute_weighted_market_snapshot(raw_venues, block_reward=50.0, now_ep=None):
        t_ep = int(now_ep if now_ep is not None else _w_time.time())
        active = []
        for k, v in raw_venues.items():
            price = float(v.get('price_usd') or 0.0)
            depth = max(0.0, float(v.get('depth_usd') or 0.0))
            vol = max(0.0, float(v.get('volume_24h_usd') or 0.0))
            if v.get('is_stale') or v.get('is_anomaly'):
                continue
            if price <= 0.0 or (depth < 1.0 and vol < 1.0):
                continue
            # Effective USD liquidity combines active +-10% orderbook / AMM LP depth with 24h USD turnover
            liq = depth + (0.25 * vol)
            if liq <= 0.0:
                continue
            item = {
                'key': k,
                'name': v.get('name') or k.capitalize(),
                'pair': v.get('pair') or 'SCASH/USDT',
                'price_usd': round(price, 6),
                'depth_usd': round(depth, 2),
                'volume_24h_usd': round(vol, 2),
                'liquidity_usd': round(liq, 2),
                'weight_pct': 0.0,
                'url': v.get('url') or '',
            }
            active.append(item)

        tot_liq = sum(x['liquidity_usd'] for x in active)
        tot_vol = sum(x['volume_24h_usd'] for x in active)
        w_price = None
        if tot_liq > 0.0 and active:
            w_price = sum(x['price_usd'] * x['liquidity_usd'] for x in active) / tot_liq
            for x in active:
                x['weight_pct'] = round(100.0 * x['liquidity_usd'] / tot_liq, 1)
        active.sort(key=lambda x: x['liquidity_usd'], reverse=True)

        # Always keep Ourbit, NonKYC & NestEx hyperlinks present even if one API is temporarily unreachable
        present_keys = set(x['key'] for x in active)
        for req_k in ('ourbit', 'nonkyc', 'nestex'):
            if req_k not in present_keys:
                meta = _CANONICAL_EXCHANGES[req_k]
                active.append({
                    'key': req_k,
                    'name': meta['name'],
                    'pair': meta['pair'],
                    'price_usd': None,
                    'depth_usd': 0.0,
                    'volume_24h_usd': 0.0,
                    'liquidity_usd': 0.0,
                    'weight_pct': 0.0,
                    'url': meta['url'],
                })

        return {
            'ok': bool(w_price is not None and w_price > 0),
            'weighted_price_usd': round(w_price, 6) if w_price is not None else None,
            'block_value_usd': round(w_price * float(block_reward or 50.0), 4) if w_price is not None else None,
            'total_liquidity_usd': round(tot_liq, 2),
            'total_volume_24h_usd': round(tot_vol, 2),
            'exchanges': active,
            'reference_links': _REFERENCE_MARKET_LINKS,
            'updated_at': t_ep,
        }

    def _refresh_scash_market_once():
        if os.environ.get('SCASH_CI_ISOLATED_MESH') == '1' and not os.environ.get('SCASH_MARKET_TEST_URLS'):
            return _market_cache['data']
        with _market_lock:
            if _market_cache['refreshing']:
                return _market_cache['data']
            _market_cache['refreshing'] = True
        try:
            venues = {}
            ourbit_base = (os.environ.get('SCASH_OURBIT_API_BASE') or 'https://www.ourbit.com').rstrip('/')
            nonkyc_base = (os.environ.get('SCASH_NONKYC_API_BASE') or 'https://api.nonkyc.io/api/v2').rstrip('/')
            nestex_base = (os.environ.get('SCASH_NESTEX_API_BASE') or 'https://api.nestex.one').rstrip('/')
            cg_url = os.environ.get('SCASH_COINGECKO_TICKERS_URL') or 'https://api.coingecko.com/api/v3/coins/satoshi-cash-network/tickers?depth=true'
            cp_url = os.environ.get('SCASH_COINPAPRIKA_MARKETS_URL') or 'https://api.coinpaprika.com/v1/coins/scash-satoshi-cash-network/markets?quotes=USD'

            # 1) Direct Ourbit public REST v2 ticker + orderbook depth
            try:
                ob_tk = _http_get_json_wan('%s/open/api/v2/market/ticker?symbol=SCASH_USDT' % ourbit_base, timeout=4.0)
                ob_rows = (ob_tk or {}).get('data') or []
                if isinstance(ob_rows, list) and ob_rows:
                    r0 = ob_rows[0] or {}
                    p_ob = float(r0.get('last') or 0.0)
                    vol_quote = float(r0.get('amount') or 0.0)
                    if vol_quote <= 0.0 and p_ob > 0.0:
                        vol_quote = float(r0.get('volume') or 0.0) * p_ob
                    d_ob = 0.0
                    if p_ob > 0.0:
                        try:
                            ob_dp = _http_get_json_wan('%s/open/api/v2/market/depth?symbol=SCASH_USDT&depth=50' % ourbit_base, timeout=4.0)
                            dp_d = (ob_dp or {}).get('data') or {}
                            d_ob = _calc_orderbook_band_usd(dp_d.get('bids'), dp_d.get('asks'), p_ob)
                        except Exception:
                            pass
                    if p_ob > 0.0:
                        venues['ourbit'] = {
                            'name': 'Ourbit',
                            'pair': 'SCASH/USDT',
                            'price_usd': p_ob,
                            'depth_usd': d_ob,
                            'volume_24h_usd': vol_quote,
                            'url': _CANONICAL_EXCHANGES['ourbit']['url'],
                        }
            except Exception:
                pass

            # 2) Direct NonKYC public REST v2 ticker + orderbook depth
            #    IMPORTANT: On NonKYC /market/getbysymbol/SCASH_USDT, 'volume' is BASE SCASH coins (NOT USD)!
            #    Always read CoinGecko-spec 'target_volume' / explicit 'usdVolume' / 'volumeUsd', or multiply base 'volume' by p_nk!
            try:
                p_nk = 0.0
                vol_nk = 0.0
                try:
                    nk_cg = _http_get_json_wan('%s/ticker/SCASH_USDT' % nonkyc_base, timeout=3.5)
                    if isinstance(nk_cg, dict):
                        p_nk = float(nk_cg.get('last_price') or nk_cg.get('lastPrice') or 0.0)
                        if nk_cg.get('target_volume') is not None:
                            vol_nk = float(nk_cg.get('target_volume') or 0.0)
                        elif nk_cg.get('base_volume') is not None and p_nk > 0.0:
                            vol_nk = float(nk_cg.get('base_volume') or 0.0) * p_nk
                except Exception:
                    pass
                if p_nk <= 0.0 or vol_nk <= 0.0:
                    nk_tk = _http_get_json_wan('%s/market/getbysymbol/SCASH_USDT' % nonkyc_base, timeout=4.0)
                    if isinstance(nk_tk, dict):
                        if p_nk <= 0.0:
                            p_nk = float(nk_tk.get('lastPrice') or nk_tk.get('last_price') or nk_tk.get('last') or 0.0)
                        if vol_nk <= 0.0:
                            explicit_usd = nk_tk.get('usdVolume') if nk_tk.get('usdVolume') is not None else nk_tk.get('volumeUsd')
                            if explicit_usd is not None and float(explicit_usd or 0.0) > 0.0:
                                vol_nk = float(explicit_usd)
                            elif nk_tk.get('target_volume') is not None and float(nk_tk.get('target_volume') or 0.0) > 0.0:
                                vol_nk = float(nk_tk.get('target_volume'))
                            elif p_nk > 0.0:
                                # 'volume' on NonKYC getbysymbol is in base SCASH coins -> convert to USD!
                                vol_nk = float(nk_tk.get('volume') or 0.0) * p_nk
                d_nk = 0.0
                if p_nk > 0.0:
                    try:
                        nk_dp = _http_get_json_wan('%s/market/getorderbookbysymbol/SCASH_USDT' % nonkyc_base, timeout=4.0)
                        if isinstance(nk_dp, dict):
                            d_nk = _calc_orderbook_band_usd(nk_dp.get('bids'), nk_dp.get('asks'), p_nk)
                    except Exception:
                        pass
                if p_nk > 0.0:
                    venues['nonkyc'] = {
                        'name': 'NonKYC',
                        'pair': 'SCASH/USDT',
                        'price_usd': p_nk,
                        'depth_usd': d_nk,
                        'volume_24h_usd': vol_nk,
                        'url': _CANONICAL_EXCHANGES['nonkyc']['url'],
                    }
            except Exception:
                pass

            # 3) Direct NestEx public REST API v1.31 (/cg/tickers/SCASH_USDT + /cg/orderbook/SCASH_USDT + /v1/liquidity/SCASH)
            try:
                nx_tk = None
                try:
                    nx_single = _http_get_json_wan('%s/cg/tickers/SCASH_USDT' % nestex_base, timeout=4.0)
                    if isinstance(nx_single, dict) and (nx_single.get('last_price') or nx_single.get('bid') or nx_single.get('ask')):
                        nx_tk = nx_single
                    elif isinstance(nx_single, list):
                        for row in nx_single:
                            if isinstance(row, dict) and str(row.get('ticker_id') or '').upper() == 'SCASH_USDT':
                                nx_tk = row
                                break
                except Exception:
                    pass
                if nx_tk is None:
                    nx_all = _http_get_json_wan('%s/cg/tickers' % nestex_base, timeout=4.5)
                    if isinstance(nx_all, list):
                        for row in nx_all:
                            if not isinstance(row, dict):
                                continue
                            tid = str(row.get('ticker_id') or '').upper()
                            bcur = str(row.get('base_currency') or '').upper()
                            tcur = str(row.get('target_currency') or '').upper()
                            if tid == 'SCASH_USDT' or (bcur == 'SCASH' and tcur in ('USDT', 'USD', 'USDC')):
                                nx_tk = row
                                break
                if isinstance(nx_tk, dict):
                    p_nx = float(nx_tk.get('last_price') or nx_tk.get('last') or 0.0)
                    if p_nx <= 0.0:
                        b_nx = float(nx_tk.get('bid') or 0.0)
                        a_nx = float(nx_tk.get('ask') or 0.0)
                        if b_nx > 0.0 and a_nx > 0.0:
                            p_nx = 0.5 * (b_nx + a_nx)
                    # Per NestEx API v1.31, target_volume is 24h volume in USDT, base_volume is in SCASH
                    vol_nx = float(nx_tk.get('target_volume') or 0.0)
                    if vol_nx <= 0.0 and p_nx > 0.0:
                        vol_nx = float(nx_tk.get('base_volume') or 0.0) * p_nx
                    liq_rec_nx = float(nx_tk.get('liquidity') or 0.0)
                    d_nx = 0.0
                    if p_nx > 0.0:
                        try:
                            nx_dp = _http_get_json_wan('%s/cg/orderbook/SCASH_USDT?depth=100' % nestex_base, timeout=4.0)
                            if isinstance(nx_dp, dict):
                                d_nx = _calc_orderbook_band_usd(nx_dp.get('bids'), nx_dp.get('asks'), p_nx)
                        except Exception:
                            pass
                        try:
                            nx_lp = _http_get_json_wan('%s/v1/liquidity/SCASH' % nestex_base, timeout=3.5)
                            lp_d = (nx_lp or {}).get('data') or {}
                            if isinstance(lp_d, dict):
                                lp_tot = float(lp_d.get('total') or 0.0)
                                if lp_tot > 0.0:
                                    d_nx += lp_tot
                        except Exception:
                            pass
                    if d_nx <= 0.0 and liq_rec_nx > 0.0:
                        d_nx = liq_rec_nx
                    if p_nx > 0.0:
                        venues['nestex'] = {
                            'name': 'NestEx',
                            'pair': 'SCASH/USDT',
                            'price_usd': p_nx,
                            'depth_usd': d_nx,
                            'volume_24h_usd': vol_nx,
                            'url': _CANONICAL_EXCHANGES['nestex']['url'],
                        }
            except Exception:
                pass

            # 4) CoinGecko multi-exchange tickers (?depth=true) -> auto-discovers ANY new SCASH exchange + cross-checks USD volumes!
            try:
                cg_obj = _http_get_json_wan(cg_url, timeout=5.0)
                for tk in ((cg_obj or {}).get('tickers') or []):
                    if not isinstance(tk, dict):
                        continue
                    if tk.get('is_stale') or tk.get('is_anomaly'):
                        continue
                    mkt = tk.get('market') or {}
                    m_name = _w_str(mkt.get('name') or '').strip()
                    m_id = _w_str(mkt.get('identifier') or '').strip()
                    ekey = _norm_exchange_key(m_id, m_name)
                    p_usd = float((tk.get('converted_last') or {}).get('usd') or 0.0)
                    v_usd = float((tk.get('converted_volume') or {}).get('usd') or 0.0)
                    cg_d = float(tk.get('cost_to_move_up_usd') or 0.0) + float(tk.get('cost_to_move_down_usd') or 0.0)
                    if p_usd <= 0.0 or (v_usd < 1.0 and cg_d < 1.0):
                        continue
                    pair_str = '%s/%s' % (str(tk.get('base') or 'SCASH').upper(), str(tk.get('target') or 'USDT').upper())
                    t_url = str(tk.get('trade_url') or '').strip()
                    if ekey in _CANONICAL_EXCHANGES and not t_url:
                        t_url = _CANONICAL_EXCHANGES[ekey]['url']
                    elif ekey in _CANONICAL_EXCHANGES:
                        m_name = _CANONICAL_EXCHANGES[ekey]['name']
                    if ekey in venues:
                        cur = venues[ekey]
                        cur_v = float(cur.get('volume_24h_usd') or 0.0)
                        # Guard against base-coin vs USD volume unit mismatch (>4x CoinGecko's verified converted_volume.usd)
                        if (cur_v <= 0.0 and v_usd > 0.0) or (v_usd > 0.0 and cur_v > 4.0 * v_usd):
                            cur['volume_24h_usd'] = v_usd
                        if float(cur.get('depth_usd') or 0.0) <= 0.0 and cg_d > 0.0:
                            cur['depth_usd'] = cg_d
                        if t_url and not cur.get('url'):
                            cur['url'] = t_url
                    else:
                        venues[ekey] = {
                            'name': m_name or ekey.capitalize(),
                            'pair': pair_str,
                            'price_usd': p_usd,
                            'depth_usd': cg_d,
                            'volume_24h_usd': v_usd,
                            'url': t_url or 'https://www.coingecko.com/en/coins/satoshi-cash-network',
                        }
            except Exception:
                pass

            # 5) CoinPaprika multi-market feed (runs every cycle too so exchanges indexed on CoinPaprika but not CoinGecko are included!)
            try:
                cp_arr = _http_get_json_wan(cp_url, timeout=4.5)
                if isinstance(cp_arr, list):
                    for mk in cp_arr:
                        if not isinstance(mk, dict) or mk.get('outlier'):
                            continue
                        q_usd = ((mk.get('quotes') or {}).get('USD')) or {}
                        p_cp = float(q_usd.get('price') or 0.0)
                        v_cp = float(q_usd.get('volume_24h') or 0.0)
                        if p_cp <= 0.0 or v_cp < 1.0:
                            continue
                        ex_nm = _w_str(mk.get('exchange_name') or '').strip()
                        ekey = _norm_exchange_key(mk.get('exchange_id'), ex_nm)
                        if ekey not in venues:
                            venues[ekey] = {
                                'name': _CANONICAL_EXCHANGES[ekey]['name'] if ekey in _CANONICAL_EXCHANGES else (ex_nm or ekey.capitalize()),
                                'pair': str(mk.get('pair') or 'SCASH/USDT'),
                                'price_usd': p_cp,
                                'depth_usd': 0.0,
                                'volume_24h_usd': v_cp,
                                'url': str(mk.get('market_url') or (_CANONICAL_EXCHANGES.get(ekey) or {}).get('url') or 'https://www.coingecko.com/en/coins/satoshi-cash-network'),
                            }
            except Exception:
                pass

            if venues:
                snap = _compute_weighted_market_snapshot(venues, block_reward=50.0)
                with _market_lock:
                    _market_cache['data'] = snap
                    _market_cache['ts'] = _w_time.time()
            else:
                with _market_lock:
                    _market_cache['ts'] = _w_time.time() - 40.0
        finally:
            with _market_lock:
                _market_cache['refreshing'] = False
        return _market_cache['data']

    def _get_cached_scash_market():
        now_t = _w_time.time()
        with _market_lock:
            age = now_t - float(_market_cache['ts'] or 0.0)
            busy = bool(_market_cache['refreshing'])
            cur = _market_cache['data']
        if age >= 60.0 and not busy:
            _mt = _w_threading.Thread(target=_refresh_scash_market_once)
            _mt.daemon = True
            _mt.start()
        return cur

    # --- Multi-Explorer Health Cycling & Automatic Failover (v0.4.2) ---
    def _get_scash_explorer_defs():
        e1_base = 'https://explorer.scash.network'
        e2_base = 'https://scash.tv'
        if os.environ.get('SCASH_EXPLORER_TEST_URLS') == '1':
            e1_base = (os.environ.get('SCASH_EXPLORER_1_BASE') or e1_base).rstrip('/')
            e2_base = (os.environ.get('SCASH_EXPLORER_2_BASE') or e2_base).rstrip('/')
        return [
            {
                'key': 'scash_network',
                'name': 'explorer.scash.network',
                'short': 'scash.network',
                'home_url': e1_base + '/',
                'probe_url': e1_base + '/',
                'block_tpl': e1_base + '/block/{id}/20/1',
                'address_tpl': e1_base + '/address/{id}/20/1',
                'is_public': True,
            },
            {
                'key': 'scash_tv',
                'name': 'scash.tv',
                'short': 'scash.tv',
                'home_url': e2_base + '/',
                'probe_url': e2_base + '/',
                'block_tpl': e2_base + '/block/{id}',
                'address_tpl': e2_base + '/address/{id}',
                'is_public': True,
            },
            {
                'key': 'local_node',
                'name': 'Local Scash Node',
                'short': 'Local Coinbase',
                'home_url': '/local_explorer',
                'probe_url': '',
                'block_tpl': '/local_explorer?block={id}',
                'address_tpl': '/local_explorer?address={id}',
                'is_public': False,
            },
        ]

    _explorer_lock = _w_threading.Lock()
    _explorer_cache = {
        'ts': 0.0,
        'probing': False,
        'data': None,
    }

    def _build_default_explorer_snapshot():
        defs = _get_scash_explorer_defs()
        items = []
        for d in defs:
            items.append({
                'key': d['key'],
                'name': d['name'],
                'short': d['short'],
                'home_url': d['home_url'],
                'block_tpl': d['block_tpl'],
                'address_tpl': d['address_tpl'],
                'online': True if not d['is_public'] else None,
            })
        return {
            'active_key': defs[0]['key'],
            'active_name': defs[0]['name'],
            'active_url': defs[0]['home_url'],
            'checked_at': 0,
            'items': items,
        }

    def _check_single_explorer_url(probe_url, timeout=3.2):
        if not probe_url:
            return True
        try:
            req = _w_ureq.Request(probe_url, headers={
                'Accept': 'text/html,application/json,*/*;q=0.8',
                'User-Agent': 'Mozilla/5.0 (compatible; Scash-P2Pool/0.4.2; +https://github.com/emoimouto/Scash-peer-to-peer-mining-pool)',
            })
            raw = _scash_open_url(req, timeout=timeout, is_local=probe_url.startswith('http://127.0.0.1'))
            if not raw or len(raw) < 16:
                return False
            sample = raw[:4096].decode('utf-8', 'replace').lower()
            for bad_sig in ('502 bad gateway', '503 service temporarily unavailable', '504 gateway time-out', 'error code 52', 'origin is unreachable'):
                if bad_sig in sample:
                    return False
            return True
        except Exception:
            return False

    def _probe_scash_explorers_once(timeout=3.2):
        if os.environ.get('SCASH_CI_ISOLATED_MESH') == '1' and os.environ.get('SCASH_EXPLORER_TEST_URLS') != '1':
            snap = _build_default_explorer_snapshot()
            with _explorer_lock:
                _explorer_cache['data'] = snap
                _explorer_cache['ts'] = _w_time.time()
            return snap
        with _explorer_lock:
            if _explorer_cache['probing'] and _explorer_cache['data'] is not None:
                return _explorer_cache['data']
            _explorer_cache['probing'] = True
        try:
            defs = _get_scash_explorer_defs()
            items = []
            chosen = None
            for d in defs:
                ok = True if not d['is_public'] else _check_single_explorer_url(d['probe_url'], timeout=timeout)
                entry = {
                    'key': d['key'],
                    'name': d['name'],
                    'short': d['short'],
                    'home_url': d['home_url'],
                    'block_tpl': d['block_tpl'],
                    'address_tpl': d['address_tpl'],
                    'online': bool(ok),
                }
                items.append(entry)
                if ok and chosen is None:
                    chosen = entry
            if chosen is None:
                chosen = items[-1]
            snap = {
                'active_key': chosen['key'],
                'active_name': chosen['name'],
                'active_url': chosen['home_url'],
                'checked_at': int(_w_time.time()),
                'items': items,
            }
            with _explorer_lock:
                _explorer_cache['data'] = snap
                _explorer_cache['ts'] = _w_time.time()
            return snap
        finally:
            with _explorer_lock:
                _explorer_cache['probing'] = False

    def _get_cached_explorers():
        now_t = _w_time.time()
        with _explorer_lock:
            cur = _explorer_cache['data']
            age = now_t - float(_explorer_cache['ts'] or 0.0)
            busy = bool(_explorer_cache['probing'])
        if cur is None:
            cur = _build_default_explorer_snapshot()
        if age >= 90.0 and not busy:
            _et = _w_threading.Thread(target=_probe_scash_explorers_once)
            _et.daemon = True
            _et.start()
        return cur

    def _html_esc(val):
        s = _w_str(val if val is not None else '')
        return s.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;').replace('"', '&quot;').replace("'", '&#39;')

    def _resolve_block_hash_and_obj(raw_block_id):
        bid = str(raw_block_id or '').strip().lower()
        if not bid:
            return '', None
        bhash = ''
        bobj = None
        if len(bid) < 64 and bid.isdigit():
            h_int = int(bid)
            with _ledger_lock:
                rec = _ledger_state['blocks'].get(str(h_int))
                if rec and rec.get('hash'):
                    bhash = str(rec.get('hash')).strip().lower()
            try:
                _, port, u, pw = _get_rpc_conn_params()
                if not bhash:
                    r_h = _scashd_rpc_batch(port, u, pw, [('getblockhash', [h_int])], timeout=3.0)
                    if r_h and isinstance(r_h[0], (str, type(u''))):
                        bhash = str(r_h[0]).strip().lower()
                if bhash:
                    r_b = _scashd_rpc_batch(port, u, pw, [('getblock', [bhash, 2])], timeout=4.0)
                    if r_b and isinstance(r_b[0], dict):
                        bobj = r_b[0]
            except Exception:
                pass
        else:
            clean_hex = ''.join(ch for ch in bid if ch in '0123456789abcdef')
            if len(clean_hex) == 64:
                bhash = clean_hex
                try:
                    _, port, u, pw = _get_rpc_conn_params()
                    r_b = _scashd_rpc_batch(port, u, pw, [('getblock', [bhash, 2])], timeout=4.0)
                    if r_b and isinstance(r_b[0], dict):
                        bobj = r_b[0]
                except Exception:
                    pass
        return bhash, bobj

    def _cycle_and_pick_explorer_url(kind, raw_target, prefer_key=''):
        k_norm = 'address' if str(kind or '').strip().lower() == 'address' else 'block'
        raw_s = str(raw_target or '').strip()
        if k_norm == 'address':
            try:
                from p2pool.bitcoin import data as _bd_ex
                clean_id = str(_bd_ex._strip_scash_worker_suffix(raw_s) or '').strip()
            except Exception:
                clean_id = raw_s.split('.')[0].strip()
        else:
            bhash, _ = _resolve_block_hash_and_obj(raw_s)
            clean_id = bhash if bhash else raw_s

        if not clean_id:
            snap = _probe_scash_explorers_once(timeout=2.5)
            return snap.get('active_url') or '/local_explorer'

        defs = _get_scash_explorer_defs()
        if prefer_key:
            for d in defs:
                if d['key'] == prefer_key:
                    tpl = d['address_tpl'] if k_norm == 'address' else d['block_tpl']
                    if d['is_public'] and k_norm == 'block' and len(clean_id) != 64:
                        break
                    return tpl.replace('{id}', clean_id)

        # If a public block explorer requires a 64-hex block hash and we only have an unresolved height, use local_explorer
        if k_norm == 'block' and len(clean_id) != 64:
            return '/local_explorer?block=' + clean_id

        now_t = _w_time.time()
        with _explorer_lock:
            cached = _explorer_cache['data']
            cache_age = now_t - float(_explorer_cache['ts'] or 0.0)

        if cached is not None and cache_age <= 45.0 and cached.get('checked_at'):
            for it in (cached.get('items') or []):
                if it.get('online'):
                    tpl = it.get('address_tpl') if k_norm == 'address' else it.get('block_tpl')
                    if tpl:
                        return str(tpl).replace('{id}', clean_id)

        snap = _probe_scash_explorers_once(timeout=2.5)
        for it in (snap.get('items') or []):
            if it.get('online'):
                tpl = it.get('address_tpl') if k_norm == 'address' else it.get('block_tpl')
                if tpl:
                    return str(tpl).replace('{id}', clean_id)
        return ('/local_explorer?address=' + clean_id) if k_norm == 'address' else ('/local_explorer?block=' + clean_id)

    def _decode_vout_scash_address(vout):
        if not isinstance(vout, dict):
            return ''
        spk = vout.get('scriptPubKey') or {}
        a1 = spk.get('address')
        if a1:
            return str(a1).strip().lower()
        for ax in (spk.get('addresses') or []):
            if ax:
                return str(ax).strip().lower()
        spk_hex = str(spk.get('hex') or '').lower()
        if len(spk_hex) == 44 and spk_hex.startswith('0014'):
            try:
                return str(_w_b32.encode_scash_address(_w_binascii.unhexlify(spk_hex[4:]), 'scash') or '').strip().lower()
            except Exception:
                pass
        return ''

    def _render_local_explorer_html(_wb_ref, block_q='', addr_q=''):
        defs = _get_scash_explorer_defs()
        e1_blk = defs[0]['block_tpl']
        e2_blk = defs[1]['block_tpl']
        e1_adr = defs[0]['address_tpl']
        e2_adr = defs[1]['address_tpl']
        parts = [
            '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">',
            '<meta name="viewport" content="width=device-width,initial-scale=1">',
            '<title>Scash P2Pool v0.4.2 — Local Full-Node Block &amp; Payout Explorer</title>',
            '<style>',
            'body{background:#120b1e;color:#f3ecff;font-family:Inter,system-ui,-apple-system,sans-serif;max-width:920px;margin:28px auto;padding:0 16px;line-height:1.55}',
            '.card{background:#1b112c;border:1px solid rgba(77,238,234,0.45);border-radius:14px;padding:18px 20px;margin-bottom:16px;box-shadow:0 10px 28px rgba(0,0,0,0.4)}',
            'h1{font-size:18px;margin:0 0 6px;color:#4deeea}h2{font-size:14px;margin:0 0 10px;color:#ffd166;text-transform:uppercase;letter-spacing:0.04em}',
            'code,.mono{font-family:JetBrains Mono,Consolas,monospace;font-size:12px}',
            'a{color:#4deeea;text-decoration:none}a:hover{text-decoration:underline}',
            'table{width:100%;border-collapse:collapse;font-size:12px;margin-top:8px}th,td{padding:8px 10px;border-bottom:1px solid rgba(168,85,247,0.22);text-align:left}',
            'th{color:#d8b4fe;background:#24163b}.amt{color:#34d399;font-weight:700;text-align:right}.pill{display:inline-block;padding:2px 8px;border-radius:999px;font-size:11px;border:1px solid rgba(77,238,234,0.5);background:#140b23;margin-right:6px}',
            '</style></head><body>',
            '<div class="card"><div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px">',
            '<div><h1>Scash P2Pool (v0.4.2) &mdash; Local Scash Core 30.4 Coinbase &amp; Payout Inspector</h1>',
            '<div style="font-size:12px;color:#c4b5fd">100% trustless verification directly from your local <code>scashd</code> blockchain &amp; P2Pool ledger (built-in fallback when external web explorers are unreachable).</div></div>',
            '<a class="pill" href="/static/">&larr; Back to Dashboard</a></div></div>',
        ]
        if block_q:
            bhash, bobj = _resolve_block_hash_and_obj(block_q)
            parts.append('<div class="card"><h2>On-Chain Block Inspection</h2>')
            if bobj and isinstance(bobj, dict):
                bh_s = _html_esc(bobj.get('hash') or bhash)
                ht_i = int(bobj.get('height') or 0)
                ts_i = int(bobj.get('time') or 0)
                iso_t = _w_time.strftime('%Y-%m-%d %H:%M:%S UTC', _w_time.gmtime(ts_i)) if ts_i > 0 else '—'
                conf_i = int(bobj.get('confirmations') or 0)
                txs = bobj.get('tx') or []
                cb_tx = txs[0] if (txs and isinstance(txs[0], dict)) else {}
                parts.append('<div class="mono" style="font-size:12px;margin-bottom:10px">')
                parts.append('<div><strong>Block Height:</strong> #%d (%d confirmations)</div>' % (ht_i, conf_i))
                parts.append('<div><strong>Block Hash:</strong> %s</div>' % bh_s)
                parts.append('<div><strong>Timestamp:</strong> %s</div>' % _html_esc(iso_t))
                parts.append('<div style="margin-top:8px"><strong>External Explorers:</strong> ')
                parts.append('<a class="pill" target="_blank" rel="noopener" href="%s">explorer.scash.network &#8599;</a>' % _html_esc(e1_blk.replace('{id}', str(bobj.get('hash') or bhash))))
                parts.append('<a class="pill" target="_blank" rel="noopener" href="%s">scash.tv &#8599;</a></div></div>' % _html_esc(e2_blk.replace('{id}', str(bobj.get('hash') or bhash))))
                parts.append('<h2>Coinbase Transaction (tx[0]) Direct Miner Payouts</h2>')
                parts.append('<table><thead><tr><th>#</th><th>Recipient Wallet (scash1...)</th><th style="text-align:right">Payout (SCASH)</th></tr></thead><tbody>')
                for idx, vo in enumerate(cb_tx.get('vout') or []):
                    if not isinstance(vo, dict):
                        continue
                    val = float(vo.get('value') or 0.0)
                    spk = vo.get('scriptPubKey') or {}
                    ad = _decode_vout_scash_address(vo)
                    if val <= 0.0 and str(spk.get('type') or '') == 'nulldata':
                        continue
                    ad_cell = ('<a class="mono" href="/local_explorer?address=%s">%s</a>' % (_html_esc(ad), _html_esc(ad))) if ad else ('<span class="mono" style="color:#a78bfa">%s</span>' % _html_esc(spk.get('type') or 'script'))
                    parts.append('<tr><td class="mono">%d</td><td>%s</td><td class="mono amt">%.8f SCASH</td></tr>' % (idx, ad_cell, val))
                parts.append('</tbody></table>')
            else:
                parts.append('<div class="mono">Block <strong>%s</strong> not found in local scashd yet (node may still be syncing).</div>' % _html_esc(block_q))
                if len(bhash) == 64:
                    parts.append('<div style="margin-top:8px"><a class="pill" target="_blank" rel="noopener" href="%s">Open on explorer.scash.network &#8599;</a><a class="pill" target="_blank" rel="noopener" href="%s">Open on scash.tv &#8599;</a></div>' % (_html_esc(e1_blk.replace('{id}', bhash)), _html_esc(e2_blk.replace('{id}', bhash))))
            parts.append('</div>')

        if addr_q:
            try:
                from p2pool.bitcoin import data as _bd_loc
                clean_a = str(_bd_loc._strip_scash_worker_suffix(addr_q) or '').strip().lower()
            except Exception:
                clean_a = str(addr_q).strip().split('.')[0].lower()
            lg_a = _summarize_ledger_stats(wallet_addr=clean_a)
            with _ledger_lock:
                all_recs = sorted(list(_ledger_state['blocks'].values()), key=lambda r: int(r.get('height') or 0), reverse=True)
            paid_rows = []
            for r in all_recs:
                pmap = r.get('payouts') or {}
                amt = float(pmap.get(clean_a) or 0.0)
                if amt > 0.0:
                    paid_rows.append((int(r.get('height') or 0), str(r.get('hash') or ''), int(r.get('ts') or 0), amt))
            parts.append('<div class="card"><h2>On-Chain P2Pool Payout History for Wallet</h2>')
            parts.append('<div class="mono" style="margin-bottom:10px"><div><strong>Wallet:</strong> %s</div>' % _html_esc(clean_a))
            parts.append('<div><strong>7d:</strong> %.4f SCASH &bull; <strong>30d:</strong> %.4f SCASH &bull; <strong>All-Time:</strong> %.4f SCASH (%d blocks paid)</div>' % (
                float(lg_a.get('miner_scash_7d') or 0.0),
                float(lg_a.get('miner_scash_30d') or 0.0),
                float(lg_a.get('miner_scash_all_time') or 0.0),
                int(lg_a.get('miner_blocks_paid') or 0),
            ))
            parts.append('<div style="margin-top:8px"><strong>External Explorers:</strong> ')
            parts.append('<a class="pill" target="_blank" rel="noopener" href="%s">explorer.scash.network &#8599;</a>' % _html_esc(e1_adr.replace('{id}', clean_a)))
            parts.append('<a class="pill" target="_blank" rel="noopener" href="%s">scash.tv &#8599;</a></div></div>' % _html_esc(e2_adr.replace('{id}', clean_a)))
            if paid_rows:
                parts.append('<table><thead><tr><th>Block</th><th>Block Hash</th><th>Time (UTC)</th><th style="text-align:right">Your Coinbase Payout</th></tr></thead><tbody>')
                for ht_i, bh_s, ts_i, amt_v in paid_rows[:100]:
                    iso_t = _w_time.strftime('%Y-%m-%d %H:%M:%S', _w_time.gmtime(ts_i)) if ts_i > 0 else '—'
                    short_h = (bh_s[:14] + '...' + bh_s[-8:]) if len(bh_s) >= 24 else bh_s
                    parts.append('<tr><td class="mono"><a href="/local_explorer?block=%s">#%d</a></td><td class="mono"><a href="/explorer_go?type=block&amp;id=%s" target="_blank" rel="noopener">%s &#8599;</a></td><td class="mono">%s</td><td class="mono amt">+%.8f SCASH</td></tr>' % (
                        _html_esc(bh_s or str(ht_i)), ht_i, _html_esc(bh_s or str(ht_i)), _html_esc(short_h), _html_esc(iso_t), amt_v
                    ))
                parts.append('</tbody></table>')
            else:
                parts.append('<div class="mono" style="color:#c4b5fd">No solved P2Pool coinbase payouts recorded for this address in local scanned blocks yet.</div>')
            parts.append('</div>')

        if not block_q and not addr_q:
            lg_all = _summarize_ledger_stats()
            parts.append('<div class="card"><h2>Recent Solved Scash P2Pool Blocks (Local Blockchain Ledger)</h2>')
            rbs = lg_all.get('recent_blocks') or []
            if rbs:
                parts.append('<table><thead><tr><th>Block</th><th>Block Hash</th><th>Time (UTC)</th><th style="text-align:right">Reward</th></tr></thead><tbody>')
                for b in rbs:
                    bh_s = str(b.get('hash') or '')
                    ht_i = int(b.get('number') or 0)
                    ts_i = int(b.get('ts') or 0)
                    iso_t = _w_time.strftime('%Y-%m-%d %H:%M:%S', _w_time.gmtime(ts_i)) if ts_i > 0 else '—'
                    short_h = (bh_s[:16] + '...' + bh_s[-8:]) if len(bh_s) >= 26 else bh_s
                    parts.append('<tr><td class="mono"><a href="/local_explorer?block=%s">#%d</a></td><td class="mono"><a href="/explorer_go?type=block&amp;id=%s" target="_blank" rel="noopener">%s &#8599;</a></td><td class="mono">%s</td><td class="mono amt">%.8f SCASH</td></tr>' % (
                        _html_esc(bh_s or str(ht_i)), ht_i, _html_esc(bh_s or str(ht_i)), _html_esc(short_h), _html_esc(iso_t), float(b.get('reward') or 50.0)
                    ))
                parts.append('</tbody></table>')
            else:
                parts.append('<div class="mono">No P2Pool blocks recorded in local ledger yet.</div>')
            parts.append('</div>')

        parts.append('</body></html>')
        return ''.join(parts)

    class _ScashExplorerGoResource(_tw_resource.Resource):
        isLeaf = True
        def __init__(self, mode='go', wb_ref=None):
            _tw_resource.Resource.__init__(self)
            self.mode = mode
            self.wb_ref = wb_ref
        def render_GET(self, request):
            def _arg(k):
                vals = request.args.get(k, request.args.get(k.encode('utf-8'), [None]))
                v = vals[0] if vals else None
                return v.decode('utf-8', 'replace') if isinstance(v, bytes) else v
            if self.mode == 'local':
                request.setHeader('Content-Type', 'text/html; charset=utf-8')
                request.setHeader('Cache-Control', 'no-store')
                html_s = _render_local_explorer_html(
                    self.wb_ref,
                    block_q=_arg('block') or '',
                    addr_q=_arg('address') or '',
                )
                return html_s if isinstance(html_s, bytes) else html_s.encode('utf-8')
            kind = _arg('type') or ('address' if _arg('address') else 'block')
            tid = _arg('id') or _arg('block') or _arg('address') or ''
            pref = _arg('prefer') or ''
            dest = _cycle_and_pick_explorer_url(kind, tid, prefer_key=pref)
            request.setResponseCode(302)
            request.setHeader('Location', dest.encode('utf-8') if isinstance(dest, type(u'')) and bytes is str else dest)
            request.setHeader('Cache-Control', 'no-store')
            body = '<html><body>Redirecting to working Scash explorer: <a href="%s">%s</a></body></html>' % (_html_esc(dest), _html_esc(dest))
            return body if isinstance(body, bytes) else body.encode('utf-8')

    _sc_sync_lock = _w_threading.Lock()
    _sc_sync_tracker = {
        'boot_ts': _w_time.time(),
        'last_items_len': 0,
        'last_ver_len': 0,
        'last_growth_ts': _w_time.time(),
        'settled': False,
    }

    def _get_sharechain_sync_state(_wb_ref, now_ts=None):
        t_now = float(now_ts if now_ts is not None else _w_time.time())
        p_cnt = 0
        tot_n = 0
        ver_n = 0
        ch_h = 0
        real_len = 5760
        try:
            _node = getattr(_wb_ref, 'node', None)
            _p2pn = getattr(_node, 'p2p_node', None)
            if _p2pn is not None and getattr(_p2pn, 'peers', None) is not None:
                p_cnt = len(_p2pn.peers)
            _tr = getattr(_node, 'tracker', None)
            _net = getattr(_node, 'net', None)
            if _net is not None:
                real_len = int(getattr(_net, 'REAL_CHAIN_LENGTH', 5760))
            if _tr is not None and hasattr(_tr, 'items'):
                tot_n = len(_tr.items)
                _ver_obj = getattr(_tr, 'verified', None)
                if _ver_obj is not None and hasattr(_ver_obj, 'items'):
                    ver_n = len(_ver_obj.items)
                _best = getattr(getattr(_node, 'best_share_var', None), 'value', None)
                if _best is not None and _best in _tr.items:
                    ch_h = int(_tr.get_height(_best))
        except Exception:
            pass

        if os.environ.get('SCASH_CI_FAST_DIFF') == '1' or os.environ.get('SCASH_SKIP_SHARECHAIN_GATE') == '1':
            return {
                'syncing': False,
                'settled': True,
                'peers': int(p_cnt),
                'chain_height': int(ch_h),
                'verified_shares': int(ver_n),
                'total_shares': int(tot_n),
                'status_text': 'Ready',
            }

        with _sc_sync_lock:
            age = max(0.0, t_now - float(_sc_sync_tracker['boot_ts']))
            if (
                (tot_n - _sc_sync_tracker['last_items_len']) >= 6
                or ((tot_n > _sc_sync_tracker['last_items_len']) and (ver_n == 0 or tot_n > ver_n))
                or ((ver_n - _sc_sync_tracker['last_ver_len']) >= 6 and ver_n < (min(int(ch_h), int(real_len)) - 5))
            ):
                _sc_sync_tracker['last_growth_ts'] = t_now
            _sc_sync_tracker['last_items_len'] = tot_n
            _sc_sync_tracker['last_ver_len'] = ver_n
            since_growth = max(0.0, t_now - float(_sc_sync_tracker['last_growth_ts']))

            if _sc_sync_tracker['settled'] or age >= 75.0:
                _sc_sync_tracker['settled'] = True
                return {
                    'syncing': False,
                    'settled': True,
                    'peers': int(p_cnt),
                    'chain_height': int(ch_h),
                    'verified_shares': int(ver_n),
                    'total_shares': int(tot_n),
                    'status_text': 'Sharechain synced',
                }

            # 1) Brief 7s startup window to let LAN/WAN peers connect before mining at genesis diff
            if p_cnt == 0 and tot_n == 0:
                if age < 7.0:
                    return {
                        'syncing': True,
                        'settled': False,
                        'peers': 0,
                        'chain_height': 0,
                        'verified_shares': 0,
                        'total_shares': 0,
                        'status_text': 'Connecting to P2Pool peers (:8344)...',
                    }
                _sc_sync_tracker['settled'] = True
                return {
                    'syncing': False,
                    'settled': True,
                    'peers': 0,
                    'chain_height': 0,
                    'verified_shares': 0,
                    'total_shares': 0,
                    'status_text': 'Solo/Seed ready (0 peers)',
                }

            # 2) Peer(s) connected: wait while share batches are actively streaming or 24h window is verifying
            target_ver = min(int(ch_h), int(real_len))
            if p_cnt > 0 and tot_n == 0 and age < 20.0:
                return {
                    'syncing': True,
                    'settled': False,
                    'peers': int(p_cnt),
                    'chain_height': 0,
                    'verified_shares': 0,
                    'total_shares': 0,
                    'status_text': 'Downloading P2Pool sharechain from %d peer(s)...' % int(p_cnt),
                }
            if since_growth < 3.5 or (tot_n > ver_n and since_growth < 12.0 and age < 60.0) or (target_ver >= 50 and ver_n < (target_ver - 10) and since_growth < 12.0 and age < 60.0):
                return {
                    'syncing': True,
                    'settled': False,
                    'peers': int(p_cnt),
                    'chain_height': int(ch_h),
                    'verified_shares': int(ver_n),
                    'total_shares': int(tot_n),
                    'status_text': 'Verifying P2Pool sharechain (%d / %d shares)...' % (int(ver_n), int(max(tot_n, target_ver))),
                }

            _sc_sync_tracker['settled'] = True
            return {
                'syncing': False,
                'settled': True,
                'peers': int(p_cnt),
                'chain_height': int(ch_h),
                'verified_shares': int(ver_n),
                'total_shares': int(tot_n),
                'status_text': 'Sharechain synced',
            }

    def _maybe_start_v032_telemetry_daemons(_wb_ref):
        if not _hr_sampler_started['active']:
            _hr_sampler_started['active'] = True
            def _hr_loop():
                while True:
                    try:
                        _sample_hashrate_rings(_wb_ref)
                    except Exception:
                        pass
                    _w_time.sleep(5.0)
            _ht = _w_threading.Thread(target=_hr_loop)
            _ht.daemon = True
            _ht.start()

        if not _ledger_daemon_started['active']:
            _ledger_daemon_started['active'] = True
            def _lg_loop():
                _w_time.sleep(8.0)
                while True:
                    try:
                        _sync_p2pool_ledger_once(_wb_ref, max_backfill_blocks=400)
                        with _ledger_lock:
                            min_s = _ledger_state['min_scanned_height']
                            ch = _ledger_state['chain']
                        target_floor = 140000 if ch in ('scash', 'main') else 1
                        if min_s is not None and int(min_s) > target_floor:
                            _w_time.sleep(1.0)
                            continue
                    except Exception:
                        pass
                    _w_time.sleep(15.0)
            _lt = _w_threading.Thread(target=_lg_loop)
            _lt.daemon = True
            _lt.start()
        _get_cached_scash_market()
        _get_cached_explorers()

    def _build_pool_telemetry_payload(_wb_ref, wallet_param=None):
        w_eff = (wallet_param or _xmrig_mgr.GLOBAL_XMRIG.wallet or '').strip()
        # Ensure initial tip scan runs immediately if ledger hasn't scanned yet
        with _ledger_lock:
            uninitialized = (_ledger_state['max_scanned_height'] is None and not _ledger_state['scanning'])
        if uninitialized:
            _init_lt = _w_threading.Thread(target=_sync_p2pool_ledger_once, args=(_wb_ref, 100))
            _init_lt.daemon = True
            _init_lt.start()
        rates = _sample_hashrate_rings(_wb_ref)
        ledger = _summarize_ledger_stats(wallet_addr=w_eff)
        market = _get_cached_scash_market()
        explorers = _get_cached_explorers()
        sc_sync = _get_sharechain_sync_state(_wb_ref)
        return {
            'ok': True,
            'version': '0.4.2',
            'hashrates': rates,
            'ledger': ledger,
            'market': market,
            'explorers': explorers,
            'sharechain_sync': sc_sync,
        }

    def _build_miningcore_pool_payload(_wb_ref):
        now_ts = _w_time.time()
        iso_now = _w_time.strftime('%Y-%m-%dT%H:%M:%SZ', _w_time.gmtime(now_ts))
        nd = _query_live_scashd_node() or {}
        blk_h = int(nd.get('blocks') or 0)
        net_diff = float(nd.get('difficulty') or 0.0)
        net_conns = int(nd.get('connections') or 0)
        net_hr = float(nd.get('networkhashps') or (net_diff * 4294967296.0 / 600.0 if net_diff > 0 else 0.0))

        pool_hr = 0.0
        shares_ps = 0.0
        miners_cnt = 0
        workers_cnt = 0
        total_blocks = 0
        last_block_iso = None

        try:
            from p2pool import data as _p2p_data
            _node = getattr(_wb_ref, 'node', None)
            _tracker = getattr(_node, 'tracker', None)
            _net = getattr(_node, 'net', None)
            _best = getattr(getattr(_node, 'best_share_var', None), 'value', None)
            if _best is not None and _tracker is not None and _best in _tracker.items:
                _ch_h = int(_tracker.get_height(_best))
                _real_len = int(getattr(_net, 'REAL_CHAIN_LENGTH', 5760))
                _scan_n = min(_ch_h, _real_len)
                if _ch_h >= 2:
                    try:
                        _lb = min(_ch_h, 360, _real_len)
                        if _lb >= 2:
                            pool_hr = float(_p2p_data.get_pool_attempts_per_second(_tracker, _best, _lb))
                            _s_tip = _tracker.items[_best]
                            _s_old = _tracker.items[_tracker.get_nth_parent_hash(_best, _lb - 1)]
                            _dt = max(1.0, float(_s_tip.timestamp - _s_old.timestamp))
                            shares_ps = round(float(_lb - 1) / _dt, 4)
                            # If actively mining right now (tip share < 300s old) after an earlier offline gap,
                            # measure the contiguous active window (no > 300s gap between shares, up to 60 shares)
                            if (now_ts - float(_s_tip.timestamp)) <= 900.0:
                                _act_n = 1
                                _cur_h = _best
                                _prev_t = float(_s_tip.timestamp)
                                for _ in range(min(_ch_h - 1, 60)):
                                    _par_h = _tracker.items[_cur_h].previous_hash
                                    if _par_h not in _tracker.items:
                                        break
                                    _par_t = float(_tracker.items[_par_h].timestamp)
                                    if (_prev_t - _par_t) > 900.0:
                                        break
                                    _act_n += 1
                                    _cur_h = _par_h
                                    _prev_t = _par_t
                                if _act_n >= 3 and _act_n < _lb:
                                    _recent_hr = float(_p2p_data.get_pool_attempts_per_second(_tracker, _best, _act_n))
                                    pool_hr = _recent_hr
                                    _dt_r = max(1.0, float(_s_tip.timestamp) - _prev_t)
                                    shares_ps = round(float(_act_n - 1) / _dt_r, 4)
                    except Exception:
                        pass
                elif _ch_h == 1:
                    try:
                        _s0 = _tracker.items[_best]
                        _att = float(2**256) / max(1.0, float(_s0.target) + 1.0)
                        _dt1 = max(15.0, float(now_ts - _s0.timestamp))
                        pool_hr = _att / _dt1
                        shares_ps = round(1.0 / _dt1, 4)
                    except Exception:
                        pass

                _scripts = set()
                _solved_ts = []
                for _sh in _tracker.get_chain(_best, _scan_n):
                    _sc = getattr(_sh, 'new_script', None)
                    if _sc:
                        _scripts.add(_sc)
                    try:
                        if getattr(_sh, 'pow_hash', None) is not None and getattr(_sh, 'header', None) is not None:
                            if _sh.pow_hash <= _sh.header['bits'].target:
                                _solved_ts.append(int(_sh.timestamp))
                    except Exception:
                        pass
                if not _scripts and hasattr(_p2p_data, 'get_expected_payouts'):
                    try:
                        _exp = _p2p_data.get_expected_payouts(_tracker, _best, 2**256 - 1, 5000000000, _net) or {}
                        for _ek in _exp.keys():
                            if _ek and int(_exp.get(_ek) or 0) > 0:
                                _scripts.add(_ek)
                    except Exception:
                        pass
                miners_cnt = len(_scripts)
                total_blocks = len(_solved_ts)
                if _solved_ts:
                    last_block_iso = _w_time.strftime('%Y-%m-%dT%H:%M:%SZ', _w_time.gmtime(max(_solved_ts)))
        except Exception:
            pass
        try:
            _lg_sum = _summarize_ledger_stats()
            if int(_lg_sum.get('pool_blocks_all_time') or 0) > total_blocks:
                total_blocks = int(_lg_sum['pool_blocks_all_time'])
            if _lg_sum.get('last_block_ts') and not last_block_iso:
                last_block_iso = _w_time.strftime('%Y-%m-%dT%H:%M:%SZ', _w_time.gmtime(int(_lg_sum['last_block_ts'])))
        except Exception:
            pass

        try:
            _xst = _xmrig_mgr.GLOBAL_XMRIG.get_status() or {}
            if _xst.get('running'):
                _lhr = float(_xst.get('hashrate_hs') or 0.0)
                if _lhr > pool_hr:
                    pool_hr = _lhr
                if miners_cnt < 1:
                    miners_cnt = 1
            _st_mon = getattr(_wb_ref, 'local_rate_monitor', None)
            if _st_mon is not None:
                _datums = [x for x in _st_mon.get_datums_in_last()[0]]
                _wset = set(d.get('user') for d in _datums if isinstance(d, dict) and d.get('user'))
                workers_cnt = max(miners_cnt, len(_wset))
            else:
                workers_cnt = miners_cnt
        except Exception:
            workers_cnt = miners_cnt

        return {
            'id': 'scash-p2pool',
            'coin': {
                'type': 'SCASH',
                'name': 'Satoshicash',
                'symbol': 'SCASH',
                'website': 'https://scashnetwork.org',
                'market': 'SCASH-USDT',
                'family': 'bitcoin',
                'algorithm': 'RandomSCASH',
            },
            'ports': {
                '8345': {
                    'name': 'Decentralized P2Pool Local Stratum (rx/scash)',
                    'listenAddress': '127.0.0.1',
                    'difficulty': 0.0625,
                    'varDiff': {
                        'minDiff': 0.015625,
                        'maxDiff': None,
                        'targetTime': 15,
                        'retargetTime': 60,
                        'variancePercent': 30,
                    },
                }
            },
            'paymentProcessing': {
                'enabled': True,
                'minimumPayment': 0.0,
                'payoutScheme': 'PPLNS',
                'payoutSchemeConfig': {'factor': 1.0},
            },
            'clientConnectionTimeout': 600,
            'jobRebroadcastTimeout': 15,
            'blockRefreshInterval': 1000,
            'poolFeePercent': 0.0,
            'address': '',
            'addressInfoLink': (_get_cached_explorers().get('active_url') if str(_get_cached_explorers().get('active_url') or '').startswith('http') else 'https://explorer.scash.network/'),
            'poolStats': {
                'connectedMiners': int(miners_cnt),
                'connectedWorkers': int(max(miners_cnt, workers_cnt)),
                'poolHashrate': round(float(pool_hr), 2),
                'sharesPerSecond': float(shares_ps),
            },
            'networkStats': {
                'networkType': 'main',
                'networkHashrate': round(float(net_hr), 2),
                'networkDifficulty': float(net_diff),
                'lastNetworkBlockTime': iso_now,
                'blockHeight': int(blk_h),
                'connectedPeers': int(net_conns),
                'rewardType': 'POW',
            },
            'topMiners': [],
            'totalPaid': 0.0,
            'totalBlocks': int(total_blocks),
            'lastPoolBlockTime': last_block_iso,
            'blockReward': 50.0,
            'updatedAt': iso_now,
            'updatedAtEpoch': int(now_ts),
        }

    def _read_ghpages_token():
        tok = (os.environ.get('SCASH_GHPAGES_TOKEN') or '').strip()
        if tok:
            return tok
        dirs = ['.']
        try:
            _here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
            for _d in (_here, os.path.dirname(_here)):
                if _d and _d not in dirs:
                    dirs.append(_d)
        except Exception:
            pass
        try:
            _sdd = os.environ.get('SCASH_ACTIVE_DATADIR') or _scash_nodes.get_scash_datadir()
            if _sdd and _sdd not in dirs:
                dirs.append(_sdd)
        except Exception:
            pass
        for _base in dirs:
            for _fn in ('ghpages_token.txt', 'ghpages_token.txt.txt', '.ghpages_token'):
                try:
                    _fp = os.path.join(_base, _fn)
                    if os.path.isfile(_fp):
                        _t = open(_fp, 'r').read().strip()
                        if _t:
                            return _t
                except Exception:
                    pass
        return ''

    def _push_ghpages_snapshot_once(tok, repo_slug, payload_obj, push_state=None):
        api_base = (os.environ.get('SCASH_GH_API_BASE') or 'https://api.github.com').rstrip('/')
        raw_base = (os.environ.get('SCASH_GH_RAW_BASE') or 'https://raw.githubusercontent.com').rstrip('/')
        now_ep = int(_w_time.time())
        if push_state is None:
            push_state = {'history': [], 'last_miners': None, 'last_blocks': None, 'last_push_ts': 0}

        # Enforce GitHub Pages soft limit (<= 9 builds per rolling 3600s hour; official cap is 10/hour)
        push_state['history'] = [t for t in push_state.get('history', []) if (now_ep - t) < 3600]
        if len(push_state['history']) >= 9:
            return False

        p0 = (payload_obj.get('pools') or [{}])[0]
        ps = p0.get('poolStats') or {}
        local_hr = float(ps.get('poolHashrate') or 0.0)
        local_miners = int(ps.get('connectedMiners') or 0)
        local_blocks = int(p0.get('totalBlocks') or 0)

        event_changed = (
            (push_state.get('last_miners') is not None and local_miners != push_state.get('last_miners'))
            or (push_state.get('last_blocks') is not None and local_blocks != push_state.get('last_blocks'))
        )
        since_last = now_ep - int(push_state.get('last_push_ts') or 0)
        # Push within 60s when miners join/leave or a block is solved; otherwise pace steady-state updates at 390s (~9/hr)
        min_gap = 60 if event_changed else 390
        if push_state.get('last_push_ts') and since_last < min_gap:
            return False

        try:
            r_req = _w_ureq.Request('%s/%s/gh-pages/api/pools.json' % (raw_base, repo_slug), headers={'User-Agent': 'Mozilla/5.0 (compatible; Scash-P2Pool/0.4.2; +https://github.com/emoimouto/Scash-peer-to-peer-mining-pool)'})
            r_txt = _w_wan_opener.open(r_req, timeout=4.0).read().decode('utf-8', 'replace')
            r_obj = (_w_json.loads(r_txt) or {}).get('pools') or []
            if r_obj:
                r_ep = int(r_obj[0].get('updatedAtEpoch') or 0)
                r_ps = r_obj[0].get('poolStats') or {}
                r_hr = float(r_ps.get('poolHashrate') or 0.0)
                r_miners = int(r_ps.get('connectedMiners') or 0)
                r_blocks = int(r_obj[0].get('totalBlocks') or 0)
                r_age = now_ep - r_ep
                # Multi-rig coordination: don't double-push right after another rig updated gh-pages
                if r_age < (55 if (local_miners != r_miners or local_blocks != r_blocks) else 360):
                    return False
                # Don't let an idle rig overwrite an active rig's live hashrate for 15 minutes
                if local_hr <= 0.0 and r_hr > 0.0 and r_age < 900:
                    return False
                # Avoid wasting hourly builds pushing identical 0-miner idle state more than once per 30 minutes
                if local_hr <= 0.0 and r_hr <= 0.0 and local_miners == 0 and r_miners == 0 and r_age < 1800:
                    return False
        except Exception:
            pass

        def _gh_call(method, path, body_dict):
            url = '%s/repos/%s%s' % (api_base, repo_slug, path)
            data = _w_json.dumps(body_dict).encode('utf-8')
            hdrs = {
                'Authorization': 'Bearer ' + tok,
                'Accept': 'application/vnd.github+json',
                'Content-Type': 'application/json',
                'User-Agent': 'Mozilla/5.0 (compatible; Scash-P2Pool/0.4.2; +https://github.com/emoimouto/Scash-peer-to-peer-mining-pool)',
            }
            req = _w_ureq.Request(url, data, hdrs)
            req.get_method = lambda: method
            resp = _w_wan_opener.open(req, timeout=8.0).read().decode('utf-8', 'replace')
            return _w_json.loads(resp)

        json_body = _w_json.dumps(payload_obj, indent=2, sort_keys=True) + chr(10)
        tree_res = _gh_call('POST', '/git/trees', {
            'tree': [
                {'path': '.nojekyll', 'mode': '100644', 'type': 'blob', 'content': ''},
                {'path': 'index.html', 'mode': '100644', 'type': 'blob', 'content': _GHPAGES_INDEX_HTML},
                {'path': 'api/pools', 'mode': '100644', 'type': 'blob', 'content': json_body},
                {'path': 'api/pools.json', 'mode': '100644', 'type': 'blob', 'content': json_body},
            ]
        })
        commit_res = _gh_call('POST', '/git/commits', {
            'message': 'Update live Scash P2Pool stats snapshot [skip ci]',
            'tree': tree_res['sha'],
            'parents': [],
        })
        c_sha = commit_res['sha']
        try:
            _gh_call('PATCH', '/git/refs/heads/gh-pages', {'sha': c_sha, 'force': True})
        except Exception:
            _gh_call('POST', '/git/refs', {'ref': 'refs/heads/gh-pages', 'sha': c_sha})

        push_state['history'].append(now_ep)
        push_state['last_push_ts'] = now_ep
        push_state['last_miners'] = local_miners
        push_state['last_blocks'] = local_blocks
        return True

    def _maybe_start_ghpages_publisher(_wb_ref):
        if _ghpages_started['active']:
            return
        tok = _read_ghpages_token()
        if not tok:
            return
        _ghpages_started['active'] = True
        try:
            import sys as _w_sys
            _w_sys.stdout.write('[Stats API] GitHub Pages auto-publisher enabled (gh-pages /api/pools)' + chr(10))
            _w_sys.stdout.flush()
        except Exception:
            pass
        repo_slug = (os.environ.get('SCASH_GHPAGES_REPO') or 'emoimouto/Scash-peer-to-peer-mining-pool').strip()
        push_state = {'history': [], 'last_miners': None, 'last_blocks': None, 'last_push_ts': 0}

        def _loop():
            _w_time.sleep(20.0)
            while True:
                try:
                    cur_tok = _read_ghpages_token()
                    if cur_tok:
                        payload = {'pools': [_build_miningcore_pool_payload(_wb_ref)]}
                        _push_ghpages_snapshot_once(cur_tok, repo_slug, payload, push_state=push_state)
                except Exception:
                    pass
                # Poll local pool state every 60s (1 minute) so miner joins & solved blocks push within 1 minute
                # while steady-state updates automatically respect GitHub Pages' <= 10 builds/hour cap!
                _w_time.sleep(60.0)

        _t = _w_threading.Thread(target=_loop)
        _t.daemon = True
        _t.start()


    _DEFAULT_COLLECTOR_REPORT_URL = 'https://scash-p2pool-stats.magicalgirlsunited.workers.dev/api/report'
    _community_reporter_started = {'active': False, 'logged': False}
    _collector_cache = {'ts': 0.0, 'url': ''}

    def _norm_report_url(raw_u):
        u = str(raw_u or '').strip()
        if not u:
            return ''
        if not (u.startswith('https://') or u.startswith('http://127.0.0.1')):
            return ''
        # If user put the root Worker URL (e.g. https://...workers.dev/), append /api/report automatically
        stripped = u.rstrip('/')
        if stripped.count('/') == 2:
            return stripped + '/api/report'
        return u

    def _resolve_collector_report_url():
        override = _norm_report_url(os.environ.get('SCASH_STATS_REPORT_URL') or '')
        if override:
            return override
        now_t = _w_time.time()
        ttl = 900.0 if _collector_cache['url'] else 45.0
        if _collector_cache['ts'] > 0 and (now_t - _collector_cache['ts']) < ttl:
            return _collector_cache['url'] or _DEFAULT_COLLECTOR_REPORT_URL
        _collector_cache['ts'] = now_t
        repo_slug = (os.environ.get('SCASH_GHPAGES_REPO') or 'emoimouto/Scash-peer-to-peer-mining-pool').strip()
        raw_base = (os.environ.get('SCASH_GH_RAW_BASE') or 'https://raw.githubusercontent.com').rstrip('/')
        for u in (
            '%s/%s/gh-pages/collector.json' % (raw_base, repo_slug),
            'https://scashnetworkcommunity.github.io/Scash-peer-to-peer-mining-pool/collector.json',
        ):
            try:
                req = _w_ureq.Request(u, headers={'User-Agent': 'Mozilla/5.0 (compatible; Scash-P2Pool/0.4.2; +https://github.com/emoimouto/Scash-peer-to-peer-mining-pool)'})
                txt = _scash_open_url(req, timeout=4.0, is_local=u.startswith('http://127.0.0.1')).decode('utf-8', 'replace')
                obj = _w_json.loads(txt) or {}
                if 'report_url' in obj:
                    raw_ru = str(obj.get('report_url') or '').strip()
                    if raw_ru.lower() in ('off', 'disabled', 'none'):
                        _collector_cache['url'] = 'DISABLED'
                        return ''
                    ru = _norm_report_url(raw_ru)
                    if ru:
                        _collector_cache['url'] = ru
                        return ru
            except Exception:
                pass
        return _collector_cache['url'] if _collector_cache['url'] and _collector_cache['url'] != 'DISABLED' else _DEFAULT_COLLECTOR_REPORT_URL

    def _send_community_report_once(_wb_ref, report_url=None):
        if os.environ.get('SCASH_DISABLE_PUBLIC_STATS') == '1':
            return False
        target_url = _norm_report_url(report_url) if report_url else _resolve_collector_report_url()
        if not target_url:
            return False
        pool_obj = _build_miningcore_pool_payload(_wb_ref)
        best_hex = ''
        chain_h = 0
        p2p_peers = 0
        _p2pn = None
        _mesh_meta = {}
        try:
            _node = getattr(_wb_ref, 'node', None)
            _tracker = getattr(_node, 'tracker', None)
            _best = getattr(getattr(_node, 'best_share_var', None), 'value', None)
            if _best is not None:
                best_hex = ('%064x' % int(_best)) if isinstance(_best, (int, getattr(__builtins__, 'long', int))) else str(_best)
                if _tracker is not None and _best in _tracker.items:
                    chain_h = int(_tracker.get_height(_best))
            _p2pn = getattr(_node, 'p2p_node', None)
            if _p2pn is not None and getattr(_p2pn, 'peers', None) is not None:
                p2p_peers = len(_p2pn.peers)
        except Exception:
            pass
        try:
            from p2pool import auto_mesh as _scash_am_rep
            _mst = _scash_am_rep.get_mesh_status() or {}
            if _mst.get('started') and int(_mst.get('external_udp_port') or 0) == 0 and report_url is None and os.environ.get('SCASH_CI_ISOLATED_MESH') != '1':
                _scash_am_rep.refresh_stun_on_shared_socket(wait_s=0.9)
                _mst = _scash_am_rep.get_mesh_status() or {}
            _mesh_meta = {
                'instance_id': str(_mst.get('instance_id') or ''),
                'external_ip': str(_mst.get('external_ip') or ''),
                'p2p_port': int(_mst.get('p2p_port') or 8344),
                'udp_port': int(_mst.get('udp_port') or 8344),
                'external_udp_port': int(_mst.get('external_udp_port') or 0),
                'upnp_open': bool(_mst.get('upnp_mapped') or _mst.get('pcp_mapped') or _mst.get('natpmp_mapped')),
                'nat_mapping': str(_mst.get('nat_mapping') or 'unknown'),
                'wan_peers': int(_mst.get('connected_wan_peers') or 0),
                'lan_peers': int(_mst.get('connected_lan_peers') or 0),
                'holepunch_tunnels': int(_mst.get('holepunch_tunnels') or 0),
                'wss_relay_tunnels': int(_mst.get('wss_relay_tunnels') or 0),
            }
        except Exception:
            _mesh_meta = {}
        body = _w_json.dumps({
            'version': '0.4.2',
            'best_share_hash': best_hex,
            'chain_height': int(chain_h),
            'p2pool_peers': int(p2p_peers),
            'mesh': _mesh_meta,
            'pool_payload': pool_obj,
        }).encode('utf-8')
        req = _w_ureq.Request(target_url, body, {
            'Content-Type': 'application/json',
            'User-Agent': 'Mozilla/5.0 (compatible; Scash-P2Pool/0.4.2; +https://github.com/emoimouto/Scash-peer-to-peer-mining-pool)',
        })
        raw_rep_resp = _scash_open_url(req, timeout=5.0, is_local=target_url.startswith('http://127.0.0.1'))
        try:
            if raw_rep_resp:
                rep_obj = _w_json.loads(raw_rep_resp.decode('utf-8', 'replace')) or {}
                if 'relay_enabled' in rep_obj or 'relay_wss_url' in rep_obj:
                    from p2pool import auto_mesh as _scash_am_rel
                    if hasattr(_scash_am_rel, 'update_wss_relay_from_report'):
                        _scash_am_rel.update_wss_relay_from_report(
                            rep_obj.get('relay_wss_url') or '',
                            bool(rep_obj.get('relay_enabled', True)),
                        )
                r_peers = rep_obj.get('rendezvous_peers')
                if isinstance(r_peers, list) and r_peers:
                    from p2pool import auto_mesh as _scash_am_ing
                    _scash_am_ing.ingest_https_rendezvous_peers(_p2pn, r_peers)
        except Exception:
            pass
        if not _community_reporter_started.get('logged'):
            _community_reporter_started['logged'] = True
            try:
                import sys as _w_sys2
                _w_sys2.stdout.write('[Stats API] Connected to live Scash P2Pool stats feed (60s updates active)' + chr(10))
                _w_sys2.stdout.flush()
            except Exception:
                pass
        return True

    def _maybe_start_community_reporter(_wb_ref):
        if _community_reporter_started['active'] or os.environ.get('SCASH_DISABLE_PUBLIC_STATS') == '1':
            return
        if os.environ.get('SCASH_CI_ISOLATED_MESH') == '1':
            return
        _community_reporter_started['active'] = True

        def _c_loop():
            _w_time.sleep(5.0)
            try:
                _send_community_report_once(_wb_ref)
            except Exception:
                pass
            _w_time.sleep(15.0)
            while True:
                try:
                    _send_community_report_once(_wb_ref)
                except Exception:
                    pass
                _w_time.sleep(60.0)

        _ct = _w_threading.Thread(target=_c_loop)
        _ct.daemon = True
        _ct.start()

    class _ScashMiningcoreApiResource(_tw_resource.Resource):
        isLeaf = True
        def __init__(self, wb_ref=None):
            _tw_resource.Resource.__init__(self)
            self.wb_ref = wb_ref
        def render_OPTIONS(self, request):
            request.setHeader('Access-Control-Allow-Origin', '*')
            request.setHeader('Access-Control-Allow-Methods', 'GET, OPTIONS')
            request.setHeader('Access-Control-Allow-Headers', 'Content-Type')
            return b''
        def render_GET(self, request):
            request.setHeader('Content-Type', 'application/json')
            request.setHeader('Access-Control-Allow-Origin', '*')
            request.setHeader('Cache-Control', 'public, max-age=15')
            raw_pp = getattr(request, 'postpath', None) or []
            segs = []
            for _s in raw_pp:
                _st = _s.decode('utf-8', 'replace') if isinstance(_s, bytes) else str(_s)
                if _st:
                    segs.append(_st)
            pool_obj = _build_miningcore_pool_payload(self.wb_ref)
            if len(segs) >= 3 and segs[0] == 'pools' and segs[2] == 'blocks':
                out = []
            elif len(segs) >= 2 and segs[0] == 'pools' and segs[1] in ('scash-p2pool', 'scash'):
                out = {'pool': pool_obj}
            else:
                out = {'pools': [pool_obj]}
            s = _w_json.dumps(out)
            return s if isinstance(s, bytes) else s.encode('utf-8')

    class _ScashMinerControlResource(_tw_resource.Resource):
        isLeaf = True
        def __init__(self, action, wb_ref=None):
            _tw_resource.Resource.__init__(self)
            self.action = action
            self.wb_ref = wb_ref
        def render_GET(self, request):
            request.setHeader('Content-Type', 'application/json')
            request.setHeader('Cache-Control', 'no-store')
            try:
                _h = request.getHost()
                if hasattr(_h, 'port') and _h.port:
                    _xmrig_mgr.GLOBAL_XMRIG.stratum_port = int(_h.port)
            except Exception:
                pass
            def _arg(k):
                vals = request.args.get(k, request.args.get(k.encode('utf-8'), [None]))
                v = vals[0] if vals else None
                return v.decode('utf-8', 'replace') if isinstance(v, bytes) else v
            def _jb(obj):
                s = _w_json.dumps(obj)
                return s if isinstance(s, bytes) else s.encode('utf-8')
            if self.action in ('start', 'stop'):
                try:
                    _cip = request.getClientIP()
                except Exception:
                    _cip = '127.0.0.1'
                if _cip and str(_cip) not in ('127.0.0.1', '::1', 'localhost'):
                    try:
                        request.setResponseCode(403)
                    except Exception:
                        pass
                    return _jb({'ok': False, 'error': 'Localhost only'})
            if self.action == 'status':
                return _jb(_xmrig_mgr.GLOBAL_XMRIG.get_status())
            elif self.action == 'start':
                _w_in = _arg('wallet')
                if _w_in and self.wb_ref is not None:
                    try:
                        from p2pool.bitcoin import data as _b_d
                        _pnet = getattr(getattr(self.wb_ref, 'node', None), 'net', None)
                        _parent = getattr(_pnet, 'PARENT', None)
                        if _parent is not None and hasattr(self.wb_ref, 'my_pubkey_hash'):
                            self.wb_ref.my_pubkey_hash = _b_d.address_to_pubkey_hash(_w_in, _parent)
                    except Exception:
                        pass
                return _jb(_xmrig_mgr.GLOBAL_XMRIG.start_mining(
                    wallet=_w_in,
                    threads=_arg('threads'),
                    worker=_arg('worker'),
                    large_pages=_arg('large_pages'),
                ))
            elif self.action == 'stop':
                return _jb(_xmrig_mgr.GLOBAL_XMRIG.stop_mining())
            elif self.action == 'sync':
                return _jb(_query_live_scashd_node())
            elif self.action == 'nodes':
                return _jb({
                    'addnodes': _scash_nodes.DEFAULT_SCASH_ADDNODES,
                    'dns_seeds': _scash_nodes.DEFAULT_DNS_SEEDS,
                })
            elif self.action == 'mesh':
                from p2pool import auto_mesh as _scash_auto_mesh
                return _jb(_scash_auto_mesh.get_mesh_status())
            elif self.action == 'telemetry':
                return _jb(_build_pool_telemetry_payload(self.wb_ref, wallet_param=_arg('wallet')))
            return _jb({'ok': False})

    _orig_scash_get_web_root = get_web_root
    def get_web_root(*args, **kwargs):
        _wr = _orig_scash_get_web_root(*args, **kwargs)
        _wb_obj = args[0] if args else kwargs.get('wb')
        try:
            from p2pool import auto_mesh as _scash_auto_mesh
            _p2p_n = getattr(getattr(_wb_obj, 'node', None), 'p2p_node', None)
            if _p2p_n is not None:
                _scash_auto_mesh.start_for_p2p_node(_p2p_n)
        except Exception:
            pass
        try:
            _maybe_start_v032_telemetry_daemons(_wb_obj)
            _maybe_start_ghpages_publisher(_wb_obj)
            _maybe_start_community_reporter(_wb_obj)
        except Exception:
            pass
        _wr.putChild(b'pool_telemetry', _ScashMinerControlResource('telemetry', wb_ref=_wb_obj))
        _wr.putChild(b'explorer_go', _ScashExplorerGoResource('go', wb_ref=_wb_obj))
        _wr.putChild(b'local_explorer', _ScashExplorerGoResource('local', wb_ref=_wb_obj))
        _wr.putChild(b'miner_status', _ScashMinerControlResource('status'))
        _wr.putChild(b'miner_start', _ScashMinerControlResource('start', wb_ref=_wb_obj))
        _wr.putChild(b'miner_stop', _ScashMinerControlResource('stop'))
        _wr.putChild(b'nodes_list', _ScashMinerControlResource('nodes'))
        _wr.putChild(b'node_sync_status', _ScashMinerControlResource('sync'))
        _wr.putChild(b'mesh_status', _ScashMinerControlResource('mesh'))
        _wr.putChild(b'api', _ScashMiningcoreApiResource(_wb_obj))
        return _wr

    if '_atomic_write' in globals():
        _orig_scash_atomic_write = getattr(_atomic_write, '_scash_orig_fn', _atomic_write)
        def _atomic_write(filename, data):
            for _att in range(3):
                try:
                    return _orig_scash_atomic_write(filename, data)
                except (OSError, IOError):
                    if _att < 2:
                        _w_time.sleep(0.05)
                    else:
                        return None
        _atomic_write._scash_orig_fn = _orig_scash_atomic_write
except Exception:
    pass
"""
    wtxt = wtxt + "\n" + real_web_tail
    with open(web_path, "w", encoding="utf-8") as f:
        f.write(wtxt)
    print("Patched real-telemetry + Miningcore /api/pools:", web_path)


# 7b. Patch p2pool/p2p.py so Node.start() ALWAYS launches Scash AutoMesh peer discovery!
p2p_path = "p2pool/p2p.py"
if os.path.exists(p2p_path):
    p2ptxt = open(p2p_path, "r", encoding="utf-8", errors="replace").read()
    p2p_marker = "# --- Scash AutoMesh P2Pool Peer Discovery Hook ---"
    if p2p_marker in p2ptxt:
        p2ptxt = p2ptxt.split(p2p_marker, 1)[0].rstrip()
    p2p_tail = """
# --- Scash AutoMesh P2Pool Peer Discovery Hook ---
try:
    _orig_scash_p2p_start = Node.start
    def _scash_wrapped_p2p_start(self, *args, **kwargs):
        _res = _orig_scash_p2p_start(self, *args, **kwargs)
        try:
            from p2pool import auto_mesh as _scash_auto_mesh
            _scash_auto_mesh.start_for_p2p_node(self)
        except Exception:
            pass
        return _res
    Node.start = _scash_wrapped_p2p_start

    if hasattr(Node, 'got_addr'):
        _orig_scash_got_addr = Node.got_addr
        def _scash_safe_got_addr(self, addr, *args, **kwargs):
            try:
                from p2pool import auto_mesh as _scash_auto_mesh
                if isinstance(addr, tuple) and len(addr) >= 2:
                    _h, _p = str(addr[0]).strip(), int(addr[1])
                    if _h.startswith('127.') or _scash_auto_mesh.is_self_endpoint(_h, _p):
                        return
            except Exception:
                pass
            return _orig_scash_got_addr(self, addr, *args, **kwargs)
        Node.got_addr = _scash_safe_got_addr

    if 'Protocol' in globals() and hasattr(Protocol, 'packetReceived') and hasattr(Protocol, 'disconnect'):
        _orig_scash_proto_disc = getattr(Protocol, '_scash_orig_disconnect', Protocol.disconnect)
        Protocol._scash_orig_disconnect = _orig_scash_proto_disc
        def _scash_safe_proto_disconnect(self, *args, **kwargs):
            self._scash_disconnecting = True
            return _orig_scash_proto_disc(self, *args, **kwargs)
        Protocol.disconnect = _scash_safe_proto_disconnect

        _orig_scash_proto_pkt = getattr(Protocol, '_scash_orig_packetReceived', Protocol.packetReceived)
        Protocol._scash_orig_packetReceived = _orig_scash_proto_pkt
        def _scash_safe_proto_packetReceived(self, command, payload2):
            # After handle_version() rejects a duplicate connection via self.disconnect(),
            # p2protocol.dataReceiver() still drains trailing packets in the same TCP buffer
            # with connected2=False. Drop them silently so we NEVER false-ban healthy peers!
            if getattr(self, '_scash_disconnecting', False) or getattr(self, 'disconnecting', False):
                return None
            _tr = getattr(self, 'transport', None)
            if _tr is not None and getattr(_tr, 'disconnecting', False):
                return None
            return _orig_scash_proto_pkt(self, command, payload2)
        Protocol.packetReceived = _scash_safe_proto_packetReceived
except Exception:
    pass
"""
    p2ptxt = p2ptxt + "\n" + p2p_tail
    with open(p2p_path, "w", encoding="utf-8") as f:
        f.write(p2ptxt)
    print("Patched AutoMesh hook:", p2p_path)


# 7c. Patch p2pool/node.py so normal peer disconnects mid-share-sync (ConnectionLost / ConnectionDone)
#     do not spam scary multi-line tracebacks in handle_share_hashes!
pnode_path = "p2pool/node.py"
if os.path.exists(pnode_path):
    pntxt = open(pnode_path, "r", encoding="utf-8", errors="replace").read()
    pnode_marker = "# --- Scash Clean Peer Disconnect Filter ---"
    if pnode_marker in pntxt:
        pntxt = pntxt.split(pnode_marker, 1)[0].rstrip()
    pnode_tail = """
# --- Scash Clean Peer Disconnect Filter ---
try:
    from twisted.internet import error as _scash_tw_err
    from twisted.python import failure as _scash_tw_fail
    from twisted.python import log as _scash_orig_log

    class _ScashQuietPeerLogProxy(object):
        def __init__(self, inner):
            self._inner = inner
        def err(self, _stuff=None, _why=None, **kw):
            try:
                f = _stuff if _stuff is not None else _scash_tw_fail.Failure()
                from twisted.internet import defer as _scash_tw_def
                if isinstance(f, _scash_tw_fail.Failure) and f.check(_scash_tw_err.ConnectionLost, _scash_tw_err.ConnectionDone):
                    return None
                if isinstance(f, (_scash_tw_err.ConnectionLost, _scash_tw_err.ConnectionDone)):
                    return None
                if isinstance(f, _scash_tw_fail.Failure) and f.check(_scash_tw_def.TimeoutError):
                    if _why is None or 'ReplyMatcher' in str(f) or 'poll_header' in str(f):
                        return None
            except Exception:
                pass
            return self._inner.err(_stuff, _why, **kw)
        def __getattr__(self, attr):
            return getattr(self._inner, attr)

    log = _ScashQuietPeerLogProxy(_scash_orig_log)
    if 'Node' in globals() and hasattr(Node, 'start'):
        from p2pool import data as _scash_pn_data
        _orig_scash_node_start = getattr(Node, '_scash_orig_start', Node.start)
        Node._scash_orig_start = _orig_scash_node_start
        def _scash_wrapped_node_start(self, *args, **kwargs):
            try:
                if hasattr(_scash_pn_data, '_SCASH_ACTIVE_NODES'):
                    _scash_pn_data._SCASH_ACTIVE_NODES.add(self)
            except Exception:
                pass
            _res = _orig_scash_node_start(self, *args, **kwargs)
            try:
                if not getattr(self, '_scash_watchdog_started', False):
                    self._scash_watchdog_started = True
                    from twisted.internet import reactor as _wd_reactor
                    _wd_state = {'tick': 0}

                    def _scash_watchdog_tick():
                        try:
                            _wd_state['tick'] += 1
                            # A) Every 20s: poll scashd RPC tip so a stalled P2P block notification NEVER leaves miners on a stale block
                            _bd = getattr(self, 'bitcoind', None)
                            _bw = getattr(self, 'bitcoind_work', None)
                            _fac = getattr(self, 'factory', None)
                            if _bd is not None and _bw is not None and _fac is not None and hasattr(_bd, 'rpc_getbestblockhash'):
                                _d_tip = _bd.rpc_getbestblockhash()
                                def _on_live_tip(_hex_h):
                                    try:
                                        if not _hex_h:
                                            return
                                        _live_int = int(str(_hex_h).strip(), 16)
                                        _cur_work = _bw.value if hasattr(_bw, 'value') else None
                                        _cur_prev = _cur_work.get('previous_block') if isinstance(_cur_work, dict) else None
                                        if _cur_prev is not None and _live_int != _cur_prev:
                                            if hasattr(_fac, 'new_block'):
                                                _fac.new_block.happened(_live_int)
                                    except Exception:
                                        pass
                                if hasattr(_d_tip, 'addCallback'):
                                    _d_tip.addCallback(_on_live_tip)
                                    _d_tip.addErrback(lambda _f: None)

                            # B) Every 40s (every 2nd tick): re-announce current best share tip to connected peers so forks auto-heal without restarts
                            if (_wd_state['tick'] % 2) == 0:
                                _p2pn = getattr(self, 'p2p_node', None)
                                _tr = getattr(self, 'tracker', None)
                                _bsv = getattr(self, 'best_share_var', None)
                                if _p2pn is not None and _tr is not None and _bsv is not None:
                                    _bh = _bsv.value
                                    _peers = getattr(_p2pn, 'peers', None) or {}
                                    if _bh is not None and _bh in _tr.items and _peers:
                                        _tip_sh = _tr.items[_bh]
                                        _known_txs = getattr(getattr(self, 'known_txs_var', None), 'value', None) or {}
                                        for _pr in list(_peers.values()):
                                            try:
                                                if not getattr(_pr, 'connected2', True) or getattr(_pr, '_scash_disconnecting', False):
                                                    continue
                                                if getattr(_tip_sh, 'peer_addr', None) != getattr(_pr, 'addr', None):
                                                    if hasattr(_pr, 'sendShares'):
                                                        _pr.sendShares([_tip_sh], _tr, _known_txs, include_txs_with=[_bh])
                                                    else:
                                                        _pr.send_shares(shares=[_tip_sh.as_share()])
                                            except Exception:
                                                pass
                        except Exception:
                            pass
                        try:
                            _wd_reactor.callLater(20.0, _scash_watchdog_tick)
                        except Exception:
                            pass

                    _wd_reactor.callLater(20.0, _scash_watchdog_tick)
            except Exception:
                pass
            return _res
        Node.start = _scash_wrapped_node_start
    if 'Node' in globals() and hasattr(Node, 'clean_tracker'):
        _orig_scash_clean_tr = getattr(Node, '_scash_orig_clean_tracker', Node.clean_tracker)
        Node._scash_orig_clean_tracker = _orig_scash_clean_tr
        def _scash_safe_clean_tracker(self, *args, **kwargs):
            try:
                _tr = getattr(self, 'tracker', None)
                if _tr is not None and hasattr(_tr, 'tails') and isinstance(_tr.tails, dict):
                    for _tk in list(_tr.tails.keys()):
                        if not _tr.tails.get(_tk):
                            _tr.tails.pop(_tk, None)
            except Exception:
                pass
            try:
                return _orig_scash_clean_tr(self, *args, **kwargs)
            except ValueError:
                return None
        Node.clean_tracker = _scash_safe_clean_tracker
except Exception:
    pass
"""
    pntxt = pntxt + "\n" + pnode_tail
    with open(pnode_path, "w", encoding="utf-8") as f:
        f.write(pntxt)
    print("Patched clean peer disconnect filter:", pnode_path)

# 8. Purge all stale *.pyc and __pycache__ files so PyPy 2.7 never hits 1-second mtime collisions with git checkout!
import shutil as _p_shutil
_removed_pyc = 0
for _r, _ds, _fs in os.walk("."):
    if ".git" in _r.replace("\\", "/").split("/"):
        continue
    for _d in list(_ds):
        if _d == "__pycache__":
            _p_shutil.rmtree(os.path.join(_r, _d), ignore_errors=True)
            _ds.remove(_d)
    for _fn in _fs:
        if _fn.endswith((".pyc", ".pyo")):
            try:
                os.remove(os.path.join(_r, _fn))
                _removed_pyc += 1
            except Exception:
                pass
print("Purged stale bytecode files:", _removed_pyc)
