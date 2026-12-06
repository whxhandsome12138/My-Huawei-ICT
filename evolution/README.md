# evolution/ — 进化日志与回滚点

```
evolution/
├── evolution_log.jsonl      # 只追加：每次改动一行（schema 见下）
└── snapshots/
    ├── EV-0014/             # 工具自测快照
    └── EV-0015/             # v71 线上基线（31 文件 / 197 KB）→ 后续改动的回滚锚点
        └── meta.json
```

完整方法见 [`../docs/EVOLUTION.md`](../docs/EVOLUTION.md)。这里只列命令与字段。

## 命令

```bash
python tools/evolution_log.py list [--limit 20] [--scope prompt] [--json]
python tools/evolution_log.py show EV-0007
python tools/evolution_log.py snapshot --scope prompt --target agent/system-prompt.md \
    --note "v72：要改什么" --files agent/system-prompt.md --version 71
python tools/evolution_log.py verdict EV-0016 --verdict retain --reason "..." \
    --evidence sum_before=2.6769 sum_after=2.7169
python tools/evolution_log.py restore EV-0015            # 预览
python tools/evolution_log.py restore EV-0015 --apply    # 覆盖
python tools/evolution_log.py --check                    # CI：schema / id / 哈希 / 回退字段
```

## 字段

| 字段 | 说明 |
|---|---|
| `id` | `EV-0001` 起，递增；`--check` 会抓跳号与重复 |
| `ts` | ISO 时间，带时区 |
| `scope` | `prompt` / `skill` / `reference` / `context_profile` / `thresholds` / `ontology` / `capabilities` / `mcp_tool` / `eval_label` / `deploy` / `baseline` |
| `target` | 改动对象 |
| `change` | 一句话（可当 changelog 读） |
| `evidence` | 数字或检查结果；已裁决条目必须有 |
| `verdict` | `pending` / `retain` / `rollback` / `inconclusive` |
| `reason` | 裁决理由；负结果写机制，不写「效果不好」 |
| `rollback_to` | `rollback` 必填 |
| `snapshot` | 快照目录，有才能 `restore` |
| `versions` | `nexent_agent_version` + `commit` |

## 三条规矩

1. **改动前建快照**，不是改动后。没有快照的改动只能靠版本号回滚。
2. **`inconclusive` 不算证据**：评测本身坏了（判分器不可用、上游 401）就记 `inconclusive`，别记成 `rollback`。
3. **文件恢复 ≠ 线上生效**：提示词重发（`link_subagents.py --base-version`）、技能上传（`upload_skills.py`）之后才算回滚完成。