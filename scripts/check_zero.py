#!/usr/bin/env python3
"""问卷数据体检 SurveyCheck — ZERO-DEPENDENCY edition (Python 3 standard library only).

Reads .xlsx/.csv, detects Likert items, reports N / missing / Cronbach α / KMO / Bartlett / Harman.
No third-party packages, no network, no data upload. For the full report (EFA loadings,
t/ANOVA, correlation, regression, mediation, moderation, Word/HTML) use SurveyStat.

Usage:
    python3 check_zero.py survey.xlsx
    python3 check_zero.py survey.csv --scales "服务品质:Q1,Q2,Q3,Q4; 满意度:Q5,Q6,Q7"
    python3 check_zero.py survey.xlsx --json out.json
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import math
import re
import sys
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

# --------------------------------------------------------------------------- #
# text Likert mapping (common Chinese / English agree-disagree anchors)
# --------------------------------------------------------------------------- #
_LIKERT_TEXT = {
    "非常不同意": 1, "很不同意": 1, "完全不同意": 1, "强烈不同意": 1, "极不同意": 1,
    "不同意": 2, "比较不同意": 2, "不太同意": 2, "较不同意": 2,
    "一般": 3, "中立": 3, "说不清": 3, "不确定": 3, "普通": 3, "中等": 3,
    "同意": 4, "比较同意": 4, "基本同意": 4, "较同意": 4,
    "非常同意": 5, "很同意": 5, "完全同意": 5, "强烈同意": 5, "极同意": 5,
    "完全不符合": 1, "非常不符合": 1, "很不符合": 1, "不符合": 2, "比较不符合": 2,
    "符合": 4, "比较符合": 4, "非常符合": 5, "完全符合": 5,
    "从不": 1, "很少": 2, "有时": 3, "经常": 4, "总是": 5,
    "极差": 1, "较差": 2, "一般": 3, "较好": 4, "极好": 5,
    "very strongly disagree": 1, "strongly disagree": 1, "disagree": 2,
    "somewhat disagree": 2, "neither agree nor disagree": 3, "neutral": 3,
    "agree": 4, "somewhat agree": 4, "strongly agree": 5, "very strongly agree": 5,
    "never": 1, "rarely": 2, "sometimes": 3, "often": 4, "always": 5,
    "poor": 1, "fair": 2, "good": 3, "very good": 4, "excellent": 5,
    "强烈反对": 1, "反对": 2, "中立": 3, "赞成": 4, "强烈赞成": 5,
    "完全不同意。": 1,
}
_LIKERT_TEXT = {re.sub(r"[\s。.!！]+", "", k.lower()): v for k, v in _LIKERT_TEXT.items()}


def norm_text(v):
    if v is None:
        return ""
    return re.sub(r"[\s。.!！]+", "", str(v).lower())


def to_number(v):
    """Return (float, mapped_by_text) or (None, False)."""
    if v is None:
        return None, False
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return float(v), False
    s = str(v).strip()
    if not s:
        return None, False
    try:
        return float(s.replace(",", "")), False
    except ValueError:
        pass
    key = norm_text(s)
    if key in _LIKERT_TEXT:
        return float(_LIKERT_TEXT[key]), True
    return None, False


# --------------------------------------------------------------------------- #
# readers
# --------------------------------------------------------------------------- #
def read_csv_rows(path: Path) -> list[list[str]]:
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "utf-8", "gb18030", "latin-1"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        text = raw.decode("utf-8", errors="replace")
    return list(csv.reader(io.StringIO(text)))


def _col_letters(ref: str) -> int:
    m = re.match(r"([A-Z]+)", ref or "")
    if not m:
        return -1
    n = 0
    for ch in m.group(1):
        n = n * 26 + (ord(ch) - 64)
    return n - 1


def read_xlsx_rows(path: Path) -> list[list[str]]:
    with zipfile.ZipFile(path) as z:
        names = set(z.namelist())
        shared: list[str] = []
        if "xl/sharedStrings.xml" in names:
            root = ET.fromstring(z.read("xl/sharedStrings.xml"))
            ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
            for si in root.findall("m:si", ns):
                texts = [t.text or "" for t in si.iter() if t.tag.endswith("}t")]
                shared.append("".join(texts))
        # first sheet: workbook.xml -> workbook.rels
        sheet_path = None
        try:
            wb = ET.fromstring(z.read("xl/workbook.xml"))
            rels = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
            rid = None
            for el in wb.iter():
                if el.tag.endswith("}sheet"):
                    for k, v in el.attrib.items():
                        if k.endswith("}id"):
                            rid = v
                            break
                    break
            if rid:
                for el in rels.iter():
                    if el.attrib.get("Id") == rid:
                        target = el.attrib.get("Target", "")
                        sheet_path = "xl/" + target.lstrip("/") if not target.startswith("xl/") else target
                        break
        except Exception:
            sheet_path = None
        if not sheet_path or sheet_path not in names:
            candidates = sorted(n for n in names if n.startswith("xl/worksheets/sheet") and n.endswith(".xml"))
            sheet_path = candidates[0] if candidates else None
        if not sheet_path:
            raise ValueError("xlsx 中找不到工作表")
        root = ET.fromstring(z.read(sheet_path))
        rows: list[list[str]] = []
        for row in root.iter():
            if not row.tag.endswith("}row"):
                continue
            cells = {}
            for c in row:
                if not c.tag.endswith("}c"):
                    continue
                ref = c.attrib.get("r", "")
                idx = _col_letters(ref)
                ctype = c.attrib.get("t", "")
                value = ""
                if ctype == "inlineStr":
                    value = "".join(t.text or "" for t in c.iter() if t.tag.endswith("}t"))
                else:
                    v = None
                    for ch in c:
                        if ch.tag.endswith("}v"):
                            v = ch.text
                            break
                    if v is None:
                        continue
                    if ctype == "s":
                        try:
                            value = shared[int(v)]
                        except Exception:
                            value = ""
                    else:
                        value = v
                cells[idx] = value
            if cells:
                width = max(cells) + 1
                rows.append([str(cells.get(i, "")) for i in range(width)])
            else:
                rows.append([])
        # pad rows to equal width
        width = max((len(r) for r in rows), default=0)
        return [r + [""] * (width - len(r)) for r in rows]


def read_rows(path: Path) -> list[list[str]]:
    suffix = path.suffix.lower()
    if suffix in (".xlsx", ".xlsm"):
        return read_xlsx_rows(path)
    if suffix == ".csv":
        return read_csv_rows(path)
    raise ValueError("只支持 .xlsx / .csv（.xls 请先另存为 .xlsx）")


# --------------------------------------------------------------------------- #
# header / column detection
# --------------------------------------------------------------------------- #
def _is_text(v: str) -> bool:
    s = str(v).strip()
    if not s:
        return False
    try:
        float(s.replace(",", ""))
        return False
    except ValueError:
        return True


def _numeric_ratio(rows: list[list[str]], start: int) -> float:
    cells = [c for r in rows[start:] for c in r if str(c).strip()]
    if not cells:
        return 0.0
    num = 0
    for c in cells:
        try:
            float(str(c).replace(",", ""))
            num += 1
        except ValueError:
            pass
    return num / len(cells)


def detect_header(rows: list[list[str]]) -> int:
    if len(rows) < 3:
        return 1
    row0, row1 = rows[0], rows[1]
    r1 = [c for c in row1 if str(c).strip()]
    if not r1 or not all(_is_text(c) for c in r1):
        return 1
    # numeric answers below => row1 might be a 问卷星 second header row
    if _numeric_ratio(rows, 2) < 0.6:
        return 1
    r0 = [c for c in row0 if str(c).strip()]
    if not r0 or sum(1 for c in r0 if _is_text(c)) / max(1, len(r0)) < 0.5:
        return 1
    has_blank = any(not str(c).strip() for c in row0)
    dup0 = len(set(map(str, r0))) < len(r0)
    low_card = len(set(map(str, r1))) <= max(1, int(len(r1) * 0.5))
    return 2 if (has_blank or dup0 or low_card) else 1


def build_names(rows: list[list[str]], n_header: int) -> tuple[list[str], list[list[str]]]:
    ncol = max(len(r) for r in rows[:n_header]) if rows else 0
    if n_header == 2:
        stems, last = [], ""
        for i in range(ncol):
            cell = str(rows[0][i]) if i < len(rows[0]) else ""
            if not cell.strip():
                stems.append(last)
            else:
                last = cell.strip()
                stems.append(last)
        opts = [str(rows[1][i]).strip() if i < len(rows[1]) else "" for i in range(ncol)]
        counts = {}
        for o in opts:
            if o:
                counts[o] = counts.get(o, 0) + 1
        names = []
        used = set()
        for i in range(ncol):
            stem, opt = stems[i], opts[i]
            if opt and opt != stem:
                base = opt if counts.get(opt) == 1 else f"{stem}__{opt}" if stem else opt
            else:
                base = stem or f"列{i + 1}"
            name, k = base, 2
            while name in used:
                name = f"{base}_{k}"
                k += 1
            used.add(name)
            names.append(name)
        data = rows[2:]
    else:
        names = [str(c).strip() or f"列{i + 1}" for i, c in enumerate(rows[0] if rows else [])]
        used = set()
        for i, n in enumerate(names):
            base, k = n, 2
            while n in used:
                n = f"{base}_{k}"
                k += 1
            used.add(n)
            names[i] = n
        data = rows[1:]
    return names, data


# --------------------------------------------------------------------------- #
# matrix helpers (pure Python)
# --------------------------------------------------------------------------- #
def _pearson(xs: list[float], ys: list[float]) -> float | None:
    pairs = [(x, y) for x, y in zip(xs, ys) if x is not None and y is not None]
    n = len(pairs)
    if n < 3:
        return None
    mx = sum(p[0] for p in pairs) / n
    my = sum(p[1] for p in pairs) / n
    sxx = sum((p[0] - mx) ** 2 for p in pairs)
    syy = sum((p[1] - my) ** 2 for p in pairs)
    if sxx <= 0 or syy <= 0:
        return None
    sxy = sum((p[0] - mx) * (p[1] - my) for p in pairs)
    return sxy / math.sqrt(sxx * syy)


def _invert(a: list[list[float]]) -> list[list[float]] | None:
    n = len(a)
    m = [row[:] + [1.0 if i == j else 0.0 for j in range(n)] for i, row in enumerate(a)]
    for col in range(n):
        piv = max(range(col, n), key=lambda r: abs(m[r][col]))
        if abs(m[piv][col]) < 1e-12:
            return None
        m[col], m[piv] = m[piv], m[col]
        d = m[col][col]
        m[col] = [v / d for v in m[col]]
        for r in range(n):
            if r != col and abs(m[r][col]) > 1e-15:
                f = m[r][col]
                m[r] = [v - f * w for v, w in zip(m[r], m[col])]
    return [row[n:] for row in m]


def _det(a: list[list[float]]) -> float:
    n = len(a)
    m = [row[:] for row in a]
    det = 1.0
    for col in range(n):
        piv = max(range(col, n), key=lambda r: abs(m[r][col]))
        if abs(m[piv][col]) < 1e-15:
            return 0.0
        if piv != col:
            m[col], m[piv] = m[piv], m[col]
            det = -det
        d = m[col][col]
        det *= d
        for r in range(col + 1, n):
            f = m[r][col] / d
            for c in range(col, n):
                m[r][c] -= f * m[col][c]
    return det


def _jacobi_eigenvalues(a: list[list[float]], max_iter: int = 100) -> list[float]:
    n = len(a)
    m = [row[:] for row in a]
    for _ in range(max_iter * n * n):
        p, q, mx = 0, 1, 0.0
        for i in range(n):
            for j in range(i + 1, n):
                if abs(m[i][j]) > mx:
                    mx, p, q = abs(m[i][j]), i, j
        if mx < 1e-10:
            break
        app, aqq, apq = m[p][p], m[q][q], m[p][q]
        theta = (aqq - app) / (2 * apq)
        t = (1 if theta >= 0 else -1) / (abs(theta) + math.sqrt(theta * theta + 1))
        c = 1 / math.sqrt(t * t + 1)
        s = t * c
        for k in range(n):
            mkp, mkq = m[k][p], m[k][q]
            m[k][p] = c * mkp - s * mkq
            m[k][q] = s * mkp + c * mkq
        for k in range(n):
            mpk, mqk = m[p][k], m[q][k]
            m[p][k] = c * mpk - s * mqk
            m[q][k] = s * mpk + c * mqk
    return sorted((m[i][i] for i in range(n)), reverse=True)


def _gammq(a: float, x: float) -> float:
    """Regularized upper incomplete gamma Q(a, x) — chi-square survival."""
    if x <= 0:
        return 1.0
    if x < a + 1:
        # series for P(a,x)
        ap, total, delta = a, 1.0 / a, 1.0 / a
        for _ in range(300):
            ap += 1
            delta *= x / ap
            total += delta
            if abs(delta) < abs(total) * 1e-14:
                break
        p = total * math.exp(-x + a * math.log(x) - math.lgamma(a))
        return max(0.0, min(1.0, 1.0 - p))
    # continued fraction for Q(a,x)
    tiny = 1e-300
    b = x + 1 - a
    c = 1 / tiny
    d = 1 / b if abs(b) > tiny else 1 / tiny
    h = d
    for i in range(1, 300):
        an = -i * (i - a)
        b += 2
        d = an * d + b
        if abs(d) < tiny:
            d = tiny
        c = b + an / c
        if abs(c) < tiny:
            c = tiny
        d = 1 / d
        delta = d * c
        h *= delta
        if abs(delta - 1) < 1e-14:
            break
    q = math.exp(-x + a * math.log(x) - math.lgamma(a)) * h
    return max(0.0, min(1.0, q))


def chi2_sf(stat: float, df: int) -> float:
    return _gammq(df / 2.0, stat / 2.0)


# --------------------------------------------------------------------------- #
# analysis
# --------------------------------------------------------------------------- #
def analyze(path: Path, scales_arg: str | None, reverse_arg: str | None = None, points: int | None = None) -> dict:
    rows = read_rows(path)
    if not rows:
        raise ValueError("数据为空")
    n_header = detect_header(rows)
    names, data = build_names(rows, n_header)
    n_raw = len(data)

    # values matrix (mapped numbers; None = not numeric / missing)
    cols: dict[str, list[float | None]] = {}
    text_mapped = {}
    for j, name in enumerate(names):
        vals = []
        mapped = 0
        for r in data:
            cell = r[j] if j < len(r) else ""
            num, by_text = to_number(cell)
            if by_text:
                mapped += 1
            vals.append(num)
        cols[name] = vals
        text_mapped[name] = mapped

    def col_ok_likert(name: str) -> bool:
        vals = [v for v in cols[name] if v is not None]
        if len(vals) < 2:
            return False
        if any(v < 1 or v > 7 for v in vals):
            return False
        intish = all(abs(v - round(v)) < 1e-9 for v in vals)
        return intish and len(set(vals)) >= 2

    likert_items = [n for n in names if col_ok_likert(n)]

    # scales: explicit or all Likert as 总量表
    scales: dict[str, list[str]] = {}
    if scales_arg:
        for part in re.split(r"[;；]", scales_arg):
            if not part.strip():
                continue
            if ":" in part or "：" in part:
                sname, rest = re.split(r"[:：]", part, maxsplit=1)
                items = [x.strip() for x in re.split(r"[,，、]", rest) if x.strip()]
                scales[sname.strip()] = [x for x in items if x in cols]
    if not scales:
        if not likert_items:
            raise ValueError("未识别到 Likert 量表题（1–7 整数或可识别的同意度量表文本）；请检查数据或用 --scales 指定。")
        scales = {"总量表": likert_items}

    all_items = []
    for items in scales.values():
        for it in items:
            if it not in all_items:
                all_items.append(it)

    # cleaning: exact duplicate rows on the item columns; straightlining within any scale (>=3 items)
    def row_tuple(r):
        return tuple((r[j] if j < len(r) else "") for j in range(len(names)))

    use_dup = len(names) >= 3
    seen = set()
    keep = []
    duplicate = 0
    for r in data:
        if use_dup:
            key = tuple(str(r[j]).strip() if j < len(r) else "" for j in range(len(names)))
            if key in seen:
                duplicate += 1
                continue
            seen.add(key)
        keep.append(r)
    data_clean = keep
    # straightlining
    straight = 0
    final = []
    for r in data_clean:
        is_straight = False
        for items in scales.values():
            if len(items) < 3:
                continue
            vals = []
            for it in items:
                j = names.index(it)
                num, _ = to_number(r[j] if j < len(r) else "")
                vals.append(num)
            if all(v is not None for v in vals) and len(set(vals)) == 1:
                is_straight = True
                break
        if is_straight:
            straight += 1
        else:
            final.append(r)
    n_used = len(final)

    # column vectors restricted to cleaned rows
    def col_vals(name: str) -> list[float | None]:
        j = names.index(name)
        out = []
        for r in final:
            num, _ = to_number(r[j] if j < len(r) else "")
            out.append(num)
        return out

    vecs = {name: col_vals(name) for name in names}
    # missing = truly empty cells in the cleaned data (non-numeric text is not missing)
    missing_cells = 0
    for r in final:
        for j in range(len(names)):
            if not str(r[j] if j < len(r) else "").strip():
                missing_cells += 1
    total_cells = max(1, n_used * len(names))
    if reverse_arg:
        rev_items = [x.strip() for x in re.split(r"[,，、]", reverse_arg) if x.strip()]
        if not rev_items:
            rev_items = []
        if rev_items and points is None:
            raise ValueError("--reverse 需要同时给 --points（量表点数，如 5）；不要用样本最大值猜。")
        for it in rev_items:
            if it in vecs:
                total = 1 + int(points)
                vecs[it] = [(total - v) if v is not None else None for v in vecs[it]]
    def alpha_for(items: list[str]) -> tuple[float | None, int]:
        pairs = [[vecs[it][i] for it in items] for i in range(n_used)]
        complete = [row for row in pairs if all(v is not None for v in row)]
        n = len(complete)
        k = len(items)
        if n < 3 or k < 2:
            return None, n
        item_vars = []
        total_var = None
        for j in range(k):
            x = [row[j] for row in complete]
            m = sum(x) / n
            item_vars.append(sum((xi - m) ** 2 for xi in x) / (n - 1))
        totals = [sum(row) for row in complete]
        mt = sum(totals) / n
        total_var = sum((t - mt) ** 2 for t in totals) / (n - 1)
        if total_var <= 0:
            return None, n
        return (k / (k - 1)) * (1 - sum(item_vars) / total_var), n

    rel = []
    for sname, items in scales.items():
        a, n = alpha_for(items)
        rel.append({"scale": sname, "n_items": len(items), "n": n, "alpha": a})

    # correlation matrix (listwise) over all items
    k = len(all_items)
    complete_rows = []
    for i in range(n_used):
        vals = [vecs[it][i] for it in all_items]
        if all(v is not None for v in vals):
            complete_rows.append(vals)
    n_val = len(complete_rows)
    corr = [[1.0] * k for _ in range(k)]
    for i in range(k):
        for j in range(i + 1, k):
            xi = [row[i] for row in complete_rows]
            xj = [row[j] for row in complete_rows]
            r = _pearson(xi, xj)
            corr[i][j] = corr[j][i] = r if r is not None else 0.0
    rank_ok = True
    try:
        inv = _invert(corr)
    except Exception:
        inv = None
    if inv is None:
        rank_ok = False
        inv = None
    kmo = None
    bartlett = None
    harman = None
    if n_val > k and k >= 2 and rank_ok:
        # KMO
        diag = [math.sqrt(max(inv[i][i], 1e-12)) for i in range(k)]
        partial = [[-inv[i][j] / (diag[i] * diag[j]) for j in range(k)] for i in range(k)]
        total_r2 = total_p2 = 0.0
        for i in range(k):
            for j in range(k):
                if i == j:
                    continue
                total_r2 += corr[i][j] ** 2
                total_p2 += partial[i][j] ** 2
        denom = total_r2 + total_p2
        kmo = total_r2 / denom if denom > 0 else None
        # Bartlett
        det = _det(corr)
        if det > 0:
            chi2 = -(n_val - 1 - (2 * k + 5) / 6.0) * math.log(det)
            df = k * (k - 1) // 2
            bartlett = {"chi2": chi2, "df": df, "p": chi2_sf(chi2, df)}
        # Harman: first eigenvalue of unrotated PCA
        eig = _jacobi_eigenvalues(corr)
        harman = eig[0] / k * 100 if eig else None

    return {
        "file": str(path),
        "n_header": n_header,
        "n_raw": n_raw,
        "n_used": n_used,
        "duplicates": duplicate,
        "straightliners": straight,
        "missing_pct": missing_cells / total_cells * 100,
        "likert_items": likert_items,
        "scales": {name: items for name, items in scales.items()},
        "reliability": rel,
        "n_valid_items": n_val,
        "kmo": kmo,
        "bartlett": bartlett,
        "harman": harman,
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="问卷数据体检（零依赖版）")
    ap.add_argument("data")
    ap.add_argument("--scales", help='如 "服务品质:Q1,Q2,Q3,Q4; 满意度:Q5,Q6,Q7"')
    ap.add_argument("--reverse", help="反向题列名，逗号分隔（如 Q4,Q9）；需同时给 --points")
    ap.add_argument("--points", type=int, help="量表点数（5 点写 5），用于反向计分 1+points-v")
    ap.add_argument("--json", dest="json_out")
    args = ap.parse_args(argv)
    try:
        res = analyze(Path(args.data), args.scales, args.reverse, args.points)
    except Exception as exc:  # noqa: BLE001
        print(f"运行失败：{type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    if args.json_out:
        Path(args.json_out).write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    print("# 问卷数据体检（免费 · 零依赖版）")
    print(f"文件：{res['file']}　表头行数：{res['n_header']}　原始样本：{res['n_raw']} → 有效：{res['n_used']}")
    print(f"清洗：重复 {res['duplicates']}、直线作答 {res['straightliners']}；缺失 {res['missing_pct']:.2f}%")
    print(f"识别到 Likert 题 {len(res['likert_items'])} 道")
    for name, items in res["scales"].items():
        print(f"- 量表「{name}」：{len(items)} 题（{', '.join(items[:8])}{'…' if len(items) > 8 else ''}）")
    print("\n## 信度（Cronbach α）")
    for r in res["reliability"]:
        a = f"{r['alpha']:.3f}" if r["alpha"] is not None else "无法计算"
        rating = ""
        if r["alpha"] is not None:
            rating = "（样本量过小，不作评级）" if (r["n"] < 30 or r["n"] < 5 * max(1, r["n_items"])) else ("信度良好" if r["alpha"] >= 0.8 else "信度可接受" if r["alpha"] >= 0.7 else "信度偏低")
        print(f"- {r['scale']}：α = {a}（n = {r['n']}，{r['n_items']} 题）{rating}")
    print("\n## 效度前置")
    if res["kmo"] is None:
        print("- 相关矩阵奇异或样本不足：KMO/Bartlett 不适用；请检查重复题或常量题。")
    else:
        print(f"- KMO = {res['kmo']:.3f}")
        if res["bartlett"]:
            b = res["bartlett"]
            p = b["p"]
            print(f"- Bartlett χ²({b['df']}) = {b['chi2']:.2f}，p {'<0.001' if p < 0.001 else '= %.4f' % p}")
        if res["harman"] is not None:
            print(f"- Harman 单因子第一主成分解释率 = {res['harman']:.2f}%")
    print("\n## 建议")
    low = [r["scale"] for r in res["reliability"] if r["alpha"] is not None and r["alpha"] < 0.7]
    if low:
        print(f"- {'、'.join(low)} 的 α < 0.70：先检查反向题（5 点量表 = 6 − x）与题项归属。")
    else:
        print("- 各量表 α ≥ 0.70（若样本量足够）。")
    if res["kmo"] is not None:
        print("- KMO ≥ 0.70 才适合做因子分析；Bartlett 需 p < 0.05。" if res["kmo"] >= 0.7 else "- KMO < 0.70：因子分析结果需谨慎。")
    print("\n（免费体检只做这些。完整版《问卷数据分析官 SurveyStat》另含 EFA 因子载荷、t/ANOVA/卡方、相关、回归、中介、调节、结论与 Word/HTML 报告。说明/样例/购买：https://11ky-code.github.io/sky-survey-analyst/ — ¥9.9 买断 / ¥39.9 人工代分析。新用户可先免费体验一次完整报告：数据+维度发到 25007729+sky@siswa.um.edu.my（标题 SurveyStat 体验），24 小时内回 Word+HTML。）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
