#!/usr/bin/env python3
"""问卷数据体检（免费版 SurveyCheck）。

只做：数据概览 / 清洗（重复、直线作答）/ Cronbach α / KMO / Bartlett / Harman 单因子。
不做也不输出：EFA 载荷、差异检验、相关、回归、中介、调节、Word/HTML 报告（这些属于完整版 SurveyStat）。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))

from pv_stats.cleaning import clean_data, resolve_scales  # noqa: E402
from pv_stats.config import ConfigError, normalize_config  # noqa: E402
from pv_stats.ingest import detect_likert_columns, read_survey  # noqa: E402
from pv_stats.reliability import reliability_analysis  # noqa: E402
from pv_stats.validity import validity_analysis  # noqa: E402


def _auto_scales(survey) -> tuple[dict, list[str]]:
    cands = detect_likert_columns(survey)
    if not cands:
        raise ConfigError(
            "未能自动识别出 Likert 量表题（列值需为 1..K 的整数或可识别的同意度量表文本）；"
            "请在 config 的 variables.scales 里手动指定题项。"
        )
    items = [c["name"] for c in cands]
    ks = {c["k"] for c in cands}
    k = max(ks) if len(ks) == 1 else None
    scales_cfg = {"总量表": {"items": items, "reverse": [], "likert_points": k}}
    return scales_cfg, items


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="问卷数据体检（免费版）")
    parser.add_argument("data", help="问卷数据文件（.xlsx / .csv）")
    parser.add_argument("--config", help="可选 config.yaml（与 SurveyStat 同格式）")
    parser.add_argument("--sheet", default="0", help="xlsx 工作表名或序号（默认 0）")
    parser.add_argument("--header-rows", default=None, help="auto | 1 | 2")
    parser.add_argument("--json", dest="json_out", help="把体检结果写入 JSON")
    args = parser.parse_args(argv)

    try:
        cfg: dict = {}
        if args.config:
            raw = yaml.safe_load(Path(args.config).read_text(encoding="utf-8")) or {}
            cfg = normalize_config(raw)
        else:
            cfg = normalize_config({})
        data_cfg = cfg.get("data") or {}
        sheet = data_cfg.get("sheet", 0) if args.sheet == "0" else args.sheet
        header_rows = args.header_rows or data_cfg.get("header_rows", "auto")
        likert_map = data_cfg.get("likert_map") or None

        survey = read_survey(
            args.data,
            sheet=sheet,
            header_rows=header_rows,
            encoding=data_cfg.get("encoding", "auto"),
            likert_map=likert_map,
        )
        scales_cfg = (cfg.get("variables") or {}).get("scales") or {}
        if not scales_cfg:
            scales_cfg, _items = _auto_scales(survey)
            auto = True
        else:
            auto = False
        scales = resolve_scales(survey.df.columns, scales_cfg)
        clean = clean_data(survey, scales, cfg)

        rels = reliability_analysis(clean.df, scales)
        all_items: list[str] = []
        for spec in scales.values():
            for item in spec["items"]:
                if item not in all_items:
                    all_items.append(item)
        val = validity_analysis(clean.df, all_items)

        result = {
            "tool": "SurveyCheck 0.1.0",
            "n_raw": clean.n_raw,
            "n_used": clean.n_used,
            "removed": clean.removed,
            "missing": clean.missing,
            "auto_scales": auto,
            "scales": {name: {"items": spec["items"], "reverse": spec["reverse"]} for name, spec in scales.items()},
            "reliability": [
                {
                    "scale": r.get("scale"),
                    "n_items": r.get("n_items"),
                    "n": r.get("n"),
                    "alpha": r.get("alpha"),
                    "omega": r.get("omega"),
                }
                for r in rels
            ],
            "kmo": (val.get("kmo") or {}).get("overall"),
            "bartlett": val.get("bartlett"),
            "harman": val.get("harman"),
            "notes": val.get("notes") or [],
        }
        if args.json_out:
            Path(args.json_out).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")

        print("# 问卷数据体检（免费版）")
        print(f"数据文件：{args.data}（原始 {clean.n_raw} 行 → 有效 {clean.n_used} 行）")
        removed = clean.removed or {}
        print(
            "清洗："
            f"重复 {removed.get('duplicates', 0)}、直线作答 {removed.get('straightliners', 0)}、"
            f"无效值 {removed.get('invalid', 0)}"
        )
        miss = clean.missing or {}
        if miss.get("pct") is not None:
            print(f"缺失：{miss.get('cells')} 个单元格（{float(miss.get('pct')) * 100:.2f}%）")
        if auto:
            print("量表：未提供 config.variables.scales，自动识别到 Likert 题并合并为「总量表」；维度划分建议手工确认。")
        for name, spec in scales.items():
            print(f"- 量表「{name}」：{len(spec['items'])} 题" + (f"，反向题 {spec['reverse']}" if spec["reverse"] else ""))
        print("\n## 内部一致性（Cronbach α）")
        for r in result["reliability"]:
            print(
                f"- {r['scale']}：α = {r['alpha']:.3f}，ω = {r['omega']:.3f}（n = {r['n']}，{r['n_items']} 题）"
                if r["alpha"] is not None and r["omega"] is not None
                else f"- {r['scale']}：α = {r['alpha']}（n = {r['n']}，{r['n_items']} 题）"
            )
        kmo = result["kmo"]
        bart = result["bartlett"] or {}
        print("\n## 效度前置（KMO / Bartlett）")
        print(f"- KMO = {kmo:.3f}" if kmo is not None else "- KMO 无法计算")
        if bart.get("p") is not None:
            p = float(bart["p"])
            print(f"- Bartlett 球形检验：χ²({bart.get('df')}) = {bart.get('chi2'):.3f}，p {'<0.001' if p < 0.001 else f'= {p:.3f}'}")
        if result["harman"]:
            h = result["harman"]
            print(
                f"- Harman 单因子：第一主成分解释率 {h.get('first_factor_variance_pct'):.2f}%"
                f"（阈值 {h.get('threshold', 40.0)}%）→ {'通过' if h.get('pass') else '未通过'}"
            )

        print("\n## 体检结论与建议")
        alphas = [r["alpha"] for r in result["reliability"] if r["alpha"] is not None]
        if alphas:
            low = [r["scale"] for r in result["reliability"] if r["alpha"] is not None and r["alpha"] < 0.7]
            if low:
                print(f"- 信度：{'、'.join(low)} 的 α 低于 0.70，建议先检查题项归属、反向计分与 CITC。")
            else:
                print(f"- 信度：各量表 α 在 {min(alphas):.3f}–{max(alphas):.3f}，内部一致性可接受。")
        if kmo is not None:
            if kmo >= 0.7:
                print("- 效度：KMO ≥ 0.70，适合做因子分析（Bartlett 需 p < .05）。")
            elif kmo >= 0.6:
                print("- 效度：KMO 在 0.60–0.70 之间，勉强可做因子分析，结果解释需谨慎。")
            else:
                print("- 效度：KMO < 0.60，当前数据不太适合做因子分析；可增大样本或检查题项设计。")
        if result["harman"] and not result["harman"].get("pass"):
            print("- 共同方法偏差：Harman 第一主成分 ≥ 40%，建议在论文中说明并做程序/统计补救。")
        if bart.get("p") is not None and float(bart["p"]) >= 0.05:
            print("- Bartlett 检验不显著，变量间相关性不足，不建议继续做因子分析。")
        for note in result["notes"][:4]:
            print(f"- {note}")
        print("\n（以上只是体检。完整版《问卷数据分析官 SurveyStat》另含：EFA 因子载荷、差异检验、相关、回归、中介、调节、结论与写作建议，以及 Word 三线表 + HTML 报告。说明/样例/购买：https://11ky-code.github.io/sky-survey-analyst/ —— ¥9.9 买断，或 ¥39.9 人工代分析。新用户可先免费体验一次完整报告：把数据+维度说明发到 25007729+sky@siswa.um.edu.my（标题写 SurveyStat 体验），24 小时内回 Word+HTML。）")
        return 0
    except ConfigError as exc:
        print(f"输入/配置错误：{exc}", file=sys.stderr)
        return 2
    except Exception as exc:  # noqa: BLE001
        print(f"运行失败：{type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
