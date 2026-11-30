---
name: ChatGPT 文件夹设置
description: 面向新手的原生 Mac 文件夹选择与保存工具
typography:
  title:
    fontFamily: "-apple-system"
    fontSize: "24pt"
    fontWeight: 600
  heading:
    fontFamily: "-apple-system"
    fontSize: "14pt"
    fontWeight: 500
  body:
    fontFamily: "-apple-system"
    fontSize: "13pt"
    fontWeight: 400
  status:
    fontFamily: "-apple-system"
    fontSize: "13pt"
    fontWeight: 500
  note:
    fontFamily: "-apple-system"
    fontSize: "12pt"
    fontWeight: 400
rounded:
  folder-list: "8pt"
spacing:
  window: "24pt"
  group: "16pt"
  controls: "12pt"
  row-content: "5pt"
  row-vertical: "8pt"
components:
  folder-list:
    rounded: "{rounded.folder-list}"
  path-sheet:
    padding: "{spacing.window}"
    width: "500pt"
---

# Design System: ChatGPT 文件夹设置

## Overview

**Creative North Star: "看得懂的文件夹设置"**

用户不需要了解连接原理。主界面围绕选择文件夹和明确保存组织，只保留当前任务需要的动作；技术诊断通过“更多选项”渐进展示。继续采用原生 macOS 系统字体、语义颜色、列表、按钮和文件夹选择器。

本文件记录 `apps/shared/FolderUI.swift 与各应用的 App.swift` 的实际实现。尺寸为 macOS 逻辑点，不是网页像素。

## Colors

使用 `NSColor.windowBackgroundColor`、`textBackgroundColor` 和 `separatorColor` 随系统外观变化。文件夹图标用 `Color.accentColor`，主要动作使用原生 `.borderedProminent`。普通文字用主前景或 `.secondary`；正常连接为绿色，未保存为橙色，失败为红色，并都有文字说明。没有固定品牌色或虚构 CSS 色阶。

## Typography

主界面使用24/14/13/12pt四档系统字号；窗口主标题 semibold，文件夹名称与状态 medium，其他文字 regular。高级手动输入 sheet 单独使用22pt标题。主界面不显示项目 ID，不允许直接编辑文件夹显示名称；完整位置通过提示与复制菜单保留。

## Layout

默认740×620，最小内容660×540；已有窗口尺寸由 macOS 记忆保留。24pt外距，16pt组间距。依次为简短任务标题、文件夹列表、分享范围提示、主要操作、简单连接状态、首次接入提示、默认关闭的更多选项及反馈。

列表最小高度140pt并内部滚动。状态检查不与主要保存操作争夺注意力。无网页侧栏、断点、营销头图或装饰图片。

## Elevation & Depth

列表仅以语义背景和半点边框区分，不设手工阴影。系统选择器、sheet、警告框使用 macOS 自有层级。

## Shapes

列表为8pt圆角，关闭斑马纹。按钮和字段保留系统外形，主要按钮使用 large 控件尺寸。移除动作是独立的原生 AppKit 文字按钮，保留清楚的鼠标、键盘和辅助访问操作。

## Components

- **文件夹列表：** 文件夹图标、显示名称和简化的位置；右侧文字“移除”。移除不会删除文件，保存前只是草稿。
- **主要操作：** 无选择时“选择文件夹”；有改动时“保存并连接”；暂停时“开始连接”；清空时“保存更改”。每个状态只有一个主要动作，支持⌘S。
- **更多选项：** 默认折叠，包含输入文件夹位置、重新检查、程序运行/准备完成/服务通信检查及详细错误复制。
- **连接反馈：** 使用“本机连接正常”“正在连接…”或“读取已暂停”，运行时可“暂停读取”。不把本机连接当作普通 Chat 已验收。
- **错误：** 主界面显示日常语言和下一步；内部原因只在更多选项中展示。保存已成功时不能称整个设置未保存。
- **退出：** 未保存时显示明确的放弃/继续选择；放弃后不重复确认。连接运行时关窗口仍保留连接，这一行为可在更多选项中查阅。

## Do's and Don'ts

- **Do** 让用户只靠选择文件夹和保存完成日常设置。
- **Do** 保留分享范围、只读含义和当前首次接入进度。
- **Do** 使用原生焦点、键盘行为、语义颜色和可访问标签。
- **Don't** 将项目 ID、MCP、隧道、轮询或完整错误作为主界面说明。
- **Don't** 自动保存用户草稿，或在启动/停止后丢失未保存选择。
- **Don't** 将本机准备完成写成普通 Chat 已经可用。


## 独立版连接设置

继续采用原生系统字号、语义颜色和单一主要动作。连接设置使用独立 sheet，分组显示 Tunnel ID、SecureField 运行密钥和官方获取链接；已保存的密钥不回显。程序数据和后台组件位于标准 Application Support，不展示开发者的安装目录。

## 3.0 两个独立程序

ChatGPT 与 Gemini 各有自己的原生窗口、应用标识、数据目录和目录列表，不再使用平台分段控件。共用布局与选择器，连接状态和设置 sheet 由各自入口提供。

ChatGPT 保留隧道设置及连接检查。Gemini 只显示本机启用/暂停、打开 Gemini 和接入设置，不显示 OpenAI 信息。已经准备过的 Gemini 从暂停恢复时不再反复弹出首次接入步骤。提示使用“首次添加见接入设置”，不假设使用者尚未安装连接，也不自动声称宿主已连接。

维持原生系统字号、24pt 外距、16pt 组间距、140pt 最小滚动列表、语义颜色与可访问文字。暂停 Gemini 使用中性圆形图标，不沿用 ChatGPT 的绿色连接图标。操作模式为 Operate，保留现有克制外观。

## ChatGPT 文件修改

每行文件夹的右侧有原生权限菜单，显示当前档位。「完全访问」的确认框显示具体文件夹和完整路径。待批准请求在独立面板内列出目标文件、操作、原文与新文。删除按钮明确写出「批准并删除」。

两款程序使用可区分的系统图标。ChatGPT 使用深青色底、薄荷色文件夹和勾选标记。Gemini 使用蓝紫色文件夹和放大镜。访达和运行中的应用读取同一个多尺寸图标资源。
