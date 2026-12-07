from pathlib import Path

p = Path("mcp_server/selfcheck.py")
t = p.read_text(encoding="utf-8")

anchor = '''            await ck.check("B 工具", "相对阈值按 |Δ|/参照 判定（5% 挡下 / 30% 留下）", t_relative_threshold)
'''
assert anchor in t

new = anchor + '''
            async def t_family_quota() -> tuple[bool, str]:
                # 按族配额选点：长度族在 criteria 顺序里排在角度族之后，没有配额时永远进不了前 3。
                # Es2-099f0f68b24e82697bc2 的手间距相对差 23.8%（> 18%），启用配额后必须出现在偏离项里。
                env = await call("assess_exercise", {"sample_id": "Es2-099f0f68b24e82697bc2"})
                d = env["data"]
                fids = [x["feature_id"] for x in (d.get("deviations") or [])]
                rule = d.get("deviation_rule") or {}
                fams = {("length" if f.startswith(("hand_distance", "shoulder_distance", "hip_distance")) else "angle")
                        for f in fids}
                ok = (
                    len(fids) == 3
                    and "hand_distance_median" in fids
                    and fams == {"angle", "length"}
                    and str(rule.get("selection") or "").startswith("family_quota")
                    and sum(1 for f in fids if f.startswith(("hand_distance", "shoulder_distance", "hip_distance"))) == 1
                )
                return ok, f"devs={fids} selection={rule.get('selection')}"

            await ck.check("B 工具", "按族配额选点（角度 2 + 长度 1，长度族不再被顺序挤掉）", t_family_quota)

            async def t_explain_length_family() -> tuple[bool, str]:
                # 长度族进入偏离项之后，explain_deviation 必须能给它的证据（此前一律回「证据里没有该特征」）。
                env = await call("explain_deviation",
                                 {"sample_id": "Es2-099f0f68b24e82697bc2", "feature_id": "hand_distance_median"})
                d = env["data"]
                ev = d.get("evidence") or []
                ok = bool(ev) and any(x.get("feature_id") == "hand_distance_median" for x in ev)
                return ok, f"evidence={len(ev)}"

            await ck.check("B 工具", "长度族偏离可被 explain_deviation 解释（不再一律「证据里没有」）",
                           t_explain_length_family)
'''
t = t.replace(anchor, new, 1)
p.write_text(t, encoding="utf-8", newline="\n")
print("selfcheck patched")