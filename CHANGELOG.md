# Changelog

## v1.8.1 (2026-12-21) — 通用体裁自动路由 + 生成后自检

### 背景
v1.8.0 接通了 20 个通用体裁,但实跑验证时发现三处问题,都在生成侧。

### 本版
- **`detect_genre` 此前完全不认识 20 个通用体裁**:不传 `--genre` 就返回
  `None`,走最小通用规则。新增 `GENERIC_ROUTE`(20 体裁 × 越/中关键词,
  按命中数打分);足球判定在通用路由之前,`--genre` 显式指定永远优先。
- **`write()` 生成后不经过 `normalize_output`**:用户拿到的正文首行带
  `**标题**`。S11 在 `check_style` 里能拦,但 `write()` 从不调用它。
- **输出侧汉字自检**:20 体裁实跑发现 1 篇混入中文词(`布满`)。规则卡是
  干净的,是模型自己漏的 → `write()` 现在在 `last_meta` 里报告
  `han_residue` / `han_clean`(**不静默删改正文**,只标记)。
- `FOOTBALL_HINTS` 补 `trận ` / `bản tin trận` / `huấn luyện viên`:
  此前「Nhận định trận Việt Nam - Thái Lan」认不出是足球。
- 新增 `bin/audit_generic_quality.py`:20 体裁批量抽检(汉字 / markdown /
  元说明 / 长度 / 声调比例 / 清单体);法律·学术·制度类豁免 markdown 与
  清单体判定(编号标题 `**1. …**` 是规范文体)。

### 验证
- 路由 12/12 正确;`GENERIC_ROUTE` 覆盖全部 20 体裁
- 20 体裁实跑:19/20 自动检查干净(唯一 1 篇中文污染被 meta 标记)
- 测试 227 项全过(新增 18 项 `tests/test_route_and_selfcheck.py`)

---

## v1.8.0 (2026-12-21) — 通用体裁接入 skill

### 背景(这是长期存在的缺口)
20 个通用子体裁的 10,000 条蒸馏范文**一直躺在本地 `distill_work/`,从没进过
skill**。三道门全关着:`GENRES` 没有这些名字、`CARD_MAP` 无映射、
`examples/generic/` 目录不存在。后果是**除足球赛果外,所有通用体裁注入 0 条
范文、0 字符规则**,只有核心提示。

### 本版
- `GENRES` / `CARD_MAP` / `GENERIC_MAP` 补齐 20 个子体裁
- `bin/build_generic_examples.py`:`distill_work` → `examples/generic`
  全量池(10,000 条 / 23MB,本地)+ 种子子集 `*_seed.jsonl`
  (每体裁 top50 / 1,000 条 / 1.8MB,**入库**)
- `bin/extract_generic_cards.py`:从范文提炼规则卡,产出 20 张
  (纯越南语、无汉字、1,160–1,680 字符)
- 未知体裁名改为**报错**(此前静默退化成只有核心提示,用户以为用了
  特定体裁、实际拿到通用输出)

### 附带修复
- `example_ab_test.py`:生成路径**漏传 `use_examples`**,导致 B 组实际
  注入 0 条范文,A/B 两组提示长度完全相同(7,442 = 7,442) — 正是此前
  评审警告过的「断言被满足、实验照样白跑」。补了运行时断言。
- `example_ab_test.py`:报告**无条件**写「范文未经人工确认」,而实际注入
  的是 `type_reviewed=True` 的导师确认稿。改为按实际条目判定。
- `extract_football.py`:`PRE_RE` 含 `lực lượng`/`đối đầu` 等高频词,把
  转会/赛后/场外稿都判成赛前(导师确认通过率仅 12%)。改为
  「强信号 + 排除赛果 + 非 ket_qua」。

### 验证
- 20/20 体裁同时具备规则卡与可注入范文
- 干净 clone 场景:种子子集可注入
- 测试 209 项全过(新增 61 项 `tests/test_generic_genres.py`)
- A/B 对照:large 档 A 组 7,442 字符/0 条 vs B 组 8,690 字符/2 条

### 已知限制
**通用体裁种子全部 `type_reviewed=False`**(Qwen 自动打分,非人工确认)。
默认配置 `allow_unreviewed=False` 下,通用体裁仍注入 0 条范文 — 需要人工
确认后才能生效。足球赛果有 17+6 篇导师确认稿,不受此限。

---

## v1.7.1 (2026-11-08) — 远端离线后的可复现范文种子

### 背景
- v1.7.0 已落地导师盲审：规则卡 `[BT]`、S21 降为建议修订、13 条改稿回归。
- 但 `*_reviewed.jsonl` 依赖远端 `distill_work/` 才能 hydrate，干净 clone 上
  4 项范文相关测试失败；对照实验也因算力舱离线未跑。

### 本版
- 新增可入库种子 `examples/football/ket_qua_mentor_bt.jsonl`（6 篇）：
  来自导师判可发/小改后的 E5 评测稿（自有生成内容，非 WanJuan），
  并套用导师改句（`đón tiếp`、相对时间、`quân bình`/`lội ngược dòng`/
  `ấn định thắng lợi` 等）；**不**套用会编造过程的改句（如「tạo nhiều cơ hội」）。
- `THEME_MAP` 优先读 `ket_qua_mentor_bt`，WanJuan 的 `ket_qua_reviewed` 仍保留
  为可选第二源。
- 干净 clone 上 `use_examples=True, allow_unreviewed=False` 可注入确认范文。

### 仍待远端恢复后
- hydrate WanJuan 17 条赛果确认范文；赛前候选过 Qwen 后再交导师。
- 目标 API 上跑纯范文对照（0 条 vs 1–2 条，`--repeat 3`）。

---
## v1.5.1 (2026-10-13) — 修复 regression_check 崩溃

### 崩溃修复(P0)
- `bin/regression_check.py` 调用了未定义的 `_load_task` → `NameError`;
  98 项测试无一覆盖其主函数,故未被发现
- 补 `_load_task` / `_load_facts`:`_eval_map.json` 是 `{gid: [task, stem]}`,
  需**按文件名反查**(评审指出的方向)
- `REAL` 从 `placeholder_matches_20261013` 改回 `real_matches_20261013`
  (此前 facts 会取到占位数据)

### 稿件路径改到仓库内
- `TABLE` 原先指向 FootballDesk 证据目录,上游永远不存在 → 每次"跳过"
- 改为 `eval/regression/realrun_smoke/` 内 3 篇(从盲审包提取:B01/B18 有比分行、
  B06 干净),clone 后即可运行

### 新增冒烟测试(4 条)
- `tests/test_regression_check.py`:直接调 `main()` 要求通过数>0;
  校验 `_load_task` 存在、`REAL` 指向已验证数据、命令行能跑
- 以后它再坏,测试会直接失败

### --dir 扫描的诚实提示
- facts 取不到时明确打印"(无对应 facts → 仅检查不依赖 facts 的规则)",
  不再静默传 None

### 验证
- 102 例测试全过(43+46+9+4);regression_check 3/3 通过

---
## v1.5.0 (2026-10-13) — 第六轮反馈

### S14 排除表修复(上一版反作用)
- 上一版按 `split()[0]` 比对,导致真地名 `sân Nhà Bè` 被漏报;
  而小写 `sân nhà` 因正则要求首字母大写本就不会匹配,排除表对它无效
- 改为**整词完全匹配**才跳过:`nm.lower() in {nhà, khách, đối phương, trung lập, chính}`
- 补 5 条回归测试(sân nhà 不报 / sân Nhà Bè 要报 / sân Đối Phương 不报 /
  真实 venue 不报 / 编造球场要报)

### 补齐 task 传递的两个入口
- `bin/regression_check.py`:从 `_eval_map.json` 取任务文本后传入 check
- `bin/check_style.py` 命令行:新增 `--task` / `--task-file`;
  未传 task 且传了 facts 时输出明确警告(S14 可能误报),不再静默降级

### 核对:盲审 18 篇阻断数 = 7/18(与本轮评审一致)
B01/B03/B07/B12/B13/B16/B18,全部为 S21 比分行泄漏。

---
## v1.4.7 (2026-10-13) — 第五轮反馈(E5 实测)

### 数据更正(重要)
- G5–G9 原为**占位数据**(球员名 "Nguyễn Văn A" 等,事件/分钟由人编造),
  上一版误标为"5 场真实比赛"。已:
  - 目录改名 `real_matches_20261012` → `placeholder_matches_20261013`
  - 每个文件加 `_placeholder/_note` 标记;新增 README 说明
  - run_eval 措辞改为"5 trận MẪU (placeholder)"
- 待评审提供 `matches.py`(已核对≥2 家越南媒体)后替换

### S1 缺分钟误报(阻断级)
- 根因:过滤只排除动词恰为 `?`,漏掉 `? (phản lưới nhà)`。
  改为**凡以 `?` 开头一律排除**;顺序不可靠时 correct_map 只放有分钟的进球

### 比分行泄漏(新增 S21,阻断)
- 整句只有"队名 比分 队名",或以 `Kết quả:` 开头 → 判为数据行泄漏
- 事实块措辞 `(viết theo sân: …)` → `(chỉ dùng khi ghi cặp đấu: …)`

### 字数下限
- 规则卡去掉 `500–900 ký tự` 下限,改为"đủ dữ kiện thì dừng, không độn chữ"
  (只留 ~900 上限)

### 检查器误报修复
- S16 两人各一球("…của A và B")不再判梅开二度;片段显示原文(不再去声调)
- S20 队名作主语正确 → 排除队名
- S12 时间范围说法("từ … cho đến trước phút X")不再判矛盾

### 补漏
- S22 因果补写接入检查流程(提示级;复用 check_fabrication,含线索词豁免)
- 缺分钟事实块的 `(?)` → `(không rõ phút)`
- S14 扩展:`sân + 专名`、`người + 国籍`、`bảng + 字母`

### 验收
- 88 例测试全过(43+36+9);check_quality 17 项 0 问题
- large 档提示 4,216 字符(仍 ≤8,000)

---

## v1.4.6 (2026-10-13) — 第四轮方案(A/B/C/D/E)

### A. large 档瘦身(P0)
- large 档提示从 24,499 → **4,184 字符**(目标 ≤8,000 ✓)
- large 档不再注入全局语言规则(17,813 字符)与长体裁文件;改用专用精简卡
  `references/cards/ket_qua_large.md`(2,133 字符)
- small 档保持卡片方案(3,432 字符),两档明确不同
- 新增规则 A2 不向读者解释规则/数据;A3 比分动词主语(球队,或"球员+đưa/giúp+队");
  A4 胜者在前的大比分写法

### B. 事实块纯数据化(P0)
- 去掉指令性标签(`→`、`dùng cho`、`dùng đúng`、加粗)
- 首行:`Chủ nhà · Khách` + `Kết quả`(两种写法都给出)
- 进球过程以**球队**作主语,比分按该队视角
- 写作提示单独成段并标注 `(KHÔNG đưa vào bài)`
- 缺分钟时只列"球员 + 球队",不写逐球比分,不放 `?`

### C. 检查器误报修复(P0)
- C1 `normalize_output()`:清理首行标题的 `**`/`#`(不调用模型);清理后仍有才判 S11
- C2 S1:顺序不可靠时只核对带分钟的进球,期望动词不含 `?`
- C3 S14 接收 task 文本;允许集合 = facts 名 + facts["context"] + task 里的大写词串
- C4 S12 改为按句判断(修跨句误报;补 `giai đoạn cuối trận` 等词)

### D. 检查器补漏(P1)
- S15 赛果方向(非平局写"hòa";nghiêng về 方向;胜者主语后小比分在前)——阻断
- S16 进球数(单球球员被写 cú đúp/hat-trick)——阻断
- S17 决胜球归属——阻断;顺序不可靠时仅提示
- S18 元说明(向读者解释规则/数据)——阻断
- S19 重复事件——提示
- S20 动词主语(球员名直连动词)——提示

### E. 评测
- E1 run_eval 新增 G5-G9(5 场真实比赛)
- E2 full 组走 `viet_writer.write` 真实路径(含 tier/修订/normalize)
- E3 新增 `--tier`;结果记录 system_chars / revise_triggered
- E4 回归表转为内置测试(TestE4RegressionTable)
- 事实块快照存 `eval/regression/real_matches_20261012/snapshots/`

### 验收
- 82 例测试全过(43+30+9);check_quality 17 项 0 问题
- 参考改写零命中;5 场事实块无 `**`/`→`/`dùng cho`/`dùng đúng`

---


Mọi thay đổi đáng chú ý của skill này được ghi ở đây.
Định dạng theo [Keep a Changelog](https://keepachangelog.com/); đánh số [SemVer](https://semver.org/).

## [Unreleased] — Đợt sửa theo đánh giá vòng 2 (Claude review)

Ưu tiên: **sự thật > prompt gọn > chất lượng ngữ liệu > đánh giá/tài liệu**.

### Thay đổi KHÔNG TƯƠNG THÍCH (breaking)
- **`social_post` và `football_tin_tuc` mặc định dùng profile `lite`**, không còn `full`.
  Prompt ngắn hơn nhiều (khoảng 5–6k ký tự thay vì ~36k). Muốn hành vi cũ, thêm `--profile full`.
- **Lệnh gọi cần thoát ra khi API lỗi timeout**: lỗi đọc (`TimeoutError`/`socket.timeout`)
  giờ raise `LLMError(kind="timeout")` và **không tự retry** (tránh tính phí trùng).
  Ai đang dựa vào việc retry timeout cần xử lý lại ở tầng gọi.

### Added
- `prompts/system_vi_writer.md`: **nguyên tắc ba tầng sự thật** (đã xác nhận / nguồn nói
  chưa xác nhận / đề không cung cấp → bỏ qua) + hai lệnh cấm (không nối nhân quả;
  tiêu đề phải giữ điều kiện "nếu/có thể").
- `bin/check_fabrication.py`: bộ phát hiện dữ kiện bịa, thêm hai lớp mới:
  **trạng thái khẳng định** ("chưa được công bố", "đang chờ") và **quan hệ nhân quả**
  ("do", "vì", "sau khi"). Phủ định chỉ miễn trừ **trong cùng câu**; chuẩn hoá trước khi
  so (gạch ngang, ngày, số chữ, "được").
- `tests/test_check_fabrication.py`: 9 ca kiểm thử (T1–T9), chạy `python -m pytest tests/`.
- `bin/clean_examples.py`: dọn metadata lẫn trong thân bài (dấu thời gian, tác giả, "Nguồn:")
  mà **không xoá cả bài**.
- `eval/evalset.md`: **nhóm F** ("thiếu thì bỏ qua") + `run_eval.py` kiểm bằng detector.
- `bin/check_quality.py`: kiểm tra **không có chữ Hán** trong `references/` và `prompts/`.
- `SKILL.md`: bảng thể loại thêm `football_pre_match`, `football_analysis`, `social_post`;
  mục giải thích `--profile`; cây thư mục cập nhật.
- `bin/summarize_eval.py`: tách báo cáo thành **[1] vi phạm bẫy** và **[2] nghi vấn dữ kiện bịa**.

### Changed
- `bin/viet_writer.py`: thêm `--profile min|lite|full`, `--post-type`; `pick_examples()`
  lọc theo loại bài, bỏ cắt cứng `content[:1500]` (cắt ở ranh giới câu), loại bài cũ hơn 3 năm,
  gắn nhãn `[Mẫu diễn đạt – không phải dữ kiện]`; `stats.examples_chars` được gán đúng.
- `references/_global_gioi_tu_tro.md`: sửa 4 quy tắc sai ("Trời là đẹp" → phản ví dụ;
  "trà với cà phê" cả hai đều đúng; lược "của" không phải lỗi; bỏ ví dụ "thì" đặt sai vị trí).
- `examples/football/social_post.jsonl`: **xây lại** — 75 bài ngắn, lọc sạch phi bóng đá và
  nhiễu; gắn `type_reviewed: false`. Tài liệu ghi rõ đây **là tin ngắn, không phải bài social thật**.
- 8 file chủ đề khác: dọn nhiễu metadata trong thân (26 bài), bỏ 1 mục xếp hạng futsal.
- `_global_*.md`: gắn header `review_status: unreviewed` (chưa có biên tập viên bản ngữ).

### Fixed
- `src/llm_client.py`: bắt `TimeoutError`/`socket.timeout` ở giai đoạn đọc (kind="timeout");
  5xx ghi log từng lần thử; sửa lỗi `learned.values()` so sánh dict-với-str (luôn đúng).
- `prompts/system_vi_writer.md`: gỡ câu "Chỉ trả về nội dung bài viết" khỏi prompt lõi
  (xung đột với `--format`); định dạng đầu ra giờ theo hợp đồng của bên gọi.

### Known gaps (chưa xử lý, nêu trung thực)
- **Chấm mù bởi người bản ngữ: CHƯA thực hiện** (cần người thật). Mẫu ở `eval/blind_review.md`.
- `type` trong `social_post.jsonl` vẫn là nhãn máy gán, chưa được người xác nhận.
- `_global_*.md` chưa qua biên tập viên bản ngữ (đánh dấu `unreviewed`).

## [v1.2.0] — 2026-10-11
- Ngữ liệu bài đăng ngắn thật cho `social_post` (48 bài, duyệt thủ công).
- Đánh giá so sánh đa model: gpt-6-luna / glm-5.3-flash / qwen local (8 ca × 3 cấu hình).
  Phát hiện chính: model tầm trung/nhỏ **bịa dữ kiện** khi prompt dài.
- `bin/check_fabrication.py` (bản đầu) — lớp kiểm tra đầu ra.
- `eval/results/REPORT-CROSS-MODEL.md`.

## [v1.1.0] — 2026-10-10
- Sửa theo đánh giá vòng 1 (P0/P1/P2): làm sạch bộ quy tắc, viết lại `extract_corpus.py`,
  tách module `src/llm_client.py`, thêm `PROVENANCE.md`, bộ đánh giá độc lập.

## [v1.0.0] — 2026-10-10
- Bản phát hành đầu tiên: skill viết tiếng Việt tập trung bóng đá, tri thức trích từ
  WanJuan-Vietnamese (CC BY 4.0).
