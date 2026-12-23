# 在 Nexent 迁移 RareEvo
1. 在目标租户中创建可用的 deepseek-chat 模型，显示名 RareEvo DeepSeek Chat。原环境模型编号 4，上下文 131072，最大输出 8192。模型凭证由平台保管。按 mcp/README.md 接入三个服务并扫描工具。
2. 复制 rareevo_agent.json。它由 Nexent 的 export_agent_dict_for_repository_impl 读取版本 1 生成。网页导出因 provide_run_summary 为 null 校验失败，仅在导出进程中按 false 处理。租户替换为 target-tenant，服务主机替换为 mcp-host。将两者改为目标租户标识和平台能访问的地址。agent_info 的键 4 表示源智能体，与模型编号分属不同对象。
3. 在智能体管理页面导入此 JSON，按平台提示重新选择模型并检查五项工具。若版本不兼容，可新建单主智能体，复制 prompt.txt，按 tool_settings.json 核对各项配置。启用上下文管理，关闭长期记忆，最大 8 步，不挂载子智能体或 Skill。导入后重新发布。导出文件已通过服务器 Nexent 的 ExportAndImportDataFormat 校验，并核对源提示词与工具名，未在另一租户做导入验收。
4. 工作台使用 single_agent_chat。选中标准层、文献层、业务层，将当前环境可见的库 ID 传给 aidp_search 的 kds_list。会话选库不随智能体文件迁移。先核对“戈谢病 脾大 血小板减少”，检查 std-CN-RD-031 的段落和 ev:HPOA 锚点。服务端可能按当前可见范围检索，核查工具回执后再描述本轮用库范围。
