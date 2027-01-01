# DropSense

> by **Alan Zhang**

面向 **Path of Exile 2 国际服** 的市价驱动拾取过滤器工具。以混沌石（C）门槛自动分档，支持实时同步通货、传奇与热门白底价格，一键覆盖写入游戏目录，免去手动维护上万行 `.filter` 文件的麻烦。

---

## 核心特性

- **无黑窗独立桌面端**：单文件 `DropSense.exe`（基于 Windows WebView2），配有专属暗金魔镜图标，双击即开独立窗口，无需安装 Python，关闭窗口自动退出无残留。
- **纯市价（C）驱动**：接入 `poe2scout` 实时同步赛季列表（自动兼容未来新赛季）、汇率、通货、赛季通货、血脉宝石与传奇价格；自动计算可堆叠物品的 `StackSize` 豁免，同底多传奇按最高价防漏，未知新物品由末尾安全规则兜底。
- **普通白底行情** 顶栏「刷新市价」同步更新通货和 POE2WAY 普通装备行情，按物等和分位价筛选。
- **饰品蓝 / 黄博弈预设**：内置「常规打宝 / 蓝底赌高词 / 极严少弯腰」三套常用 T 级预设，支持自定义底材勾选。
- **游戏物品繁中 / 英文即时切换**：工具界面固定简体中文，顶栏一键切换游戏物品名称（内置 4,008 条官方繁中译名与 1,686 个官方底材/饰品图标），搜索框支持繁中与英文双向匹配；导出 `.filter` 保持国际服标准英文 `BaseType`，英/繁客户端均可直接加载。
- **自动覆盖与安全备份**：自动识别 `%USERPROFILE%\Documents\My Games\Path of Exile 2`（也可手动指定目录与文件名），内容变动时自动原子覆写并在 `backups/` 滚动保留最近 10 份历史备份。
- **AI Agent 友好架构**：全部用户策略收拢在数十行的 `data/policy.json` 中，附带 `cli.py` 命令行入口，可直接对接外部 AI Agent 自动调优与编译。

---

## v1.4.1 白底估价与拾取策略

升级后点击「刷新市价」。白底行情来自 [POE2WAY 公开页面](https://www.poe2way.com/market/bases)，按赛季缓存 24 小时。「白底管理 → 更新白底行情」可提前刷新，3 分钟内重复点击复用缓存。页面结构变化、数据异常或赛季不符时保留原文件。过期的批量数据不参与自动筛选。请遵守[来源网站的使用条款](https://www.poe2way.com/terms)。

- 默认「快速出手 P10」取低价端第 10 百分位，另有「均衡 P25」和「中位价 P50」。切换档位可直接使用本地数据重算。挂牌统计与实际成交价可能有差距。
- 普通装备使用无孔、品质上限 20 的样本作为估价基准，按当前赛季崇高石汇率换算成混沌石。未腐化普通装备不计孔位溢价，卓越保护独立执行。途石、石板、药剂、护符和试炼币仍走原有规则。
- 自动扫描本地物品库能识别的普通装备，按 1–74、75–79、80、81、82、83+ 分档。内置最低物等保留，自定义候选可设置最低物等，同名取自定义的最低值。手动必显、必藏仍按名称作用于全部白底物等。
- 可信度按 UTC 日期与报价样本量计算。按最近挂牌日判断活跃度，同时检查样本统计跨度（最近挂牌日减统计起始日）。距今及跨度都不超过 1 天且至少 10 条为高，采用所选分位价。两者均不超过 3 天且至少 5 条为中，采用 P10。两者均不超过 7 天且至少 3 条为低，采用 P10 × 80%。其余最近 14 天内有挂牌的样本为极低，采用 P10 × 50%。以上折扣是估价策略，不代表实际成交折扣。仅高可信度可触发高亮和蓝黄联动。超过 14 天或日期异常的统计不参与估价。白底独立门槛及联动门槛保持原设置。

通货和玩法材料参考 [NeverSink PoE2 1.0.3a](https://github.com/NeverSinkDev/NeverSink-Filter-for-PoE2/tree/1060872099223f442448b5769f0685e58861c1e3) 的终局可见性，常规、高严、极严分别对应 Regular、Very Strict、Uber Plus Strict。前两档未鉴定蓝黄珠宝的可见性相同，因此珠宝只设常规和极严。点击「自定义」可按物品调整，修改后会自动保存。切换预设只重置当前区块。达到最低捡取价值（含等于）的物品优先显示，即使加入黑名单也不会隐藏。开启堆叠计算时按整堆总价判断。未达标时依次使用个人名单、单品设置、玩法设置和预设。白底独立使用白底名单和白底价格门槛，热门底材联动独立判断。

- 通货列表随行情更新。三档均保留单个崇高石，极严档富豪石按市价。未匹配条目按市价处理。
- 珠宝设置作用于未鉴定的蓝黄珠宝。常规显示全部，极严保留黄色与失落珠宝。腐化保护单独设置。传奇仍按市价处理。
- 玩法材料可按组设置或逐项修改。炸坟组包含三种维里西姆，极严档普通维里西姆默认 30 个起显示。裂痕与谵妄碎片均保留单个。预设取自固定版本，更新参考数据可运行 python scripts/reference_presets.py 加本地 NeverSink 源码目录，授权见 data/NeverSink-LICENSE.txt。
- Windows 桌面版优先使用保存的目录，再检测系统文档和 OneDrive 文档中的国际服目录。点击顶栏文件夹按钮可核对游戏选中的文件、手动选目录或关闭启动更新检查。检查更新优先读取 GitHub 最新发布页，失败后再查 API。更新提示打开发布页，不会自动安装。
- 升级时优先保留程序旁的个人数据目录。自本版起，桌面版还会在 \`%LOCALAPPDATA%\\DropSense\\profile.json\` 记住策略与常用设置，不复制登录凭据。旧版本首次升级请将新版放在原目录或导入旧 \`data/policy.json\`。
- 新版导出的过滤器头部含压缩策略注释，分享文件也会分享物品选择与黑白名单，不含登录凭据、目录或白底备注。在「变动与高级」里可从新版 .filter 或 JSON 导入。仅从过滤器自动恢复时会暂停自动覆盖。

## 快速开始

### 方式一：Windows 单文件桌面版（推荐）

1. 前往 [Releases](https://github.com/yifuz/poe2-filter-studio/releases) 下载最新版 `DropSense.exe`。
2. 将文件放进任意可写文件夹并双击打开（无需 Python）。
3. 首次启动会自动生成同级目录 `dropsense_data/` 存放你的个人策略、行情缓存与备份（老版本已有的 `poe2_filter_data/` 会自动兼容沿用），并预置行情快照。首次使用请刷新市价获取白底行情。
4. 点顶栏 **「刷新市价」** 拉取最新行情，调整最低价值后点 **「立即覆盖写入」**（或开启自动覆盖），回游戏内重载过滤器即可。

> **小提示**
> - 如需沿用自定义语音包，请将本地 `音效\` 文件夹放在游戏过滤目录下；没有语音包时在「音效模式」切至 **游戏内置音效** 即可。
> - 后续升级只需直接替换新版 `DropSense.exe`，保留 `dropsense_data/`（或旧版 `poe2_filter_data/`）目录，个人配置与缓存不会丢失。
> - 如极少数旧系统缺少 WebView2 Runtime，程序会自动回退至系统默认浏览器打开（也可通过命令行参数 `--browser` 手动使用浏览器模式）。

### 方式二：源码运行 / 自行打包

需要 Windows 与 Python 3.11+（无需 Node.js）：

```powershell
git clone https://github.com/yifuz/poe2-filter-studio.git
cd poe2-filter-studio

# 直接启动本地网页版
.\start.bat

# 重新打包单文件无黑窗 EXE（输出至 dist\DropSense.exe）
.\build_exe.bat
```

打包脚本会自动在隔离的 `.build-venv` 中安装依赖，不会打包本机个人设置、`POESESSID`、历史备份或本地 `.mp3` 文件。

---

## 常用维护与进阶用法

### 白底查价与可选 `POESESSID`
- 批量行情不需要登录。官方单件查价按物等区间查看即时购买挂牌，取前 10 条中不同卖家最低三家的中位价。有 POE2WAY 数据时作为对照，缺少该档行情时可使用 24 小时内的单件报价。
- Trade2 限流时请等待。可选的 POESESSID 是敏感登录凭证，仅供官方查询和测试使用，明文保存在本机 local_settings.json 中。请勿分享，可留空保存清除。

### 多设备同步配置
- 个人偏好均保存在 `data/policy.json`，可通过网页「变动与高级 → 策略导入 / 导出」导出为单个 JSON 文件分享或迁移，也可以通过 Git 同步源码目录。

### 命令行与 AI Agent 接口

所有编译逻辑均为确定性执行，AI Agent 只需修改 `data/policy.json` 并调用 `cli.py`，无需直接编辑上万行 `.filter` 文本：

```powershell
python cli.py fetch-market --league "Conquerors of Wraeclast"
python cli.py fetch-bases
python cli.py set-policy --min-chaos 1.0 --sound-mode builtin
python cli.py set-policy --patch-json '{"category_overrides":{"ritual":0.5},"pins":{"show":{"Divine Orb":"S"}}}'
python cli.py diff
python cli.py compile --out output/my.filter
python -m unittest discover -s tests -v
```

更新官方繁中译名与底材图标：

```powershell
python -m app.i18n_fetcher
python -m app.icon_fetcher
```

---

## 免责声明

本项目为非官方社区工具，与 Grinding Gear Games 无任何关联，未经其官方授权或认可。行情数据来自 poe2scout 和 POE2WAY，单件核验来自官方交易接口，请遵守 [GGG 第三方开发者政策](https://www.pathofexile.com/developer/docs/index) 合理使用。
