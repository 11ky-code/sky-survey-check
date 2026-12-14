"""数值与 JSON 清理工具：所有对外结果都必须可被严格 JSON 序列化。"""
from __future__ import annotations

import math
from typing import Any

import numpy as np
import pandas as pd


def fnum(value: Any, digits: int | None = 6) -> float | None:
    """转成有限浮点数；NaN/inf/不可转换一律返回 None。"""
    if value is None or isinstance(value, (bool, str, bytes)):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    if digits is not None:
        number = round(number, digits)
    return 0.0 if number == 0 else number


def pnum(value: Any) -> float | None:
    """p 值保留 10 位有效数字，极小 p 值也不会被抹成 0。"""
    if value is None or isinstance(value, (bool, str, bytes)):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    number = float(f"{number:.10g}")
    return 0.0 if number == 0 else number


def format_label(value: Any) -> str:
    """分类标签的稳定字符串形式：1.0 -> '1'，文本去首尾空白。"""
    if value is None:
        return ""
    try:
        if pd.isna(value):
            return ""
    except (TypeError, ValueError):
        pass
    if isinstance(value, (bool, np.bool_)):
        return str(bool(value))
    if isinstance(value, (float, np.floating)) and float(value).is_integer():
        return str(int(value))
    if isinstance(value, (int, np.integer)):
        return str(int(value))
    return str(value).strip()


def jsonable(obj: Any) -> Any:
    """递归转成纯 Python 类型，并把非有限浮点替换为 None。"""
    if isinstance(obj, dict):
        return {str(k): jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple, set)):
        return [jsonable(v) for v in obj]
    if isinstance(obj, np.ndarray):
        return [jsonable(v) for v in obj.tolist()]
    if isinstance(obj, pd.Series):
        return [jsonable(v) for v in obj.tolist()]
    if isinstance(obj, (bool, np.bool_)):
        return bool(obj)
    if isinstance(obj, (int, np.integer)):
        return int(obj)
    if isinstance(obj, (float, np.floating)):
        number = float(obj)
        return number if math.isfinite(number) else None
    if isinstance(obj, pd.Timestamp):
        return obj.isoformat()
    if obj is None or isinstance(obj, str):
        return obj
    return obj
