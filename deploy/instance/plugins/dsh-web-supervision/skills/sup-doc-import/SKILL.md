---
name: sup-doc-import
description: 把督办专责上传的纪要/报告/批示件或 Excel 台账识别成候选任务表。Use when 督办面板出现待处理的导入会话（sup_imports status=pending），或用户让你"识别台账/纪要里的督办任务"。只读规整结果、提交候选表；确认入库由专责在页面完成。
---

# 督办任务识别（S11/S12）

## 数据通道（实例会话即可，无需平台登录）

- 列表：`GET api/dsh-web-supervision/imports`
- 读一次导入：`GET api/dsh-web-supervision/import?id=<import_id>`
  返回 `{id, kind, status, normalized, candidates}`：
  - `kind=sheet`：`normalized` 是 `[{sheet, headers, rows}]`，已规整
    （合并回填、标题行已跳过、隐藏列已去掉、日期已转 ISO、进度已转百分数）
  - `kind=doc`：`normalized` 是 `{kind:'doc', text}`，MarkItDown 转的纯文本
- 交候选：`POST api/dsh-web-supervision/import?id=<import_id>` body
  `{"candidates": [...]}`，可整表替换

## 候选字段

每条 `{title, dept_names, assist_names?, deadline, status?, assign_date?, classify?, extra?, progress?}`：

- `title`：任务内容（必填）
- `dept_names`：责任部门名数组，必须精确匹配平台部门名；
  台账一格写多个部门的拆成多个名字（会建多条责任线）
- `assist_names`：配合部门名数组，同样精确匹配平台部门名；
  没有配合部门就省略
- `deadline`：完成时限 ISO 日期（必填）
- `status`：完成状态（推进中/已完成/延期/滞后），默认推进中
- `assign_date`：交办时间（文件识别时给出；台账没有就用上传日）
- `progress`：台账已有的最近一期进展 `{report_status,
  progress_note, progress_pct, delay_note}`，没有就省略
- `classify`：按类别 `config.levels` 顺序的分类值（"按部门"级
  不用填，平台自动写）

## 原则

- 识别是建议不是入库：交完候选表即停，专责在页面增删改后
  自己确认。
- 拿不准的字段宁可留空，不编部门名——不认识的部门名会让
  整单确认失败。
- 纪要/批示件：每条议定事项一行；交办时间取文件日期或文中
  "X月X日"；责任部门写文中明确点到的。
