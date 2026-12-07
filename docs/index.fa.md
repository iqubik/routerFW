# file: docs/index.fa.md
<p align="center">
  <a href="index.md">🇷🇺 Русский</a> | <a href="index.en.md">🇺🇸 English</a> | <b>فارسی</b> | <a href="index.zh.md">简体中文</a>
</p>

---

# درس‌های سازندهٔ همه‌کارهٔ OpenWrt

این مجموعه از مبانی تا روش‌های پیشرفته، کار با سازندهٔ همه‌کاره را آموزش می‌دهد.

## فهرست

1. [**درس ۱: آشنایی با سازنده**](./01-introduction.fa.md)
   * این ابزار چیست، چه مسئله‌هایی را حل می‌کند و مزیت‌های اصلی آن چیست.
2. [**درس ۲: همزاد دیجیتال تنظیمات روتر**](./02-digital-twin.fa.md)
   * راهنمای عملی ثبت تنظیمات روتر در یک پروفایل و یک روند ساخت قابل استفادهٔ مجدد.
3. [**درس ۳: ساخت از کد منبع؛ بیشترین کنترل**](./03-source-build.fa.md)
   * کار با حالت `Source Builder` در یک نمونهٔ واقعی، با استفاده از `defconfig` و `menuconfig` برای ساخت‌های پیچیده.
4. [**درس ۴: حالت پیشرفتهٔ ساخت از منبع؛ وصله‌ها، راهکارها و بسته‌های سفارشی**](./04-adv-source-build.fa.md)
   * کار با `vermagic`، اعمال وصله‌ها، افزودن برنامه‌های ثالث از منبع و مدیریت feedها.
5. [**درس ۵: سامانهٔ پیشرفتهٔ وصله‌کردن کد منبع**](./05-patch-sys.fa.md)
   * سفارشی‌سازی ساخت با تغییر مستقیم کد OpenWrt از طریق «پوشش آینه‌ای».
6. [**درس ۶: فلش‌کردن RAX3000M eMMC**](./06-rax3000m-emmc-flash.fa.md)
   * چیدمان دستی GPT، محیط بوت، نوشتن پارتیشن‌ها از طریق SSH و عیب‌یابی پوشش و U-Boot.
7. [**درس ۷: عیب‌یابی و پرسش‌های متداول**](./07-troubleshooting-faq.fa.md)
   * محدودیت‌های ساخت (zapret/nfqws)، نکات دستگاه‌ها و پیوند به درس‌های مرتبط.
8. [**درس ۸: گنجاندن APK/IPK در Image Builder**](./08-ib-apk-import-embed.fa.md)
   * افزودن بستهٔ سفارشی در حالت IB، اعتبارسنجی خودکار نام فایل APK، رسیدگی به معماری‌های noarch/all و پویشگر APK.
9. [**درس ۹: مجوزهای فایل**](./09-file-permissions.fa.md)
   * حفظ مجوزهای فایل هنگام ساخت و استفاده از پوشش فایل‌ها.

## معماری پروژه

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/iqubik/routerFW/output/architecture-tetris-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="https://raw.githubusercontent.com/iqubik/routerFW/output/architecture-tetris.svg">
  <img alt="تتریس نسخه‌ها: بخش‌های معماری بر اساس تاریخ انتشار" src="https://raw.githubusercontent.com/iqubik/routerFW/output/architecture-tetris.svg" width="800" height="160">
</picture>

* [**معماری و جریان پردازش**](./ARCHITECTURE_fa.md): نمودارهای متنی همهٔ مراحل ساخت.
* [**نمودارهای Mermaid**](./ARCHITECTURE_diagram_fa.md): نمودار جریان آغاز به کار، منو، ساخت، پاک‌سازی و Menuconfig.
* [**نقشهٔ توسعهٔ پروژه**](./map.fa.md): دوره‌ها، نسخه‌های CHANGELOG و نمای رشد پروژه.

---

[**ممیزی پروژه**](audit.fa.md#routerfw-project-audit): وضعیت مخزن، قراردادها و ریسک‌ها.
# checksum:MD5=2fa12711f011ca3cd2d3f06b3e4a5a4d