# 能力关系图（自动生成，勿手改）

生成脚本：`tools/gen_capabilities.py`；数据：`mcp_server/capabilities.json`。

```mermaid
graph LR
  subgraph tools
    tool_list_samples["list_samples"]
    tool_assess_exercise["assess_exercise"]
    tool_explain_deviation["explain_deviation"]
    tool_query_criteria["query_criteria"]
    tool_plan_session["plan_session"]
    tool_check_video_capture["check_video_capture"]
    tool_check_image_posture["check_image_posture"]
    tool_dual_report["dual_report"]
    tool_analyze_image["analyze_image"]
    tool_analyze_video["analyze_video"]
    tool_analyze_audio["analyze_audio"]
    tool_knowledge_base_search["knowledge_base_search"]
    tool_record_assessment["record_assessment"]
    tool_subject_history["subject_history"]
  end
  subgraph skills
    skill_S1_intake(["S1_intake"])
    skill_S2_assess_explain(["S2_assess_explain"])
    skill_S3_plan_compare(["S3_plan_compare"])
    skill_S4_followup(["S4_followup"])
    skill_S5_override(["S5_override"])
    skill_S6_capture_check(["S6_capture_check"])
  end
  class Feature["Feature ×17"]
  skill_S1_intake --> tool_list_samples
  skill_S1_intake --> tool_assess_exercise
  skill_S1_intake --> tool_query_criteria
  skill_S2_assess_explain --> tool_assess_exercise
  skill_S2_assess_explain --> tool_query_criteria
  skill_S2_assess_explain --> tool_explain_deviation
  skill_S2_assess_explain --> tool_list_samples
  skill_S3_plan_compare --> tool_plan_session
  skill_S3_plan_compare --> tool_assess_exercise
  skill_S3_plan_compare --> tool_query_criteria
  skill_S4_followup --> tool_list_samples
  skill_S4_followup --> tool_assess_exercise
  skill_S4_followup --> tool_plan_session
  skill_S4_followup --> tool_query_criteria
  skill_S5_override --> tool_assess_exercise
  skill_S5_override --> tool_explain_deviation
  skill_S5_override --> tool_query_criteria
  skill_S6_capture_check --> tool_check_video_capture
  skill_S6_capture_check --> tool_check_image_posture
  skill_S6_capture_check --> tool_list_samples
  skill_S2_assess_explain --> skill_S1_intake
  skill_S3_plan_compare --> skill_S2_assess_explain
  skill_S4_followup --> skill_S2_assess_explain
  skill_S5_override --> skill_S2_assess_explain
  skill_S6_capture_check --> tool_check_video_capture
  tool_dual_report --> tool_check_video_capture
  tool_record_assessment --> tool_assess_exercise
  tool_subject_history --> tool_record_assessment
  skill_S4_followup --> tool_subject_history
```

特征（feature.*）由 `tool.assess_exercise` / `tool.query_criteria` / `tool.explain_deviation` 暴露，全部 `instance_of class.Feature`；逐条清单见 `mcp_server/capabilities.json`。
