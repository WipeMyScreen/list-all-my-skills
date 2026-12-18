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


## Skills技能手册.html 详细模式, 可参考以下截图
> 存在更新的skills旁边有小绿点标记
<img width="2510" height="1404" alt="image" src="https://github.com/user-attachments/assets/efcb6cdb-4765-4c0e-9c5d-b8048af93d4a" />

## Skills技能手册.html 简易模式, 可参考以下截图
> 注意存在附属关系的skills会自动折叠
<img width="2511" height="1380" alt="image" src="https://github.com/user-attachments/assets/be009d75-eb1a-4bfd-a198-bddc154880e7" />

