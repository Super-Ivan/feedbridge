# FeedBridge · 从笔记到订阅与电台收件箱

把读书随笔交给 RSS 阅读器，或挑一篇发给 Radio 选材。先看哪些笔记会通过检查，再决定是否导出或投递。**收件、编辑、播报分别授权。**

![飞牛手选预览，三篇虚构笔记中一篇通过，两篇被排除](docs/nas-preview.png)

*飞牛手选预览，来自[离线实测](examples/nas_preview.py)。无标签的《雨后散步》通过检查，另外两篇分别带有 `#private/日记` 和 `share: false`。本次仅预览，未投递。*

## 一分钟试跑 Node 标签筛选

在仓库根目录使用 Node.js 22.13 以上版本，推荐 24。这个[离线示例](examples/preview.mjs)在临时目录创建另一组三篇虚构笔记，结束时自动清理。无需 Radio 或配对码。

```sh
npm ci --ignore-scripts
node examples/preview.mjs
```

```mermaid
flowchart LR
    A["01 · 带 radio 标签"] --> P["入选 1 篇"]
    B["02 · 没有指定标签"] --> S["跳过 1 篇"]
    C["03 · 同时标记私密"] --> X["拦截 1 篇"]
    P -. "另行确认导出" .-> F["RSS / Atom / JSON Feed"]
    P -. "配对并启用推送" .-> R["Radio 收件箱"]
    classDef pass fill:#d9f4ea,color:#064e3b,stroke:#178069
    classDef stop fill:#fee2e2,color:#881337,stroke:#be4456
    class P pass
    class X stop
```

示例停在筛选这一步。标准输出直连交互终端时，会先逐篇列出相对文件名和结果。通过管道或文件重定向时，成功运行的标准输出只有下面一行 JSON。Node 的 SQLite 实验性警告可能出现在标准错误流，解析 JSON 时请分开两路输出。

```json
{"preview":true,"counts":{"入选":1,"缺少指定标签":1,"私密标签":1}}
```

## 选一个入口

| 想做什么 | 怎么预览 | 怎么撤回 |
| --- | --- | --- |
| [Node 批量筛选](bridge.mjs) | 按目录和标签选文，默认要求独立的 `#radio` 或 YAML 标签。只显示入选情况，不打印正文 | 标记私密后用原配置和原状态目录重新扫描。启用推送才会向 Radio 发送撤回 |
| [飞牛手选](nas/) | 授权目录内一次选 1 至 50 篇，查看脱敏全文、排除原因和重复提示。预览 10 分钟有效，确认时整批复查，每篇发送前再次检查 | 在「投递记录」点撤回。重新投递需再次预览 |
| [Windows 单篇](single/window.py) | 选择本机文件，核对脱敏全文，勾选后确认。发送前会复查，正文变化或转为私密时停止 | 在「记录与撤回」选中记录，无需原文件 |

手选端无需 `#radio`。三端都会拦截私密标签、禁止分享声明和私钥标记，并处理常见口令行、邮箱、号码、链接和路径。**请自行核对人名、住址和业务信息。** 规则无法识别所有敏感信息，复杂 Markdown 和异常 YAML 的处理也有差异。Node 读到无法解析的元数据会中止整轮，手选端会提示该篇不可用。

三端都会排除正文带 `#private` 或 `#private/工作` 这类子标签的笔记，也会检查 YAML 的 `tag` 和 `tags`。Node 即使同时有 `#radio` 或关闭了 `requireTag`，隐私标记仍优先。Node 已选笔记改为私密后，下次成功扫描会用无正文的撤回事件替换该篇待发内容。发送撤回需要启用推送，更新静态文件需要重新导出。

导出文件含正文。请先检查内容，再通过有访问控制的方式提供给阅读器。删除源文件不会替你收回已经发出的副本。

## 从预览到投递

1. 复制[示例配置](config.example.json)为 `config.json`。设置笔记库 `root`、相对目录 `folders` 和标签 `tag`，将 `state` 放在库外。队列含正文和设备身份，切勿公开。
2. 执行 `node bridge.mjs --preview config.json`。只读检查当前文件，即使配置开启推送也不会配对、写队列、导出或发送。它不会读取历史待发事件。正式扫描会重新读取笔记。
3. 按下表选择出口，再执行 `node bridge.mjs config.json`。每次只运行一轮，默认仅更新本机 SQLite 队列。

| 出口 | 所需操作 |
| --- | --- |
| 静态订阅 | 核对 `feedBase`，同时开启 `exportFeeds` 和 `confirmPublication`，在 `state/out/` 读取三个文件。飞牛端可单独下载未加密的 RSS 快照。两者都不会自动托管 |
| 签名投递 | 首次在 Radio 创建设备配对码，用全新的 `state`，先核对 `server` 和设备授权，再开启 `push`。首次正式扫描前通过临时环境变量 `FEED_PAIR` 提供配对码，结束后清除。后续沿用同一状态目录。若已先做本地扫描，另选新目录配对，保留旧队列 |

**怎么看结果**　`selected` 是本轮入选篇数，`upsert` 和 `withdraw` 是新建的更新、撤回事件数。`accepted` 是已确认的事件数，`stale` 表示接收端已有更新版本。`pending` 是剩余队列，含 `failed` 标记的失败项。启用推送后若仍有待发项，退出码为 2。

**没有收到回执**　先核对收件箱。Node 下次运行时重试到期事件。手选端重新预览同一文件再确认，待核实的相同内容复用事件 ID，已确认的相同内容会跳过。不同路径或不同设备不保证去重。手选端修改原文件不会自动撤回旧投递。

## 配置接收目标

- Windows 单篇工具使用 [配置模板](single/radio.example.json)。复制为 radio.local.json，放在 sender.py 或打包后的程序旁，填入内网 IPv4、端口及经过核对的 64 位小写十六进制证书指纹。源码模式在同目录放 radio.pem。没有本机文件时可使用 RADIO_BIND、RADIO_PORT 和 RADIO_CERT_SHA256，缺少指纹不能发送。
- 飞牛端粘贴 FB1 配对信息或手动输入，不预填个人地址。已配对设备继续核对原目标和证书。
- Docker P4 联动使用 [环境模板](nas/.env.example)。复制为 nas/.env，设置与 Radio 对外入口相同的地址和端口。仅在 FB_P4 模式且目标完全一致时映射到 radio:8443。单独运行的飞牛窗口仍使用 18481。不要用新配置覆盖旧绑定。

## 验证与回退

```sh
npm test
python -B -m unittest discover -s tests
```

Python 环境与依赖见[接手指南](HANDOFF.md)。[共用虚构样本](tests/notes.json)覆盖私密标记、脱敏和手选差异。[Node 测试](bridge.test.mjs)和[手选测试](tests/test_delivery.py)使用模拟回执。接口见 [OpenAPI](openapi.json)、[事件结构](delivery.schema.json)与 [Radio 合同测试](contract.test.mjs)。

升级前用只读预览核对差异。新规则可能改变正文摘要或触发撤回。要回退时先停止推送和导出，保留配对、队列和记录，用上一版代码在隔离副本复验。回退代码无法撤销已送达事件，也无法清除阅读器缓存。
