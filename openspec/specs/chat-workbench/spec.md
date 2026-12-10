# Chat Workbench Specification

## Purpose

定义员工日常对话工作台的单一清晰功能动线、全量在线可配「通用助手」、重构后的对话底栏、原生 DSH 语音转文字与独立「记录会议」工作台、纯通用办公技能及 `dsh-open` 脚本客户端契约。

## Requirements

### Requirement: Online-Configurable General Assistant and Clean Persona Boundary
The platform SHALL expose a single daily-office assistant (`preset-standard` / `通用助手`) whose display name, avatar, summary, starter prompts, instructions, and default skill/MCP bindings are editable online in `/ops` without container restart or seed overwrites, SHALL keep `preset-cordis` disabled by default, and SHALL NOT fabricate virtual business personas inside the base repository.

#### Scenario: Administrator edits General Assistant starter prompts in Ops
- **WHEN** an administrator updates starter prompts or instructions of `preset-standard` in `/ops` and restarts the platform container
- **THEN** the customized values survive restart without seed overwrite and render starter prompts as aligned capsule chips below the new-chat composer

#### Scenario: Opening a historical session with a retired preset ID
- **WHEN** a user opens an older conversation referencing a retired built-in preset ID
- **THEN** the workbench folds the session cleanly into `preset-standard`（「通用助手」）

### Requirement: Deduplicated Command Palette Navigation
The `Ctrl/Cmd + K` global command palette SHALL normalize slot short names and package names by stem to prevent duplicates and SHALL separate standalone business apps from conversational assistants.

#### Scenario: Mounted business app appears alongside conversational assistants
- **WHEN** an employee opens `Ctrl/Cmd + K` while authorized for standalone business apps
- **THEN** each app appears once in its own section with no duplicate slot/package entries

### Requirement: Chat Composer Tier Selector and Context Strip
The chat composer bar SHALL synchronize visible logical tiers (`enabled && visible_in_chat`) on the left, collapsing selector chrome when only 1 tier is visible and linking `ptc_enabled` variants when multiple tiers exist, and SHALL align the top attachment/context strip with the composer width while hiding skills already active via a selected scenario capsule.

#### Scenario: Single visible logical tier
- **WHEN** only one logical model tier is marked `enabled && visible_in_chat`
- **THEN** the composer collapses redundant dropdown chrome while routing chat through that tier

### Requirement: Responsive Office Scenario Capsules and Overflow Menu
The composer bar SHALL render real built-in office scenario capsules (`帮我写作`, `PPT 生成`, `数据分析`, `记录会议`) and an upward `更多` menu (`文档解析转换`, `引用个人资料库`, `上传大文件至资料库`, `网页操作`, `技能与连接器`, `内网统一认证`) with zero placeholder actions, collapsing overflow capsules into `更多` on narrow viewports.

#### Scenario: Selecting and deselecting an office scenario capsule
- **WHEN** a user clicks `数据分析` in the composer bar
- **THEN** the capsule highlights, mounts `skill-excel-diff` and `skill-chart-report`, updates the placeholder without duplicating those skills in the top strip, and restores general mode on a second click

#### Scenario: Narrow viewport responsive layout
- **WHEN** the workbench viewport narrows in split-screen mode
- **THEN** overflow office scenario capsules automatically move into the upward `更多` popover menu

### Requirement: Native DSH Voice Dictation Reuse
The composer microphone button SHALL exclusively reuse upstream `@deepseek-ai/dsh-experimental-{speech-to-text,api-speech-to-text,client-ui-voice-input}` wired through `dsh-web-speech.mjs` to loopback `127.0.0.1:18935/api/open/v1/speech/v1/audio/transcriptions` and insert transcribed text via Lexical `inputActions.insertText()`.

#### Scenario: Short dictation into chat input
- **WHEN** a user clicks the native microphone button next to the send arrow and completes dictation
- **THEN** the upstream `<Waveform />` control transcribes via `speech_asr` and inserts text at the active Lexical selection without custom DOM microphone widgets

### Requirement: Decoupled Meeting Recorder Workbench
The `记录会议` drawer SHALL operate as a business-agnostic meeting workspace supporting 30-second chunked live recording, audio file upload (`.mp3/.m4a/.wav/.webm`), speaker diarization (`diarize=true`), `.docx` minute generation into personal library for direct Univer editing, and draft insertion or reset.

#### Scenario: Recording or uploading a multi-speaker meeting
- **WHEN** a user records live audio or uploads a meeting file in the `记录会议` drawer
- **THEN** live chunks persist every 30 seconds against accidental loss, diarization invokes `speech_diarize`, and generating minutes writes a `.docx` file to the personal library ready for Univer editing

### Requirement: Pure General Office Skills, dsh-open CLI, and Onboarding UX
The base platform SHALL ship 11 pure general office skills free of vertical business wording, SHALL expose the `dsh-open` CLI with `--json` output across all open gateway subcommands, and SHALL provide a 30-second first-login tour, dismissible announcement banner, and one-click feedback carrying `session_id`.

#### Scenario: Skill invokes platform capability via dsh-open
- **WHEN** an agent skill executes `dsh-open image --input <file> --json` or `dsh-open decide --json`
- **THEN** `dsh-open` calls loopback `http://127.0.0.1:18935/api/open/v1/*` and emits structured JSON or a Fail-Loud non-zero error
