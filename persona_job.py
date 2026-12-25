# tep dem — ban that la persona_job.pyce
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
        _m.tao_job = lambda *a, **k: (None, None)
        _m.gan = lambda *a, **k: None
elif _o.path.exists(_b + '.pyc'):
    _sp = _u.spec_from_file_location(__name__, _b + '.pyc')
    _m = _u.module_from_spec(_sp)
    _s.modules[__name__] = _m
    _sp.loader.exec_module(_m)
