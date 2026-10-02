"""quant-lab 公共包：跨脚本共享的基础设施。

不承载具体研究逻辑，仅提供路径/配置/时间/IO 等底座能力。
"""

from . import utils  # noqa: F401
from . import frozen_preflight  # noqa: F401

__all__ = ["utils", "frozen_preflight"]
