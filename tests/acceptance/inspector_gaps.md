# Инспектор: повторная проверка 15 проблемных образцов

14.11.2026 все доступные бинарники из исходного списка повторно проверены
текущим Docker-инспектором. Для 12 восстановленных файлов отдельно подтверждены
идентичность OpenWrt и rootfs extraction; итоговый exit code полного аудита не
равен нулю, потому что историческим коллекциям не хватает build snapshot, а XR30
также имеет несовпадение исторического SHA-манифеста. Это provenance/integrity
проблемы, не ошибка распаковки. Отчёты и слепки сохранены в
`artifacts/acceptance/inspector-recheck-20261114/`.

| № | Образ | SHA256 образа | Результат инспектора | Остаточный пробел |
|---:|---|---|---|---|
| 1 | NanoPi R3S ext4 `.img.gz` | `0682e1f828ca7d69fce2c741d3542d4597e59dd9460560e93cfee6c338bdb396` | OpenWrt identity PASS; rootfs 1293 объектов | Исторический build snapshot отсутствует |
| 2 | NanoPi R3S squashfs `.img.gz` | `c7e2847fd4e879f83efeefed1c370745b9e3fe9826decf47282fbad001660d4c` | OpenWrt identity PASS; rootfs 1293 объектов | Исторический build snapshot отсутствует |
| 3 | NanoPi R5C ext4 `.img.gz` | `443c2b162ce510c156e4371e5a3268a805e4adf403b364c9b130d253bac31e73` | OpenWrt identity PASS; rootfs 2501 объект | Исторический build snapshot отсутствует |
| 4 | NanoPi R5C squashfs `.img.gz` | `191ce8efd528359b008b7a35ca13befe236b80133bd8c92b08b2132e91e2b5a3` | OpenWrt identity PASS; rootfs 2501 объект | Исторический build snapshot отсутствует |
| 5 | Radxa Rock 5T ext4 `.img.gz` | `ad2fa6b672edd203f13e1395138c01e21c25eabb63a33a0a4ed5449839f84d90` | OpenWrt identity PASS; rootfs 2260 объектов | Исторический build snapshot отсутствует |
| 6 | Radxa Rock 5T squashfs `.img.gz` | `7f568df046616d97e7e2fa84521b6adbe84143ff42027cc158f8029429be89c1` | OpenWrt identity PASS; rootfs 2260 объектов | Исторический build snapshot отсутствует |
| 7 | Giga 24.10.4 factory | `53acdfa27ad775961e7daf589ddb5525f45698d7efaf7f86aa6bd6e2c4de9c75` | OpenWrt identity PASS; rootfs 1772 объекта | Historical snapshot отсутствует |
| 8 | Giga 24.10.5 main factory | `06f4c15e043587a8917f79c6656bf5d0aac3988cc76bb5c8cb8e292f9b18b5c6` | OpenWrt identity PASS; rootfs 3600 объектов | Historical snapshot отсутствует |
| 9 | Giga 24.10.5 repeater factory | `b5f594beefcc66be8c5a83d99a1c045a91932b4711a53eb9ba920f1ad8dd97ee` | OpenWrt identity PASS; rootfs 2933 объекта | Historical snapshot отсутствует |
| 10 | S1010 Sercomm CPJ factory | `02f459135450a053b3aa6f658dd48d5ce82cacac24c9c8a27f8ca7270526f67c` | OpenWrt identity PASS; rootfs 1321 объект | Старой коллекции не хватает snapshot; та же точная image SHA прошла свежую R08 acceptance-сборку |
| 11 | XR30 NAND factory | `1b572d9ab1ff1f2be6a22075fb0c4b15ec3be6fad943d565b77284e85864973a` | OpenWrt identity PASS; rootfs 4414 объектов | Не совпадает старый SHA manifest; snapshot отсутствует |
| 12 | XR30 stock factory | `cac0bfdfd432cce2ef9dee571b7445a8e3dcb4ce51bc9ac1de0de58fb84d42de` | OpenWrt identity PASS; rootfs 4414 объектов | Не совпадает старый SHA manifest; snapshot отсутствует |
| 13 | ITB, в старом сообщении `Permission denied` | SHA/путь не восстановлены | Не проверен конкретный исторический бинарник | В сохранённых логах нет исходной ошибки или пути; не подменять произвольным ITB |
| 14 | Второй ITB, `Permission denied` | SHA/путь не восстановлены | Не проверен конкретный исторический бинарник | Та же нехватка первичного лога |
| 15 | Мультипрофильный RAX `.itb` (`cmcc_rax3000me`) | `9afebec568cc6e0f7091c7ace8b9c882b259cbf1621f2ad9e4e8cae11ed2fd8c` | По `profiles.json` выбран `cmcc_rax3000me`; rootfs PASS, 4414 объектов | Старый snapshot отсутствует; SHA manifest не покрывает `build.config` |

Повторно проверенные 12 файлов — 12 отдельных image SHA (в том числе разные
factory-обёртки XR30 с одинаковым rootfs-tree SHA). Они прошли extraction, но
не превращаются из-за этого в исторический end-to-end PASS: для старых сборок
нельзя задним числом доказать build-time профиль, config и feed provenance.

Точные пути исходных ITB-ошибок 13–14 нельзя восстановить из имеющихся отчётов.
В репозитории есть множество RAX `.itb`, но выбор похожего по имени не докажет,
что это те же файлы. Нужны исходные error-логи/пути. Дополнительная проверка
старого `cmcc_rax3000m-squashfs-sysupgrade.itb` из той же multiprofile-коллекции
показала, что FIT содержит gzip-kernel и FDT, а `rootfs-1` имеет нулевой размер;
сигнатуры rootfs в образе нет. Rootfs extraction FAIL здесь корректен: нельзя
подменять отсутствующую файловую систему другим subimage. Это не доказывает, что
данный файл был одним из двух исторических `Permission denied` случаев.

## Первый минимальный smoke

Для быстрой проверки экстрактора достаточно повторять три бинарника с закреплённым
SHA: один `.img.gz`, один Sercomm Giga factory и S1010 CPJ factory. Текущий прогон
показал extraction PASS на всех трёх классах. Отдельно держать негативные fixture
tests на произвольный TAR, битый gzip/ITB и symlink traversal; они запускаются
offline в TestGate. Историческую provenance-проверку проводить отдельно от
проверки распаковки, чтобы успешное извлечение не маскировало отсутствующие
snapshot/mанifest.
