# 17 项特征对照表（Es2 躯干侧倾）

`display_name` 是工具的原文，回答里就用这个，不改写、不缩写。

| feature_id | display_name | 单位 | 证据等级 | 依赖相机竖直轴 | 可报峰值帧 |
|---|---|---|---|---|---|
| torso_tilt_left_peak | 左侧躯干额状面峰值倾角 | degree | 论文实测 | 是 | 是 |
| torso_tilt_right_peak | 右侧躯干额状面峰值倾角 | degree | 论文实测 | 是 | 是 |
| torso_tilt_left_range | 左侧躯干倾角活动范围 | degree | 工程派生 | 否 | 否 |
| torso_tilt_right_range | 右侧躯干倾角活动范围 | degree | 工程派生 | 否 | 否 |
| elbow_angle_left_median | 左肘关节角中位数 | degree | 论文实测 | 否 | 否 |
| elbow_angle_right_median | 右肘关节角中位数 | degree | 论文实测 | 否 | 否 |
| knee_angle_left_median | 左膝关节角中位数 | degree | 论文实测 | 否 | 否 |
| knee_angle_right_median | 右膝关节角中位数 | degree | 论文实测 | 否 | 否 |
| hand_distance_median | 双手间距中位数 | source_length_unit | 论文实测 | 否 | 否 |
| shoulder_distance_median | 双肩间距中位数 | source_length_unit | 论文实测 | 否 | 否 |
| hip_distance_median | 双髋间距中位数 | source_length_unit | 论文实测 | 否 | 否 |
| repetition_count_left | 左侧动作重复次数（峰值计数） | count | 工程派生 | 否 | 否 |
| repetition_count_right | 右侧动作重复次数（峰值计数） | count | 工程派生 | 否 | 否 |
| torso_tilt_left_excursion_up | 左侧躯干倾角上向偏移（相对自身中位） | degree | 工程派生 | 否 | 否 |
| torso_tilt_left_excursion_down | 左侧躯干倾角下向偏移（相对自身中位） | degree | 工程派生 | 否 | 否 |
| torso_tilt_right_excursion_up | 右侧躯干倾角上向偏移（相对自身中位） | degree | 工程派生 | 否 | 否 |
| torso_tilt_right_excursion_down | 右侧躯干倾角下向偏移（相对自身中位） | degree | 工程派生 | 否 | 否 |

## 三组要分清的概念

- **峰值倾角**（`*_peak`）：整段记录里躯干侧倾的最大值，依赖相机竖直轴，只能相对比较。
- **活动范围**（`*_range`）：峰值减谷值，是相对量，不依赖竖直轴，跨记录比较更稳。
- **上下向偏移**（`*_excursion_up/down`）：相对该受试者自身中位的偏离，同样不依赖竖直轴。

## 单位口径

- `degree`：角度。回答里写"26.5°"。
- `source_length_unit`：原始数据的长度单位（Kinect 骨架坐标），不是厘米也不是米，回答里不要换算。
- `count`：次数。

## 回答里怎么用这张表

- 用户问"这个特征是什么" → 用 `display_name` + 一句话解释 + 单位，不展开论文。
- 用户问"是不是论文里的指标" → 看"证据等级"列：论文实测可以这么说，工程派生的要说明"这是我们在论文特征基础上派生的量"。
- 用户问"为什么不能直接比绝对值" → 看"依赖相机竖直轴"列：标"是"的只能相对比较。
