"""配置加载、缺省合并与结构校验（YAML/JSON）。"""
from __future__ import annotations

from copy import deepcopy
from pathlib import Path
from typing import Any

import yaml

DEFAULT_CONFIG: dict[str, Any] = {
    "title": "问卷数据分析报告",
    "subtitle": "",
    "author": "",
    "institution": "",
    "data": {
        "file": None,
        "sheet": 0,
        "header_rows": "auto",
        "encoding": "auto",
        "likert_map": {},
    },
    "variables": {
        "demographics": [],
        "scales": {},
        "filter": {
            "drop_straightliners": True,
            "drop_duplicates": True,
            "min_straightline_items": 3,
            "drop_invalid": True,
        },
    },
    "analyses": {
        "descriptives": True,
        "reliability": True,
        "validity": {"enabled": True, "n_factors": None},
        "correlations": [],
        "differences": [],
        "regressions": [],
        "mediations": [],
        "moderations": [],
    },
    "output": {
        "dir": "out",
        "formats": ["html", "docx"],
        "charts": True,
        "seed": 20261214,
    },
}

ALLOWED_METHODS = ("auto", "t-test", "anova", "chi-square")


class ConfigError(ValueError):
    """输入或配置错误（CLI 退出码 2）。"""


def _merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    out = deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _merge(out[key], value)
        else:
            out[key] = deepcopy(value)
    return out


def _as_str(value: Any, field: str) -> str:
    if value is None:
        return ""
    if isinstance(value, (str, int, float, bool)):
        return str(value)
    raise ConfigError(f"配置项 {field} 应为字符串。")


def _as_str_list(value: Any, field: str, allow_none: bool = True) -> list[str]:
    if value is None and allow_none:
        return []
    if isinstance(value, str):
        return [value] if value.strip() else []
    if not isinstance(value, (list, tuple)):
        raise ConfigError(f"配置项 {field} 应为字符串列表。")
    result: list[str] = []
    for item in value:
        if not isinstance(item, (str, int, float)):
            raise ConfigError(f"配置项 {field} 的元素应为字符串。")
        text = str(item).strip()
        if text:
            result.append(text)
    return result


def _as_bool(value: Any, field: str) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in ("true", "yes", "1", "是"):
            return True
        if lowered in ("false", "no", "0", "否"):
            return False
    if isinstance(value, int) and value in (0, 1):
        return bool(value)
    raise ConfigError(f"配置项 {field} 应为布尔值（true/false）。")


def _as_int(value: Any, field: str, minimum: int | None = None) -> int:
    if isinstance(value, bool):
        raise ConfigError(f"配置项 {field} 应为整数。")
    try:
        number = int(value)
    except (TypeError, ValueError) as exc:
        raise ConfigError(f"配置项 {field} 应为整数。") from exc
    if isinstance(value, float) and not float(value).is_integer():
        raise ConfigError(f"配置项 {field} 应为整数。")
    if minimum is not None and number < minimum:
        raise ConfigError(f"配置项 {field} 不能小于 {minimum}。")
    return number


def _normalize_validity(value: Any) -> dict[str, Any]:
    if isinstance(value, bool):
        return {"enabled": value, "n_factors": None}
    if value is None:
        return {"enabled": True, "n_factors": None}
    if isinstance(value, dict):
        enabled = _as_bool(value.get("enabled", True), "analyses.validity.enabled")
        raw_factors = value.get("n_factors", value.get("factors"))
        n_factors = None
        if raw_factors is not None:
            n_factors = _as_int(raw_factors, "analyses.validity.n_factors", 1)
        return {"enabled": enabled, "n_factors": n_factors}
    raise ConfigError("配置项 analyses.validity 应为布尔值或包含 enabled/n_factors 的映射。")


def normalize_config(cfg: dict[str, Any] | None) -> dict[str, Any]:
    """合并缺省值并校验类型；返回规范化后的新配置。"""
    if cfg is None:
        cfg = {}
    if not isinstance(cfg, dict):
        raise ConfigError("配置顶层必须是键值对映射。")
    merged = _merge(DEFAULT_CONFIG, cfg)
    out: dict[str, Any] = {}

    for key in ("title", "subtitle", "author", "institution"):
        out[key] = _as_str(merged.get(key), key)

    data = merged.get("data") or {}
    if not isinstance(data, dict):
        raise ConfigError("配置项 data 应为映射。")
    file_value = data.get("file")
    if file_value is not None:
        file_value = _as_str(file_value, "data.file").strip() or None
    sheet = data.get("sheet", 0)
    if isinstance(sheet, bool) or not isinstance(sheet, (int, str)):
        raise ConfigError("配置项 data.sheet 应为工作表名称或序号（整数）。")
    header_rows = data.get("header_rows", "auto")
    if isinstance(header_rows, str):
        if header_rows.strip().lower() == "auto":
            header_rows = "auto"
        elif header_rows.strip() in ("1", "2"):
            header_rows = int(header_rows.strip())
        else:
            raise ConfigError("配置项 data.header_rows 仅支持 auto、1 或 2。")
    elif header_rows in (1, 2):
        header_rows = int(header_rows)
    else:
        raise ConfigError("配置项 data.header_rows 仅支持 auto、1 或 2。")
    encoding = _as_str(data.get("encoding", "auto"), "data.encoding").strip() or "auto"
    likert_map = data.get("likert_map") or {}
    if not isinstance(likert_map, dict):
        raise ConfigError("配置项 data.likert_map 应为 文本->数字 的映射。")
    clean_map: dict[str, float] = {}
    for key, val in likert_map.items():
        if isinstance(val, bool):
            raise ConfigError(f"data.likert_map 中“{key}”的映射值应为数字。")
        try:
            clean_map[str(key)] = float(val)
        except (TypeError, ValueError) as exc:
            raise ConfigError(f"data.likert_map 中“{key}”的映射值应为数字。") from exc
    out["data"] = {
        "file": file_value,
        "sheet": sheet,
        "header_rows": header_rows,
        "encoding": encoding,
        "likert_map": clean_map,
    }

    variables = merged.get("variables") or {}
    if not isinstance(variables, dict):
        raise ConfigError("配置项 variables 应为映射。")
    demographics = _as_str_list(variables.get("demographics"), "variables.demographics")
    scales_raw = variables.get("scales") or {}
    if not isinstance(scales_raw, dict):
        raise ConfigError("配置项 variables.scales 应为 量表名 -> {items, reverse, likert_points} 的映射。")
    scales: dict[str, dict[str, Any]] = {}
    for name, spec in scales_raw.items():
        scale_name = str(name).strip()
        if not scale_name:
            raise ConfigError("variables.scales 中存在空的量表名。")
        if not isinstance(spec, dict):
            raise ConfigError(f"量表“{scale_name}”的配置应为映射，包含 items/reverse/likert_points。")
        items = _as_str_list(spec.get("items"), f"variables.scales.{scale_name}.items", allow_none=False)
        if not items:
            raise ConfigError(f"量表“{scale_name}”未配置题项（items）。")
        reverse = _as_str_list(spec.get("reverse"), f"variables.scales.{scale_name}.reverse")
        points = spec.get("likert_points")
        likert_points = None
        if points is not None:
            likert_points = _as_int(points, f"variables.scales.{scale_name}.likert_points", 2)
            if likert_points > 11:
                raise ConfigError(f"量表“{scale_name}”的 likert_points={likert_points} 过大（应在 2–11 之间）。")
        scales[scale_name] = {"items": items, "reverse": reverse, "likert_points": likert_points}
    filt_raw = variables.get("filter") or {}
    if not isinstance(filt_raw, dict):
        raise ConfigError("配置项 variables.filter 应为映射。")
    filter_cfg = {
        "drop_straightliners": _as_bool(filt_raw.get("drop_straightliners", True), "variables.filter.drop_straightliners"),
        "drop_duplicates": _as_bool(filt_raw.get("drop_duplicates", True), "variables.filter.drop_duplicates"),
        "min_straightline_items": _as_int(
            filt_raw.get("min_straightline_items", 3), "variables.filter.min_straightline_items", 2
        ),
        # 扩展键：超出 1..K 的无效作答是否删除（缺省 true）
        "drop_invalid": _as_bool(filt_raw.get("drop_invalid", True), "variables.filter.drop_invalid"),
    }
    out["variables"] = {"demographics": demographics, "scales": scales, "filter": filter_cfg}

    analyses = merged.get("analyses") or {}
    if not isinstance(analyses, dict):
        raise ConfigError("配置项 analyses 应为映射。")
    validity = _normalize_validity(analyses.get("validity", True))
    norm_analyses: dict[str, Any] = {
        "descriptives": _as_bool(analyses.get("descriptives", True), "analyses.descriptives"),
        "reliability": _as_bool(analyses.get("reliability", True), "analyses.reliability"),
        "validity": validity,
        "correlations": _as_str_list(analyses.get("correlations"), "analyses.correlations"),
        "differences": [],
        "regressions": [],
        "mediations": [],
        "moderations": [],
    }

    for idx, entry in enumerate(analyses.get("differences") or []):
        field = f"analyses.differences[{idx}]"
        if not isinstance(entry, dict):
            raise ConfigError(f"{field} 应为映射（group/outcome/method）。")
        group = _as_str(entry.get("group"), f"{field}.group").strip()
        outcome = _as_str(entry.get("outcome"), f"{field}.outcome").strip()
        if not group or not outcome:
            raise ConfigError(f"{field} 需要同时指定 group 与 outcome。")
        method = _as_str(entry.get("method", "auto"), f"{field}.method").strip().lower() or "auto"
        method = {"chi_square": "chi-square", "chisquare": "chi-square", "t_test": "t-test"}.get(method, method)
        if method not in ALLOWED_METHODS:
            raise ConfigError(f"{field}.method 仅支持 auto、t-test、anova、chi-square，当前为“{method}”。")
        norm_analyses["differences"].append({"group": group, "outcome": outcome, "method": method})

    for idx, entry in enumerate(analyses.get("regressions") or []):
        field = f"analyses.regressions[{idx}]"
        if not isinstance(entry, dict):
            raise ConfigError(f"{field} 应为映射（dependent/independent/controls）。")
        dependent = _as_str(entry.get("dependent"), f"{field}.dependent").strip()
        independent = _as_str_list(entry.get("independent"), f"{field}.independent", allow_none=False)
        controls = _as_str_list(entry.get("controls"), f"{field}.controls")
        if not dependent or not independent:
            raise ConfigError(f"{field} 需要 dependent 与非空的 independent 列表。")
        norm_analyses["regressions"].append(
            {"dependent": dependent, "independent": independent, "controls": controls}
        )

    for section, keys in (("mediations", ("x", "m", "y")), ("moderations", ("x", "w", "y"))):
        for idx, entry in enumerate(analyses.get(section) or []):
            field = f"analyses.{section}[{idx}]"
            if not isinstance(entry, dict):
                raise ConfigError(f"{field} 应为映射。")
            item = {}
            for key in keys:
                text = _as_str(entry.get(key), f"{field}.{key}").strip()
                if not text:
                    raise ConfigError(f"{field} 需要指定 {key}。")
                item[key] = text
            if section == "mediations" and entry.get("boot_n") is not None:
                item["boot_n"] = _as_int(entry.get("boot_n"), f"{field}.boot_n", 1)
            norm_analyses[section].append(item)

    out["analyses"] = norm_analyses

    output = merged.get("output") or {}
    if not isinstance(output, dict):
        raise ConfigError("配置项 output 应为映射。")
    formats_raw = output.get("formats", ["html", "docx"])
    formats = [f.strip().lower() for f in _as_str_list(formats_raw, "output.formats", allow_none=False)]
    if not formats:
        formats = ["html", "docx"]
    bad = [f for f in formats if f not in ("html", "docx")]
    if bad:
        raise ConfigError(f"output.formats 仅支持 html、docx，当前包含：{', '.join(bad)}。")
    out["output"] = {
        "dir": _as_str(output.get("dir", "out"), "output.dir").strip() or "out",
        "formats": formats,
        "charts": _as_bool(output.get("charts", True), "output.charts"),
        "seed": _as_int(output.get("seed", 20261214), "output.seed", 0),
    }
    return out


def load_config(path: str | Path) -> dict[str, Any]:
    """读取 YAML/JSON 配置并规范化。"""
    cfg_path = Path(path)
    if not cfg_path.exists():
        raise ConfigError(f"配置文件不存在：{cfg_path}")
    try:
        text = cfg_path.read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise ConfigError(f"无法读取配置文件 {cfg_path}：{exc}") from exc
    except UnicodeDecodeError as exc:
        raise ConfigError(f"配置文件不是 UTF-8 编码：{cfg_path}") from exc
    try:
        raw = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise ConfigError(f"配置文件解析失败（YAML/JSON 语法错误）：{exc}") from exc
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise ConfigError("配置文件顶层必须是键值对映射。")
    return normalize_config(raw)


def config_summary(config: dict[str, Any]) -> dict[str, Any]:
    """结果 meta.config_summary 的缺省结构（解析后由 pipeline 填入实际列名）。"""
    return {
        "scales": {
            name: {"items": list(spec["items"]), "reverse": list(spec["reverse"])}
            for name, spec in (config.get("variables", {}).get("scales") or {}).items()
        }
    }
