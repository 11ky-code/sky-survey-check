# 问卷数据体检 SurveyCheck（免费）

> 把问卷星/Excel/CSV 问卷数据做一次体检：数据质量 + Cronbach α / McDonald's ω + KMO / Bartlett / Harman 单因子，并给信效度建议。
> **全程本机 Python 运行，不联网、不上传、不留存数据；不编数据、不改数据、不调显著。**

## 能做什么

- 读：问卷星导出的 xlsx（自动识别两行表头）、普通 xlsx、csv（utf-8 / GBK）；文本 Likert 自动映射为数字；可配反向题。
- 洗：完全重复、直线作答、无效值；缺失统计；给出原始 N 与有效 N。
- 算：每个量表的 Cronbach's α、McDonald's ω、n、题数；KMO（总体）、Bartlett 球形检验；Harman 单因子第一主成分解释率。
- 说：哪些量表信度偏低、KMO/Bartlett 是否支持因子分析、样本量是否够；如实提示局限。

## 用法（零依赖版，推荐：不用装包）

```bash
python3 scripts/check_zero.py survey.xlsx                     # 自动识别 Likert，合并为「总量表」
python3 scripts/check_zero.py survey.xlsx \
  --scales "服务品质:Q1,Q2,Q3,Q4; 满意度:Q5,Q6,Q7" --reverse "Q4" --points 5
```

纯标准库（Python 3.9+），无需 pip install；支持 .xlsx/.csv、问卷星两行表头、文本 Likert、重复/直线作答、α、KMO、Bartlett、Harman。

## pandas 版（可选，多 McDonald ω）

```bash
python3 -m pip install -r requirements.txt
python3 scripts/check_cli.py survey.xlsx --config config.yaml
```

config.yaml 只需要 `variables.scales`，与完整版 SurveyStat 同格式：

```yaml
variables:
  scales:
    服务品质: { items: [Q1, Q2, Q3, Q4], reverse: [Q4], likert_points: 5 }
    满意度:   { items: [Q5, Q6, Q7] }
```

其他参数：`--header-rows auto|1|2`、`--sheet 0`、`--json out.json`。

## 它不做什么

- 不生成 Word/HTML 报告；不算 EFA 因子载荷、差异检验、相关、回归、中介、调节（这些在完整版 **问卷数据分析官 SurveyStat**）。
- 不提供"代填问卷 / 改数据 / 调显著"，任何这类承诺都是学术不端。

## 完整版

**问卷数据分析官 SurveyStat**：在免费体检之上，增加探索性因子分析（载荷/方差解释）、t 检验/方差分析/卡方（带效应量）、Pearson 相关、OLS 回归（β/VIF/DW）、简单中介 Bootstrap 5000、调节与简单斜率、自动结论与写作建议，输出 **Word 学术三线表 + 自包含 HTML 报告 + 图表**。

- 产品页 / 样例报告：<https://11ky-code.github.io/sky-survey-analyst/>
- 购买（¥9.9 买断，微信支付）：<https://11ky-code.github.io/sky-survey-analyst/buy.html>

## 许可

Proprietary — 个人学习/研究使用；未经许可不得转售或二次分发。统计结论仅供研究参考，不替代导师/统计顾问的复核。
