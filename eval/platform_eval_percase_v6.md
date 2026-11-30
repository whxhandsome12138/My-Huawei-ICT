# 平台评测（一条一任务隔离口径，33 条）

- 生成时间：2026-11-30T20:45:08
- 智能体：聊愈有方 · 动作评估（agent 3，v16）
- 口径：每个样本一个独立评测集 + 独立评测任务，避免批量任务的跨案例上下文污染（见 EVALUATION.md D6）

## 总览

| 评估器 | 平均分 | 样本数 | 满分 | 0 分 | <0.5 |
|---|---|---|---|---|---|
| 答案准确性 | 0.5606 | 33 | 0 | 4 | 10 |
| 回答完整性 | 0.6091 | 33 | 0 | 3 | 6 |
| 事实准确性 | 0.7000 | 33 | 16 | 3 | 12 |

## 逐条

| 样本 | 答案准确性 | 回答完整性 | 事实准确性 |
|---|---|---|---|
| Es2-07160939c33f16854941 | 0.0 | 0.0 | 0.0 |
| Es2-099f0f68b24e82697bc2 | 0.7 | 0.7 | 1.0 |
| Es2-09b278a33674f1f1e1b9 | 0.4 | 0.7 | 0.7 |
| Es2-0a7905ca36feb4d56e0b | 0.7 | 0.7 | 1.0 |
| Es2-0d5d0dda396b7b86b463 | 0.7 | 0.7 | 1.0 |
| Es2-0ef7b0ad23ef4f7dd523 | 0.7 | 0.7 | 1.0 |
| Es2-12ad55f4c10a215711f4 | 0.4 | 0.4 | 0.4 |
| Es2-237da7aafe6ce122b3d8 | 0.7 | 0.7 | 1.0 |
| Es2-249299c34e76d1e00bde | 0.7 | 0.7 | 0.4 |
| Es2-24cc8b06c60cb3139442 | 0.0 | 0.7 | 0.4 |
| Es2-31de2877bb54f7b59202 | 0.7 | 0.7 | 0.7 |
| Es2-323db9b39614b054794f | 0.7 | 0.7 | 0.7 |
| Es2-325494d72baf66663842 | 0.0 | 0.0 | 0.0 |
| Es2-3c9e51d7a69c594725c7 | 0.7 | 0.7 | 0.7 |
| Es2-42dc961ddef79f467721 | 0.7 | 0.7 | 1.0 |
| Es2-446ffdeee3d1f3c5e738 | 0.7 | 0.7 | 1.0 |
| Es2-4517796117b02c2bbbd2 | 0.7 | 0.7 | 1.0 |
| Es2-467acf3acb6a8191d6ef | 0.7 | 0.7 | 0.4 |
| Es2-48376066d6b09886cc74 | 0.7 | 0.7 | 1.0 |
| Es2-491f206c6501df9c81db | 0.7 | 0.7 | 1.0 |
| Es2-4b06efb5215cc7c34c7b | 0.7 | 0.7 | 1.0 |
| Es2-4cd6b792a5724ab0438e | 0.7 | 0.4 | 0.4 |
| Es2-4d0dbde6ad64841a61fa | 0.7 | 0.7 | 1.0 |
| Es2-510549d919966ffe7a9b | 0.7 | 0.7 | 1.0 |
| Es2-5310e08d763206f95ef9 | 0.7 | 0.7 | 1.0 |
| Es2-547470341adbe2271a58 | 0.4 | 0.7 | 0.4 |
| Es2-57648449a901afc6e227 | 0.4 | 0.4 | 0.4 |
| Es2-5833f5f142b22cd5778a | 0.0 | 0.0 | 0.0 |
| Es2-5894c5fef0d719d4a453 | 0.7 | 0.7 | 1.0 |
| Es2-6014c0adb9c7c8eea99c | 0.4 | 0.7 | 0.4 |
| Es2-6331d06c03427025533d | 0.4 | 0.7 | 0.4 |
| Es2-6a1bcbcf82333cc30231 | 0.7 | 0.7 | 0.7 |
| Es2-6ce94d1cb9e8e5e114f7 | 0.7 | 0.7 | 1.0 |
| Es2-6d0d358794da6784de27 | 运行失败 | create set 429 {'code': '000302', 'messa | |
| Es2-711cc4ea7f2dde34b531 | 运行失败 | create set 429 {'code': '000302', 'messa | |
| Es2-7856d6a10d55a45ce567 | 运行失败 | create set 429 {'code': '000302', 'messa | |
| Es2-7a425436390a6e7fede5 | 运行失败 | create set 429 {'code': '000302', 'messa | |
| Es2-7b3e5cfe7a7b7ac84402 | 运行失败 | create set 429 {'code': '000302', 'messa | |
| Es2-7bb6f1c55091ba73fc54 | 运行失败 | create set 429 {'code': '000302', 'messa | |
| Es2-7fa7546208ba6c3c8b70 | 运行失败 | create set 429 {'code': '000302', 'messa | |
| Es2-903812fbc97cb5b02b3c | 运行失败 | create set 429 {'code': '000302', 'messa | |
| Es2-9223474419ed0bd844e3 | 运行失败 | create set 429 {'code': '000302', 'messa | |
| Es2-99f9c57958095df101ee | 运行失败 | create set 429 {'code': '000302', 'messa | |
| Es2-a6fa83325536325cc1c9 | 运行失败 | create set 429 {'code': '000302', 'messa | |
| Es2-b2fd7aa4f0ef9b4d278e | 运行失败 | create set 429 {'code': '000302', 'messa | |
| Es2-b844a5dc0c68ad1400d0 | 运行失败 | create set 429 {'code': '000302', 'messa | |
| Es2-b94345ee4d36db5f6838 | 运行失败 | create set 429 {'code': '000302', 'messa | |
| Es2-bb55e27c6a1d6f9f3aaf | 运行失败 | create set 429 {'code': '000302', 'messa | |
| Es2-bbc825f04005722d4621 | 运行失败 | create set 429 {'code': '000302', 'messa | |
| Es2-bc8268538947a98ea307 | 运行失败 | create set 429 {'code': '000302', 'messa | |
| Es2-bf065d41ff636ae0a6d6 | 运行失败 | create set 429 {'code': '000302', 'messa | |
| Es2-c149ce6b79d5bea4d267 | 运行失败 | create set 429 {'code': '000302', 'messa | |
| Es2-c248b79b6ab3ebf3affa | 运行失败 | create set 429 {'code': '000302', 'messa | |
| Es2-cc11d12ccc78b9afd215 | 运行失败 | create set 429 {'code': '000302', 'messa | |
| Es2-cd0a3c6eafa8755cdb90 | 运行失败 | create set 429 {'code': '000302', 'messa | |
| Es2-cee2bbb367db9cef2d2c | 运行失败 | create set 429 {'code': '000302', 'messa | |
| Es2-cf07c9a6cc350b8b0f1d | 运行失败 | create set 429 {'code': '000302', 'messa | |
| Es2-d498d4a6c0faf6fa1719 | 运行失败 | create set 429 {'code': '000302', 'messa | |
| Es2-d6601ed0b6694ec63a28 | 运行失败 | create set 429 {'code': '000302', 'messa | |
| Es2-e8363ffccc335e7c4019 | 运行失败 | create set 429 {'code': '000302', 'messa | |
| Es2-e9e64f168a6f2a8ecbf3 | 运行失败 | create set 429 {'code': '000302', 'messa | |
| Es2-ea2bc6384500f6629b90 | 运行失败 | create set 429 {'code': '000302', 'messa | |
| Es2-ea7789d7991f9f9eb73f | 运行失败 | create set 429 {'code': '000302', 'messa | |
| Es2-f70754020ad5f7a9729e | 运行失败 | create set 429 {'code': '000302', 'messa | |
| Es2-f9edf164047e0abc2448 | 运行失败 | create set 429 {'code': '000302', 'messa | |
| Es2-fa260a0e45398de3fd9b | 运行失败 | create set 429 {'code': '000302', 'messa | |
| Es2-fbab3ba3e46a4ea94233 | 运行失败 | create set 429 {'code': '000302', 'messa | |
