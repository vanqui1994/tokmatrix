# tep dem — ban that la browser_profiles.pyce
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
        try:
            from app import config as _cfg
            _m._phien_ban_exe = _cfg._phien_ban_exe

            def _mac_detect_chrome_ver():
                exe = _o.environ.get('ANDANH_CHROME', '').strip().strip('"')
                if not exe or not _o.path.exists(exe) or exe.lower().endswith('.exe'):
                    exe = _cfg.persona_chrome(None) or ''
                full = _cfg._phien_ban_exe(exe) if exe else ''
                if full and '.' in full:
                    return full.split('.', 1)[0], full
                return ('148', '148.0.7745.0')

            _m._detect_chrome_ver = _mac_detect_chrome_ver
        except Exception:
            pass
elif _o.path.exists(_b + '.pyc'):
    _sp = _u.spec_from_file_location(__name__, _b + '.pyc')
    _m = _u.module_from_spec(_sp)
    _s.modules[__name__] = _m
    _sp.loader.exec_module(_m)
