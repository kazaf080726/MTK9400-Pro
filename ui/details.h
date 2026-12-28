// 自动从 v15 HTML 的 DETAILS 提取 —— 各页「详细」弹窗文本（HTML 片段）
#pragma once

static const char *kDetail_connect = R"HTML(<p><b>USB 还是 COM。</b>默认走 USB（WinUSB / libusb）通道：mtkclient 自动握手，不看 COM 号，不受口号漂移影响；preloader 的握手窗口只有 ~0.3s，USB 更稳、带宽也高。COM 串口只是后备 —— 口号会变、窗口难抓、带宽低，而且 exploit 救砖走不了串口。</p>
      <p><b>C16 / C17。</b>两种 ColorOS 的 Preloader 协议：C17 跳过 0xE1 GET_ME_ID 那一步。先试 C16，握手失败或超时再换 C17。</p>
      <p><b>引导文件。</b>自动载入 DA = OPLUS_DA_mt6991.bin、Auth = OPLUS_mt6991.auth（MT6991 + OPLUS DA 专用）；也可手动换。</p>
      <p><b>顺序。</b>等设备（22d9:0006 或 0e8d:201c）→ 握手 → 上传 DA1 → patch DA2 → printgpt。若识别到 fastboot（0e8d:201c 但不是 MTK 握手）会弹窗问：进入 MTK 深刷？同意 → 自动 fastboot reboot → 再插线进 Preloader。</p>
      <p><b>连不上时。</b>手机先关机（长按电源 10s），不按任何键插线 = Preloader；按住音量键 = BROM。别同时开两个实例抢同一台设备：会话会被打断，报 Read flash isn't supported。</p>
      <p><b>只读自检。</b>连接前先查 engine/mtk.py、OPLUS_DA_mt6991.bin、OPLUS_mt6991.auth、fastboot.exe、数据目录 —— 5 项都在才允许连接。</p>)HTML";

static const char *kDetail_parts = R"HTML(<p><b>GPT。</b>printgpt 读主 GPT（LBA1 的 header → 128 条分区项）：name / 起始 LBA / 扇区数 / 类型 GUID → 97 个分区。扇区 4096B：printgpt 按 512B 算的 total sectors 会多 28 扇区（124960793），用主 GPT 头的 backup_lba 纠正成 124960768。</p>
      <p><b>super。</b>18 个逻辑分区不在 GPT 里，来自 LP metadata（geometry @0x1000、header @0x3000）：每个分区的 extent → 绝对扇区。别的机型 super 可能同时有 _a / _b（_b 为 0 字节未用槽），映射时只取 size&gt;0 的。</p>
      <p><b>读 / 写 分区。</b>r / w 按分区名（索引 GPT 得起始 LBA）。wo / ro 是按字节偏移读写的原始版本，绕过 GPT。写前一定比大小：镜像 &gt; 分区容量直接拒绝。</p>)HTML";

static const char *kDetail_backup = R"HTML(<p><b>备份什么。</b>关键 18 个：nvram、nvdata、persist、proinfo、seccfg、frp、misc、boot_para、dram_para、cdt_engineering_a/b …（基带 / 引导链 / 一机一码）。全量 96 个：不含 userdata（太大）。</p>
      <p><b>产物。</b>manifest.json（每分区 SHA256 + size + 起始扇区）+ scatter.txt。恢复前校验 manifest / SHA256 / 大小 / 整盘容量 —— 任一不符直接拒绝。</p>
      <p><b>原理。</b>备份 = r &lt;分区&gt; &lt;文件&gt; 按扇区读；恢复 = w &lt;分区&gt; &lt;文件&gt; 写回；回读 SHA256 不一致就标失败。</p>
      <p><b>注意。</b>nvram / nvdata / persist 丢了不可再生 —— 官方固件包里也没有；备份到别的盘，别只放手机里。</p>)HTML";

static const char *kDetail_flash = R"HTML(<p><b>先预检再写。</b>镜像大小 ≤ GPT 分区容量 / LP 逻辑分区容量，超出直接拒绝（引擎可能静默截断）。sparse 镜像要先展开成 raw，再比较展开后的大小。</p>
      <p><b>系统包完整刷写。</b>读 super 的 LP metadata（0xE4800000 起 64KB）→ 每个逻辑分区按 extent 算绝对扇区：30 个 GPT 镜像写 _a / _b 双槽 = 60 次 w；16 个 super 逻辑镜像按 extent 用 wo 写进 super。preloader 跳过（写错更危险）。</p>
      <p><b>逻辑分区不能按名 w。</b>bootloader 的 fastboot 不认动态分区（只有 fastbootd 能刷）；所以用 wo 直接写 super 里的 extent。普通分区 w &lt;分区&gt; &lt;镜像&gt; 即可。</p>
      <p><b>失败即停。</b>某一步失败立刻中止（不再连续写 60 次）；日志里没有 Failed 才算成功；写完重启。xread: Wrong length 说明这台 DA 的 erase 不支持（e / es 都失败）。</p>
      <p><b>清数据。</b>不勾「保留数据」也不会跑 e userdata —— 这台 DA 不支持；需要清就进 Recovery：清除数据 → 格式化数据分区。</p>
      <p><b>按 Scatter / 自定义地址。</b>scatter：解析 physical_start / partition_size / file_name → 逐条 wo。自定义地址：直接 wo &lt;offset&gt; &lt;长度&gt; &lt;文件&gt;，无边界校验 —— 写错就砖，所以标实验性。</p>)HTML";

static const char *kDetail_gpt = R"HTML(<p><b>读。</b>mtkclient 读 GPT 只认主表，不回退备份表。主表在盘头 LBA1，备份表在盘尾（last LBA）。</p>
      <p><b>写。</b>用规范的 w gpt（裸写 user 区 0x0，不依赖现有表）；SGPT 是盘尾冗余副本，按名字补写即可，主表对就能启动。</p>
      <p><b>恢复。</b>写前先 ro 备份原表 → wo 写回 → 写后回读校验 CRC32；磁盘 GUID 与分区起始扇区不符直接拒绝。</p>
      <p><b>从 Scatter 重建（实验性）。</b>由 scatter 的 physical_start / size 生成 128 条分区项 → pgpt / sgpt。必须是完整 scatter（含 pgpt / sgpt）；简化 scatter 会漏分区，可能开不了机。</p>)HTML";

static const char *kDetail_tools = R"HTML(<p><b>常用。</b>擦除 / 恢复出厂 / 清 FRP（这台 DA 的 e 不支持，会回 xread: Wrong length —— 会失败）；重启（reset）；A/B 槽位（写 misc 0x800 的 slot 字节）；vbmeta（da vbmeta 改 verity 标志）；BL 解锁 / 上锁（da seccfg）；RPMB（da rpmb）；Preloader 读 / 写 / 擦；导出 BROM（da dumpbrom）；生成密钥（da generatekeys）；自定义地址 ro / wo；da poke 内存读写；super 解包 / 打包（按 LP extent）；printgpt。</p>
      <p><b>危险项。</b>擦除 / 恢复出厂 / 清 FRP / 写 Preloader / da poke 都会二次确认；能只读就不写。</p>)HTML";

static const char *kDetail_super = R"HTML(<p><b>super 重组。</b>按 super_def.json 的布局（分区顺序 / 大小 / group / block device）生成 LP metadata + super.img；支持 Virtual A/B、full OTA、my_preload / my_company 覆盖。输出可直接拿去「刷入」或 fastbootd。</p>)HTML";

static const char *kDetail_payload = R"HTML(<p><b>payload 解包。</b>payload.bin 是 Android A/B OTA 的载荷：manifest 里每个分区（partition_name / size / operation）→ 按 block 解压成 .img。支持增量 ops；支持本地路径或 http(s) URL。纯本地。</p>)HTML";

static const char *kDetail_lk = R"HTML(<p><b>LK 修补。</b>lk.img 是 bootloader（Little Kernel）。按 ARM64 指令语义找对应分支 / 字符串改写：伪装回锁、去黄字（boot state 提示）、去写保护。改的是 lk 的字节，不是改设备；重新刷入才会生效。</p><p><b>必须先清数据：</b>修补改变 BL 锁定状态 → TEE 解不开旧数据 → 卡解密。</p>)HTML";
