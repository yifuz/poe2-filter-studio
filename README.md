# PoE2 Filter Studio

> by **Alan Zhang**

国际服 PoE 2 后期市价驱动拾取过滤器工坊。本机极简调参，按赛季自动同步行情与白底价格，导出标准英文 `.filter`（兼容英文及繁中客户端）。项目与 Grinding Gear Games 无关联，未经其官方授权或认可。

## Windows 单文件版（开箱即用）

直接前往 [Releases](https://github.com/yifuz/poe2-filter-studio/releases) 下载 `PoE2FilterStudio.exe`，放进任意可写文件夹双击即可运行，**无需安装 Python**。首次启动自带预置行情、实盘白底报价、4,008 条官方繁中物品译名与 1,686 个官方底材/饰品图标，点 **刷新市价** 获取最新数据。没有本地语音包时可一键切换游戏内置音效。关闭控制台即可停止服务。

- 设置、行情和备份保存在 EXE 旁的 `poe2_filter_data/`。升级时只替换 EXE，迁移时一起移动数据目录。发给朋友时不要附带个人数据目录。
- 重复启动会打开现有页面。默认端口 8765 被其他程序占用时，依次尝试后续 10 个端口。可用 `POE2_STUDIO_PORT` 指定起始端口，用 `POE2_STUDIO_NO_BROWSER=1` 禁止自动打开浏览器。
- 设置 `POE2_STUDIO_DATA_DIR` 可在便携版或源码版指定数据根目录。该目录的 `data/template_bundle.json` 与 `data/i18n_items_zh_tw.json` 优先于随包资源。
- 重新打包需 Windows、Python 3.11+ 和至少一份当前行情快照。双击 `build_exe.bat` 或执行 `python scripts/build_exe.py`，脚本会在 `.build-venv` 安装依赖并生成单文件 EXE。个人策略、登录信息、历史快照和 MP3 不会打包。

## 源码版第一次使用

1. Windows 安装 Python 3.11+，双击 `start.bat`。启动器优先复用已有依赖，缺失时在 `.venv` 安装四个包并打开 [本地界面](http://127.0.0.1:8765)。关闭终端即可停止。无需 Node.js。
2. 选择赛季，点 **刷新市价**。poe2scout 提供赛季、汇率、通货、宝石和传奇。换季须重新刷新。离线时可继续使用同赛季缓存。
3. 调整最低价值，默认 0.5 C。必显和必藏优先于保护规则。未鉴定传奇按底材最高价显示，**必藏同底会一起隐藏大奖**。没有可靠价格的行情条目会保留，未知物品通过末尾规则提醒。
4. 默认使用原版语音。把自备的 `音效` 文件夹与过滤器并排放在 `%USERPROFILE%\Documents\My Games\Path of Exile 2`。缺少 MP3 时请切换 **游戏内置音效**。网页缺文件时仅播放模拟提示音。
5. 自动覆盖默认开启。检测到游戏目录或指定有效目录后，网页保存策略、刷新市价、白底任务成功、开启自动覆盖或更改输出路径时会更新 `poe2_filter_studio.filter`。仅内容变化时写入，`backups/` 保留最近 10 份。也可点 **立即覆盖写入** 或 **下载 .filter**，然后在游戏内重载。

工具界面固定为简体中文，顶栏支持 **游戏物品名称「繁中 / EN」即时切换**（内置 4,008 条官方繁中译名与 1,686 个官方底材/饰品小图标），搜索框同时支持英文名与繁中名双向匹配。用 `python -m app.i18n_fetcher` 和 `python -m app.icon_fetcher` 可按需更新本地词典与图标。切换显示语言不修改导出 `.filter` 里的国际服标准英文条件。

## 白底智能更新与饰品博弈

白底按价筛选与热门底材蓝/黄装联动采用独立卡片与一键折叠列表，直接展示当前已入选白底与触发联动的底材清单；「饰品蓝 / 黄博弈」内置 **常规打宝 / 蓝底赌高词 / 极严少弯腰** 三套一键预设，并支持自定义勾选底材。

**刷新白底** 采用一键智能两段式引擎（双桶独立滑动窗口限流 + 异步流水线）：
1. **阶段 1（约 1–1.5 分钟）**：扫描 5 大装备/饰品高价热门区并精查 Top 22 个核心底材，完成后**立即自动覆盖同步一次 `.filter`**。
2. **阶段 2（自动补齐）**：跳过 7 天内已新鲜的缓存，按 `82 → 81 → 78` 高物等剪枝补齐缺漏或过期底材；中途随时取消也会保留已完成报价并同步过滤。

有效挂牌至少 5 条时自动剔除最低两条防钓鱼单并取中位数。绿色表示七天内有有效报价，黄色表示尚未查价或已超过七天，红色表示最近检测或刷新遇到访问限制。**测试连接** 发送一次单条探测验证直连或 Cookie 是否可用。

Trade2 是交易网站接口，兼容性和访问权限可能变化。请先核对 [GGG 第三方政策](https://www.pathofexile.com/developer/docs/index)，仅在获准时使用。可选 `POESESSID` 相当于登录凭据，仅在白底页填写，保存在本机明文 `local_settings.json`，留空保存可清除。不要发给 AI、上传或在共享电脑保存。服务只监听本机。

## 两台电脑同步

首次把源码、`data/i18n_items_zh_tw.json`、`data/template_bundle.json`、`data/policy.default.json` 和 `data/policy.json` 放入自己的 Git 仓库。公司电脑刷新并调整后，在已配置远端和上游分支的仓库执行以下命令。缓存可选，不共享时略去第二行。

```powershell
git add data/policy.json
git add data/cache/
git commit -m "Update league policy and prices"
git push
```

家中电脑先 `git pull --ff-only`，再双击 `start.bat` 并写入游戏目录。两台机器分别配置路径和音效包。运行无需 `_reference/`。仅重建原始 1.0 模板时需要 `_reference/source.filter`，执行 `python -m app.reference_extractor`。替换参考版本前须校对分段和主题索引。

## AI Agent 与 CLI

只修改 `data/policy.json`。默认策略可从 `data/policy.default.json` 导入恢复。AI 可用 PowerShell 7.3+ 运行以下命令，读取 stdout JSON 和退出码。`set-policy` 深合并对象，替换列表，校验失败不会覆盖文件。`fetch-* --league` 只决定缓存赛季，编译使用策略中的赛季。

```powershell
python cli.py set-policy --min-chaos 1.0 --sound-mode builtin
python cli.py set-policy --patch-json '{"category_overrides":{"ritual":0.5},"pins":{"show":{"Divine Orb":"S"}}}'
python cli.py fetch-market --league "Conquerors of Wraeclast"
python cli.py fetch-bases --limit 1
python cli.py diff
python cli.py compile --out output/my.filter
python -m unittest discover -s tests -v
```

- 自动 S / A / B / C 阈值为最低价值的 100 / 20 / 4 / 1 倍。手动分档须严格递减，最低门槛取 C 档和 `min_chaos` 的较高值。分类覆盖使用数字，例如 `{"uniques":2,"currency":0.5,"bases":5}`。堆叠门槛默认跟随有效最低值，上限为物品最大堆叠与 20 的较小值。
- 白底按底材与物等去重，固定名单按底材全物等生效。原参考的 79 级蓝黄装补入 78 级候选。饰品精选取自参考的 81 级优先名单，启用时替代传统饰品阶级兜底，特殊词缀、赛季与热门底材仍可单独显示。
- `diff` 用当前策略比较前后两份市价。24h 取最新有效日志和相隔一天的价格。新赛季会随 API 列表出现，新增类别使用通用样式。游戏语法与静态规则仍需随版本复核。
- 内部校验检查指令、引号、RGB/A 和字号。原样式保存在模板中，输出字号按[过滤器说明](https://www.pathofexile.com/item-filter/about)限制到 45。最终兼容性请以游戏加载结果为准。
