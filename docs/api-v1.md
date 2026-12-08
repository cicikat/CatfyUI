# /api/v1 领域接口契约（M02 起，增量）

同一服务、同一 `studio.sqlite`。旧 `/api/state`、`/api/assets`、`/api/enqueue`、`/api/batch/*`、`/api/agent/*`、`/media/*` 保持兼容。

错误格式：`{"error": "...", "code": "<code>"}`，code ∈ validation(400) / file_missing(404) / revision_conflict(409) / dependency_exists(409)。

| 方法与路径 | 说明 |
|---|---|
| GET `/api/v1/projects` | 项目列表（含种子：dream-archive、liquid-moonlight、archive 历史归档） |
| POST `/api/v1/projects` | `{name, slug?, brief?}` 新建项目 |
| GET `/api/v1/references?project_id=&q=&tag=` | 参考列表（项目过滤、文本搜索、标签过滤） |
| POST `/api/v1/references/upload?name=&project_id=&learn_what=&category=&tags=&palette=&source_url=&creator=&rights_status=` | 原始图片字节上传：内容 sha256 去重存 `data/objects/`，登记 blob/asset/version/reference；同字节不重复落盘 |
| POST `/api/v1/references/url` | URL-only 参考（不伪造文件，version 为空） |
| POST `/api/v1/references/update` | `{id, revision, fields}` 带 revision 更新，冲突 409；learn_what 非空自动转已确认 |
| POST `/api/v1/references/delete` | `{id}`；被组件引用的参考删除返回 dependency_exists |
| GET `/media/blob/{blob_id}` | 按 blob ID 读托管/关联文件（支持 Range，同旧媒体服务） |
| GET `/api/v1/components?kind=` / GET `/api/v1/components/{id}` | 公共审美组件及当前版本 |
| POST `/api/v1/components` | `{kind, name, content, source_reference_ids[]}` 提炼组件（版本 1） |
| POST `/api/v1/components/version` | `{component_id, content, source_reference_ids?, note?}` 新增不可变版本 |
| GET `/api/v1/styles?project_id=` / GET `/api/v1/styles/{id}` | 风格圣经版本（fields/field_sources/resolved 快照） |
| POST `/api/v1/styles` | `{project_id, fields, note?}` 保存不可变新版本；字段 spec：`{value}` 覆盖 / `{component_version_id}` 引用 / `{cleared:true}` 显式清空；旧键 `type` 映射 `typography` |
| GET `/api/v1/styles/diff?from=&to=` | 两版本 resolved 差异（升级预览） |
| GET `/api/v1/prompts?project_id=` / GET `/api/v1/prompts/{id}` | 提示词版本历史（不可变） |
| POST `/api/v1/prompts/compile` | `{project_id, purpose(kv/h3/wan/3d/flat), subject, selected_fields?, overrides?, style_version_id?}` 单一服务端编译器，落库并返回同一结果；3d 模板显式忽略 lens 并给 warning |
| POST `/api/enqueue`（旧） | 新增可选 `project_id / prompt_version_id / shot_id / experiment_case_id`，入队后写入 jobs 关联列；Worker 完成时幂等登记 asset_version（输出文件只链接不复制，登记失败写 `registration-error.log` 不伪装成功） |

领域实现：`studio_domain.py`（迁移版本 1–3，`schema_migrations` 表；jobs 仅新增可空列，旧代码可打开迁移后 DB）。
