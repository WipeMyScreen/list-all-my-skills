# list-all-my-skills

统计电脑里安装了哪些 skill 并用 HTML 展示，可查看各技能的功能、示例用法，以及是否有更新版本，避免安装太多技能后难以查找。

本目录是可调用的 `list-all-my-skills` 技能，也是当前技能手册的生成源码。使用 `$list-all-my-skills`，先通过对话弹窗选择技能目录，再生成手册。具体调用流程见 [SKILL.md](SKILL.md)。Python 3.10+，扫描和生成只用标准库。

[GitHub repository](https://github.com/WipeMyScreen/list-all-my-skills)

## 安装与调用

```text
npx skills add WipeMyScreen/list-all-my-skills --skill list-all-my-skills --global
```

在 Codex 中调用 `$list-all-my-skills`，选择扫描目录后生成手册。技能使用英文名称，生成的手册和用途说明默认使用中文。

## 保留的文件

- `template.html`：最新页面结构与交互。
- `command-center.css`：暖纸色工作区、深色磨砂侧栏及顶栏、橙色强调的完整样式，生成时嵌入 HTML。
- `build_catalog.py`：通用目录发现、事实扫描及渲染入口，不再保存固定技能名单。
- `catalog-data.json`（仅原有本机保留，不随仓库分发）：改造前的本机整理资料，作为原有手册首次迁移的数据，不自动覆盖。
- `maintenance-records.json`（仅原有本机保留，不随仓库分发）：改造前用户明确确认的本机时间事实，首次迁移时按实际技能路径关联，不按名字应用到其他电脑或独立副本。
- `agents/openai.yaml`：技能显示信息，保持正常自动发现。

原有资料保留在这里；后续每份手册的数据在输出 HTML 旁边，不污染本技能附带的迁移资料。原本 `python build_catalog.py` 的固定单目录生成方式改为下面三个明确子命令，不传命令时仅显示用法。

## 命令

使用实际位置替换 `<skill>`。默认 HTML 输出到执行命令时的工作目录；扫描位置不会改变输出位置。

```text
python "<skill>/build_catalog.py" discover --project "<项目目录>" --output "<输出目录>/Skills技能手册.html"
python "<skill>/build_catalog.py" scan --root "<用户选定目录>" --project "<项目目录>" --output "<输出目录>/Skills技能手册.html" --draft "<临时目录>/catalog-draft.json"
python "<skill>/build_catalog.py" render --data "<临时目录>/catalog-draft.json" --output "<输出目录>/Skills技能手册.html"
```

- `discover` 不读取技能内容，也不写文件。返回存在的目录、关联入口及上次选择范围。Junction 和软链接按实际路径合并。
- 用户选择“全部”时，把本次发现的实际目录分别作为 `--root` 传入 `scan`；命令没有会绕过选择的隐式全盘扫描。
- `scan` 递归查找选择范围内的 `SKILL.md`，支持分类子目录与链接；找到技能后不继续进入它的资源目录。跳过隐藏目录、插件缓存和常见构建目录。草稿列出新增或变化、需要整理的条目。
- 整理草稿中的中文资料及来源后，标记 `curated=true`、`needsReview=false`，再执行 `render`。不需要修改生成器来新增技能。
- `render` 校验资料，生成独立 HTML 与同名 `.data.json`。HTML 不依赖 Python、CSS 文件或 sidecar 即可离线打开。
- 默认生成时对有安装记录的技能自动执行只读 `npx --yes skills@latest check`，分别使用 `--global` 或 `--project` 和对应技能名称；不升级技能。每组最多等待 120 秒。需要 Node.js/npm 和网络；首次使用 npx 可能下载 Skills CLI 到 npm 缓存。
- `render --skip-update-check` 可离线生成，不运行 npx，也不沿用旧的“有新版本”标记。网络失败或无法解析的检查结果均显示“暂未确认”，不视为最新版。
- 已知沙箱限制联网时，由调用本技能的宿主直接按权限流程选用联网执行环境。生成器不能自行提权。临时连接失败／超时最多自动重试一次；DNS／访问权限失败不在同一环境重试，而是返回 `updateCheckNeedsNetworkAccess=true`。宿主获准切换环境后用 `render ... --network-retry` 完成最后一次尝试。每次任务最多两次检查，持续失败保留手册并显示“版本检查未完成”。
- `meta.updateChecks[].attempts` 记录本次运行内的尝试与错误；换环境成功重跑后以成功结果覆盖本次状态。最终结论依据成功检查，不能把网络失败当作没有新版。
- 读取不到安装记录时标为未知；读取不到实际技能文件、已有 sidecar 损坏或存在未整理条目时停止并报错，保留原页面。

## 数据格式

同名 `.data.json` 和扫描草稿使用相同结构：

```json
{
  "schemaVersion": 1,
  "meta": {
    "output": "绝对 HTML 路径",
    "roots": [{"path": "实际目录", "aliases": ["入口目录"]}],
    "timezone": "Asia/Shanghai",
    "categories": [["discover", "技能发现", "查找、生成和管理技能手册"]]
  },
  "skills": [],
  "manualRecords": {},
  "warnings": []
}
```

`skills` 保留全部主技能与附加技能。每项的事实字段包括 `id`（实际路径生成的稳定标识）、`name`、`path`、`aliases`、`root`、`contentHash`、`rawDescription`、`version`、时间字段、`lockFile`、`lockEntry` 和 `documentation`。同名独立副本使用不同 id。新增或变化的技能有 `needsReview`、`reviewReason`；检查后用 `curated` 标记整理完成。

人工整理字段：`title`、`summary`、`when`、`example`、`notes`、`tags`、`category`、`repo`、`site`、`extraLink`（可选的 `[名称, URL]`）、`evidence`、`sourceLabel`、`sourcePath`、`updateTitle`、`update`、`command`。未知的仓库、网站与命令留空，正文说明依据及未知之处。分类标识在 `meta.categories` 定义，可随实际用途扩充，不能使用保留值 `all`。

人工时间事实写入 `manualRecords[技能id]`，字段为 `installedAt`、`updatedAt`、`dateSource`，可选 `updateCommands` 数组。日期或包含时分的北京时间都可用；有时区的 ISO 时间会转为北京时间。不要以文件时间冒充安装时间。

附加技能记录 `bundleParentId` 和 `bundleEvidence`，主技能没有 `bundleParentId`。主技能与附加技能必须都在本次扫描范围，不能嵌套归并。页面从数据动态计算数量，不固定为六个附加技能或某一个技能包。

生成器补充 `installMethod`（`npx skill`／`手动安装`）、`updateStatus`（`available`／`current`／`unknown`／`unsupported`／`not_checked`）及 `updateCheckedAt`。仅 `available` 展示绿色“有新版本”标记。`meta.updateChecks` 保存各安装范围的命令、检查时间、退出码和结果；退出码 1 本身不能用于判断更新，因为 CLI 也用它表示本地修改或错误。当前解析依据：[Skills CLI 检查源码](https://github.com/vercel-labs/skills/blob/main/src/update.ts)。

来源筛选新增“通过npx skill安装”；安装方式在详细列表的日期前展示。简洁模式也显示新版标记，附加技能按自身检查结果显示。未在 CLI 安装记录中登记的技能按页面约定显示“手动安装”，不自动检查新版。页面打开／刷新不会调用本机命令，标记仅代表最近一次生成时的检查结果。

## 页面与事实维护约定

- 保留简洁／详细模式，默认详细模式；`?mode=compact` 直接打开简洁模式。模式切换保留侧栏及上方布局。简洁表格按名称排序，附加项缩进并有连接线。
- 附加项默认折叠。三角、名称及数量是同一个按钮，支持点击与键盘切换，更新 `aria-expanded` 和操作名称。子行原位更新，保留焦点和滚动位置；页尾仅预留避免上跳所需的空间，正常筛选和模式切换时清除留白。
- 附加项名称、用途搜索应命中主条目；没有主条目的分类不显示。独立同名副本显示所在目录以便区分。
- 版本放在列表时间右侧，未声明时显示“未声明”。展开详情保留“用途”“调用举例”，不重复增加分类、版本、时间说明区块。
- 更新与维护说明使用非模态气泡，保留关闭按钮、外部点击和 Esc 关闭及焦点归还。“备注”沿用当前正文排版。保留暖纸色和橙色主题，不增加深色切换或恢复旧标志。
- 人工确认的时间优先，其次本地安装记录。生成日期与技能更新时间分别记录；过早的归档文件时间不作为参考。
- 来源来自对应安装的实际记录、技能自身 Git origin、说明文件或核实过的官方资料，不猜同名 GitHub 仓库。新命令先核实语法；未知时保留说明并留空命令。
- 维护只改变手册与其数据，不执行技能安装、升级、删除或被扫描技能的业务操作。
