# 模板图片

由 `image/screen` 下的截图通过 OCR 定位文本区域后裁剪生成，保持原始分辨率。

- 相同文本的按钮按序号区分：`got_it1` / `got_it2`、`tap_chest_open1` / `tap_chest_open2`。
- `ad_close_icon1~3` 分别裁剪三张广告截图中的白色/蓝色 X 关闭按钮；位置和颜色会随截图变化。
- `manifest.json` 记录了每个模板对应的源文件、文本区域和最终裁剪框。
- `preview.png` 是所有模板的拼图预览，便于快速检查。

| 源文件 | 模板 | 文本 |
| --- | --- | --- |
| 不加倍.png | `no_double.png` | 不加倍 |
| 不叫b.png | `no_call.png` | 不叫 |
| 不抢.png | `no_grab.png` | 不抢 |
| 出战.png | `go_battle.png` | 出战 |
| 开始匹配.png | `start_match.png` | 开始匹配 |
| 开始游戏.png | `start_game.png` | 开始游戏 |
| 我知道了1.png | `got_it1.png` | 我知道了 |
| 我知道了2.png | `got_it2.png` | 我知道了 |
| 技能排位.png | `skill_rank.png` | 技能排位 |
| 确定.png | `confirm.png` | 确定 |
| 结束本轮.png | `end_round.png` | 结束本轮 |
| 继续对局.png | `continue_match.png` | 继续对局 |
| 继续游戏.png | `continue_game.png` | 继续游戏 |
| 要不起.png | `cannot_beat.png` | 要不起 |
| 点击宝箱开启1.png | `tap_chest_open1.png` | 点击宝箱开启 |
| 点击宝箱开启2.png | `tap_chest_open2.png` | 点击宝箱开启 |
| 广告关闭图标1.png | `ad_close_icon1.png` | X 关闭按钮 |
| 广告关闭图标2.png | `ad_close_icon2.png` | X 关闭按钮 |
| 广告关闭图标3.png | `ad_close_icon3.png` | X 关闭按钮 |

## 裁剪方式

1. 从文件名提取目标文本（去掉末尾序号/字母）。
2. 对截图分块做 OCR，定位目标文本行；对低置信度的文本行再做局部裁剪复核。
3. 以文本区域为中心，按文字高度留出水平约 40%、垂直约 25% 的边距裁剪按钮区域。
4. 广告关闭按钮按各张截图中 X 图标的实际位置分别裁剪。
