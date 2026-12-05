"""正文标准化解析：把官方全文切成带字符 offset 的条款段。

每一段都带 ``start`` / ``end`` 两个**字符偏移**（相对原文），因此任何一条依据
都能回查到原文的准确区间，并用 ``quote_hash`` 校验「引的还是不是那段原文」。

官方公文的版式在语料里实际有四种，本模块逐一处理：

- 制度要点体：``一、会诊制度`` → ``（一）定义`` → ``1. 按会诊范围……``
- 条例办法体：``第一章 总则`` → ``第十五条 违反本条例规定的……``
- 通知体：一、二、三 编号条目，编号后直接接正文（``一、高度重视，统筹部署安排。…``）
- 解读体：自然段

区分「标题」与「编号条目正文」的办法：带编号的行若**不含句末标点**，就是标题；
含句末标点则是编号条目正文（编号与正文同行）。这样 ``（一）定义`` 是标题，
而 ``（一）以医疗、科学研究或者教学为目的；`` 是条目。

网页抓取留下的导航残渣（首页 / 简繁 / 打印 / 收藏 等）会被剔除，但剔除有据可查：
每个被丢掉的行都记在 ``boilerplate`` 里，不静默消失。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import List, Sequence, Tuple

from .corpus import CorpusDocument

#: 导航残渣：整行命中即视为非正文
_BOILERPLATE_EXACT = {
    "首页",
    "简",
    "繁",
    "EN",
    "登录",
    "个人中心",
    "退出",
    "邮箱",
    "无障碍",
    "打印",
    "打印本页",
    "收藏",
    "分享",
    "扫一扫",
    "字号",
    "字号：默认大超大",
    "来源：",
    "浏览次数：",
    "内容概述",
    "时效",
    "主题词",
    "索 引 号",
    "您现在的位置：",
    "简体繁体站点地图",
    "简体",
    "繁体",
    "网站地图",
    "上一篇",
    "下一篇",
    "返回顶部",
}

_BOILERPLATE_PATTERNS = (
    re.compile(r"^【?字体[：:]"),
    re.compile(r"^索\s*引\s*号[：:]"),
    re.compile(r"^发文机关[：:]"),
    re.compile(r"^成文日期[：:]"),
    re.compile(r"^标\s*题[：:]"),
    re.compile(r"^文\s*号[：:]"),
    re.compile(r"^主题分类[：:]"),
    re.compile(r"^信息来源[：:]"),
    re.compile(r"^发布机构"),
    re.compile(r"^更新(时间|日期)"),
    re.compile(r"^浏览(次数|量)"),
    re.compile(r"^附件[：:]?\s*$"),
    re.compile(r"^第?[一二三四五六七八九十]+页"),
    re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$"),
)

#: 各级标题 / 编号条目的识别式
RE_CHAPTER = re.compile(r"^第[一二三四五六七八九十百零〇0-9]+[章节]")
RE_ARTICLE = re.compile(r"^第[一二三四五六七八九十百零〇0-9]+条")
RE_SECTION = re.compile(r"^[一二三四五六七八九十]+、")
RE_SUBSECTION = re.compile(r"^（[一二三四五六七八九十]+）")
RE_ITEM = re.compile(r"^\d{1,3}[.．、]\s*")
RE_PAREN_ITEM = re.compile(r"^[（(]\d{1,3}[）)]\s*")

#: 行尾内嵌的标题（跟在句号之后，例如「……就诊。 二、三级查房制度」）
RE_INLINE_HEADING = re.compile(
    r"(?<=[。；])[ \t]+(?P<head>"
    r"[一二三四五六七八九十]+、[^。；\n]{1,38}"
    r"|第[一二三四五六七八九十百零〇0-9]+[章节][^。；\n]{1,38}"
    r")[ \t]*$"
)

_CJK = re.compile(r"[一-鿿]")
_SENTENCE_END = "。；：？！"

#: 无句末标点且长度不超过此值的带编号行，按标题处理
_HEADING_MAX_LEN = 40
#: 无句末标点且长度不超过此值、且不带编号的短行，按导航残渣处理
_NAV_MAX_LEN = 8


@dataclass(frozen=True)
class Clause:
    """一个可引用的条款段。"""

    doc_id: str
    index: int
    kind: str  # item | paragraph
    text: str
    start: int
    end: int
    heading_path: Tuple[str, ...] = ()

    @property
    def section(self) -> str:
        """最靠近正文的标题（通常是「三、会诊制度」这类章）。"""
        return self.heading_path[-1] if self.heading_path else ""

    @property
    def locator(self) -> str:
        """人类可读的定位串：标题路径 + 段序。"""
        head = " / ".join(self.heading_path)
        return f"{head} 第{self.index}段" if head else f"第{self.index}段"


@dataclass
class ParsedDocument:
    """一份文档的解析结果。"""

    doc_id: str
    clauses: List[Clause] = field(default_factory=list)
    boilerplate: List[str] = field(default_factory=list)


def _is_boilerplate(line: str) -> bool:
    stripped = line.strip()
    if not stripped:
        return True
    if stripped in _BOILERPLATE_EXACT:
        return True
    if any(pat.match(stripped) for pat in _BOILERPLATE_PATTERNS):
        return True
    # 纯 ASCII 短行（网页控件残留）
    if len(stripped) <= 60 and not _CJK.search(stripped):
        return True
    # 短导航标签：无句末标点、长度小、又没有任何编号标记
    if (
        len(stripped) <= _NAV_MAX_LEN
        and not any(ch in _SENTENCE_END for ch in stripped)
        and not RE_SECTION.match(stripped)
        and not RE_SUBSECTION.match(stripped)
        and not RE_ITEM.match(stripped)
        and not RE_CHAPTER.match(stripped)
        and not RE_ARTICLE.match(stripped)
    ):
        return True
    return False


def _looks_like_heading(line: str) -> bool:
    """带编号的行：不含句末标点才算标题，否则是「编号 + 正文同行」的条目。"""
    return not any(ch in _SENTENCE_END for ch in line) and len(line) <= _HEADING_MAX_LEN


def _classify(line: str) -> str:
    """判定一行是标题、条目还是段落。"""
    if RE_CHAPTER.match(line):
        return "chapter" if _looks_like_heading(line) else "item"
    if RE_ARTICLE.match(line):
        # 条：标题与正文同行，正文就是这一行
        return "article"
    if RE_SECTION.match(line):
        return "section" if _looks_like_heading(line) else "item"
    if RE_SUBSECTION.match(line):
        return "subsection" if _looks_like_heading(line) else "item"
    if RE_ITEM.match(line) or RE_PAREN_ITEM.match(line):
        return "item"
    return "paragraph"


def _split_inline_heading(raw_line: str) -> Tuple[str, str]:
    """拆出行尾内嵌的标题，返回 ``(正文, 标题)``；没有则标题为空串。"""
    match = RE_INLINE_HEADING.search(raw_line)
    if not match:
        return raw_line.strip(), ""
    head = match.group("head").strip()
    body = raw_line[: match.start()].strip()
    return body, head


def parse_document(doc: CorpusDocument) -> ParsedDocument:
    """把一份官方全文切成带字符 offset 的条款段。"""
    parsed = ParsedDocument(doc_id=doc.doc_id)
    headings: List[Tuple[str, str]] = []
    offset = 0
    index = 0

    for raw_line in doc.text.splitlines(keepends=True):
        # 偏移要指向正文真正开始的位置：行首空白不能算进区间
        raw_lead = len(raw_line) - len(raw_line.lstrip())
        line = raw_line.strip()
        line_start = offset + raw_lead
        offset += len(raw_line)

        if not line:
            continue

        body, inline_head = _split_inline_heading(line)
        if body and _is_boilerplate(body):
            parsed.boilerplate.append(body)
            body = ""
        if inline_head:
            headings = [("section", inline_head)]

        if not body:
            continue

        kind = _classify(body)
        if kind in ("chapter", "section"):
            headings = [(kind, body)]
            continue
        if kind == "subsection":
            headings = [h for h in headings if h[0] != "subsection"] + [("subsection", body)]
            continue
        if kind == "article":
            marker = RE_ARTICLE.match(body)
            assert marker is not None
            headings = [h for h in headings if h[0] != "article"] + [("article", marker.group(0))]
            if len(body.strip()) <= len(marker.group(0)):
                # 条款标题单独成行，正文在下一段
                continue

        index += 1
        stripped = body.strip()
        parsed.clauses.append(
            Clause(
                doc_id=doc.doc_id,
                index=index,
                kind="item" if kind == "item" else "paragraph",
                text=stripped,
                start=line_start,
                end=line_start + len(stripped),
                heading_path=tuple(text for _, text in headings),
            )
        )

    return parsed


def parse_corpus(documents: Sequence[CorpusDocument]) -> List[ParsedDocument]:
    """批量解析。"""
    return [parse_document(doc) for doc in documents]


def resolve_offset(doc_text: str, start: int, end: int) -> str:
    """按字符偏移回查原文片段。越界时返回空串（不抛异常，由调用方判定）。"""
    if start < 0 or end > len(doc_text) or start >= end:
        return ""
    return doc_text[start:end]
