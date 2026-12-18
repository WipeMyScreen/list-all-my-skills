# list-all-my-skills

扫描电脑里安装的所有 skill ，分类后并用 HTML 展示，可查看各技能的功能、示例用法，以及有无更新版本（提供更新的CLI命令），避免安装太多技能后难以查找。

安装后，在你的Agent中调用 list-all-my-skills，选择要扫描的技能目录，然后在此目录生成 `Skills技能手册.html`。选择多个目录或“全部目录”时，在第一个实际扫描目录生成一份合并手册；也可以在调用时指定 HTML 的输出路径。

## 安装与调用

```text
npx skills add WipeMyScreen/list-all-my-skills --skill list-all-my-skills --global
```

## Skills技能手册.html的特点

- 可选 简洁／详细模式。
- 如果是通过npx下载的skill，会自动查找该skill是否有更新版本（旁边会显示小绿点），并提供更新命令复制到终端即可。
- 如果1个skill下载时会连同安装其他skill，则html里会展示主次关系，列出哪些是额外安装的。
- 会给出每个skill的版本号，如果没有版本号显示“未声明”，也会给出skill的安装/更新日期。
- 会给出每个skill的官方GitHub页面（如果有的话）


## Skills技能手册.html 效果可参考以下截图
<img width="1494" height="1354" alt="image" src="https://github.com/user-attachments/assets/04b13037-4669-44a7-9edd-460b43806508" />

### 技能包检查（每次扫描必做）

检查全部技能，包括旧手册中已整理但未归并的条目。核对 scan 输出的 bundled 和 bundleCandidates，结合本地插件清单、安装脚本、README、实际路径及更新渠道确认主入口。只读这些资料，不运行安装脚本。扫描器会在同一实际插件清单下，目录与技能名一致、插件名称匹配且只有一个公共主入口时自动归并。检查自动结果，发现冲突时纠正，手动覆盖时移除相关条目的 bundleAuto 标记。没有共同前缀的技能也要核对。

- 有同包依据和明确主入口时，直接为附加项填写 bundleParentId、bundleEvidence。保留每项原始资料和人工时间。
- 仅有共同仓库、命令、目录或名称前缀时，不能直接归并。已确认应分开展示时，在草稿顶层 bundleDecisions 中以候选 key 为键，填写非空的具体理由。证据存在歧义且无法判断时请用户确认。
- render 会重新计算候选，遗漏判断时在写入前停止。按错误中最新的 key 补充决定后再生成。不要清空候选列表来跳过核对。成员、说明或候选信号变化后可能需要重新判断。主技能移除后附加项恢复独立展示。
