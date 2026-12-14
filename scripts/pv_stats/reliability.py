"""信度分析：Cronbach's α、CITC、删除该项后的 α、McDonald's ω。"""
from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from .utils import fnum


def _complete_frame(df: pd.DataFrame, items: list[str]) -> pd.DataFrame:
    return df[items].apply(pd.to_numeric, errors="coerce").dropna(axis=0, how="any").astype(float)


def cronbach_alpha(sub: pd.DataFrame) -> float | None:
    """α = k/(k-1) * (1 - Σσ_i² / σ_total²)，方差为样本方差（ddof=1）。"""
    k = int(sub.shape[1])
    n = int(sub.shape[0])
    if k < 2 or n < 2:
        return None
    total = sub.sum(axis=1)
    total_var = float(total.var(ddof=1))
    if not np.isfinite(total_var) or total_var <= 0:
        return None
    item_var_sum = float(sub.var(axis=0, ddof=1).sum())
    alpha = k / (k - 1) * (1.0 - item_var_sum / total_var)
    return float(alpha)


def _citc(sub: pd.DataFrame, item: str) -> float | None:
    if sub.shape[1] < 2:
        return None
    rest = sub.drop(columns=[item]).sum(axis=1)
    x = sub[item]
    if float(x.std(ddof=1)) <= 0 or float(rest.std(ddof=1)) <= 0:
        return None
    value = float(x.corr(rest))
    return value if np.isfinite(value) else None


def mcdonald_omega(sub: pd.DataFrame) -> float | None:
    """单因子 McDonald's ω（ML 因子载荷）：(Σλ)² / ((Σλ)² + Σ(1-λ²))。"""
    k = int(sub.shape[1])
    if k < 2 or int(sub.shape[0]) < 3:
        return None
    sd = sub.std(ddof=1)
    if bool((sd <= 0).any()):
        return None
    z = (sub - sub.mean()) / sd
    try:
        from statsmodels.multivariate.factor import Factor

        res = Factor(z.to_numpy(dtype=float), n_factor=1).fit()
        loadings = np.asarray(res.loadings, dtype=float).ravel()
        if loadings.size != k or not bool(np.all(np.isfinite(loadings))):
            return None
        if float(loadings.sum()) < 0:
            loadings = -loadings
        error_var = np.clip(1.0 - loadings**2, 0.0, None)
        common = float(loadings.sum() ** 2)
        denom = common + float(error_var.sum())
        if denom <= 0:
            return None
        return float(min(max(common / denom, 0.0), 1.0))
    except Exception:  # noqa: BLE001 - 数值不稳定时返回 None，不中断整体分析
        return None


def reliability_analysis(df: pd.DataFrame, scales_resolved: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    for name, spec in scales_resolved.items():
        items = list(spec["items"])
        sub = _complete_frame(df, items)
        n = int(len(sub))
        alpha = cronbach_alpha(sub) if sub.shape[1] >= 2 else None
        omega = mcdonald_omega(sub) if sub.shape[1] >= 2 else None
        rows: list[dict[str, Any]] = []
        for item in items:
            if n > 0 and item in sub.columns:
                mean = fnum(sub[item].mean())
                sd = fnum(sub[item].std(ddof=1)) if n >= 2 else None
            else:
                mean = sd = None
            citc = _citc(sub, item) if n > 2 else None
            if sub.shape[1] - 1 >= 2:
                alpha_deleted = cronbach_alpha(sub.drop(columns=[item]))
            else:
                alpha_deleted = None
            rows.append(
                {
                    "item": item,
                    "mean": mean,
                    "sd": sd,
                    "citc": fnum(citc),
                    "alpha_if_deleted": fnum(alpha_deleted),
                    "deleted": False,
                }
            )
        results.append(
            {
                "scale": name,
                "n_items": len(items),
                "n": n,
                "alpha": fnum(alpha),
                "omega": fnum(omega),
                "items": rows,
            }
        )
    return results


def reliability_warnings(results: list[dict[str, Any]]) -> list[str]:
    warnings: list[str] = []
    for entry in results:
        scale = entry.get("scale", "")
        alpha = entry.get("alpha")
        if entry.get("n_items", 0) < 2:
            warnings.append(f"量表“{scale}”少于 2 个题项，无法计算 Cronbach's α。")
        elif alpha is not None:
            if alpha < 0.6:
                warnings.append(f"量表“{scale}”的 Cronbach's α = {alpha:.3f}，信度不足（< 0.60），建议检查题项。")
            elif alpha < 0.7:
                warnings.append(f"量表“{scale}”的 Cronbach's α = {alpha:.3f}，低于 0.70 的常用参考标准，建议修订题项。")
        for item in entry.get("items", []):
            citc = item.get("citc")
            if citc is not None and citc < 0.3:
                warnings.append(
                    f"量表“{scale}”题项 {item['item']} 的 CITC = {citc:.3f} 偏低（< 0.30），可考虑修订或删除。"
                )
    return warnings
