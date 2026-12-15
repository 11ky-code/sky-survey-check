"""效度分析：KMO、Bartlett 球形检验、PCA+varimax 探索性因子分析、Harman 单因子检验。"""
from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd
from scipy import stats as sps

from .utils import fnum, pnum


def _corr_matrix(sub: pd.DataFrame) -> np.ndarray | None:
    values = sub.to_numpy(dtype=float)
    if values.shape[0] < 2 or values.shape[1] < 2:
        return None
    with np.errstate(invalid="ignore", divide="ignore"):
        corr = np.corrcoef(values, rowvar=False)
    if not bool(np.all(np.isfinite(corr))):
        return None
    return corr


def compute_kmo(corr: np.ndarray, n: int, items: list[str]) -> dict[str, Any] | None:
    k = corr.shape[0]
    if k < 2:
        return None
    try:
        if np.linalg.matrix_rank(corr) < k:
            return None
        inv = np.linalg.inv(corr)
    except np.linalg.LinAlgError:
        return None
    diag = np.sqrt(np.clip(np.diag(inv), 1e-12, None))
    partial = -inv / np.outer(diag, diag)
    r = corr.copy()
    np.fill_diagonal(r, 0.0)
    np.fill_diagonal(partial, 0.0)
    r2 = r**2
    p2 = partial**2
    denom_total = float(r2.sum() + p2.sum())
    overall = float(r2.sum() / denom_total) if denom_total > 0 else None
    per_item: dict[str, float | None] = {}
    for idx, item in enumerate(items):
        denom = float(r2[idx].sum() + p2[idx].sum())
        per_item[item] = fnum(float(r2[idx].sum() / denom)) if denom > 0 else None
    return {
        "overall": fnum(overall),
        "per_item": per_item,
        "n": int(n),
        "n_items": int(k),
        "adequate": bool(overall is not None and overall >= 0.6),
    }


def compute_bartlett(corr: np.ndarray, n: int) -> dict[str, Any] | None:
    k = corr.shape[0]
    if k < 2 or n < 2:
        return None
    sign, logdet = np.linalg.slogdet(corr)
    if sign <= 0 or not np.isfinite(logdet):
        return None
    chi2 = -(float(n) - 1.0 - (2.0 * k + 5.0) / 6.0) * float(logdet)
    df = int(k * (k - 1) / 2)
    p = float(sps.chi2.sf(chi2, df)) if chi2 > 0 else 1.0
    return {"chi2": fnum(chi2), "df": df, "p": pnum(p), "sig": bool(p < 0.05)}


def varimax(loadings: np.ndarray, gamma: float = 1.0, max_iter: int = 1000, tol: float = 1e-8) -> np.ndarray:
    """方差最大正交旋转（与 R/statsmodels 的 varimax 目标函数一致）。"""
    phi = np.asarray(loadings, dtype=float)
    n_rows, n_cols = phi.shape
    if n_cols <= 1:
        return phi.copy()
    rotation = np.eye(n_cols)
    objective = 0.0
    for _ in range(max_iter):
        prev = objective
        lam = phi @ rotation
        basis = lam**3 - (gamma / n_rows) * lam @ np.diag(np.diag(lam.T @ lam))
        u, singular, vh = np.linalg.svd(phi.T @ basis)
        rotation = u @ vh
        objective = float(np.sum(singular))
        if prev != 0 and objective / prev < 1.0 + tol:
            break
    return phi @ rotation


def compute_efa(corr: np.ndarray, n: int, items: list[str], n_factors: int | None = None) -> dict[str, Any] | None:
    k = corr.shape[0]
    if k < 2 or n < 2:
        return None
    eigenvalues, eigenvectors = np.linalg.eigh(corr)
    order = np.argsort(eigenvalues)[::-1]
    eigenvalues = eigenvalues[order]
    eigenvectors = eigenvectors[:, order]
    if n_factors is not None:
        m = int(n_factors)
        selection = f"指定因子数 (n_factors={m})"
        if m > k:
            m = k
            selection = f"指定因子数超过题项数，已截断为 {k}"
        if m < 1:
            m = 1
    else:
        m = int(np.sum(eigenvalues > 1.0 + 1e-12))
        selection = "Kaiser (eigenvalue > 1)"
        if m <= 0:
            m = 1
            selection = "Kaiser (eigenvalue > 1)；无特征值大于 1，按 1 个因子提取"
    m = max(1, min(m, k))
    unrotated = eigenvectors[:, :m] * np.sqrt(np.clip(eigenvalues[:m], 0.0, None))
    rotated = varimax(unrotated) if m > 1 else unrotated.copy()
    # 每个因子上载荷绝对值最大的题项取正号，保证结果方向可复现
    for j in range(m):
        idx = int(np.argmax(np.abs(rotated[:, j])))
        if rotated[idx, j] < 0:
            rotated[:, j] = -rotated[:, j]
    communalities = np.sum(rotated**2, axis=1)
    ss_loadings = np.sum(rotated**2, axis=0)
    variance_explained = ss_loadings / k * 100.0
    cumulative = float(np.sum(variance_explained))
    loadings_rows = [
        {
            "item": items[i],
            "loadings": [fnum(v) for v in rotated[i, :]],
            "communality": fnum(communalities[i]),
        }
        for i in range(k)
    ]
    return {
        "method": "principal component analysis + varimax",
        "n": int(n),
        "n_items": int(k),
        "n_factors": int(m),
        "eigenvalues": [fnum(v) for v in eigenvalues],
        "variance_explained": [fnum(v) for v in variance_explained],
        "cumulative_variance": fnum(cumulative),
        "loadings": loadings_rows,
        "rotation": "varimax",
        "selection": selection,
    }


def compute_harman(corr: np.ndarray) -> dict[str, Any] | None:
    """Harman 单因子检验：未旋转 PCA 第一主成分方差解释率（%），阈值 40%。"""
    k = corr.shape[0]
    if k < 1:
        return None
    eigenvalues = np.linalg.eigvalsh(corr)
    first = float(np.max(eigenvalues))
    pct = first / k * 100.0
    return {
        "first_factor_variance_pct": fnum(pct),
        "threshold": 40.0,
        "pass": bool(pct < 40.0),
        "method": "未旋转主成分分析，第一主成分方差解释率",
    }


def validity_analysis(
    df: pd.DataFrame,
    items: list[str],
    n_factors: int | None = None,
) -> dict[str, Any]:
    """对全部量表题合并做效度分析；样本不足时给 notes 警告但仍计算。"""
    blank: dict[str, Any] = {
        "kmo": None,
        "bartlett": None,
        "efa": None,
        "harman": None,
        "notes": [],
    }
    unique_items: list[str] = []
    for item in items:
        if item not in unique_items:
            unique_items.append(item)
    if len(unique_items) < 2:
        blank["notes"].append("量表题项少于 2 道，无法进行 KMO/Bartlett 与因子分析。")
        return blank
    sub = df[unique_items].apply(pd.to_numeric, errors="coerce").dropna(axis=0, how="any").astype(float)
    n = int(len(sub))
    if n < 2:
        blank["notes"].append(f"完整病例数 n = {n}，样本量不足，无法进行效度分析。")
        return blank
    notes: list[str] = []
    usable = [c for c in unique_items if float(sub[c].std(ddof=1)) > 0]
    if len(usable) < len(unique_items):
        dropped = [c for c in unique_items if c not in usable]
        notes.append(f"题项 {'、'.join(dropped)} 方差为零，已从效度分析中剔除。")
        unique_items = usable
        sub = sub[unique_items]
    if len(unique_items) < 2:
        blank["notes"] = notes + ["剩余可用题项少于 2 道，无法进行效度分析。"]
        return blank
    corr = _corr_matrix(sub)
    if corr is None:
        blank["notes"] = notes + ["题项相关矩阵无法计算（可能存在常数列或数据异常）。"]
        return blank
    k = len(unique_items)
    try:
        cond = float(np.linalg.cond(corr))
        rank = int(np.linalg.matrix_rank(corr))
    except np.linalg.LinAlgError:
        cond, rank = float("inf"), 0
    if rank < k or not np.isfinite(cond) or cond > 1e10:
        blank["notes"] = notes + [
            "相关矩阵奇异或近乎奇异（题项间存在完全/近完全线性相关），KMO、Bartlett 与因子分析不适用；请检查重复题项或恒定题项。"
        ]
        return blank
    if n < 5 * k:
        notes.append(
            f"样本量 n = {n} 低于题项数的 5 倍（{5 * k}）；KMO 与因子分析结果稳定性有限，仅供参考。"
        )
    elif n >= 10 * k:
        notes.append(f"样本量 n = {n}，满足 ≥ 10 × 题项数（{10 * k}）的常用经验要求。")
    elif n >= 5 * k:
        notes.append(f"样本量 n = {n}，满足 ≥ 5 × 题项数（{5 * k}）的最低经验要求；变量数偏多时建议扩大样本。")
    kmo = compute_kmo(corr, n, unique_items)
    bartlett = compute_bartlett(corr, n)
    if bartlett is None:
        notes.append("相关矩阵奇异或非正定，Bartlett 球形检验无法计算。")
    efa = compute_efa(corr, n, unique_items, n_factors)
    harman = compute_harman(corr)
    return {"kmo": kmo, "bartlett": bartlett, "efa": efa, "harman": harman, "notes": notes}
