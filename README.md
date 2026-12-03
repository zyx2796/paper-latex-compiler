# 写作13｜LaTeX 写作与编译（重做实构建版）

本 Skill 面向已有科研 LaTeX 工程的实际写作、模板适配和编译修复。它让模型先完成可编辑工程，再以安全副本构建、真实日志驱动的最小修改和重编译闭环验证；不会把静态诊断当作任务答案，也不会在没有 TeX 时声称生成了 PDF。

## 组成

- `SKILL.md`：四条命令的正常工作流、修复规则、交付与诚实状态约束。
- `resources/latex_build.py`：仅 Python 标准库；清点、哈希校验、安全复制、静态引用分析、实际构建、日志解析、重建与证据保存。
- `resources/harbor_case.py`：按要求复制的 Harbor 输入清点和 `result.json` 合同收尾适配器。
- `resources/selftest_latex.py`：无需 TeX 的正向/负向自测；也可选择执行真实 TeX 正向构建。
- `resources/template/`、`case.example.json`、`task.example.md`：均为 **synthetic example**，只演示接口。
- `resources/fixtures/synthetic_tex_log.txt`：明确标注的 **synthetic bad log**，不是实际编译记录。

不包含正式案例、预写答案、白板或测评分数。

## 环境与可复现性

运行需要 Python 3，无第三方 Python 依赖，不执行安装。实际编译需要输入环境已有 `latexmk`，或 `pdflatex`/`xelatex`/`lualatex`；传统参考文献可能需要 `bibtex`，`biblatex` 可能需要 `biber`。Skill 不捆绑 TeX、宏包或字体。

有 `latexmk` 时按所选引擎使用 `-pdf`/`-xelatex`/`-lualatex`，启用非交互、遇错停止、file-line-error 和 recorder，最多重复五轮。若 `latexmk` 因缺少 Perl 等脚本引擎而无法启动，且请求的 TeX 引擎实际存在，构建器保留该失败命令并标记 `superseded`，随后回退到直接引擎工作流。直接流程先运行引擎，依据 `.bcf` 或 `.aux` 调用 `biber`/`bibtex`，再按 rerun 警告最多运行四遍引擎。每条实际命令保存参数、工作目录、真实退出码、超时状态和合并控制台输出。原始引擎 `.log`、分遍日志和 `.fls`（若生成）保留在 `logs/<attempt>/`；引擎、宏包与字体版本应以这些原始记录为准。

## 调用

官方布局下按 `SKILL.md` 的四条命令执行。首次构建：

```bash
python3 /skills/weekly-skill/resources/latex_build.py \
  --project /input/project --main main.tex \
  --case /input/case.json --task /input/task.md \
  --outdir /app/output --engine pdflatex --attempt initial
```

模型随后直接编辑 `/app/output/source-copy`，完成任务并依据日志最小修复，再运行同一构建器，增加 `--rebuild --attempt final`。`--rebuild` 会校验副本归属并保留编辑，不会用原工程覆盖修复。需要再次迭代时使用新的 attempt 名，保留每一轮证据。输出目录和原工程不得互相包含；已有 `source-copy` 只有带本工具安全标记且归属一致时才可使用或替换，不跟随符号链接。

任务指定引擎时优先遵循。`--no-compile` 仅用于明确只需静态检查或自测，状态固定为 `skipped`；正常流程不要用它掩盖环境问题。

## 产物与字段

典型输出：

- `source-copy/`：最终可编辑 `.tex`、`.bib`、类/样式及资源；`main_tex` 指向入口。
- 根目录 `<主文件名>.pdf`：仅在实际构建产生且 `%PDF-` 签名核验后出现。
- `logs/initial/`、`logs/final/` 等：真实命令控制台、原始 TeX 日志和合并构建日志。
- `attempts/<attempt>/`：该轮结果、映射和存在时的 PDF 快照。
- `latex-map.json`：最终副本的标签、引用、引文、bib/bibitem、环境问题、源哈希差异及限制。
- `result.json`：构建真实性、合同字段、来源、变更、不确定性和产物清单。
- `CHANGES.md`、`SOURCES.md`：由模型依据实际修改与材料填写，逐项映射任务和来源。

`compile_status` 为 `success`、`failed`、`skipped` 或 `unavailable`。`success=true` 只表示真实构建成功、最终日志无已解析 TeX 错误且已收敛，不代表写作任务自动完成。最终 `status=complete` 还要求模型逐项核验任务、引用和参考文献；无工具、构建失败、未收敛或合同缺字段时必须诚实标为 `partial`。构建失败本身不会阻止源码和日志交付；Harbor finalize 返回 1 表示仍有空合同字段，也不会删除产物。

静态分析覆盖常见 `ref`/`cite` 命令、重复标签、缺失引用、缺失或重复 bib 键、`bibitem` 和环境配对。它不是完整 TeX 宏展开器，动态路径、条件分支和未使用文件可能产生不确定项，应结合最终日志人工判断。

## 最小 synthetic 示例

以下仅演示接口，不是正式案例结果；`--no-compile` 明确表示不生成 PDF：

```bash
python3 resources/latex_build.py \
  --project resources/template --main main.tex \
  --case resources/case.example.json --task resources/task.example.md \
  --outdir .example-output --no-compile
```

对应的 **synthetic 示意输出**为：

```json
{"case_id":"synthetic-latex-positive","compile_status":"skipped","success":false,"pdf":null}
```

去掉 `--no-compile` 才会探测并调用本机 TeX；找不到工具时真实状态是 `unavailable`，仍无 PDF。

## 自测

在 Skill 根目录运行：

```bash
python3 resources/selftest_latex.py
python3 resources/harbor_case.py selftest
```

前者包含：正向 synthetic 工程的安全副本、引用映射、编辑保留与原件不变；负向 synthetic 工程的重复标签、未解析引用/文献和环境错误；坏日志分类；未知合同字段的 `null` 披露；无 TeX 时的 `unavailable`/无伪 PDF（有 TeX 时负向工程可真实失败）。默认不声称实际编译。仅在已有 TeX 且希望额外验证真实正向 PDF 时运行：

```bash
python3 resources/selftest_latex.py --with-tex
```

该模式实际执行首次构建和修改后的 `--rebuild`，检查 BibTeX、收敛、PDF 签名、编辑保留及 initial/final 日志。本次 MiKTeX 实测记录见 `TEST_RESULTS.md`。

自测使用临时目录，不写回工程，不安装软件。维护修改后应重跑两组自测，并检查 `SKILL.md` 行数、frontmatter、UTF-8 文件数与大小限制。

## 限制与失败处理

缺类、宏包、字体、参考文献事实或模板信息时，不安装、不补造；保留可编辑结果、真实错误与人工确认项。超时退出码为 `null`，不能伪写为 0。对权限失败、非 UTF-8 源、符号链接、动态宏和模板特有检查保留限制。构建器覆盖常见文章/书籍及 bibtex/biber 工作流，但不保证处理任意自定义构建脚本、外部图形生成或复杂 shell-escape 流程；这些均需按任务明确记录为未验证或部分完成。
