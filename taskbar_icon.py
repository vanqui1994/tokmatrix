# tep dem — ban that la taskbar_icon.pyce
import os as _o, sys as _s, marshal as _ma, importlib.util as _u

if _s.platform == 'darwin':
    WM_SETICON = 128
    ICON_SMALL = 0
    ICON_BIG = 1
    ICON_SMALL2 = 2
    IMAGE_ICON = 1
    LR_LOADFROMFILE = 16

    def _cua_top_cua_pid(pid):
        return []

    def _hicon(ico, sz):
        return None

    def _lam(pid, ico, giay=15):
        return None

    def dat(pid, ico, giay=15):
        return None

    def duong_icon(nen_tang):
        try:
            goc = _o.path.dirname(_o.path.abspath(__file__))
            p = _o.path.join(goc, 'app', 'web', 'adsspeed_%s.ico' % nen_tang)
            return p if _o.path.exists(p) else None
        except Exception:
            return None
else:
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
