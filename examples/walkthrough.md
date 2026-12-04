# 端到端示例（SYNTHETIC，仅演示接口）

> 本目录所有内容都是 **synthetic 示例**：工程是自造的小文章，TeX 引擎是本地桩程序（输出固定日志与合法 PDF 签名）。
> 它们不是官方案例、不是基准分数，也不能当作某道题的标准答案。

## 输入

`project/main.tex`（article，含一张 `tabular` 表、一条 `equation`、一条 `\ref`）：

```latex
\documentclass[11pt]{article}
...
\section{Introduction}
Dense retrievers degrade when the query distribution shifts. Prior work reports a 12.5\% drop on BEIR.
As shown in Section~\ref{sec:method}, we address this with a reweighting scheme.
\begin{table}\centering
\begin{tabular}{lcc}
...
```

`task.md`：

```markdown
1. 修复表格列宽，使三线表在 A4 版面内不溢出，保持全部数值不变。
2. 在引言中补充对第 2 节方法与式 (1) 的交叉引用。
3. 为 BEIR 上的 12.5% 下降与 2.8 点提升标注文献来源（不得编造文献）。
4. 确保工程可以真实编译通过并生成 PDF。
```

`case.json` 的 `output_contract`：`manuscript`、`pdf`、`change_summary`、`evidence_map`。

## 五条命令

```bash
# 1) 计划：主文件 auto 识别 + 引擎建议 + 逐条要求 + 章节行锚点
python3 resources/deliver.py plan --case case.json --task task.md --project proj --out work/TASK_PLAN.md
# {"case_id":"arena-w13-demo","main":"main.tex","confidence":"structural","engine":"pdflatex","requirements":4}

# 2) 首次构建：安全副本 + 真实编译
python3 resources/latex_build.py --project proj --main auto --case case.json --task task.md \
  --outdir out --attempt initial
# {"attempt":"initial","compile_status":"success","success":true,"static_issue_count":0}

# 3) 直接编辑 out/source-copy/main.tex（改为 p{4.2cm} 列宽、补 \label{eq:loss} 与 \eqref、
#    为两个数字补 \cite{thakur2021beir} / \cite{karpukhin2020dpr}）

# 4) 重建：保留编辑 + 重编译
python3 resources/latex_build.py --project proj --main auto --case case.json --task task.md \
  --outdir out --rebuild --attempt final
# {"attempt":"final","compile_status":"success","success":true}

# 5) 交付：报告 + 清单 + 证据 + 复现 + diff + 合同字段 + 状态
python3 resources/deliver.py finish --case case.json --task task.md --output-dir out --project proj
# {"status":"complete","contract_complete":true,"pdf":"main.pdf",
#  "requirements":{"verified":3,"delivered":1},"documents":["REPORT.md","CHECKLIST.md","EVIDENCE.md","REPRODUCE.md","CHANGES.diff"]}
```

## 产出片段（真实运行结果，节选）

`REPORT.md` 的编译实录与需求对照：

```markdown
| 请求引擎 | `pdflatex` |
| 实际引擎 | `pdflatex` |
| 引擎版本 | `This is pdfTeX, Version 3.141592653-2.6-1.40.25 (MiKTeX 25.12)` |
| 引擎遍数 | 1 |
| 退出码 | [0] |
| 收敛 | True（The final parsed engine log contains no rerun warnings.） |
| PDF | `main.pdf`（3 页，签名有效） |

| 需求 | 状态 | 证据 |
|---|---|---|
| R1 修复表格列宽…保持全部数值不变 | delivered | 表格 1→1，tabular 1→1 ｜ -\begin{tabular}{lcc}；+\begin{tabular}{p{4.2cm}cc} |
| R2 补充交叉引用 | verified | label 2 个，引用 2 处，未解析 0 处 |
| R3 标注文献来源 | verified | bib 条目 2 条，引用 2 处，未解析 0 处 |
| R4 编译通过并生成 PDF | verified | compile_status=success，退出码 [0]，收敛 True |
```

`result.json` 的合同解析（每个值都标注依据，不编造）：

```json
"contract_resolution": {
  "manuscript":    {"basis": "可编辑源码副本", "resolved": true},
  "pdf":           {"basis": "真实构建产物", "resolved": true},
  "change_summary":{"basis": "逐文件哈希与 unified diff", "resolved": true},
  "evidence_map":  {"basis": "来源/证据定位表", "resolved": true}
}
```

## 无 TeX 时的同一流程

引擎不可用时不换做法、不编造：`initial` 只做静态核验，`finish` 输出 `compile_status="unavailable"`、`pdf=null`、
`status="partial"`，`unresolved_contract_fields=["pdf"]`，并把「环境中没有可用的 TeX 工具链」写进
`REPORT.md` 的限制章节与 `result.json.uncertainty`。源码、日志、证据表、diff 仍然完整交付。

复现本示例：

```bash
python3 resources/selftest_latex.py          # 静态 + 负向，无 TeX
python3 resources/deliver.py selftest        # 合同解析、诚实 null、文档生成
python3 resources/benchmark_static.py        # 9 类静态问题检测矩阵
```
