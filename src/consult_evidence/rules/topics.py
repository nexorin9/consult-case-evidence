"""制度要件清单：每条要件都写清出处（文号 + 条款位置 + 原文摘录）。

这一层是**人工按官方条款拆解**的，不是模型生成的，也不是本产品自己拍脑袋定的：
每条要件的 ``source_quote`` 都是原文逐字摘录，判定时按要素逐个核对，
因此「为什么这条算依据、那条不算」可以回到原文复核。

判定口径（与 spec.md「证据条目字段结构」一致）：

- 一条条款要成为某要件的**依据**，必须同时满足：命中该要件的全部必备要素，
  且不命中任何排除要素；
- 命中主题锚点但要素不全 → ``adjacent``（同主题但非依据），提示人别拿错条；
- 连主题锚点都没命中 → ``not_relevant``。

新增要件的规矩：先在 ``domain/`` 里找到原文，把摘录写进 ``source_quote``，
再拆要素；没有原文摘录的要件不允许进这张表。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Tuple


@dataclass(frozen=True)
class Element:
    """要件的一个必备要素。``any_of`` 里的词命中任意一个即算该要素满足。"""

    key: str
    label: str
    any_of: Tuple[str, ...]


@dataclass(frozen=True)
class Exclude:
    """排除项：命中即不得作为该要件的依据（范围不符、口径不同）。"""

    key: str
    label: str
    any_of: Tuple[str, ...]


@dataclass(frozen=True)
class Topic:
    """一条制度要件（会诊组织岗日常要核对的口径）。"""

    id: str
    name: str
    anchor: Tuple[str, ...]
    elements: Tuple[Element, ...]
    excludes: Tuple[Exclude, ...]
    source_doc_no: str
    source_doc_id: str
    source_locator: str
    source_quote: str
    note: str = ""

    @property
    def query_terms(self) -> Tuple[str, ...]:
        """检索用词：锚点 + 各要素的候选词（取前两个，够召回也不至于太散）。"""
        terms: list[str] = list(self.anchor)
        for element in self.elements:
            terms.extend(element.any_of[:2])
        return tuple(dict.fromkeys(terms))

    @property
    def citation(self) -> str:
        return f"{self.source_doc_no} {self.source_locator}"


TOPICS: Tuple[Topic, ...] = (
    Topic(
        id="consult_time_limit",
        name="会诊时限",
        anchor=("会诊",),
        elements=(
            Element("subject", "会诊行为", ("会诊",)),
            Element("deadline", "时限数值", ("10分钟", "24小时", "分钟内", "小时内")),
            Element("scene", "机构内或普通/急会诊", ("机构内", "普通会诊", "急会诊")),
        ),
        excludes=(Exclude("out_of_institution", "机构外会诊", ("机构外",)),),
        source_doc_no="国卫医发〔2018〕8号",
        source_doc_id="core_systems_18",
        source_locator="三、会诊制度（二）基本要求 第2项",
        source_quote=(
            "2.按病情紧急程度，会诊分为急会诊和普通会诊。机构内急会诊应当在会诊请求发出后10分钟内到位，"
            "普通会诊应当在会诊发出后24小时内完成。"
        ),
        note="急会诊 10 分钟、普通会诊 24 小时，是会诊组织岗排期时最常被问到的两个数字。",
    ),
    Topic(
        id="consult_organizer",
        name="会诊组织主体",
        anchor=("会诊",),
        elements=(
            Element("subject", "会诊行为", ("会诊",)),
            Element("organizer", "组织主体", ("医疗管理部门", "组织")),
        ),
        excludes=(),
        source_doc_no="国卫医发〔2018〕8号",
        source_doc_id="core_systems_18",
        source_locator="三、会诊制度（二）基本要求 第1项",
        source_quote=(
            "1.按会诊范围，会诊分为机构内会诊和机构外会诊。机构内多学科会诊应当由医疗管理部门组织。"
        ),
        note="谁组织会诊：机构内多学科会诊由医疗管理部门（医务科）组织，不是临床科室自己发起。",
    ),
    Topic(
        id="consult_form",
        name="会诊单格式与填写规范",
        anchor=("会诊",),
        elements=(
            Element("form", "会诊单载体", ("会诊单",)),
            Element("format", "格式或填写规范", ("格式", "填写规范", "统一")),
        ),
        excludes=(),
        source_doc_no="国卫医发〔2018〕8号",
        source_doc_id="core_systems_18",
        source_locator="三、会诊制度（二）基本要求 第3项",
        source_quote="3.医疗机构应当统一会诊单格式及填写规范，明确各类会诊的具体流程。",
        note="会诊单是统一格式的：附件里的证据要按本院会诊单字段填，不能自造格式。",
    ),
    Topic(
        id="consult_record",
        name="会诊情况与意见的记录去向",
        anchor=("会诊",),
        elements=(
            Element("carrier", "记录载体", ("会诊单", "病程")),
            Element("record", "记录动作", ("记录", "记载")),
        ),
        excludes=(),
        source_doc_no="国卫医发〔2018〕8号",
        source_doc_id="core_systems_18",
        source_locator="三、会诊制度（二）基本要求 第4项",
        source_quote=(
            "4.原则上，会诊请求人员应当陪同完成会诊，会诊情况应当在会诊单中记录。"
            "会诊意见的处置情况应当在病程中记录。"
        ),
        note="会诊情况进会诊单、会诊意见处置进病程——两处去向不同，附件别只贴一处。",
    ),
    Topic(
        id="consult_out_of_institution",
        name="机构外会诊的外部规定",
        anchor=("会诊",),
        elements=(
            Element("scope", "机构外范围", ("机构外",)),
            Element("rule", "外部规定", ("国家有关规定", "有关规定", "遵照")),
        ),
        excludes=(),
        source_doc_no="国卫医发〔2018〕8号",
        source_doc_id="core_systems_18",
        source_locator="三、会诊制度（二）基本要求 第5项",
        source_quote="5.前往或邀请机构外会诊，应当严格遵照国家有关规定执行。",
        note="机构外会诊要「遵照国家有关规定」，院内自定流程不能替代。",
    ),
    Topic(
        id="critical_value_report",
        name="危急值报告与告知流程",
        anchor=("危急值",),
        elements=(
            Element("report", "报告或报出动作", ("报告", "报出", "复核")),
        ),
        excludes=(),
        source_doc_no="国卫医发〔2018〕8号",
        source_doc_id="core_systems_18",
        source_locator="十、危急值报告制度（二）基本要求 第1项",
        source_quote=(
            "1.医疗机构应当分别建立住院和门急诊患者危急值报告具体管理流程和记录规范，"
            "确保危急值信息准确，传递及时，信息传递各环节无缝衔接且可追溯。"
        ),
        note="会诊材料里如果涉及危急值，要能指到危急值报告流程，而不是只写「已上报」。",
    ),
    Topic(
        id="pre_op_consult",
        name="术前讨论与相关科室参与",
        anchor=("术前讨论",),
        elements=(
            Element("related", "相关科室参与", ("邀请相关科室", "相关科室参与", "邀请")),
        ),
        excludes=(),
        source_doc_no="国卫医发〔2018〕8号",
        source_doc_id="core_systems_18",
        source_locator="八、术前讨论制度（二）基本要求 第2项",
        source_quote=(
            "2.术前讨论的范围包括手术组讨论、医师团队讨论、病区内讨论和全科讨论。…"
            "患者手术涉及多学科或存在可能影响手术的合并症的，应当邀请相关科室参与讨论，"
            "或事先完成相关学科的会诊。"
        ),
        note="「相关科室参与讨论」与「事先完成会诊」是两条路，前者不能替代后者。",
    ),
    Topic(
        id="special_antibiotic_consult",
        name="特殊使用级抗菌药物会诊专家库",
        anchor=("抗菌药物",),
        elements=(
            Element("level", "特殊使用级", ("特殊使用级",)),
            Element("pool", "会诊专家库", ("会诊专家库", "专家库")),
        ),
        excludes=(),
        source_doc_no="国卫医发〔2018〕8号",
        source_doc_id="core_systems_18",
        source_locator="十七、抗菌药物分级管理制度（二）基本要求 第3项",
        source_quote=(
            "3.医疗机构应当建立全院特殊使用级抗菌药物会诊专家库，"
            "按照规定规范特殊使用级抗菌药物使用流程。"
        ),
        note="特殊使用级抗菌药物要请专家库会诊，和普通会诊不是一回事。",
    ),
    Topic(
        id="rx_review",
        name="处方审核主体",
        anchor=("处方",),
        elements=(
            Element("reviewer", "审核主体", ("药师", "药学专业技术人员")),
            Element("action", "审核动作", ("审核",)),
        ),
        excludes=(),
        source_doc_no="国卫办医发〔2018〕14号",
        source_doc_id="rx_review_spec_full",
        source_locator="第二章基本要求 第二条",
        source_quote=(
            "第二条 处方审核是指药学专业技术人员运用专业知识与实践技能，"
            "根据相关法律法规、规章制度与技术规范等，对医师在诊疗活动中为患者开具的处方，"
            "进行合法性、规范性和适宜性审核，并作出是否同意调配发药决定的药学技术服务。"
        ),
        note="会诊用药的处方同样要过药师审核，附材料时不能漏这一环。",
    ),
    Topic(
        id="smart_review_defense",
        name="智能审核的事前事中事后防线",
        anchor=("智能审核",),
        elements=(
            Element("stages", "三道防线口径", ("事前提醒", "事中审核", "事后监控", "事中预警")),
        ),
        excludes=(),
        source_doc_no="国新办医保基金常态化监管吹风会实录",
        source_doc_id="smart_review_briefing",
        source_locator="智能监控常态化部署段",
        source_quote=(
            "一是推进智能监控做实做细。…结合大数据应用试点工作，"
            "构建事前提醒、事中预警、事后监控的全流程监督管理的基金安全技术防线。"
        ),
        note="医保费用被智能审核拦下时，事后自查要按事前/事中/事后三段找原因。",
    ),
    Topic(
        id="critical_value_notify",
        name="危急值通知到人",
        anchor=("危急值",),
        elements=(
            Element("notify", "通知动作", ("通知", "接收")),
        ),
        excludes=(),
        source_doc_no="国卫医发〔2018〕8号",
        source_doc_id="core_systems_18",
        source_locator="十四、危急值报告制度（二）基本要求 第5项",
        source_quote=(
            "5.临床科室任何接收到危急值信息的人员应当准确记录、复读、确认危急值结果，"
            "并立即通知相关医师。"
        ),
        note="危急值不能只到系统里，必须通知到人；材料里要能指到通知环节。",
    ),
    Topic(
        id="critical_value_check",
        name="危急值双人核对",
        anchor=("危急值",),
        elements=(
            Element("check", "核对动作", ("核对",)),
        ),
        excludes=(),
        source_doc_no="国卫医发〔2018〕8号",
        source_doc_id="core_systems_18",
        source_locator="十四、危急值报告制度（二）基本要求 第3项",
        source_quote=(
            "3.出现危急值时，出具检查、检验结果报告的部门报出前，应当双人核对并签字确认，"
            "夜间或紧急情况下可单人双次核对。"
        ),
        note="危急值报出前要双人核对并签字——「已报出」不等于「已核对」。",
    ),
    Topic(
        id="antibiotic_graded_catalog",
        name="抗菌药物分级目录与医师处方权限",
        anchor=("抗菌药物",),
        elements=(
            Element("catalog", "分级目录或处方权限", ("分级管理目录", "处方权限")),
        ),
        excludes=(),
        source_doc_no="国卫医发〔2018〕8号",
        source_doc_id="core_systems_18",
        source_locator="十六、抗菌药物分级管理制度（二）基本要求 第2项",
        source_quote=(
            "2.医疗机构应当严格按照有关规定建立本机构抗菌药物分级管理目录和医师抗菌药物处方权限，"
            "并定期调整。"
        ),
        note="分级目录与处方权限是院内的两个抓手，与「专家库会诊」不是一回事。",
    ),
    Topic(
        id="narcotic_prescription_register",
        name="麻精处方专册登记与保存年限",
        anchor=("麻醉药品",),
        elements=(
            Element("register", "专册登记或保存", ("专册登记", "保存")),
        ),
        excludes=(),
        source_doc_no="国务院令第442号(2024年797号令修订)",
        source_doc_id="narcotic_reg_442",
        source_locator="第四十一条",
        source_quote=(
            "医疗机构应当对麻醉药品和精神药品处方进行专册登记，加强管理。"
            "麻醉药品处方至少保存3年，精神药品处方至少保存2年。"
        ),
        note="麻精处方要专册登记并按年限保存，调阅会诊材料时是硬要求。",
    ),
    Topic(
        id="flight_check_unannounced",
        name="飞行检查不预先告知",
        anchor=("飞行检查",),
        elements=(
            Element("manner", "检查方式", ("不预先告知", "现场检查")),
        ),
        excludes=(),
        source_doc_no="国家医疗保障局令第6号",
        source_doc_id="flycheck_mgmt_2023",
        source_locator="第一章 总则 第二条",
        source_quote=(
            "第二条 本办法所称医疗保障基金飞行检查（以下简称飞行检查），是指国家和省级医疗保障行政部门"
            "组织实施的，对定点医药机构、医保经办机构、承办医保业务的其他机构等被检查对象"
            "不预先告知的现场监督检查。"
        ),
        note="飞检是不预先告知的现场检查，不能提前准备材料——与常规检查口径不同。",
    ),
    Topic(
        id="record_timing",
        name="病历书写时限（细项）",
        anchor=("病历书写",),
        elements=(
            Element("subject", "病历书写", ("病历书写",)),
            Element("hours", "具体时限数值", ("8小时", "24小时", "48小时")),
        ),
        excludes=(),
        source_doc_no="卫医政发〔2010〕11号",
        source_doc_id="mr_writing_spec_2010",
        source_locator="病历书写基本规范 书写时限条款",
        source_quote="（本轮语料中该文件抓取时编码损坏，未收录；时限数值待人工补录）",
        note=(
            "负样本来源：卫医政发〔2010〕11号《病历书写基本规范》的 .txt 在抓取阶段编码已损坏，"
            "语料装载时被跳过，因此本要件在本轮语料里判不出依据——这是「应判不出」的真实场景，"
            "不是造出来的。"
        ),
    ),
)

TOPICS_BY_ID: Dict[str, Topic] = {topic.id: topic for topic in TOPICS}


def get_topic(topic_id: str) -> Topic:
    """按 id 取要件；不认识就报错并列出可用 id。"""
    topic = TOPICS_BY_ID.get(topic_id)
    if topic is None:
        raise KeyError(f"未知的制度要件 id：{topic_id!r}；可用：{'、'.join(sorted(TOPICS_BY_ID))}")
    return topic
