# 采集回归基准（golden.json）

对 `capture_mcp` 的判定逻辑做「改了阈值有没有把某条素材的结论改掉」的回归。
每条素材只断言 **verdict + 失败项**，不断言具体数值（数值受编解码、机器差异影响）。

```powershell
# 校验（默认行为，CI 用这个）
python tools\capture_regression.py

# 录制：把当前实现的行为写成新基准
python tools\capture_regression.py --record
```

## 当前基准

- 版本 `1.1`，录制日期见文件里的 `captured_at`
- 12 条素材：通过 11、跳过 1（`vid_reject_uu` 的 `capture_mcp/samples/uu.mp4`
  在任何机器上都不存在，属历史遗留条目，保留是为了留痕）
- `fingerprint` 记录录制时的**阈值指纹**（`capture_core.TH` 的内容哈希）与
  **素材指纹**（8 个素材的大小哈希）。这两项对不上，说明阈值或素材变了，
  基准需要重新评审，而不是直接相信它通过

旧基线另存为 `golden.v1.json`（2026-12-03，版本 1.0），只作对照，不参与校验。

## 2026-12-09 重录说明

重录的原因：`v1.0` 录制时还没有 `blur_frame_ratio`、`crop`、`person` 三项检查，
所以旧基准跑出来是「通过 1 / 不符 5 / 跳过 6」。逐条核对后确认：**这些不符全部是
新增检查项带来的，不是判定逻辑坏了**——每条素材的 verdict 仍是原来的 reject/warn，
只是失败项列表变长了。

重录后有一处语义变化，已确认可以接受：

- `vid_late_entry`（受试者开场后 1/3 才走进画面）：旧基准 `warn`，现在 `reject`。
  原因是 `pose_coverage` 实测 0.667，低于 reject 线 0.85，同时 `blur_frame_ratio`
  0.333 触到 warn 线 0.3。**这个 reject 是对的**：三分之一的时间画面里没有人，
  不能用来做动作评估。这个 case 的本意是守住「中途进画面不崩」这个代码路径，
  现在它同时守住了判定口径。

## 素材从哪来

`capture_mcp/samples/` 里的是随仓库走的合成素材；`media_share/` 下的是本机素材
（`repo/media_share/` 被 gitignore，不进仓库）。本机素材缺了就从部署副本取：

```powershell
foreach ($f in "pose_good.mp4","pose_stand.jpg","selfie_test.jpg","selfie_back_test.jpg") {
  Copy-Item "E:\study\3u\ICT\test\My-Huawei-ICT\media_share\$f" "repo\media_share\$f" -Force
}
```

缺素材的条目不会失败，会记为 SKIP——所以「全过」不等于「全测了」，看结果时要
确认跳过数是 1（只有 `vid_reject_uu`）而不是更多。