#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
viet_writer — 越南语写作引擎主入口

用法:
    python bin/viet_writer.py --task "viết bản tin MU thắng 3-1" --genre football_tin_tuc
    python bin/viet_writer.py --task "bình luận trận Việt Nam - Thái Lan"   # 自动识别足球
    python bin/viet_writer.py --task "..." --dump-prompt        # 只看提示词体积与入选样本,不调模型
    python bin/viet_writer.py --task "..." --dry-run            # 同 dump-prompt 的别名
    python bin/viet_writer.py --interactive

设计要点(对应评审 P1):
  - build_prompt() 是纯函数:只组装规则+范文,返回文本与元数据,不调用任何模型。
  - 预算分离:全局规则、场景规则、范文各有独立字符预算,超限时按语义边界截断并报告。
  - 显式体裁优先:--genre 给了就用;只有没给才自动识别;识别不出加载"最小通用规则",
    而不是把全部 7 个文体规范全塞进去。
  - 范文明确标注"仅参考表达、非事实",提示模型不要继承其中的姓名/比分/伤停。
  - 语言指导与输出合同分离:输出合同(JSON/纯文本/分段)由调用方通过 --format 指定,
    skill 不默认强制"只输出完整文章"。
"""
import os, sys, argparse, json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

def strip_card_meta(text):
    """卡片注入前去掉元信息行(> 开头的说明、审定状态等),只留规则本体。"""
    keep = []
    for l in text.split("\n"):
        if l.lstrip().startswith(">"):
            continue
        keep.append(l)
    return "\n".join(keep).strip()


REFERENCES = ROOT / "references"
CARDS = ROOT / "references" / "cards"   # 可执行规则卡(lite 档专用)
EXAMPLES = ROOT / "examples"
PROMPTS = ROOT / "prompts"

# 所有可用体裁(显式指定时校验)
GENRES = ["van_hoc", "bao_chi", "bach_khoa", "cong_van",
          "mang_xa_hoi", "doi_song", "chuyen_mon", "lich_su",
          # 20 个通用子体裁(来自 WanJuan 蒸馏,见 GENERIC_MAP)
          "van_hoa_phong_tuc", "nghe_thuat", "ton_giao", "giai_tri",
          "am_thuc", "du_lich", "cong_viec", "dia_ly", "di_san",
          "quan_su", "the_che", "y_te", "tai_chinh", "cong_nghe",
          "hoc_thuat", "phap_luat", "giao_duc",
          "football_thuat_ngu", "football_binh_luan", "football_tin_tuc",
          "football_chuyen_nhuong", "football_doi_tuyen", "football_nhan_vat",
          "football_pre_match", "football_analysis", "social_post",
          "football_ket_qua"]

# large 档专用卡片(线上强模型;更全的写作规则,仍是精简版)
LARGE_CARD_MAP = {
    "football_ket_qua": "ket_qua_large.md",
    "football_tin_tuc": "ket_qua_large.md",
}


# 卡片映射:体裁 → references/cards/<file>(lite 档只读卡片)
CARD_MAP = {
    "football_ket_qua": "ket_qua_tran.md",
    "football_tin_tuc": "ket_qua_tran.md",      # 赛果体裁,先用赛果卡
    "football_chuyen_nhuong": "chuyen_nhuong.md",
    "football_pre_match": "nhan_dinh_truoc_tran.md",
    "social_post": "social_post.md",
}
# 通用子体裁:卡文件名即体裁名(由 bin/extract_generic_cards.py 从范文提炼)
for _g in ("van_hoc", "van_hoa_phong_tuc", "nghe_thuat", "ton_giao",
           "doi_song", "giai_tri", "am_thuc", "du_lich", "cong_viec",
           "lich_su", "dia_ly", "di_san", "quan_su", "the_che",
           "y_te", "tai_chinh", "cong_nghe", "hoc_thuat", "phap_luat",
           "giao_duc"):
    CARD_MAP.setdefault(_g, f"{_g}.md")

# 新增体裁对应的 reference 文件(有些新体裁复用已有规范文件)
GENRE_FILE = {
    "football_ket_qua": "football_tin_tuc.md",
    "football_pre_match": "football_pre_match.md",
    "football_analysis": "football_analysis.md",
    "social_post": "social_post.md",
    # 5 个旧体裁有独立的 references/*.md(非 card 格式),接入以免 0 字符规则
    "bach_khoa": "bach_khoa.md",
    "bao_chi": "bao_chi.md",
    "chuyen_mon": "chuyen_mon.md",
    "cong_van": "cong_van.md",
    "mang_xa_hoi": "mang_xa_hoi.md",
}

# ── 默认预算(字符)。可在 config 里覆盖。──
DEFAULT_BUDGET = {
    "core": 4000,        # system_vi_writer.md 核心指令
    "global": 18000,     # 全局维度规则(_global_*.md)合计上限
    "genre": 16000,      # 场景体裁规范上限
    "examples": 12000,   # few-shot 范文合计上限
}

# ── profile:预设的提示词体积档位(2nd review §2.1)──
#   min : 核心 + 体裁规则,无范文
#   lite: 核心 + 体裁规则 + 少量范文(默认给社交/快讯类,降低长提示词幻觉)
#   full: 现有行为(全局规则 + 体裁 + 多范文)
PROFILES = {
    "min": {"global": 0,      "genre": 4000,  "examples": 0,    "ex_max_n": 0,  "ex_max_chars": 0},
    "lite": {"global": 0,    "genre": 2000,  "examples": 1000, "ex_max_n": 3,  "ex_max_chars": 700},
    "full": {"global": 18000, "genre": 16000, "examples": 12000, "ex_max_n": 99, "ex_max_chars": 10**9},
}
# 这些体裁默认用 lite(上游跨模型报告:full 会放大中端模型虚构)
LITE_DEFAULT_GENRES = {"social_post", "football_tin_tuc", "football_ket_qua"}

# C3: 模型档次 → profile 与范文策略
#   small(本地 27B 等): 卡片 + 预处理 + 1-2 范文;不注全局规则;默认启用风格检查
#   large(GPT 级): 卡片 + 长文件节选 + 更多范文
MODEL_TIERS = {
    # small: 卡片 + 事实预处理 + **1 条**范文;不注全局规则;建议配合 --revise(风格检查)
    "small": {"profile": "lite", "ex_max_n": 0, "global_rules": False,
              "suggest_revise": True, "require_facts": True},
    # A1:large 档=卡片(不注长文件/全局规则),目标 ≤8000 字符(线上强模型)
    # 范文位:最多 2 条、每条 ≤1200 字符;**默认关闭**,仅 allow_unreviewed=True 时注入
    # (用于对照实验;线上默认仍是 0 条范文)
    "large": {"profile": "lite", "ex_max_n": 2, "ex_max_chars": 1200,
              "global_rules": False, "suggest_revise": False,
              "use_card_only": True, "examples_default_off": True},
}

FOOTBALL_HINTS = ["bóng đá", "bình luận", "trận đấu", "cầu thủ", "đội bóng",
                  "world cup", "champions league", "v-league", "aff cup",
                  "chuyển nhượng", "chiêu mộ", "ký hợp đồng", "bàn thắng",
                  "hlv", "huấn luyện viên", "tuyển việt nam", "đội tuyển",
                  "sea games", "ghi bàn", "thủ môn", "vòng loại", "penalty",
                  "tỷ số", "kết quả", "tiền đạo", "hậu vệ", "tiền vệ", "clb",
                  "câu lạc bộ", "giải bóng", "cúp", "sân vận động",
                  "bản tin trận", "trận đấu", "trận ", "huấn luyện viên",
                  "足球", "解说", "比赛", "球队", "世界杯", "转会", "赛前", "前瞻",
                  "签约", "加盟", "前锋"]

# 通用体裁 → 蒸馏范文文件(examples/generic/{genre}.jsonl)
# 20 个子体裁各 500 条,来自 WanJuan 蒸馏(bin/build_generic_examples.py 生成)。
# type_reviewed=False:模型打分选的,未经人工确认,分数只能排序不能证明质量。
GENERIC_MAP = {
    # 原有 8 个体裁(保持兼容),改指向最贴近的细分池
    "van_hoc": "van_hoc.jsonl",
    "bach_khoa": "hoc_thuat.jsonl",          # 原指 encyclopedia(不存在),改用学术池
    "doi_song": "doi_song.jsonl",
    "lich_su": "lich_su.jsonl",
    "bao_chi": "the_che.jsonl",              # 原指 news(不存在),改用制度/时政池
    "chuyen_mon": "hoc_thuat.jsonl",
    "cong_van": "phap_luat.jsonl",           # 公文与法律文书近亲
    "mang_xa_hoi": "doi_song.jsonl",         # 社交短帖先用生活池兜底
    # 20 个子体裁细分入口
    "van_hoa_phong_tuc": "van_hoa_phong_tuc.jsonl",
    "nghe_thuat": "nghe_thuat.jsonl",
    "ton_giao": "ton_giao.jsonl",
    "giai_tri": "giai_tri.jsonl",
    "am_thuc": "am_thuc.jsonl",
    "du_lich": "du_lich.jsonl",
    "cong_viec": "cong_viec.jsonl",
    "dia_ly": "dia_ly.jsonl",
    "di_san": "di_san.jsonl",
    "quan_su": "quan_su.jsonl",
    "the_che": "the_che.jsonl",
    "y_te": "y_te.jsonl",
    "tai_chinh": "tai_chinh.jsonl",
    "cong_nghe": "cong_nghe.jsonl",
    "hoc_thuat": "hoc_thuat.jsonl",
    "phap_luat": "phap_luat.jsonl",
    "giao_duc": "giao_duc.jsonl",
}

# 各足球体裁对应的范文主题(可多个)
THEME_MAP = {
    "football_binh_luan": ["doi_tuyen_vn", "world_cup", "phan_tich_chien_thuat"],
    "football_tin_tuc": ["world_cup", "ngoai_hang", "champions_league"],
    # ket_qua_mentor_bt = 导师盲审认可的评测稿(自有生成稿+导师改句,可入库)。
    # ket_qua_reviewed = WanJuan 语料确认后 hydrate 的范文(版权不入库;远端恢复后补)。
    "football_ket_qua": ["ket_qua_mentor_bt", "ket_qua_reviewed", "world_cup",
                         "ngoai_hang", "champions_league", "v_league", "chau_a"],
    "football_chuyen_nhuong": ["chuyen_nhuong"],
    "football_doi_tuyen": ["doi_tuyen_vn", "chau_a"],
    "football_nhan_vat": ["ngoai_hang", "world_cup", "doi_tuyen_vn"],
    "football_thuat_ngu": ["phan_tich_chien_thuat"],
    "football_pre_match": ["doi_tuyen_vn", "chau_a", "world_cup"],
    "football_analysis": ["phan_tich_chien_thuat", "champions_league"],
    "social_post": ["social_reviewed", "social_post", "doi_tuyen_vn"],
}

EXAMPLE_HEADER = (
    "## Ví dụ mẫu (bài thật, CHỈ để tham khảo cách diễn đạt — KHÔNG phải dữ kiện)\n\n"
    "> Quan trọng: các ví dụ dưới đây là bài báo cũ, chỉ dùng để học **cách hành văn, "
    "từ ngữ, nhịp điệu**. TUYỆT ĐỐI không sao chép hoặc kế thừa tên người, tỷ số, "
    "tình hình chấn thương, mốc thời gian hay kết luận của chúng vào bài mới.\n\n"
)


def load_file(p):
    try:
        return Path(p).read_text(encoding="utf-8")
    except Exception:
        return ""


def _truncate_semantic(text, budget):
    """按段落/句子边界截断到 budget 字符内。返回 (截断后文本, 是否截断)。"""
    if len(text) <= budget:
        return text, False
    cut = text[:budget]
    # 优先回退到最后一个段落边界,其次句子边界
    for sep in ("\n\n", "\n", ". ", "。 "):
        idx = cut.rfind(sep)
        if idx > budget * 0.5:
            return cut[:idx].rstrip(), True
    return cut.rstrip(), True


def _is_clean_title(title):
    """标题噪声过滤:排除混入机构名、广告、赌博关键词的标题。"""
    import re
    bad = re.compile(
        r"(bắn cá|đổi thưởng|casino|soi cầu|đánh bài|cá độ|nhà cái|fun88|w88|m88"
        r"|tài xỉu online|game bài|lô đề|khuyến mãi|tạp chí|liên hệ quảng cáo"
        r"|http|www\.|\d{4,}|xem thêm|đọc tiếp|theo dõi|hotline)", re.I)
    if bad.search(title):
        return False
    # 标题里出现"—"后跟疑似站点名的（长尾 SEO 标题）也排除
    if title.count("-") >= 2 and len(title) > 90:
        return False
    return True


def _cut_at_sentence(text, limit):
    """在句末边界截断到 limit 字符内(不硬切);无合适边界则整条返回。"""
    if len(text) <= limit:
        return text
    cut = text[:limit]
    for sep in (". ", "! ", "? ", "\n"):
        idx = cut.rfind(sep)
        if idx > limit * 0.5:
            return cut[:idx + 1].rstrip()
    return cut.rstrip()


def pick_examples(genre, budget=None, post_type=None, max_n=None,
                  max_chars=None, max_age_years=3, article_type=None,
                  strict_reviewed=True):
    """为足球体裁挑选范文。返回 (范文文本, 元数据列表)。

    - post_type:社交短帖类型(ket_qua/lich_thi_dau/...),给了就按它筛选
    - max_n / max_chars:篇数上限、单条字符上限(来自 profile)
    - max_age_years:排除 published_at 早于 N 年的条目(降低旧事实污染);
      无日期字段的条目不受限(全库多数无日期)。
    """
    budget = budget if budget is not None else DEFAULT_BUDGET["examples"]
    if max_chars is None:
        max_chars = 10**9
    if max_n is None:
        max_n = 99
    chunks, meta, used = [], [], 0
    seen_titles = set()

    import datetime
    cutoff_year = datetime.date.today().year - max_age_years

    # 通用体裁:优先入库的种子子集(*_seed.jsonl,干净 clone 可用),
    # 其次本地全量池(23MB,不入库)。足球体裁:读 THEME_MAP 多文件。
    if genre in GENERIC_MAP:
        _base = EXAMPLES / "generic"
        _seed = _base / GENERIC_MAP[genre].replace(".jsonl", "_seed.jsonl")
        _full = _base / GENERIC_MAP[genre]
        if _seed.exists():
            sources = [_seed]
        elif _full.exists():
            sources = [_full]
        else:
            sources = [_seed]   # 两者都缺:报缺失(下面会记 sources_missing)
    else:
        sources = [EXAMPLES / "football" / f"{d}.jsonl" for d in THEME_MAP.get(genre, [])]

    sources_missing = []
    for fp in sources:
        if not fp.exists():
            sources_missing.append(fp.name)
            continue
        for line in fp.read_text(encoding="utf-8").splitlines():
            if used >= budget or len(chunks) >= max_n:
                break
            try:
                r = json.loads(line)
            except Exception:
                continue
            title = (r.get("title") or "").strip()
            if title in seen_titles or not _is_clean_title(title):      # 去重 + 噪声过滤
                continue
            # 按 post_type 筛选(仅当该文件有 type 字段且调用方指定了)
            if post_type and r.get("type") and r["type"] != post_type:
                continue
            # C1: 只选**人工确认过**的范文(type_reviewed=True)。
            # 启发式标注不可靠(评审:赛果稿配到转会八卦),未经人工确认的一律不用。
            if strict_reviewed and not r.get("type_reviewed"):
                continue
            # 按 article_type 筛选(赛果体裁只选 ket_qua 范文)
            if article_type:
                at = r.get("article_type")
                if at != article_type:
                    continue
            # 排除过旧条目(有日期才判)
            pub = (r.get("published_at") or "")
            if pub:
                import re as _re
                my = _re.search(r"(19|20)\d{2}", pub)
                if my and int(my.group(0)) < cutoff_year:
                    continue
            content = (r.get("content") or "").strip()
            if not content:
                continue
            # 整条短文,或在句末边界截断(不再 content[:1500] 硬切)
            body = _cut_at_sentence(content, max_chars)
            block = f"[Mẫu diễn đạt – không phải dữ kiện] [{title}]\n{body}"
            if used + len(block) > budget:
                continue
            seen_titles.add(title)
            chunks.append(block)
            used += len(block)
            meta.append({"theme": fp.stem, "title": title[:80], "type": r.get("type"),
                         "article_type": r.get("article_type"),
                         "type_reviewed": bool(r.get("type_reviewed")),
                         "source_url": r.get("source_url"),
                         "content_sha256": (r.get("content_sha256") or "")[:12]})
        if used >= budget or len(chunks) >= max_n:
            break
    return "\n\n---\n\n".join(chunks), meta, sources_missing


def detect_genre(task):
    """从任务描述自动识别体裁。仅在未显式指定 --genre 时作为回退。"""
    t = task.lower()
    is_fb = any(h in t for h in FOOTBALL_HINTS)
    if is_fb:
        if any(k in t for k in ["chuyển nhượng", "转会", "chiêu mộ", "ký hợp đồng"]):
            return "football_chuyen_nhuong"
        if any(k in t for k in ["soi kèo", "nhận định", "tài xỉu", "trước trận",
                                "赛前", "前瞻", "dự đoán"]):
            return "football_pre_match"
        if any(k in t for k in ["phân tích", "chiến thuật", "分析", "战术"]):
            return "football_analysis"
        if any(k in t for k in ["bản tin", "新闻", "kết quả", "tỷ số"]):
            return "football_tin_tuc"
        if any(k in t for k in ["chân dung", "tiểu sử", "人物", "cầu thủ", "hlv"]):
            return "football_nhan_vat"
        if any(k in t for k in ["tuyển việt nam", "đội tuyển", "aff cup", "sea games"]):
            return "football_doi_tuyen"
        if any(k in t for k in ["thuật ngữ", "术语"]):
            return "football_thuat_ngu"
        if any(k in t for k in ["mạng xã hội", "status", "facebook", "社交", "帖子"]):
            return "social_post"
        return "football_binh_luan"   # 默认足球 = 解说
    if any(k in t for k in ["mạng xã hội", "facebook", "status", "社交"]):
        return "social_post"
    # 通用体裁自动路由:按关键词命中数打分,取最高分(同分按顺序优先)。
    # 只在 --genre 未指定时作为回退;用户显式指定永远优先。
    best, best_score = None, 0
    for genre, kws in GENERIC_ROUTE:
        score = sum(1 for k in kws if k in t)
        if score > best_score:
            best, best_score = genre, score
    if best:
        return best
    return None    # 无体裁:走最小通用规则


# 通用体裁路由关键词(越南语 + 中文,小写匹配)
GENERIC_ROUTE = [
    ("am_thuc", ["ẩm thực", "món ăn", "phở", "bún", "đặc sản", "nấu ăn",
                 "nhà hàng", "美食", "菜", "小吃"]),
    ("du_lich", ["du lịch", "điểm đến", "tour", "khách sạn", "resort",
                 "旅游", "景点", "行程"]),
    ("tai_chinh", ["lãi suất", "chứng khoán", "đầu tư", "ngân hàng", "tài chính",
                   "giá vàng", "lạm phát", "财经", "股票", "利率", "投资"]),
    ("cong_nghe", ["công nghệ", "trí tuệ nhân tạo", "ai ", "smartphone",
                   "phần mềm", "internet", "科技", "人工智能", "手机"]),
    ("y_te", ["sức khỏe", "y tế", "bệnh", "thuốc", "bác sĩ", "tiêm chủng",
              "dinh dưỡng", "医疗", "健康", "疾病"]),
    ("giao_duc", ["giáo dục", "trường học", "học sinh", "sinh viên", "tuyển sinh",
                  "dạy học", "教育", "学校", "学生"]),
    ("phap_luat", ["pháp luật", "luật", "quy định", "nghị định", "hợp đồng",
                   "tòa án", "法律", "法规", "合同"]),
    ("lich_su", ["lịch sử", "triều đại", "kháng chiến", "năm 19", "chiến thắng",
                 "trận đánh", "vua", "历史", "朝代", "战役"]),
    ("dia_ly", ["địa lý", "sông", "núi", "tỉnh", "vùng", "khí hậu", "地理", "地形"]),
    ("di_san", ["di sản", "nhã nhạc", "cổ vật", "di tích", "文化遗产", "遗迹"]),
    ("ton_giao", ["tôn giáo", "chùa", "đền", "nhà thờ", "tín ngưỡng", "宗教", "寺庙"]),
    ("van_hoa_phong_tuc", ["phong tục", "tập quán", "lễ hội", "tết", "cúng",
                           "风俗", "习俗", "节庆"]),
    ("nghe_thuat", ["nghệ thuật", "hội họa", "âm nhạc", "điện ảnh", "triển lãm",
                    "艺术", "绘画", "电影"]),
    ("giai_tri", ["giải trí", "phim", "ca sĩ", "showbiz", "ngôi sao",
                  "娱乐", "明星"]),
    ("quan_su", ["quân sự", "quốc phòng", "tác chiến", "vũ khí", "军事", "国防"]),
    ("the_che", ["chính sách", "cải cách", "hành chính", "thể chế", "政策", "制度"]),
    ("cong_viec", ["việc làm", "nghề nghiệp", "kỹ năng", "tuyển dụng",
                   "职场", "职业", "招聘"]),
    ("hoc_thuat", ["nghiên cứu", "học thuật", "luận văn", "khoa học",
                   "学术", "研究", "论文"]),
    ("doi_song", ["đời sống", "xã hội", "người trẻ", "gia đình",
                  "生活", "社会", "家庭"]),
    ("van_hoc", ["truyện", "tiểu thuyết", "nhà văn", "thơ", "văn học",
                 "小说", "故事", "文学"]),
]


# 体裁 → 默认 article_type(用于范文匹配)
GENRE_ARTICLE_TYPE = {
    "football_ket_qua": "ket_qua",
    "football_tin_tuc": "ket_qua",
    "football_chuyen_nhuong": "chuyen_nhuong",
    "football_pre_match": "nhan_dinh",
    "football_nhan_vat": "nhan_vat",
}


def build_prompt(genre=None, budget=None, examples=True, format_contract=None,
                 profile=None, post_type=None, model_tier=None, allow_unreviewed=False,
                 use_examples=False):
    """
    纯函数:组装提示词,不调用任何模型。
    profile: min / lite / full。None 时按体裁自动(社交/快讯 → lite,其余 → full)。
    返回 dict: { "system", "genre", "profile", "stats", "examples_meta",
                 "truncations", "format_contract" }
    """
    # 决定 profile(显式 profile > model_tier > 体裁默认)
    # 显式给了 genre 却不在 GENRES 里 → 直接报错。否则拼错体裁名会静默
    # 退化成"只有核心提示",用户以为用了特定体裁,实际拿到通用输出。
    if genre is not None and genre not in GENRES:
        raise ValueError(
            f"未知体裁: {genre!r}。可用体裁见 viet_writer.GENRES"
            f"(共 {len(GENRES)} 个);拼写错误不会被静默忽略。"
        )
    tier = MODEL_TIERS.get(model_tier) if model_tier else None
    if profile is None:
        if tier:
            profile = tier["profile"]
        else:
            profile = "lite" if (genre in LITE_DEFAULT_GENRES) else "full"
    if profile not in PROFILES:
        profile = "full"
    pcfg = PROFILES[profile]

    # profile 覆盖默认预算(显式 budget 参数优先级最高)
    base_budget = dict(DEFAULT_BUDGET)
    base_budget["global"] = pcfg["global"]
    base_budget["genre"] = pcfg["genre"]
    base_budget["examples"] = pcfg["examples"]
    budget = {**base_budget, **(budget or {})}
    truncations = []
    parts = []

    # 1) 核心指令
    core = load_file(PROMPTS / "system_vi_writer.md")
    core, cut = _truncate_semantic(core, budget["core"])
    if cut:
        truncations.append(("core", budget["core"]))
    if core:
        parts.append(core)

    # 2) 全局规则(合计预算)。min profile 下 global=0 → 跳过;
    #    small/large 模型档都不注全局规则(A1:large 档目标 ≤8000 字符,
    #    全局语言细节规范移出提示词,留在 references/ 供人查阅)
    gparts, gused = [], 0
    skip_global = bool(tier and not tier.get("global_rules", False))
    if budget["global"] > 0 and not skip_global:
        for f in sorted(REFERENCES.glob("_global_*.md")):
            txt = load_file(f)
            if not txt.strip():
                continue
            if gused + len(txt) > budget["global"]:
                remain = budget["global"] - gused
                if remain < 800:      # 剩太少就整块跳过,不塞半截文件进来
                    truncations.append((f.name, "skipped(global budget)"))
                    continue
                txt, cut = _truncate_semantic(txt, remain)
                if cut:
                    truncations.append((f.name, remain))
            gparts.append(txt)
            gused += len(txt)
    if gparts:
        parts.append("\n\n---\n\n".join(gparts))

    # 3) 场景体裁规则
    resolved_genre = genre
    examples_meta = []
    genre_chars = 0
    card_used = None
    if resolved_genre and resolved_genre in GENRES:
        fname = GENRE_FILE.get(resolved_genre, f"{resolved_genre}.md")
        # large 档优先用 large 专用卡
        if model_tier == "large" and resolved_genre in LARGE_CARD_MAP:
            card_name = LARGE_CARD_MAP[resolved_genre]
        else:
            card_name = CARD_MAP.get(resolved_genre)
        card_path = CARDS / card_name if card_name else None
        has_card = bool(card_path and card_path.exists())

        # lite 档:优先只读卡片(不截断);无卡片则回退读长文件并报告
        if profile == "lite" and has_card:
            ctxt = strip_card_meta(load_file(card_path))
            genre_chars = len(ctxt)
            card_used = card_name
            parts.append(ctxt)
        else:
            if profile == "lite" and not has_card:
                truncations.append((f"card_missing:{resolved_genre}", "读长文件前 N 字符"))
            gtxt = load_file(REFERENCES / fname)
            if gtxt.strip():
                gtxt, cut = _truncate_semantic(gtxt, budget["genre"])
                if cut:
                    truncations.append((fname, budget["genre"]))
                genre_chars = len(gtxt)     # 截断后实际注入长度
                parts.append(gtxt)
            # full 档:卡片 + 长文件都注入
            if profile == "full" and has_card:
                ctxt = strip_card_meta(load_file(card_path))
                genre_chars += len(ctxt)
                card_used = card_name
                parts.append(ctxt)
        # 4) few-shot 范文(仅足球/社媒体裁)
        if examples and budget["examples"] > 0 and \
           (resolved_genre.startswith("football_") or resolved_genre == "social_post"
            or resolved_genre in GENERIC_MAP):
            atype = GENRE_ARTICLE_TYPE.get(resolved_genre)
            ex_max_n = (tier["ex_max_n"] if tier else pcfg["ex_max_n"])
            # large 档范文位:由 use_examples 单独控制(与放宽确认互不影响)
            # 默认关闭;use_examples=True 时才启用(对照实验用)
            if tier and tier.get("examples_default_off") and not use_examples:
                ex_max_n = 0
            ex_max_chars = (tier.get("ex_max_chars")
                            if tier and use_examples and tier.get("ex_max_chars")
                            else pcfg["ex_max_chars"])
            ex, examples_meta, ex_missing = pick_examples(
                resolved_genre, budget["examples"], post_type=post_type,
                max_n=ex_max_n, max_chars=ex_max_chars,
                article_type=atype, strict_reviewed=not allow_unreviewed)
            for mf in ex_missing:
                truncations.append((f"examples_missing:{mf}", "范文文件不存在 → 注入 0 条"))
            if ex:
                parts.append(EXAMPLE_HEADER + ex)

    system = "\n\n---\n\n".join(p for p in parts if p.strip())
    # 范文注入的实际长度 = 总长 - 各已知部分(EXAMPLE_HEADER 也计入范文块)
    examples_chars = len(system) - len(core) - gused - genre_chars
    if examples_chars < 0:
        examples_chars = 0
    stats = {
        "total_chars": len(system),
        "core_chars": len(core),
        "global_chars": gused,
        "genre_chars": genre_chars,
        "examples_chars": examples_chars,
        "n_examples": len(examples_meta),
        "profile": profile,
        "card": card_used,
    }
    return {
        "system": system,
        "genre": resolved_genre,
        "profile": profile,
        "model_tier": model_tier,
        "allow_unreviewed_examples": allow_unreviewed,
        "use_examples": use_examples,
        "card_used": card_used,
        "stats": stats,
        "examples_meta": examples_meta,
        "truncations": truncations,
        "format_contract": format_contract,
    }


def build_user_prompt(task, genre=None, extra="", format_contract=None, length=None):
    lines = ["Yêu cầu viết:", task, ""]
    if genre:
        lines.append(f"Nhóm văn bản: {genre}")
    if extra:
        lines.append(extra)
    # B4: 篇幅合同
    if length:
        lines.append(f"Độ dài mục tiêu: {length} ký tự. "
                     "Viết hết dữ kiện thì dừng; không độn chữ, không nhắc lại thông tin đã nêu.")
    lines.append("")
    if format_contract:
        lines.append("Định dạng đầu ra do hệ thống gọi yêu cầu:")
        lines.append(format_contract)
    else:
        lines.append("Hãy viết bằng tiếng Việt tự nhiên, đúng phong cách, phù hợp với người đọc Việt Nam. "
                     "Chỉ trả về NỘI DUNG BÀI VIẾT, không giải thích.")
    return "\n".join(lines)


def write(client, task, genre=None, extra="", format_contract=None, gen_kw=None,
          profile=None, post_type=None, length=None, facts=None, revise=False,
          model_tier=None, allow_unreviewed=False, use_examples=False):
    """调用模型写作。genre 为 None 时自动识别。生成参数由 gen_kw 显式传入(否则用配置)。

    length: 篇幅合同(如 "500-900")
    facts: 结构化事实 dict → 先跑 prepare_facts 预处理,结果注入用户提示
    revise: 首稿经 check_style 检查,有疑点时再修订一次(最多一次)
    """
    if genre is None:
        genre = detect_genre(task)
    prompt = build_prompt(genre, format_contract=format_contract, use_examples=use_examples,
                          profile=profile, post_type=post_type, model_tier=model_tier,
                          allow_unreviewed=allow_unreviewed)
    # B1: 事实预处理 → 注入(small 档视为必需)
    facts_block = ""
    tier_cfg = MODEL_TIERS.get(model_tier) if model_tier else None
    if tier_cfg and tier_cfg.get("require_facts") and not facts and \
       genre in ("football_ket_qua", "football_tin_tuc"):
        print("[warn] model-tier=small 未提供 --facts:比分动词/决胜事件推算不可用,"
              "质量会下降。建议传入结构化事实。", file=sys.stderr)
    if facts:
        try:
            from prepare_facts import compute, format_for_prompt, check_input_text
            result = compute(facts)
            warns = check_input_text(task, result)
            facts_block = format_for_prompt(result, warns)
        except Exception as e:
            facts_block = f"(prepare_facts 失败: {e})"
    user = build_user_prompt(task, prompt["genre"], extra, format_contract, length)
    if facts_block:
        user = user + "\n\n" + facts_block
    # C3: model-tier=small 自动启用风格检查修订(这才是 small 的真实差别)
    tier_now = MODEL_TIERS.get(model_tier) if model_tier else None
    if tier_now and tier_now.get("suggest_revise") and not revise:
        revise = True
        print("[tier=small] 自动启用 --revise(风格检查后修订一次)", file=sys.stderr)

    kw = dict(gen_kw or {})
    result = client.chat(prompt["system"], user, **kw)
    text = result.text if hasattr(result, "text") else str(result)
    # 生成后立即规范化:清掉首行标题外层的 ** / # 与首尾空白。
    # 不调模型,纯字符串处理。否则用户拿到的正文带 markdown 标记
    # (S11 在 check_style 里能拦,但 write() 此前从不经过它)。
    try:
        from check_style import normalize_output
        text = normalize_output(text)
    except Exception:
        pass
    first_draft = text
    revise_issues = []

    # B3: 可选修订一次(仅当存在**实质问题**时;S8 属"请编辑确认",不触发修订)
    revise_after = []
    if revise:
        try:
            from check_style import check as style_check
            revise_issues = style_check(text, facts, task)
            blocking = [i for i in revise_issues
                        if i.get("blocking") or (i["rule"] != "S8" and not i.get("hint_only"))]
            if blocking:
                fix_list = "\n".join(f"- [{i['rule']}] {i['msg']} (\"{i['snippet']}\")"
                                     for i in blocking)
                revise_user = (user + "\n\n## Bản nháp cần sửa:\n" + text +
                               "\n\n## Sửa các vấn đề sau (giữ nguyên dữ kiện):\n" + fix_list +
                               "\n\nTrả về bản viết lại hoàn chỉnh.")
                r2 = client.chat(prompt["system"], revise_user, **kw)
                text = r2.text if hasattr(r2, "text") else str(r2)
                # 修订后再检查一次并保存结果
                revise_after = style_check(text, facts, task)
            else:
                revise_issues = []      # 只有 S8 → 不修订,也不计为问题
        except Exception as e:
            print(f"[revise] 修订失败: {e}", file=sys.stderr)

    # 最终自检:汉字残留是硬错误(越南语正文里不该出现汉字)。
    # 不静默返回——标记在 meta 里,让调用方决定是否重生成。
    # 实测 20 个通用体裁里有 1 篇混入中文词(布满),说明这层必要。
    import re as _re
    _han = _re.findall(r"[\u4e00-\u9fff]+", text)

    setattr(write, "last_meta", {
        "genre": prompt["genre"],
        "finish_reason": getattr(result, "finish_reason", None),
        "truncated": getattr(result, "truncated", False),
        "usage": getattr(result, "usage", {}),
        "n_examples": prompt["stats"].get("n_examples", 0),
        "first_draft": first_draft if revise else None,
        "revise_issues": revise_issues,
        "revise_after": revise_after,
        "han_residue": _han,          # 非空 = 正文混入汉字,建议重生成
        "han_clean": not _han,
    })
    return text


def main():
    ap = argparse.ArgumentParser(description="越南语写作引擎")
    ap.add_argument("--task", "-t", help="写作任务(越南语或中文)")
    ap.add_argument("--genre", "-g", choices=GENRES, help="体裁(不填则自动识别;识别不出用最小通用规则)")
    ap.add_argument("--extra", "-e", default="", help="额外要求")
    ap.add_argument("--format", "-f", dest="format_contract", default=None,
                    help="输出合同(如 'trả về JSON {...}' 或 'chia 3 đoạn')。默认纯文章。")
    ap.add_argument("--profile", dest="profile", choices=["min", "lite", "full"], default=None,
                    help="提示词体积档位。默认:social_post/football_tin_tuc→lite,其余→full")
    ap.add_argument("--allow-unreviewed-examples", dest="allow_unreviewed",
                    action="store_true",
                    help="允许使用未经人工确认的范文(默认关闭;开启时在元数据记录,便于对照实验)")
    ap.add_argument("--model-tier", dest="model_tier", choices=["small", "large"], default=None,
                    help="模型档次:small(本地小模型,卡片+少量范文)/large(强模型,完整规则)")
    ap.add_argument("--length", dest="length", default=None,
                    help="篇幅合同,如 '500-900'(字符)。替代'至少N字'")
    ap.add_argument("--facts", dest="facts_file", default=None,
                    help="结构化事实 JSON(prepare_facts 预处理后注入)")
    ap.add_argument("--revise", action="store_true",
                    help="首稿经风格检查后有疑点时修订一次(会增加一次调用)")
    ap.add_argument("--post-type", dest="post_type", default=None,
                    choices=["ket_qua", "lich_thi_dau", "chua_xac_nhan", "quan_diem", "hoi_dap"],
                    help="社交短帖类型(仅 social_post 用),按类型筛选范文")
    ap.add_argument("--config", "-c", help="配置文件路径(JSON/YAML)")
    ap.add_argument("--max-tokens", type=int, help="显式覆盖 max_tokens(优先于配置)")
    ap.add_argument("--temperature", type=float, help="显式覆盖 temperature")
    ap.add_argument("--dump-prompt", action="store_true", help="只打印提示词体积与实际入选样本,不调用模型")
    ap.add_argument("--dry-run", action="store_true", help="--dump-prompt 的别名")
    ap.add_argument("--interactive", "-i", action="store_true", help="交互模式")
    args = ap.parse_args()

    cfg = None
    if args.config:
        txt = Path(args.config).read_text(encoding="utf-8")
        if args.config.endswith((".yaml", ".yml")):
            try:
                import yaml; cfg = yaml.safe_load(txt)
            except ImportError:
                cfg = json.loads(txt)
        else:
            cfg = json.loads(txt)

    # 组装显式生成参数(未给则 None,由客户端按"配置>默认"决定)
    gen_kw = {}
    if args.max_tokens is not None:
        gen_kw["max_tokens"] = args.max_tokens
    if args.temperature is not None:
        gen_kw["temperature"] = args.temperature

    # 读 facts(如果给了)
    facts = None
    if getattr(args, "facts_file", None):
        facts = json.loads(Path(args.facts_file).read_text(encoding="utf-8"))

    # dump-prompt 模式:不需要 API Key
    if args.dump_prompt or args.dry_run:
        if not args.task:
            ap.error("--dump-prompt 需要 --task")
        genre = args.genre or detect_genre(args.task)
        p = build_prompt(genre, format_contract=args.format_contract,
                         profile=args.profile, post_type=args.post_type,
                         model_tier=args.model_tier,
                         allow_unreviewed=getattr(args, "allow_unreviewed", False))
        print(f"任务: {args.task}")
        print(f"体裁: {p['genre'] or '(无 · 最小通用规则)'}")
        print(f"档位: profile={p['profile']}" + (f"  tier={args.model_tier}" if args.model_tier else "") + (f"  card={p['stats'].get('card')}" if p['stats'].get('card') else ""))
        print(f"提示词总字符: {p['stats']['total_chars']:,}")
        print(f"  核心: {p['stats']['core_chars']:,} 字符")
        print(f"  全局规则: {p['stats']['global_chars']:,} 字符")
        print(f"  场景规则: {p['stats']['genre_chars']:,} 字符")
        print(f"  few-shot: {p['stats']['n_examples']} 篇 / {p['stats']['examples_chars']:,} 字符注入")
        if p.get("allow_unreviewed_examples") and p["examples_meta"]:
            print("⚠ đang dùng ví dụ CHƯA duyệt (chỉ dùng cho thí nghiệm đối chứng)")
        if p["examples_meta"]:
            print("入选范文:")
            for m in p["examples_meta"]:
                print(f"  - [{m['theme']}] {m['title']}  (#{m['content_sha256']})")
        if p["truncations"]:
            print("截断/跳过:")
            for name, lim in p["truncations"]:
                print(f"  - {name}: {lim}")
        if os.environ.get("VIET_DUMP_FULL") == "1":
            print("\n════════ 完整 system prompt ════════")
            print(p["system"])
        else:
            print("\n(设 VIET_DUMP_FULL=1 可打印完整 system prompt)")
        return

    from llm_client import LLMClient
    client = LLMClient(cfg)

    if args.interactive or not args.task:
        print("=== 越南语写作引擎 (nhập 'q' để thoát) ===")
        genre = args.genre
        while True:
            try:
                task = input("\n任务> ").strip()
            except (EOFError, KeyboardInterrupt):
                break
            if task.lower() in ("q", "quit", "exit"):
                break
            if not task:
                continue
            print("\n--- 生成中 ---")
            print(write(client, task, genre, args.extra, args.format_contract, gen_kw,
                        profile=args.profile, post_type=args.post_type,
                        length=args.length, facts=facts, revise=args.revise,
                        model_tier=args.model_tier))
            meta = getattr(write, "last_meta", {})
            if meta.get("truncated"):
                print(f"\n[警告] 输出可能被 max_tokens 截断(finish_reason=length)", file=sys.stderr)
        return

    out = write(client, args.task, args.genre, args.extra, args.format_contract, gen_kw,
                profile=args.profile, post_type=args.post_type,
                length=args.length, facts=facts, revise=args.revise,
                model_tier=args.model_tier)
    print(out)
    meta = getattr(write, "last_meta", {})
    if meta.get("truncated"):
        print("\n[警告] 输出可能被 max_tokens 截断(finish_reason=length)", file=sys.stderr)


if __name__ == "__main__":
    main()
