# 小达人点读笔工具箱（Talking Pen Toolkit）

这是一个以**小达人 / XDR QPen Android 客户端**为研究对象的维护笔记和工具备份仓库。

当前实现主要复现小达人 Android 客户端 `1.2.7` 的设备识别、DAB 导入、槽号分配、DAS/DAR 路由和头部绑定逻辑，并补齐实测 `908d` 设备分支中被跳过的绑定步骤。仓库同时保留 BNF、跨品牌 OID 和内容码重叠的辅助分析，但这些属于独立路径，不代表不同品牌贴纸天然通用。

> 目标不是只保存一次成功命令，而是把已经验证的判断依据、字段、算法、修改入口和回滚方法留在 Git 中，方便后续直接继续开发。

## 当前状态

- 主目标：小达人 / XDR QPen 点读笔。
- 参考客户端：Android `1.2.7`，包名 `cn.deepcs.java.android.maiya.phone`。
- APK 样本 SHA-256：`e6272db1dd0c0ace0d0b1c7eec2ad4e01c87852443162415d351ba8c14905238`。
- 实测设备配置：`maiya qpen`，服务端型号映射为 `908d`。
- 设备侧协议：USB Host/OTG + USB Mass Storage + FAT 文件系统。
- 主要目录：`SYS/INI/PRODUCT.INI`、`USER/CUSTOM/`。
- 当前工具：本地包检查、DAB 绑定、设备安装、安装验证、路由重叠审计、跨品牌 OID 判定、BNF 检查、设备指纹。
- 自动分享码下载安装：调用链已定位，列入后续开发计划。

## 为什么需要这个项目

Android 客户端对正常 DAB 安装的完整语义并非简单改名或复制：

```text
DAB 来源包
  -> 读取包头和服务端元数据
  -> 选择三位槽号
  -> 决定 .das / .dar
  -> 复制到 USER/CUSTOM
  -> 写入书码、设备令牌和书码令牌
  -> 校验后由点读笔固件扫描
```

实测 `908d` 在 Android `1.2.7` 中进入 `state0`，写入 `decryptflag=0`，随后安装器跳过 `q0.a.b` 绑定函数。因此客户端可能完成文件复制，但包内仍保留未分配书码或来源设备令牌，点读笔会播报“请添加文件”或“请选择教材”。

本仓库的导入器保持 Android 的目录和槽号语义，同时主动执行已验证的绑定算法。

## 三种使用方式

| 路由 | 目标文件 | 典型入口 | 绑定语义 |
|---|---|---|---|
| `ordinary` | `.dar` | 小达人书名贴 + 内容贴 | `q0.a.a`，普通点读码段 |
| `smart` | `.das` | 小达人书名贴进入，书内印刷 OID 点读 | `q0.a.b` |
| `direct` | `.das` | 实体书封面 OID 进入，书内印刷 OID 点读 | `q0.a.b` + 封面 OID |

这里的“直接点读”表示**封面本身充当教材入口**。若多本书共享正文 OID 区间，固件仍需要先建立 active-book 上下文。只修改包头不会让所有正文 OID 自动具备全局唯一教材身份。

### 小达人槽号公式

三位槽号记为 `n`：

```text
DAS，n <= 302：book_code = 0xFECE + n
DAS，n >  302：book_code = 0xFAE6 + n
DAR：            book_code = 0xDAC0 + n
```

这些公式来自小达人安装逻辑，不是跨品牌贴纸标准。

## DAB/DAS/DAR 已确认字段

| 偏移 | 长度 | 含义 |
|---:|---:|---|
| `0x14C` | 4 | `direct` 路由的实体封面 OID |
| `0x150` | 4 | 安装后的书码 / 选择码 |
| `0x154` | 1 | 格式版本 |
| `0x156` | 1 | 设备令牌 selector |
| `0x157` | 1 | 书码令牌 selector |
| `0x159` | 4 | 由 `PRODUCT.INI` 第一行派生的设备令牌 |
| `0x175` | 4 | 加密后的书码令牌 |
| `0x17B` | 4 | 普通 DAR 内容起始码 |
| `0x1AF` | 2 | 已观察到的 version-2 音轨数量 |
| `0x400` | `8 x 8` | 8 个引导音频索引项 |
| `0x440` | 变长 | 正文音频索引项 |

### DAS 绑定步骤

1. 将 `0x156..0x178` 写入 `1..254` 范围的随机字节。
2. 根据槽号计算书码并写入 `0x150`。
3. 取 `0x157` 为 book selector，将书码的 4-byte little-endian 表示逐字节 XOR `(selector ^ 0xDE)`，写入 `0x175..0x178`。
4. 从 `PRODUCT.INI` 第一行派生设备基值。
5. 取 `0x156` 为 device selector，生成 4-byte 设备令牌并写入 `0x159..0x15C`。
6. `direct` 路由额外把实体封面 OID 写入 `0x14C`。

索引、音频正文和末尾标记保持原样。工具会验证文档化可变区域之外的字节一致性，而不是要求绑定后文件与源 DAB 的完整哈希相同。

## 点读入口和正文的关系

点读笔播报内容可以作为路由证据：

| 播报或现象 | 当前解释 |
|---|---|
| “请添加文件” | 已识别入口 OID，但对应书码没有注册到可用包 |
| “请选择教材” | 已识别正文 OID，但当前 active-book 上下文为空 |
| 先点封面后正文正确 | 包绑定、封面入口和正文索引整体可用 |
| 图案区域播报“进入/退出点读模式” | 该印刷 OID 与固件全局控制码碰撞 |
| 进入教材后大量正文串音 | 内容起始码、索引或铺码范围需要继续核对 |

当前 `340` 实测属于“先点封面入口后正文可用”。这证明绑定和正文资源已经生效，也说明正文依赖教材上下文。儿童直接点正文的体验，需要从以下方向处理：

1. 使用书上本来设计的封面入口；
2. 在显眼位置覆盖/补贴一个小达人兼容入口 OID；
3. 分析正文 OID 是否跨包重叠；
4. 若要完全省略入口，重新规划成全局唯一内容码并同步重建索引，而非只改 `0x14C/0x150`。

## 贝灵贴纸与小达人贴纸

贝灵贴纸上印刷的 `005` 是贝灵体系内的可见编号，小达人 `005` 是另一套编号。判断兼容性要分四层：

1. 传感器是否识别该 OID 点阵代际；
2. 实际解出的 raw OID 数值；
3. 小达人固件把这个值当作入口、正文还是全局控制码；
4. 安装包是否注册并映射同一个值。

因此，跨品牌测试先用读码模式记录 raw OID：

```bash
python3 scripts/oid_code.py classify RAW_OID --visible-label 5
```

可见数字相同只表示标签文字相同。点一下就退出点读模式，通常意味着 raw OID 先命中了小达人固件的全局控制层。

## 快速开始

### 1. 获取与测试

```bash
git clone https://github.com/kings0527/talking-pen-toolkit.git
cd talking-pen-toolkit

python3 -m unittest discover -s tests -v
```

工具只使用 Python 标准库。

### 2. 检查已挂载的小达人点读笔

```bash
python3 scripts/dab_importer.py inspect \
  --target /Volumes/TARGET \
  --source /path/to/book.dab

python3 scripts/pen_fingerprint.py collect \
  /Volumes/TARGET \
  --output /tmp/xdr-pen.json
```

### 3. 只生成绑定后的本地文件

以下示例把标题中候选封面码 `64570`、槽号 `340` 生成为 `340.das`：

```bash
python3 scripts/dab_bind.py \
  /path/to/book.dab \
  /tmp/340.das \
  --route direct \
  --slot 340 \
  --cover-code 64570 \
  --product-ini /Volumes/TARGET/SYS/INI/PRODUCT.INI \
  --report /tmp/340-bind.json
```

### 4. 预演、安装和验证

```bash
# 预演
python3 scripts/dab_importer.py install /path/to/book.dab \
  --target /Volumes/TARGET \
  --route direct \
  --slot 340 \
  --cover-code 64570 \
  --dry-run

# 替换已占用槽位时保留回滚文件
python3 scripts/dab_importer.py install /path/to/book.dab \
  --target /Volumes/TARGET \
  --route direct \
  --slot 340 \
  --cover-code 64570 \
  --force --keep-backup --progress

# 从点读笔重新读取并验证
python3 scripts/dab_importer.py verify /path/to/book.dab \
  --target /Volumes/TARGET \
  --route direct --ext das --slot 340 --cover-code 64570
```

验证重点：

- 目标书码正确；
- device token 正确；
- book token 正确；
- direct 封面码正确；
- 文件大小一致；
- 文档化头部改动之外的字节一致；
- 回滚路径确实存在。

## 工具索引

| 文件 | 用途 |
|---|---|
| `scripts/dab_binding.py` | 小达人 DAS/DAR 书码与双令牌核心算法 |
| `scripts/dab_bind.py` | 从源 DAB 生成本地绑定文件和 JSON 报告 |
| `scripts/dab_importer.py` | 目标扫描、槽号选择、预演、事务安装、验证、清理 |
| `scripts/das_route_audit.py` | 只读统计各 DAS 正文 OID，并检查跨包重叠 |
| `scripts/oid_code.py` | 对比 raw OID 与小达人已知码段 |
| `scripts/pen_fingerprint.py` | 采集设备目录、控制文件和包头指纹 |
| `scripts/bnf_tool.py` | BNF 元数据检查、旧式书码实验和 `check.bin` 记录检查 |

## 仓库结构

```text
talking-pen-toolkit/
├── README.md                  # 给人看的维护笔记与项目入口
├── SKILL.md                   # 给 Codex/Agent 使用的工作流
├── agents/openai.yaml         # Skill 展示与默认提示
├── references/                # 格式、路由、证据边界和后续设计
├── scripts/                   # 可直接执行的工具
└── tests/                     # 自包含回归测试
```

## 后续修改从哪里开始

### 修改书码或令牌算法

先查看：

- `scripts/dab_binding.py::das_book_code`
- `scripts/dab_binding.py::dar_book_code`
- `scripts/dab_binding.py::derive_device_base`
- `scripts/dab_binding.py::build_bound_header`
- `scripts/dab_binding.py::validate_bound_header`

同步补充 `tests/test_dab_binding.py`，重点检查字段精确值和正文不变性。

### 修改安装行为

先查看：

- `scripts/dab_importer.py::installation_profile`
- `scripts/dab_importer.py::install_package`
- `scripts/dab_importer.py::verify_package`
- `scripts/dab_importer.py::files_equal_except_ranges`

同步补充 `tests/test_dab_importer.py`，覆盖槽位占用、临时文件、备份、失败回滚和二次验证。

### 新增设备型号

1. 保存 `PRODUCT.INI` 三行内容和文件 SHA-256；
2. 保存设备目录树和一组已正常播放的 DAS/DAR 头部；
3. 用 `pen_fingerprint.py` 建立基线；
4. 用正常包验证 device token 公式；
5. 新型号结论与 `908d` 分支分开记录。

## 分享码一键安装路线图

Android `1.2.7` 中已经定位到分享码入口：

```text
用户输入 sharecode
  -> n0/j
  -> SOAP MaiyaFunc#bookview(strpid, sharecode)
  -> 返回下载 URL
  -> 处理直接 URL / getcodeurl.php?code=... 重定向
  -> 下载 JSON 元数据或 DAB 内容
  -> 解析 category、ext、name、guid、number、size、path
  -> 选择本地点读笔槽号
  -> 执行现有 bind + install + verify
```

APK 中硬编码的 `bookview` 服务信息为：

```text
endpoint: http://api.maiya.com/MaiyaFunc.php/
namespace: urn:MaiyaFunc
SOAPAction: urn:MaiyaFunc#bookview
parameters: strpid, sharecode
```

`strpid` 来自点读笔 `PRODUCT.INI` 的产品标识行。服务端返回值仍应按运行时响应验证，避免把历史 URL 结构当成固定协议。

计划中的命令形式：

```bash
python3 scripts/share_code_install.py SHARE_CODE \
  --target /Volumes/TARGET \
  --dry-run

python3 scripts/share_code_install.py SHARE_CODE \
  --target /Volumes/TARGET \
  --install --keep-backup
```

实现顺序：

1. `resolve`：读取 `PRODUCT.INI`，调用 `bookview`，保存原始响应和解析报告；
2. `download`：下载到本地临时文件，验证 HTTP 状态、大小、扩展名、包头和 SHA-256；
3. `inspect`：解析 DAB 元数据，显示路由、候选槽号、封面码和目标路径；
4. `bind`：复用 `dab_binding.py`，不复制第二套算法；
5. `install`：复用 `dab_importer.py` 的临时文件、原子替换和回滚流程；
6. `verify`：从点读笔重新读取双令牌与不可变区域；
7. `cache`：保存分享码、解析时间、源 URL 摘要、源文件 SHA-256 和最终目标 SHA-256，便于服务端变化后复现。

详细证据边界见 [`references/share-code-roadmap.md`](references/share-code-roadmap.md)。

## BNF 说明

BNF 是独立容器和固件路径，不沿用 DAB 的 `deb` 头部、双令牌区域或 `EOID` 尾标记。当前工具用于检查元数据、实验旧式书码和观察注册记录：

```bash
python3 scripts/bnf_tool.py inspect /path/to/book.bnf
python3 scripts/bnf_tool.py patch-old /path/to/book.bnf /tmp/book-patched.bnf --code 0xFC3A
python3 scripts/bnf_tool.py checkbin /path/to/check.bin
```

BNF 注册成功和实体 OID 播放是两个验证阶段。

## 维护与发布

每次修改后运行：

```bash
python3 -m compileall -q scripts tests
python3 -m unittest discover -s tests -v
python3 /path/to/skill-creator/scripts/quick_validate.py .
git diff --check
```

建议每个实机实验都保存：

- 源文件和输出文件 SHA-256；
- 点读笔型号指纹；
- 修改偏移及前后十六进制；
- 安装目标路径和回滚文件；
- 冷启动后的入口、正文和异常区域测试结果。

## License

[MIT](LICENSE)
