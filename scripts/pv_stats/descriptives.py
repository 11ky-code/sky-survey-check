"""描述统计：题目级、量表级、样本特征，以及变量解析与量表分计算。"""
from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from .config import ConfigError
from .ingest import match_column
from .utils import fnum, format_label


def compute_scale_scores(df: pd.DataFrame, scales_resolved: dict[str, dict[str, Any]]) -> pd.DataFrame:
    """量表分 = 题项均分；任一转项缺失则该样本量表分为缺失（完整病例口径）。"""
    data: dict[str, pd.Series] = {}
    for name, spec in scales_resolved.items():
        sub = df[spec["items"]].apply(pd.to_numeric, errors="coerce")
        data[name] = sub.mean(axis=1, skipna=False)
    return pd.DataFrame(data, index=df.index)


def resolve_numeric_measure(
    df: pd.DataFrame,
    scales_resolved: dict[str, dict[str, Any]],
    scores: pd.DataFrame,
    name: str,
    what: str = "变量",
) -> tuple[str, pd.Series]:
    """量表名 → 量表分；列名 → 数值列。返回 (规范显示名, 数值序列)。"""
    if name in scales_resolved:
        return name, scores[name].astype(float)
    actual = match_column(list(df.columns), name, what)
    original = df[actual]
    converted = pd.to_numeric(original, errors="coerce")
    non_null = original.notna()
    if int(non_null.sum()) > 0 and int(converted.notna().sum()) != int(non_null.sum()):
        raise ConfigError(f"{what}“{name}”包含非数值内容，无法用于数值分析；请检查是否应为量表名或数值列。")
    return actual, converted.astype(float)


def _item_stats(values: pd.Series) -> dict[str, Any]:
    vals = pd.to_numeric(values, errors="coerce").dropna().astype(float)
    n = int(len(vals))
    out: dict[str, Any] = {
        "n": n,
        "mean": None,
        "sd": None,
        "min": None,
        "max": None,
        "median": None,
        "skew": None,
        "kurtosis": None,
    }
    if n == 0:
        return out
    out["mean"] = fnum(vals.mean())
    out["sd"] = fnum(vals.std(ddof=1)) if n >= 2 else None
    out["min"] = fnum(vals.min())
    out["max"] = fnum(vals.max())
    out["median"] = fnum(vals.median())
    # pandas 口径：偏度 G1（n-1 校正）、峰度为超额峰度 Fisher（n-1 校正）
    out["skew"] = fnum(vals.skew()) if n >= 3 else None
    out["kurtosis"] = fnum(vals.kurt()) if n >= 4 else None
    return out


def item_descriptives(df: pd.DataFrame, scales_resolved: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for scale, spec in scales_resolved.items():
        for item in spec["items"]:
            stats = _item_stats(df[item])
            rows.append({"variable": item, "scale": scale, **stats})
    return rows


def scale_descriptives(df: pd.DataFrame, scales_resolved: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    scores = compute_scale_scores(df, scales_resolved)
    rows: list[dict[str, Any]] = []
    for name, spec in scales_resolved.items():
        values = scores[name].dropna()
        n = int(len(values))
        rows.append(
            {
                "scale": name,
                "n_items": len(spec["items"]),
                "n": n,
                "mean": fnum(values.mean()) if n else None,
                "sd": fnum(values.std(ddof=1)) if n >= 2 else None,
                "min": fnum(values.min()) if n else None,
                "max": fnum(values.max()) if n else None,
            }
        )
    return rows


def sample_descriptives(df: pd.DataFrame, demo_columns: list[str]) -> dict[str, Any]:
    """样本特征：数值型（均值/SD/极值）与分类型（频数/百分比）。"""
    samples: dict[str, Any] = {}
    for col in demo_columns:
        if col not in df.columns:
            continue
        series = df[col]
        missing = int(series.isna().sum())
        non_null = series.dropna()
        numeric_summary = False
        if pd.api.types.is_numeric_dtype(series) and len(non_null) > 0:
            values = pd.to_numeric(non_null, errors="coerce").dropna()
            unique = int(values.nunique())
            is_int = bool(np.all(np.isclose(values % 1, 0)))
            # 连续数值（或取值很多的数值）按数值汇总；低基数整数编码按分类汇总
            if unique > 10 or (not is_int and unique > 5):
                numeric_summary = True
            if numeric_summary:
                samples[col] = {
                    "type": "numeric",
                    "n": int(len(values)),
                    "mean": fnum(values.mean()),
                    "sd": fnum(values.std(ddof=1)) if len(values) >= 2 else None,
                    "min": fnum(values.min()),
                    "max": fnum(values.max()),
                    "missing": missing,
                }
                continue
        labels = non_null.map(format_label)
        counts = labels.value_counts()
        n = int(counts.sum())
        ordered = sorted(counts.items(), key=lambda kv: (-int(kv[1]), str(kv[0])))
        rows = [
            {"label": str(label), "n": int(cnt), "pct": round(int(cnt) / n * 100, 2) if n else None}
            for label, cnt in ordered
        ]
        samples[col] = {"type": "categorical", "n": n, "counts": rows, "missing": missing}
    return samples
