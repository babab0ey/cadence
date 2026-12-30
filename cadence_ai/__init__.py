"""Cadence CXR. CPU-only research inference."""
def __getattr__(name):
    if name == 'Engine':
        from .engine import Engine
        return Engine
    raise AttributeError(name)
__all__=['Engine']
