"""一次性脚本：给 12 个本体类补「不承载 / 误用后果」两个注解属性。

背景：`tools/asset_quality_card.py` 给 12 个本体类打分时，「风险披露」一律 1 分
（类的 rdfs:comment 只描述类是什么，没写它不是什么），「医学相关性」也偏低
（类的摘要里没有临床语境词）。这不是评分脚本的问题，是本体资产本身缺边界声明。

做法：新增两个 owl:AnnotationProperty（不参与推理，不影响 SHACL）：
  kimore:doesNotCarry       本类明确不表达的内容
  kimore:misuseConsequence  把本类当作它不承载的内容使用时，会产生什么具体错误

跑法：python tools/_annotate_ontology_classes.py [--check]
"""
from __future__ import annotations

import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
TTL = ROOT / "ontology" / "ontology.ttl"

DECLS = """
##############################################################################
# 零、类边界注解（供质量卡与自检引用；不参与推理，不影响 SHACL）
##############################################################################

kimore:doesNotCarry a owl:AnnotationProperty ;
    rdfs:label "不承载"@zh ;
    rdfs:comment "本类明确不表达的内容。用于阻止把本类资源当作它并不具备的能力、结论或权威来使用。"@zh .

kimore:misuseConsequence a owl:AnnotationProperty ;
    rdfs:label "误用后果"@zh ;
    rdfs:comment "把本类资源当作它不承载的内容使用时，产生的具体错误。写具体后果，不写「注意」之类的空话。"@zh .
"""

# (类名, 现有 rdfs:comment 原文, 不承载, 误用后果)
CLASSES = [
    (
        "Exercise",
        "KIMORE 定义的标准化动作（Es1–Es5）。一个动作由一组特征共同刻画，不含评分模型。",
        "不承载评分模型、难度分级与训练处方；同一动作在不同人群间的可比性不由本类保证。",
        "把动作名读成运动处方（「练 Es2 就是练髋」），会让康复计划建立在错误因果上。",
    ),
    (
        "Feature",
        "可从骨架序列稳定算出的度量。特征本身不是结论，只是证据原料。",
        "不承载诊断结论、严重程度分级与因果解释；单个特征的绝对值不能单独作为异常依据。",
        "拿单个特征读数判断「有没有问题」，忽略参照人群与符号约定，会得出反向结论。",
    ),
    (
        "Assessment",
        "对一条录制（或一次实时采集）执行评估流水线的结果，是全部结论的唯一挂载点。",
        "不承载实时性声明、连续监测与疗效判定；一次评估只描述本次录制这一时点。",
        "把单次评估当疗效评价（「练了两周变好了」）是跨时点比较，本类不支持这种结论。",
    ),
    (
        "ReferenceDistribution",
        "某个特征在同类人群中的分布。只能是数据集内相对描述，不是临床常模。",
        "不承载临床常模、诊断切点与人群外推；分布只来自 KIMORE 受试者池，不能推广到其他人群。",
        "把数据集内相对描述当临床常模（「低于正常值」），会对非腰痛人群给出错误判断。",
    ),
    (
        "Deviation",
        "观察值相对参照分布的方向与幅度。不是诊断，不是异常判定。",
        "不承载异常判定、病因推断与治疗优先级；方向与幅度只描述与参照的差异。",
        "把偏离项读成「异常 / 病变」，或据此排治疗优先顺序，越过评估边界进入诊断。",
    ),
    (
        "Evidence",
        "一条可被引用、可被追到出处的判断依据（论文页码 / 代码行 / 数据集统计）。",
        "不承载临床指南的效力等级与专家共识；它只保证可追溯，不保证结论本身正确。",
        "引到论文页码就当权威背书（「研究证明」），把可追溯性误当成有效性。",
    ),
    (
        "Plan",
        "面向下一步的可执行建议。必须显式声明不提供哪些结论类型。",
        "不承载处方剂量、禁忌症筛查与疗效承诺；本类只组织建议，不做医学决策。",
        "把建议当处方直接执行（没有面诊、没有红旗征筛查），存在实际伤害风险。",
    ),
    (
        "Skill",
        "可复用的智能体工作流模板，绑定允许调用的工具集合与版本。",
        "不承载模型能力与医学正确性；技能只编排工具与读取参考文档，不产生读数。",
        "认为「装了技能就有能力」而绕过工具直出数字，产生无出处的结论。",
    ),
    (
        "SignConvention",
        "角度类特征的正负方向定义。缺少该定义的倾角特征不得进入解释文案。",
        "不承载严重程度与临床意义的判断；本类只定义正负方向，不判断方向好坏。",
        "缺符号约定仍解读倾角方向，会把左右侧或上下偏移说反，直接造成事实错误。",
    ),
    (
        "Dataset",
        "评估所用数据的来源与采集方式。必须声明是否为回放、是否可宣称实时性。",
        "不承载实时采集能力的声明与人群泛化；回放数据不能用于宣称实时性。",
        "把回放当实时采集对外宣传，或把几十人样本外推到所有腰痛人群。",
    ),
    (
        "LabelScheme",
        "历史临床评分方案，如 KIMORE 的 cTS / cPO / cCF。",
        "不承载本次动作的表现分；历史评分只作基线参照，不评价当前这次动作做得好不好。",
        "把 cTS / cPO / cCF 当成本次评估得分（「今天 45 分」），混淆了时点与对象。",
    ),
]

TOOL_COMMENT = "可被智能体调用的原子能力，输入输出由冻结契约约束；工具只提供读数，不提供结论。"
TOOL_DOES_NOT_CARRY = "不承载临床判断与推荐；工具返回的是读数与证据，不做诊断，不给方案。"
TOOL_MISUSE = "没有工具出处就写数字（自造帧号、自设阈值），或把工具读数直接当结论输出。"


def build() -> str:
    ttl = TTL.read_text(encoding="utf-8")
    if "kimore:doesNotCarry a owl:AnnotationProperty" in ttl:
        return ttl  # 已注解，幂等

    # 1) 插入两个注解属性声明（放在「一、顶层类」之前）
    anchor = "##############################################################################\n# 一、顶层类"
    assert anchor in ttl, "找不到「一、顶层类」分节标题"
    ttl = ttl.replace(anchor, DECLS.strip() + "\n\n" + anchor, 1)

    # 2) 逐个类补注解
    for name, comment, does_not, misuse in CLASSES:
        pat = re.compile(re.escape(f'    rdfs:comment "{comment}"@zh') + r"\s*([.;])")
        m = pat.search(ttl)
        assert m, f"类 {name} 的 comment 不匹配"
        tail = m.group(1)
        new = (
            f'    rdfs:comment "{comment}"@zh ;\n'
            f'    kimore:doesNotCarry "{does_not}"@zh ;\n'
            f'    kimore:misuseConsequence "{misuse}"@zh {tail}'
        )
        ttl = ttl[: m.start()] + new + ttl[m.end():]

    # 3) Tool 类补 comment 与两条注解
    old_tool = 'kimore:Tool a owl:Class ;\n    rdfs:label "工具"@zh .'
    assert old_tool in ttl, "kimore:Tool 定义不匹配"
    new_tool = (
        'kimore:Tool a owl:Class ;\n'
        f'    rdfs:label "工具"@zh ;\n'
        f'    rdfs:comment "{TOOL_COMMENT}"@zh ;\n'
        f'    kimore:doesNotCarry "{TOOL_DOES_NOT_CARRY}"@zh ;\n'
        f'    kimore:misuseConsequence "{TOOL_MISUSE}"@zh .'
    )
    ttl = ttl.replace(old_tool, new_tool, 1)
    return ttl


def main(argv: list[str]) -> int:
    check = "--check" in argv
    new = build()
    cur = TTL.read_text(encoding="utf-8")
    if check:
        print("up-to-date" if new == cur else "STALE: ontology.ttl 需要补类边界注解")
        return 0 if new == cur else 1
    if new != cur:
        TTL.write_text(new, encoding="utf-8", newline="\n")
        print(f"updated {TTL.relative_to(ROOT)}")
    else:
        print("no change")
    n_does = new.count("kimore:doesNotCarry \"")
    n_mis = new.count("kimore:misuseConsequence \"")
    print(f"doesNotCarry={n_does} misuseConsequence={n_mis} bytes={len(new.encode('utf-8'))}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))