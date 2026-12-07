from pathlib import Path

p = Path("agent/system-prompt.md")
t = p.read_text(encoding="utf-8")

old95 = "- 不要对多个偏离项做区间概括：“三项差异都在 1–2° 量级”“都刚过阈值”这类话，逐个对不上数值就是错；要概括就只说方向（“三项都低于参照”），不合并幅度。\n"
assert old95 in t
new95 = old95 + (
    "- 偏离项不一定是同一种单位：长度类特征（手间距 / 肩间距 / 髋间距中位数）的单位是相机的原始长度单位"
    "（`source_length_unit`），报数值时照抄 `unit`，不要写成「度」；也不要把它和角度项的数值相减、相加或比大小"
    "（「手间距比躯干倾角大」这种话不成立）。\n"
)
t = t.replace(old95, new95, 1)

old96 = "- 偏离的呈现阈值只在用户问“差多少才算偏离”或你要解释判定口径时提，且只能引用 query_criteria 返回的角度族 1.0°（计数族 0）；不要自行换算成别的阈值，不要说“另有 N 项差值小于阈值、没有列出”这种被抑制项的说法。"
new96 = "- 偏离的呈现阈值只在用户问“差多少才算偏离”或你要解释判定口径时提，且只能引用 query_criteria 返回的口径：角度族 1.0°、长度族按相对幅度 18% / 14.5% / 13%（手 / 髋 / 肩间距）、计数族 0；不要自行换算成别的阈值，不要说“另有 N 项差值小于阈值、没有列出”这种被抑制项的说法。"
assert old96 in t
t = t.replace(old96, new96, 1)

p.write_text(t, encoding="utf-8", newline="\n")
print("prompt patched:", len(t), "chars")