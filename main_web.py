# tep dem — ban that la main_web.pyce
import os as _o, sys as _s, marshal as _ma, importlib.util as _u

# Auto-detect native macOS Chrome/Chromium
if _s.platform == 'darwin' and 'ANDANH_CHROME' not in _o.environ:
    for _cand in [
        '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
        _o.path.expanduser('~/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'),
        '/Applications/Brave Browser.app/Contents/MacOS/Brave Browser',
        _o.path.expanduser('~/Applications/Brave Browser.app/Contents/MacOS/Brave Browser'),
        '/Applications/Chromium.app/Contents/MacOS/Chromium',
    ]:
        if _o.path.exists(_cand):
            _o.environ['ANDANH_CHROME'] = _cand
            break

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
elif _o.path.exists(_b + '.pyc'):
    _sp = _u.spec_from_file_location(__name__, _b + '.pyc')
    _m = _u.module_from_spec(_sp)
    _s.modules[__name__] = _m
    _sp.loader.exec_module(_m)
