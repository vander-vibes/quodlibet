from importlib import import_module

_EXPORTS = {
    "TopBar": "quodlibet.qltk.panels.toolbar",
    "StatusBarBox": "quodlibet.qltk.panels.status",
}
__all__ = list(_EXPORTS)


def __getattr__(name):
    try:
        module = import_module(_EXPORTS[name])
    except KeyError:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}") from None
    return getattr(module, name)
