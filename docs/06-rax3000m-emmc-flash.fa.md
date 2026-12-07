<p align="center">
  <a href="06-rax3000m-emmc-flash.md">Русский</a> | <a href="06-rax3000m-emmc-flash.en.md">English</a> | <b>فارسی</b> | <a href="06-rax3000m-emmc-flash.zh.md">简体中文</a>
</p>

---

# درس ۶: فلش کردن RAX3000M eMMC با پارتیشن‌بندی دستی

**هدف:** نصب قدم‌به‌قدم میان‌افزار (از جمله Padavanonly) روی مدل eMMC روتر RAX3000M در مواردی که sysupgrade استاندارد ممکن نیست؛ با چیدمان درست GPT، تنظیم bootenv و نوشتن پارتیشن‌ها از راه SSH.

> **هشدار:** همهٔ عملیات eMMC با دستور `dd` بالقوه خطرناک‌اند. تنها یک رقم اشتباه ممکن است دستگاه را از کار بیندازد. اگر سراغ نصب دستی می‌روید، نسخهٔ پشتیبان بگیرید و به UART دسترسی داشته باشید.

---

## چه زمانی لازم است؟

*   دستگاه هنوز چیدمان GPT سفارشی ندارد (مثلاً OpenWrt استاندارد یا Keenetic روی آن است) و sysupgrade از نصب تصویر خودداری می‌کند.
*   از میان‌افزار دیگری (OpenWrt، ‏ImmortalWrt یا Keenetic) به Padavanonly یا ساخت دیگری می‌روید که چیدمان پارتیشن مخصوص خود را لازم دارد.

**رفتن از Keenetic به Padavanonly:** اول با دستورالعمل رسمی OpenWrt استاندارد را نصب کنید و سپس مراحل eMMC زیر را دنبال کنید.

---

## محدودیت‌ها و خطرها

*   **eMMC:** داده مستقیماً در حافظهٔ غیرفرّار نوشته می‌شود. انتخاب پارتیشن یا آفست نادرست می‌تواند دستگاه را از کار بیندازد.
*   **`dd`:** همیشه دستگاه را با `lsblk`، نام فایل‌ها را و مقدارهای `seek` و `count` را دوباره بررسی کنید.
*   **UART:** برای نخستین نصب دستی، دسترسی به کنسول U-Boot توصیه می‌شود تا در صورت بروز مشکل bootenv را بازیابی کنید.
*   **پشتیبان:** در صورت امکان، یک تصویر کامل از eMMC یا دست‌کم کپی پارتیشن `factory` (کالیبراسیون Wi‑Fi) ذخیره کنید.

---

## فایل‌های لازم

فایل‌های زیر را آماده کنید و مثلاً با WinSCP به `/tmp` روتر بفرستید:

*   **GPT:** جدول پارتیشن استاندارد یا دارای swap ‏(۲ گیگابایت). فایل‌ها را از گفت‌وگوی 4pda بگیرید یا با [bl-mt798x-dhcpd](https://github.com/Yuzhii0718/bl-mt798x-dhcpd) تولید کنید. دستورهای زیر نسخهٔ دارای swap یعنی `gpt-rax3000m-emmc-swap.bin` را استفاده می‌کنند. برای چیدمان بدون swap، نام فایل متفاوت است؛ مثلاً `gpt-rax3000m-emmc.bin`. مقدارهای `seek` در فرمان‌های dd یکسان می‌مانند.
*   **بوت‌لودر (FIP):** فایل `u-boot.fip` از ساخت خودتان یا مخزن [bl-mt798x-dhcpd](https://github.com/Yuzhii0718/bl-mt798x-dhcpd).
*   **هسته و rootfs:** فایل‌های `kernel.bin` و `rootfs.bin` را با ابزار آرشیو (مانند 7z) از تصویر sysupgrade استخراج کنید.

به کمک دستور زیر بررسی کنید که eMMC با نام `mmcblk0` شناسایی شده باشد:

```bash
lsblk
```

---

## گام ۰: تنظیم Bootenv در U-Boot

اگر `bootargs` و `bootcmd` درست نباشند، روتر میان‌افزار جدید را راه‌اندازی نمی‌کند.

### نصب ابزارها

```bash
opkg update
opkg install uboot-envtools
```

### پیکربندی fw_env

محل ذخیرهٔ محیط U-Boot را به ابزار معرفی کنید:

```bash
echo "/dev/mmcblk0p1 0x0 0x80000" > /etc/fw_env.config
```

بررسی کنید:

```bash
fw_printenv
```

اگر متغیرها چاپ شدند به مرحلهٔ نوشتن بروید.

### تنظیم متغیرهای بوت

```bash
fw_setenv bootargs "console=ttyS0,115200 root=/dev/mmcblk0p5 rootwait"
fw_setenv bootcmd 'mmc dev 0; gpt setenv mmc 0 kernel; mmc read ${loadaddr} ${gpt_part_addr} ${gpt_part_size}; bootm ${loadaddr}'
```

راستی‌آزمایی:

```bash
fw_printenv bootargs
fw_printenv bootcmd
```

خروجی باید رشته‌های درست را، شامل `${loadaddr}`، بدون قسمت خالی نشان دهد.

---

## گام ۱: نوشتن داده‌ها

نام فایل‌ها و مقدارهای `seek` باید با GPT و دستورالعمل تثبیت‌شدهٔ شما یکی باشند. در زیر مقادیر معمول RAX3000M eMMC آمده‌اند.

**نوشتن جدول پارتیشن (GPT):**

```bash
dd if=/tmp/gpt-rax3000m-emmc-swap.bin of=/dev/mmcblk0 bs=512 count=34 conv=notrunc
```

**نوشتن بوت‌لودر (U-Boot / FIP):**

```bash
dd if=/tmp/u-boot.fip of=/dev/mmcblk0 bs=512 seek=13312 conv=notrunc
```

**نوشتن هسته:**

```bash
dd if=/tmp/kernel.bin of=/dev/mmcblk0 bs=512 seek=21504 conv=notrunc
```

**نوشتن rootfs:**

```bash
dd if=/tmp/rootfs.bin of=/dev/mmcblk0 bs=512 seek=152576 conv=notrunc
```

---

## گام ۲: نهایی‌سازی

پیش از راه‌اندازی دوباره، داده‌ها را روی دیسک همگام کنید:

```bash
sync
```

چند ثانیه صبر کنید. اگر چیدمان دارای swap است:

```bash
mkswap /dev/mmcblk0p7
```

سپس:

```bash
reboot
```

نخستین راه‌اندازی ممکن است به‌دلیل آماده‌سازی پارتیشن‌ها بیشتر طول بکشد. پس از بوت موفق توصیه می‌شود sysupgrade واقعی را از آرشیو کامل میان‌افزار نصب کنید تا vermagic و مجموعهٔ تصاویر درست باشند.

---

## رفع عیب

### تنظیمات ذخیره نمی‌شوند (overlay سوار نشده است)

اگر تنظیمات با هر راه‌اندازی دوباره از نو تنظیم می‌شوند، شاید اندازهٔ سامانهٔ فایل پارتیشن overlay ‏(`/dev/mmcblk0p6`) با GPT تازه همخوان نباشد. سیستم پارتیشن «خراب» را سوار نمی‌کند.

**«روش خراب‌کردن سربرگ»** (وقتی Failsafe در دسترس نیست): سربرگ پارتیشن را پاک کنید تا سیستم در بوت بعد آن را خالی تشخیص دهد و دوباره قالب‌بندی کند.

از راه SSH:

```bash
dd if=/dev/zero of=/dev/mmcblk0p6 bs=4096 count=100 conv=notrunc
reboot -f
```

پس از بوت، overlay دوباره ساخته می‌شود. اگر از GPT با swap استفاده می‌کنید، swap را هم دوباره تنظیم کنید:

```bash
mkswap /dev/mmcblk0p7
uci set fstab.@swap[-1]=swap
uci set fstab.@swap[-1].device='/dev/mmcblk0p7'
uci set fstab.@swap[-1].enabled='1'
uci commit fstab
/etc/init.d/fstab boot
```

### روتر بالا نمی‌آید ولی کنسول U-Boot از راه UART در دسترس است

اگر بوت از کار افتاده، پارامترها را دستی در U-Boot تنظیم کنید:

```
setenv bootargs "console=ttyS0,115200 root=/dev/mmcblk0p5 rootwait"
setenv bootcmd "mmc dev 0; gpt setenv mmc 0 kernel; mmc read ${loadaddr} ${gpt_part_addr} ${gpt_part_size}; bootm ${loadaddr}"
saveenv
reset
```

### دستورهای مفید

**استخراج پارتیشن `factory` (کالیبراسیون) از نسخهٔ پشتیبان کامل:**

```bash
zcat full_backup.img.gz | dd of=factory.bin bs=512 skip=$((0x2400)) count=$((0x1000)) status=progress
```

**مقایسهٔ هش فایل و پارتیشن (مثلاً factory):**

```bash
sha256sum /tmp/factory.bin
dd if=/dev/mmcblk0p2 bs=2M count=1 | sha256sum
```

---

## همچنین ببینید

*   **تولیدکنندهٔ GPT:** ‏[bl-mt798x-dhcpd](https://github.com/Yuzhii0718/bl-mt798x-dhcpd) برای چیدمان سفارشی، از جمله swap.
*   **تصاویر و ساخت‌های آماده:** گفت‌وگوی 4pda و [Releases](https://github.com/iqubik/routerFW/releases) را ببینید. برای سفارشی‌سازی، از [سازندهٔ RouterFW](https://github.com/iqubik/routerFW) و [درس ۳](03-source-build.fa.md) استفاده کنید.

بازگشت به [فهرست درس‌ها](index.fa.md).
# checksum:MD5=6a254a096f1d36b8c90a6cf5a91ee432