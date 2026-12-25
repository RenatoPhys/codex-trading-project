"""Interface dos três sinais univariados."""
from .fragmentacao import negocios
from .secundarios import persistencia, retencao

__all__ = ["negocios", "persistencia", "retencao"]
