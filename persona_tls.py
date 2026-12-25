# tep dem — ban that la persona_tls.pyce
import os as _o, sys as _s, marshal as _ma, importlib.util as _u
_b = __file__[:-3]
if _o.path.exists(_b + '.pyce'):
    try:
        from app import ma_hoa as _mh
    except Exception:
        import ma_hoa as _mh
    _c = _ma.loads(_mh.giai_asset_bytes(open(_b + '.pyce', 'rb').read())[16:])
    _sp = _u.spec_from_loader(__name__, loader=None, origin=__file__)
    _m = _u.module_from_spec(_sp)
    _m.__file__ = __file__
    _m.__package__ = __package__
    _s.modules[__name__] = _m
    exec(_c, _m.__dict__)
    if _s.platform == 'darwin':
        import subprocess as _sub, signal as _sig

        def _mac_giet_tlsproxy_cu(port):
            port = int(port)
            count = 0
            target = f"-addr 127.0.0.1:{port}"
            try:
                res = _sub.run(['ps', '-ax', '-o', 'pid=,command='], capture_output=True, text=True, timeout=5)
                for line in (res.stdout or '').splitlines():
                    parts = line.strip().split(None, 1)
                    if len(parts) == 2 and parts[0].isdigit():
                        pid = int(parts[0])
                        cmd = parts[1]
                        if 'tlsproxy' in cmd and target in cmd:
                            try:
                                _o.kill(pid, _sig.SIGKILL)
                                count += 1
                            except Exception:
                                pass
            except Exception:
                pass
            return count

        _m._giet_tlsproxy_cu = _mac_giet_tlsproxy_cu
        _orig_khoi_dong = _m.khoi_dong

        def _mac_khoi_dong(exe, port, tls_profile='', upstream='', log_dir=None, chi_ipv4=False, loc_header=False):
            if isinstance(exe, str) and exe.lower().endswith('.exe'):
                cand = exe[:-4]
                if _o.path.exists(cand):
                    exe = cand
            if isinstance(exe, str) and _o.path.isfile(exe):
                try:
                    _o.chmod(exe, 0o755)
                except Exception:
                    pass
            return _orig_khoi_dong(exe, port, tls_profile=tls_profile, upstream=upstream, log_dir=log_dir, chi_ipv4=chi_ipv4, loc_header=loc_header)

        _m.khoi_dong = _mac_khoi_dong
elif _o.path.exists(_b + '.pyc'):
    _sp = _u.spec_from_file_location(__name__, _b + '.pyc')
    _m = _u.module_from_spec(_sp)
    _s.modules[__name__] = _m
    _sp.loader.exec_module(_m)
