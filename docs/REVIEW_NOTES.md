# 审阅说明 · vietnamese-writing v1.8.x

给外部审阅者（AI 或人）的说明。**请先读这一节，可以省掉重复发现已知问题的时间。**

仓库：https://github.com/Lcking/vietnamese-writing
审阅版本：`v1.8.1`（master = `7368323`）
测试：`python -m pytest -q tests` → 227 passed

---

## 一、这个 skill 是什么

让任意 **OpenAI 兼容 API 的模型**（GPT / Gemini / Kimi / Claude / DeepSeek / 本地 Qwen）
写越南语时更像越南人写的。**代价最小的一条路：不做训练、不做微调**。

做法是**提示层注入**：

1. **规则卡** `references/cards/<genre>.md` — 从语料范文提炼的写作规范
2. **范文** `examples/**/*.jsonl` — few-shot 用
3. **检查器** `bin/check_style.py` — S1–S22 规则，事后拦截/修订
4. **自动路由** `detect_genre()` — 用户不用记体裁名

语料来源：WanJuan-Vietnamese（303GB，CC BY 4.0）——**原文不进仓库**，只放统计
结果和经确认的少量样本。

---

## 二、本轮（v1.8.0 / v1.8.1）改了什么

v1.8.0 修的是一个**长期存在的能力缺口**：20 个通用体裁的 10,000 条蒸馏范文
一直躺在本地，**从没进过 skill**。三道门全关着：`GENRES` 没这些名字、
`CARD_MAP` 无映射、`examples/generic/` 目录不存在。

结果就是：**除足球赛果外，所有通用体裁注入 0 条范文、0 字符规则**。

改动清单：

| 项 | 内容 |
|----|------|
| `GENRES` / `CARD_MAP` / `GENERIC_MAP` | 补齐 20 个通用子体裁 |
| `examples/generic/*_seed.jsonl` | 20 体裁 × 50 条 = 1,000 条（1.8MB，入库） |
| `references/cards/*.md` | 新增 20 张规则卡（纯越南语、无汉字、1,160–1,680 字符） |
| `detect_genre` + `GENERIC_ROUTE` | 20 体裁 × 越/中关键词自动路由 |
| `write()` | 生成后调 `normalize_output`；`last_meta` 报告 `han_residue` |
| `extract_football.py` | 收紧赛前规则（此前通过率仅 12%） |
| `bin/audit_generic_quality.py` | 新增：20 体裁批量自动抽检 |

---

## 三、请重点审这几个点

### 1. 规则卡质量（最该审的）

20 张卡是**从范文自动提炼的**（`bin/extract_generic_cards.py`，用本地 Qwen），
**从未经母语者审定**。请抽查几张，看：

- 规则是否具体、可执行？还是空话（「要自然」「要有感染力」这类）？
- 有没有**把范文中已知的错误变成立规**？
- 不同体裁的卡是否真的区分开了（还是 20 张长得一样）？
- 有没有把「关于这个主题的常识」错写成「写作规范」？

文件：`references/cards/am_thuc.md`、`tai_chinh.md`、`y_te.md`、`phap_luat.md` 等 20 个。

### 2. 通用体裁范文未经人工确认（**已知限制，不用再报告**）

`examples/generic/*_seed.jsonl` 1,000 条 **全部 `type_reviewed=false`**
（分数由 Qwen 自动打，不是人确认）。

后果：**默认配置 `allow_unreviewed=False` 下，通用体裁仍注入 0 条范文**。
只有足球有 23 篇导师确认稿（`type_reviewed=true`）能在默认配置下注入。

**这是有意为之**——`type_reviewed=True` 只能由人确认后写入，不能用模型标注冒充。
不必再提「为什么不直接标 True」。

### 3. 自动路由的误判风险

`GENERIC_ROUTE` 是关键词命中数打分，取最高分。担心：

- 跨领域任务被错分（「人工智能对教育的影响」是 `cong_nghe` 还是 `giao_duc`？）
- 命中数为 0 时返回 `None` → 走最小通用规则，用户不自知
- 中文关键词混在越南语文本里的行为

测试：`tests/test_route_and_selfcheck.py`（18 项）。**这套测试是不是太薄？**

### 4. 文档与实现是否一致

`SKILL.md` / `CHANGELOG.md` 本轮改了不少（因为之前没写 20 个体裁）。
请核对：文档里说的行为，代码里是不是真的那样。

### 5. 既有约定的严格遵守

这个仓库有几条**硬约束**，改动必须守住：

- `type_reviewed=True` **只能由人**确认后写入，`reviewed_by=human`
- 含正文的语料文件**不入库**（`.gitignore`）
- 不许「打分当成质量证明」——分数只用于排序
- 提交前 `pytest -q tests` 与 `pytest -q` 两种跑法都要过

---

## 四、已知限制（**不用报告，正在处理中**）

| 项 | 现状 |
|----|------|
| 通用体裁范文无人工确认 | 需要越南语编辑，用户暂无资源 |
| 赛前体裁通过率 12% | 规则已收紧，候选池待重跑 |
| 通用体裁抽检样本小 | 此前只有 1 篇/体裁；**本轮在跑 20 体裁全量抽检** |
| 8 篇盲审稿（B05–B10/B15/B16）未评 | 等导师交回 |
| git 历史里有 77MB 语料 | 工作树已移除，历史未重写（另议） |

---

## 五、怎么复现

```bash
git clone https://github.com/Lcking/vietnamese-writing
cd vietnamese-writing

# 测试（不需要 API key）
VIET_NO_AI=1 python -m pytest -q tests     # 227 passed

# 看 20 体裁是否都有卡 + 可用范文
VIET_NO_AI=1 python -c "
import sys; sys.path.insert(0,'bin')
import viet_writer as vw
for g in vw.GENERIC_MAP:
    r = vw.build_prompt(g, profile='full', model_tier='large', use_examples=True)
    print(g, 'card:', r.get('card_used') is not None, 'examples:', r['stats']['n_examples'])
"

# 自动路由
VIET_NO_AI=1 python -c "
import sys; sys.path.insert(0,'bin')
import viet_writer as vw
for t in ['Viết bài giới thiệu về phở Hà Nội',
          'Phân tích lãi suất ngân hàng tăng',
          'Viết bản tin trận Việt Nam - Thái Lan']:
    print(t, '→', vw.detect_genre(t))
"

# 真实生成（需要一个 OpenAI 兼容端点）
python bin/viet_writer.py --genre am_thuc --model-tier large \
  --task "Viết bài giới thiệu về phở Hà Nội"
```

---

## 六、给审阅者的实话

这一版的**核心风险不在代码**，在两点：

1. **20 张规则卡是机器提炼的**——写得像不像回事，得母语者说了才算。
   自动检查（汉字/markdown/长度/声调比例）只能证明「不是垃圾」，
   不能证明「写得像越南人」。
2. **通用体裁的范文池没有人工确认**——所以默认配置下它其实**还没生效**，
   用户现在拿到的是「规则卡 + 核心提示」，没有范文。

如果你要挑毛病，请优先从这两点入手。代码层面的 bug（比如路由漏判、
文档不一致）也欢迎，但相对次要。
