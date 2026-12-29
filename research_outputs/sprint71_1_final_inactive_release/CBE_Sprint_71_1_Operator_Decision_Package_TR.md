# CBE MASTER SPRINT 71.1 — OPERATÖR KARAR PAKETİ (ÖZET)

## 1. Sadeleştirilmiş Depolama Yönetişimi
- **Mod:** `LOCAL_PERSISTENCE_ONLY_BACKUPS_DEFERRED`
- Harici depolama (Backblaze B2 / Amazon S3) kullanılmıyor.
- Günlük yerel yedekleme, zamanlanmış checkpoint, otomatik saklama (retention) ve yedekleme/kurtarma tatbikatları operatör kararıyla bu aşamada devre dışı bırakıldı.
- Mevcut SQLite WAL kalıcılığı, atomik muhasebe, `Decimal ROUND_DOWN` kuralları, olay hash zinciri ve 4 varlıklı 5 dakikalık piyasa verisi toplayıcısı (`341` ortak saatlik mum >= 169) korunmaktadır.
- **Açık Risk Beyanı:** Yerel SQLite kalıcılığı, tam VPS kaybına, fiziksel disk arızasına veya yetkili sunucu ele geçirilmesine karşı koruma sağlamaz.

## 2. Protokol Adayı (`DRAFT_V6`)
- **Dosya:** `CBE_Paper_Portfolio_Observation_Protocol_DRAFT_V6.json`
- **SHA-256 (LF):** `583337e0fea25e53a6f3db925e0b3a568a8160cde512a2b46c531adae9b66da9`
- **Durum:** `DRAFT_NOT_LOCKED` (kilitlenmedi, gözlem başlamadı, 0 işlem).

## 3. Kalan 7 Temel Operatör Kararı (+ Tek Üretim Dağıtım Onayı)
1. **Nihai İstatistiksel Sözleşme:** 5 karşılaştırmalı sabit aile (`H1: C vs B`, `H2: D vs B`, `H3: D vs C`, `H4: E vs D`, `H5: F vs C`), Holm-Bonferroni, `B=2000`, `L=7 gün`, `alpha=0.05`, takvim boşluklarının birleştirilmemesi.
2. **Portföy B Başlangıç Alım Hatası Politikası:** Onaylı pencerede BTC alımı başarısız olursa nakit korunur, takvim sıfırlanmaz, B-bağımlı karşılaştırmalar sonuçsuz (`INCONCLUSIVE`) işaretlenir.
3. **`DRAFT_V6` İçeriği ve Sadeleştirilmiş Depolama Risk Kabulü:** Yedeklemenin bu aşamada ertelendiğinin ve bağımsız felaket kurtarma olmadığının kabulü.
4. **Nihai Yürütme Sözleşmesi Onayı:** 17 parametre (`10 bps` komisyon + `5 bps` kayma, bid/ask, `10 USDT` alt sınır, `ROUND_DOWN`).
5. **Seçenek B Bilimsel İzolasyon Yönetişim Onayı:** Gözlem boyunca performans gizliliği, yalnızca operasyonel sağlık görünürlüğü.
6. **Resmi Protokol Kilidi (Protocol Lock).**
7. **Ayrı Sanal Portföy Gözlem Aktivasyon Yetkisi** (6 portföy, 60.000 sanal USDT, 180 gün).

**Üretim Dağıtım Notu:** `release/sprint71-1-final-inactive-production` dalı pasif üretim adayı olarak hazırdır; `main` birleştirmesi ve Coolify dağıtımı yalnızca açık üretim dağıtım onayınızla yapılacaktır.
