"""数据读取与类型识别：xlsx/csv、问卷星两行表头、文本 Likert 映射、列名匹配。"""
from __future__ import annotations

import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from .config import ConfigError

# 内置同意度/符合度/满意度/频次文本量表（5 点）
_BUILTIN_LIKERT: dict[str, float] = {
    "非常不同意": 1, "很不同意": 1, "完全不同意": 1, "极其不同意": 1, "强烈不同意": 1, "十分不同意": 1,
    "不同意": 2, "比较不同意": 2, "不太同意": 2, "有些不同意": 2, "较不同意": 2,
    "一般": 3, "中立": 3, "说不清": 3, "不确定": 3, "无所谓": 3, "中性": 3,
    "同意": 4, "比较同意": 4, "比较赞同": 4, "基本同意": 4, "有些同意": 4, "较同意": 4,
    "非常同意": 5, "很同意": 5, "完全同意": 5, "极其同意": 5, "强烈同意": 5, "十分同意": 5,
    "完全不符合": 1, "非常不符合": 1, "很不符合": 1, "极不符合": 1,
    "不符合": 2, "比较不符合": 2, "不太符合": 2,
    "部分符合": 3, "一般符合": 3,
    "符合": 4, "比较符合": 4, "基本符合": 4, "较符合": 4,
    "完全符合": 5, "非常符合": 5, "很符合": 5, "极符合": 5,
    "非常不满意": 1, "很不满意": 1, "完全不满意": 1,
    "不满意": 2, "比较不满意": 2, "不太满意": 2,
    "满意": 4, "比较满意": 4, "基本满意": 4,
    "非常满意": 5, "很满意": 5, "完全满意": 5,
    "非常不赞同": 1, "很不赞同": 1, "不赞同": 2, "比较不赞同": 2, "不太赞同": 2,
    "赞同": 4, "比较赞同": 4, "非常赞同": 5, "很赞同": 5,
    "从不": 1, "从不如此": 1, "很少": 2, "偶尔": 2, "有时": 3, "经常": 4, "总是": 5, "一直": 5,
    "strongly disagree": 1, "disagree": 2, "somewhat disagree": 2, "neutral": 3,
    "neither agree nor disagree": 3, "agree": 4, "somewhat agree": 4, "strongly agree": 5,
    "never": 1, "rarely": 2, "sometimes": 3, "often": 4, "always": 5,
    "very poor": 1, "poor": 2, "bad": 2, "fair": 3, "average": 3, "good": 4,
    "very good": 5, "excellent": 5, "outstanding": 5,
    "very dissatisfied": 1, "dissatisfied": 2, "satisfied": 4, "very satisfied": 5,
}

# 问卷星导出中常见的元数据列，自动识别人口学变量时跳过
_METADATA_PATTERNS = (
    "序号", "提交答卷时间", "所用时间", "来源详情", "来自ip", "来源ip", "ip地址", "浏览器",
    "操作系统", "答题时长", "开始时间", "结束时间", "提交时间", "openid", "unionid",
    "微信昵称", "用户id", "答卷编号", "回答时间",
)


def normalize_label(value: Any) -> str:
    """全角转半角、去空白并保留文本内容。"""
    text = unicodedata.normalize("NFKC", str(value))
    return re.sub(r"\s+", "", text).strip()


def build_likert_map(custom: dict[str, float] | None = None) -> dict[str, float]:
    unified = {normalize_label(k).lower(): float(v) for k, v in _BUILTIN_LIKERT.items()}
    if custom:
        for key, value in custom.items():
            unified[normalize_label(key).lower()] = float(value)
    return unified


@dataclass
class SurveyData:
    df: pd.DataFrame
    raw_df: pd.DataFrame
    header_rows: int
    columns: list[dict[str, str]]
    types: dict[str, str]
    text_mapped: dict[str, str]
    source_file: str
    sheet: Any = 0
    encoding: str = ""


def _read_excel_table(path: Path, sheet: Any) -> pd.DataFrame:
    try:
        return pd.read_excel(path, sheet_name=sheet, header=None, dtype=object, engine="openpyxl")
    except Exception as exc:  # noqa: BLE001 - 统一转中文配置错误
        raise ConfigError(f"Excel 读取失败（sheet={sheet!r}）：{exc}") from exc


def _read_csv_table(path: Path, encoding: str) -> tuple[pd.DataFrame, str]:
    encodings = ["utf-8-sig", "gb18030"] if encoding in (None, "", "auto") else [encoding]
    last_error: Exception | None = None
    for enc in encodings:
        try:
            df = pd.read_csv(path, header=None, dtype=object, encoding=enc, skip_blank_lines=True)
            return df, enc
        except (UnicodeDecodeError, LookupError, pd.errors.ParserError, pd.errors.EmptyDataError) as exc:
            last_error = exc
    raise ConfigError(f"CSV 读取失败（已尝试编码 {', '.join(encodings)}）：{last_error}")


def _clean_table(table: pd.DataFrame) -> pd.DataFrame:
    table = table.dropna(axis=0, how="all").dropna(axis=1, how="all")
    return table.reset_index(drop=True)


def _is_text_cell(value: Any) -> bool:
    if not isinstance(value, str):
        return False
    text = value.strip()
    if not text:
        return False
    try:
        float(text.replace(",", ""))
        return False
    except ValueError:
        return True


def _numeric_cell_ratio(table: pd.DataFrame, start_row: int = 2, max_rows: int = 60) -> float:
    """表头之后数据区中数值/编码单元格的比例。"""
    sub = table.iloc[start_row:start_row + max_rows]
    total = 0
    numeric = 0
    for value in sub.to_numpy().ravel():
        try:
            if pd.isna(value):
                continue
        except (TypeError, ValueError):
            pass
        total += 1
        if isinstance(value, (int, float, np.number)) and not isinstance(value, bool):
            numeric += 1
        elif isinstance(value, str):
            try:
                float(value.strip().replace(",", ""))
                numeric += 1
            except ValueError:
                pass
    return numeric / total if total else 0.0


def detect_header_rows(table: pd.DataFrame) -> int:
    """判定表头行数：1（普通）或 2（问卷星题干+选项文字）。

    仅当第 2 行像选项标签/子题干，且其下数据区基本为数值（编码答案）时才判 2 行表头；
    若第 2 行本身是文本作答（如 Agree/Disagree）且第 3 行同样是文本作答，则判 1 行表头。
    """
    if table.shape[0] < 2:
        return 1
    row0 = table.iloc[0]
    row1 = table.iloc[1]
    r1 = row1.dropna()
    if r1.empty or not all(_is_text_cell(v) for v in r1):
        return 1
    r0 = row0.dropna()
    if r0.empty:
        return 1
    # 数据区（第 3 行起）若主要为文本作答，则第 2 行是第一条答卷而不是表头
    data_numeric_ratio = _numeric_cell_ratio(table, start_row=2)
    if data_numeric_ratio < 0.6:
        return 1
    has_blank = bool(row0.isna().any())
    has_dup = bool(row0.dropna().duplicated().any())
    low_card = r1.nunique() <= max(1, int(len(r1) * 0.5))
    # 第一个表头行本身通常是文字题干预留；若几乎都是数字则更像数据
    r0_text = sum(1 for v in r0 if _is_text_cell(v)) / max(1, len(r0))
    if r0_text < 0.5:
        return 1
    return 2 if (has_blank or has_dup or low_card) else 1


def _dedupe_name(base: str, used: set[str]) -> str:
    name = base
    index = 2
    while name in used:
        name = f"{base}_{index}"
        index += 1
    used.add(name)
    return name


def build_columns(table: pd.DataFrame, header_rows: int) -> list[dict[str, str]]:
    """按表头行生成列名；两行表头时第1行题干向下填充，第2行选项文字。"""
    ncol = table.shape[1]
    columns: list[dict[str, str]] = []
    used: set[str] = set()
    if header_rows == 2:
        stems: list[str] = []
        last = ""
        for value in table.iloc[0]:
            if pd.isna(value) or str(value).strip() == "":
                stems.append(last)
            else:
                last = str(value).strip()
                stems.append(last)
        options = ["" if pd.isna(v) else str(v).strip() for v in table.iloc[1]]
        counts = Counter(o for o in options if o)
        for idx in range(ncol):
            stem, option = stems[idx], options[idx]
            if option and option != stem:
                base = option if counts[option] == 1 else (f"{stem}__{option}" if stem else option)
            else:
                base = stem or f"列{idx + 1}"
            base = base or f"列{idx + 1}"
            name = _dedupe_name(base, used)
            columns.append({"name": name, "stem": stem, "option": option})
    else:
        for idx, value in enumerate(table.iloc[0]):
            base = f"列{idx + 1}" if pd.isna(value) or str(value).strip() == "" else str(value).strip()
            name = _dedupe_name(base or f"列{idx + 1}", used)
            columns.append({"name": name, "stem": base, "option": ""})
    return columns


def _classify_text_column(series: pd.Series, non_null: pd.Series) -> str:
    count = int(len(non_null))
    unique = int(non_null.nunique())
    if unique <= 10 and unique <= max(3, count * 0.5):
        return "categorical"
    return "text"


def classify_column(series: pd.Series, base_type: str) -> str:
    """把初始类型细分为 likert / categorical / numeric / text。"""
    if base_type == "likert":
        return "likert"
    if base_type == "numeric":
        values = pd.to_numeric(series, errors="coerce").dropna()
        if values.empty:
            return "text"
        unique = values.nunique()
        is_int = bool(np.all(np.isclose(values % 1, 0)))
        if is_int and values.min() >= 1 and values.max() <= 7 and unique >= 3:
            return "likert"
        return "numeric"
    if base_type == "categorical":
        return "categorical"
    return _classify_text_column(series, series.dropna())


def convert_types(
    raw_df: pd.DataFrame, likert_map: dict[str, float] | None = None
) -> tuple[pd.DataFrame, dict[str, str], dict[str, str]]:
    """把文本 Likert/数字列转成数值型；其余保留文本并猜测 categorical/text。"""
    unified = build_likert_map(likert_map)
    typed = pd.DataFrame(index=raw_df.index)
    types: dict[str, str] = {}
    text_mapped: dict[str, str] = {}
    for col in raw_df.columns:
        series = raw_df[col].map(lambda v: v.strip() if isinstance(v, str) else v)
        non_null = series.dropna()
        count = len(non_null)
        if count == 0:
            typed[col] = np.nan
            types[col] = "text"
            continue
        mapped_values: list[float] = []
        map_ok = True
        used_text_map = False
        for value in non_null:
            if isinstance(value, str):
                key = normalize_label(value).lower()
                if key in unified:
                    mapped_values.append(float(unified[key]))
                    used_text_map = True
                    continue
                try:
                    mapped_values.append(float(value.strip().replace(",", "")))
                    continue
                except ValueError:
                    map_ok = False
                    break
            elif isinstance(value, (int, float, np.integer, np.floating, bool)):
                mapped_values.append(float(value))
            else:
                map_ok = False
                break
        if map_ok and used_text_map:
            converted = pd.Series(np.nan, index=series.index, dtype=float)
            for idx, value in series.items():
                if pd.isna(value):
                    continue
                if isinstance(value, str):
                    key = normalize_label(value).lower()
                    if key in unified:
                        converted.at[idx] = float(unified[key])
                    else:
                        try:
                            converted.at[idx] = float(value.strip().replace(",", ""))
                        except ValueError:
                            converted.at[idx] = np.nan
                else:
                    converted.at[idx] = float(value)
            typed[col] = converted
            types[col] = "likert"
            text_mapped[col] = "likert_text"
            continue
        conv = pd.to_numeric(series, errors="coerce")
        if int(conv.notna().sum()) == count:
            typed[col] = conv.astype(float)
            types[col] = "numeric"
            continue
        typed[col] = series
        types[col] = _classify_text_column(series, non_null)
    final_types = {col: classify_column(typed[col], types[col]) for col in typed.columns}
    return typed, final_types, text_mapped


def read_survey(
    path: str | Path,
    sheet: Any = 0,
    header_rows: Any = "auto",
    encoding: str = "auto",
    likert_map: dict[str, float] | None = None,
) -> SurveyData:
    """读取 xlsx/csv 问卷数据，自动识别表头与列类型。"""
    data_path = Path(path)
    if not data_path.exists():
        raise ConfigError(f"数据文件不存在：{data_path}")
    suffix = data_path.suffix.lower()
    read_encoding = ""
    if suffix in (".xlsx", ".xlsm"):
        table = _read_excel_table(data_path, sheet)
    elif suffix == ".csv":
        table, read_encoding = _read_csv_table(data_path, encoding)
    elif suffix == ".xls":
        raise ConfigError("暂不支持旧版 .xls，请另存为 .xlsx 或 .csv 后再试。")
    else:
        raise ConfigError(f"不支持的数据文件格式：{suffix}（支持 .xlsx/.xlsm/.csv）")
    table = _clean_table(table)
    if table.shape[0] == 0 or table.shape[1] == 0:
        raise ConfigError("数据文件为空，未找到表头或内容。")
    if isinstance(header_rows, str):
        if header_rows.strip().lower() == "auto":
            n_header = detect_header_rows(table)
        elif header_rows.strip() in ("1", "2"):
            n_header = int(header_rows.strip())
        else:
            raise ConfigError("data.header_rows 仅支持 auto、1 或 2。")
    elif header_rows in (1, 2):
        n_header = int(header_rows)
    else:
        raise ConfigError("data.header_rows 仅支持 auto、1 或 2。")
    if table.shape[0] <= n_header:
        raise ConfigError(f"数据文件没有数据行（表头行数={n_header}，总行数={table.shape[0]}）。")
    columns = build_columns(table, n_header)
    names = [c["name"] for c in columns]
    data = table.iloc[n_header:].reset_index(drop=True).copy()
    data.columns = names
    raw_df = data.copy()
    typed, types, text_mapped = convert_types(raw_df, likert_map)
    return SurveyData(
        df=typed,
        raw_df=raw_df,
        header_rows=n_header,
        columns=columns,
        types=types,
        text_mapped=text_mapped,
        source_file=data_path.name,
        sheet=sheet,
        encoding=read_encoding,
    )


def _norm_key(value: Any) -> str:
    return normalize_label(value).lower()


def match_column(columns: Any, wanted: str, what: str = "变量") -> str:
    """列名匹配：精确 → 去空格/全半角归一 → 唯一子串。"""
    names = [str(c) for c in list(columns)]
    wanted_text = str(wanted).strip()
    if wanted_text in names:
        return wanted_text
    stripped = {name.strip(): name for name in names}
    if wanted_text in stripped:
        return stripped[wanted_text]
    key = _norm_key(wanted_text)
    if not key:
        raise ConfigError(f"{what}“{wanted}”为空，无法匹配列名。")
    exact_norm = [name for name in names if _norm_key(name) == key]
    if len(exact_norm) == 1:
        return exact_norm[0]
    if len(exact_norm) > 1:
        raise ConfigError(f"{what}“{wanted}”归一化后匹配到多个列：{'、'.join(exact_norm)}，请写完整列名。")
    subs = [name for name in names if key in _norm_key(name)]
    if len(subs) == 1:
        return subs[0]
    if len(subs) > 1:
        starts = [name for name in subs if _norm_key(name).startswith(key)]
        if len(starts) == 1:
            return starts[0]
        preview = "、".join(subs[:6]) + (" 等" if len(subs) > 6 else "")
        raise ConfigError(f"{what}“{wanted}”匹配到多个列：{preview}，请写完整列名。")
    preview = "、".join(names[:12]) + (" 等" if len(names) > 12 else "")
    raise ConfigError(f"找不到{what}“{wanted}”对应的列；现有列：{preview}")


def detect_likert_columns(survey: SurveyData, exclude: set[str] | None = None) -> list[dict[str, Any]]:
    """自动识别 Likert 题：整数 1..K 且至少 3 个取值，或由文本量表映射而来。"""
    excluded = set(exclude or ())
    candidates: list[dict[str, Any]] = []
    for col in survey.df.columns:
        if col in excluded or survey.types.get(col) != "likert":
            continue
        values = pd.to_numeric(survey.df[col], errors="coerce").dropna()
        if values.empty:
            continue
        if not bool(np.all(np.isclose(values % 1, 0))):
            continue
        n_unique = values.nunique()
        vmin, vmax = float(values.min()), float(values.max())
        if vmin >= 1 and vmax <= 7 and n_unique >= 3:
            candidates.append(
                {"name": col, "k": int(vmax), "text_mapped": col in survey.text_mapped}
            )
    return candidates


_OPEN_TEXT_HINTS = ("备注", "建议", "意见", "留言", "原因", "说明", "其他请", "文本", "开放", "请补充", "感受", "评价说明")


def looks_like_open_text(name: str) -> bool:
    """按列名判断是否像开放文本（备注/建议/意见…）。"""
    key = _norm_key(name)
    return any(hint in key for hint in _OPEN_TEXT_HINTS)


def _looks_like_metadata(name: str) -> bool:
    key = _norm_key(name)
    return any(pattern in key for pattern in _METADATA_PATTERNS)


def detect_demographics(survey: SurveyData, exclude: set[str] | None = None) -> list[str]:
    """自动识别剩余的分类/低基数变量（跳过元数据列、开放性文本与 Likert 题）。"""
    excluded = set(exclude or ())
    result: list[str] = []
    for col in survey.df.columns:
        if col in excluded or _looks_like_metadata(col):
            continue
        if looks_like_open_text(col):
            continue
        col_type = survey.types.get(col)
        if col_type == "categorical":
            result.append(col)
        elif col_type == "numeric":
            values = pd.to_numeric(survey.df[col], errors="coerce").dropna()
            if 0 < values.nunique() <= 10:
                result.append(col)
    return result
