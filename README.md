# 山西地电用电查询

[![HACS Custom](https://img.shields.io/badge/HACS-Custom-orange.svg)](https://github.com/hacs/integration)
[![GitHub Release](https://img.shields.io/github/release/wuwweizn/sxgjdl_power.svg)](https://github.com/wuwweizn/sxgjdl_power/releases)
[![License](https://img.shields.io/github/license/wuwweizn/sxgjdl_power.svg)](LICENSE)

在 Home Assistant 中查询**山西省地方电力（集团）有限公司**的用电数据，支持余额、用电量、电费账单等 15 个传感器，可接入 HA 能源面板。

---

## ✨ 功能

| 传感器 | 说明 | 单位 |
|--------|------|------|
| 预付余额 | 当前账面预付电费余额（未填/过期 `WXSESSION` 时由日测算数据自动精确反算） | 元 |
| 测算实时余额 | 扣除当月累计测算电费后的实际可用余额（负数代表当月已超预付余额，推荐用于低余额提醒） | 元 |
| 应收电费 | 当前待缴账单金额 | 元 |
| 当前电价 | 每度电价格 | 元/kWh |
| 昨日用电量 | 昨日消耗电量 | kWh |
| 昨日电费 | 昨日电费 | 元 |
| 本月用电量 | 本月已结算用电量 | kWh |
| 本月预估用电量 | 本月预估总用电量 | kWh |
| 本月预估电费 | 本月预估总电费 | 元 |
| 上月用电量 | 上月结算用电量 | kWh |
| 上月电费 | 上月结算电费 | 元 |
| 本年用电量 | 本年累计用电量 | kWh |
| 本年电费 | 本年累计电费 | 元 |

---

## 📦 安装

### 方法一：通过 HACS 安装（推荐）

1. 在 HACS 中点击右上角菜单 → **自定义仓库**
2. 输入仓库地址：`https://github.com/wuwweizn/sxgjdl_power`
3. 类别选择：**集成（Integration）**
4. 点击添加，然后在 HACS 集成列表中找到 **山西地电用电查询** 并安装
5. 重启 Home Assistant

### 方法二：手动安装

1. 下载最新 [Release](https://github.com/wuwweizn/sxgjdl_power/releases) 中的 zip 文件
2. 将 `custom_components/sxgjdl_power` 目录复制到你的 HA 配置目录下的 `custom_components/`
3. 重启 Home Assistant

---

## ⚙️ 配置

安装后，在 **设置 → 设备与服务 → 添加集成** 中搜索 **山西地电**，填写：

| 字段 | 说明 | 是否必填 |
|------|------|----------|
| 户号 (consNo) | 电力用户编号 | 必填 |
| 供电所编号 (orgNo) | 所属供电所编号 | 必填 |
| 微信 openId | 微信在「山西地电」公众号的唯一用户标识（固定不变） | **必填** |
| WXSESSION | 微信临时会话 Cookie，**推荐留空**（仅充值后需秒级刷新余额时选填，过期后自动无缝降级为日测算余额） | 可选 |
| 刷新间隔（分钟） | 默认 60 分钟 | 可选 |

### 如何获取户号、供电所编号和 openId？

1. **获取户号 (`consNo`) 和供电所编号 (`orgNo`)**：  
   关注微信公众号 **山西地电** → 点击「用电查询」 → 进入用电详情页，复制页面链接（URL）：

   ```text
   http://ddwxyw.sxgjdl.com/.../dlcx-detail.html?...&consNo=0123456789&orgNo=144160206
   ```

   - `consNo` 的值 = 户号
   - `orgNo` 的值 = 供电所编号

2. **获取微信 `openId`**：  
   由于山西地电接口升级，页面 URL 中的 `openId` 已置空，但服务端所有接口均要求携带 `openId` 校验。可通过以下方式获取（每个微信号固定不变，获取一次即可长期使用）：
   - 使用抓包工具（如 Reqable / Charles / Fiddler / 微信开发者工具等），在电脑或手机微信中打开「山西地电」公众号 →「用电查询」或「户号管理」；
   - 找到请求 `getWxUserAndConsNoRelaswb`，查看其返回的 JSON 数据；
   - 在 `rows` 列表中即可找到 `"openId": "xxxxxxxxxxxxxxxxxxxxxxxxxxxx"`（同时也能直接看到 `consNo` 和 `orgNo`）。

3. **关于 `WXSESSION`（可选，推荐留空）**：  
   - **默认无需填写**：插件会自动通过每日测算数据（每天早上 8:40 左右更新）精确计算「预付余额」与「测算实时余额」，单靠永久不变的 `openId` 即可长期无人值守运行；
   - 若希望刚充完电费后立刻秒级刷新账面余额，可在抓包工具中复制 `Cookie: WXSESSION=xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx` 填入；
   - `WXSESSION` 在服务端过期失效后，插件会自动熔断并无缝切换回日测算余额计算，**不会影响用电量、电费及余额传感器的正常更新**。

> ⚠️ **注意**：`openId` 和 `WXSESSION` 均属于个人会话/身份标识，请妥善保管，切勿公开分享。

> 💡 **老用户升级提示**：升级到 `v2.1.6+` 后无需删除原集成，直接在 **设置 → 设备与服务 → 山西地电 → 配置** 中补填 `openId` 并保存即可。

---

## 🔋 接入能源面板


---

## ❓ 常见问题

**Q: 添加时提示"户号或 openId 无效"？**  
A: 确认 `consNo`、`orgNo` 和 `openId` 均填写正确且无多余空格。山西地电接口已强制校验 `openId`，留空或填错会导致校验失败。

**Q: 传感器显示"不可用"或提示"无法连接到服务器"？**  
A: 检查 HA 能否**直连**访问 `http://ddwxyw.sxgjdl.com`（仅 HTTP，无 HTTPS；若 HA 走了代理/旁路由，请将 `ddwxyw.sxgjdl.com` 加入直连规则，否则服务器可能会丢包超时）。

**Q: 昨日用电量为 0？**  
A: 服务器次日才上传当日数据，属正常现象。

**Q: 刷新频率多久合适？**  
A: 建议 60 分钟，过于频繁可能被服务器限流。

---

## 📝 许可证

本项目基于 [MIT License](LICENSE) 开源，仅供个人学习和使用。
