"""数据清洗：重复行、无效值、直线作答、反向计分；输出清洗后的分析数据。"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

from .config import ConfigError
from .ingest import SurveyData, match_column


@dataclass
class CleanResult:
    df: pd.DataFrame
    removed: dict[str, int]
    missing: dict[str, Any]
    n_raw: int
    n_used: int
    notes: list[str]
    applied_reverse: list[dict[str, Any]]


def resolve_scales(columns: Any, scales_cfg: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """把配置里的量表/题项/反向题名称解析为实际列名。"""
    if not scales_cfg:
        raise ConfigError("未配置量表（variables.scales）。")
    cols = list(columns)
    resolved: dict[str, dict[str, Any]] = {}
    for name, spec in scales_cfg.items():
        items_cfg = spec.get("items") or []
        if not items_cfg:
            raise ConfigError(f"量表“{name}”未配置题项（items）。")
        items: list[str] = []
        for wanted in items_cfg:
            actual = match_column(cols, wanted, f"量表“{name}”的题项")
            if actual in items:
                raise ConfigError(f"量表“{name}”的题项“{wanted}”重复。")
            items.append(actual)
        reverse: list[str] = []
        for wanted in spec.get("reverse") or []:
            actual = match_column(items, wanted, f"量表“{name}”的反向题")
            if actual not in reverse:
                reverse.append(actual)
        resolved[name] = {
            "items": items,
            "reverse": reverse,
            "likert_points": spec.get("likert_points"),
        }
    return resolved


def _item_frame(df: pd.DataFrame, items: list[str], scale: str) -> pd.DataFrame:
    sub = df[items].apply(pd.to_numeric, errors="coerce")
    non_na = df[items].notna()
    if int(sub.notna().sum().sum()) < int(non_na.sum().sum()):
        raise ConfigError(f"量表“{scale}”的题项包含非数值内容，无法按 Likert 计分；请检查映射或 data.likert_map。")
    return sub.astype(float)


def clean_data(survey: SurveyData, scales_resolved: dict[str, dict[str, Any]], config: dict[str, Any]) -> CleanResult:
    """按 重复行 → 无效值 → 直线作答 的顺序清洗，再做反向计分。"""
    filter_cfg = config["variables"]["filter"]
    df = survey.df.copy()
    raw = survey.raw_df.copy()
    n_raw = int(len(df))
    notes: list[str] = []
    removed = {"duplicates": 0, "straightliners": 0, "invalid": 0}

    # 先确认量表题都是数值型
    for name, spec in scales_resolved.items():
        _item_frame(df, spec["items"], name)

    # 1) 完全重复行：按全部原始列判断
    dup_mask = raw.duplicated(keep="first") if len(raw) else pd.Series(False, index=raw.index)
    n_dup = int(dup_mask.sum())
    if filter_cfg["drop_duplicates"] and n_dup:
        df = df.loc[~dup_mask].copy()
        raw = raw.loc[~dup_mask].copy()
        removed["duplicates"] = n_dup
        notes.append(f"按全部原始列识别完全重复行 {n_dup} 行，已删除。")
    elif n_dup:
        notes.append(f"发现完全重复行 {n_dup} 行（drop_duplicates=false，未删除）。")

    # 2) 超出 1..K 的无效值：K 优先用 likert_points，否则用该量表实际取值范围
    invalid_mask = pd.Series(False, index=df.index)
    for name, spec in scales_resolved.items():
        sub = _item_frame(df, spec["items"], name)
        points = spec.get("likert_points")
        if points is None:
            finite = sub.to_numpy(dtype=float)
            finite = finite[np.isfinite(finite)]
            high = float(finite.max()) if finite.size else None
        else:
            high = float(points)
        bad = (sub < 1).any(axis=1)
        if high is not None:
            bad = bad | (sub > high).any(axis=1)
        invalid_mask = invalid_mask | bad.fillna(False)
    n_invalid = int(invalid_mask.sum())
    if filter_cfg.get("drop_invalid", True) and n_invalid:
        df = df.loc[~invalid_mask].copy()
        raw = raw.loc[~invalid_mask].copy()
        removed["invalid"] = n_invalid
        notes.append(f"删除超出允许取值范围的无效作答 {n_invalid} 行。")
    elif n_invalid:
        notes.append(f"发现超出允许取值范围的作答 {n_invalid} 行（drop_invalid=false，未删除）。")

    # 3) 直线作答：同一量表内全部题目作答相同且该量表题数 >= 阈值
    min_items = int(filter_cfg.get("min_straightline_items", 3))
    straight_mask = pd.Series(False, index=df.index)
    for name, spec in scales_resolved.items():
        items = spec["items"]
        if len(items) < min_items:
            continue
        sub = df[items].apply(pd.to_numeric, errors="coerce")
        complete = sub.notna().all(axis=1)
        equal = sub.nunique(axis=1, dropna=True) == 1
        straight_mask = straight_mask | (complete & equal)
    n_straight = int(straight_mask.sum())
    if filter_cfg["drop_straightliners"] and n_straight:
        df = df.loc[~straight_mask].copy()
        raw = raw.loc[~straight_mask].copy()
        removed["straightliners"] = n_straight
        notes.append(
            f"删除直线作答 {n_straight} 行（同一量表内全部题目作答相同且题数≥{min_items}）。"
        )
    elif n_straight:
        notes.append(f"发现直线作答 {n_straight} 行（drop_straightliners=false，未删除）。")

    if len(df) == 0:
        raise ConfigError("清洗后没有剩余有效样本，请检查数据内容、表头行数或清洗规则。")

    # 缺失统计（清洗后、反向计分前；按全部变量与单元格计）
    missing_cells = int(df.isna().sum().sum())
    total_cells = int(len(df) * df.shape[1])
    by_var = {str(col): int(cnt) for col, cnt in df.isna().sum().items() if int(cnt) > 0}
    missing = {
        "cells": missing_cells,
        "pct": round(missing_cells / total_cells, 6) if total_cells else 0.0,
        "by_var": by_var,
    }

    # 4) 反向计分：点数优先用 likert_points，否则用该量表实际范围 min+max - v
    applied_reverse: list[dict[str, Any]] = []
    for name, spec in scales_resolved.items():
        reverse = spec["reverse"]
        if not reverse:
            continue
        points = spec.get("likert_points")
        if points is not None:
            low, high = 1.0, float(points)
        else:
            sub = _item_frame(df, spec["items"], name)
            finite = sub.to_numpy(dtype=float)
            finite = finite[np.isfinite(finite)]
            if finite.size == 0:
                continue
            low, high = float(finite.min()), float(finite.max())
        total = low + high
        for item in reverse:
            df[item] = total - pd.to_numeric(df[item], errors="coerce")
        applied_reverse.append({"scale": name, "items": list(reverse), "formula": f"{total:g} - v"})
        notes.append(f"反向计分：量表“{name}”的 {'、'.join(reverse)} 按 {total:g} - v 转换。")

    notes.append("缺失值不做插补；各分析基于相应变量的完整病例（相关分析为成对完整）。")
    return CleanResult(
        df=df,
        removed=removed,
        missing=missing,
        n_raw=n_raw,
        n_used=int(len(df)),
        notes=notes,
        applied_reverse=applied_reverse,
    )
