# 反馈飞轮数据集 v1

由 `tools/build_dataset_v1.py` 从 67 段真实评测、本体修正与版本演进记录生成。
说明见 `datasheet.md`，指纹见 `MANIFEST.json`。

```powershell
python tools/build_dataset_v1.py            # 重新生成
python tools/build_dataset_v1.py --check     # 校验是否过期
```

**不要把它当训练集**：它记录读数与被判语，用来做回归、审计与阈值标定。
