# FeedBridge · 把本地笔记变成订阅源

给一个 Markdown 文件夹划定范围，只选带标签的文章。你可以把结果交给 RSS 阅读器，也可以单独授权，投递到 [Obsidian Radio](https://github.com/Super-Ivan/obsidian-radio) 的收件箱。

**Node.js ≥ 22.13**　·　SQLite　·　RSS 2.0 / Atom / JSON Feed

## 用一篇虚构笔记试跑

在仓库根目录执行，推荐 Node.js 24。

```sh
npm ci --ignore-scripts
npm test
node -e "const fs=require('node:fs');fs.mkdirSync('example-vault/Radio',{recursive:true});fs.writeFileSync('example-vault/Radio/hello.md','#radio\n\n今天读完了一本书。',{flag:'wx'})"
node bridge.mjs config.example.json
```

看输出中的 `selected` 和 `pending`。示例只扫描一次，保留本地队列，默认关闭网络推送和文件导出。

## 选择出口

| 用途 | 做法 |
| --- | --- |
| 给阅读器订阅 | 复制 [示例配置](config.example.json) 为 `config.json`。核对 `root`、`folders`、`tag` 和 `feedBase`，再将 `exportFeeds` 和 `confirmPublication` 同时设为 `true`。运行 `node bridge.mjs config.json`，在 `state/out/` 查看三个文件。 |
| 给电台选材 | 先在电台配对，核对接收地址与设备授权。接口见 [OpenAPI](openapi.json) 和 [事件结构](delivery.schema.json)。收件、编辑和播报分别授权。 |
| 使用图形界面 | [飞牛端](nas/) 和 [Windows 单篇投递](single/) 是独立入口。单篇工具需要自己的 `radio.pem` 和 `RADIO_CERT_SHA256`。示例中的地址须改为你的服务器。 |

导出文件含正文。请先检查内容，再通过有访问控制的方式提供给阅读器。删除源文件不会替你收回已经发出的副本。

[采集逻辑](bridge.mjs) · [独立测试](bridge.test.mjs) · [电台合同测试](contract.test.mjs)（放在 Radio 的 `tools/feedbridge` 下运行）
