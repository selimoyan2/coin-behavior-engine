# CBE Sprint 69 — Operatör Karar Paketi (Kararlar A – H)

> **Not:** Bu kararların hiçbiri tek başına protokol kilidi veya sanal portföy aktivasyonu anlamına gelmez.

- **KARAR A — `DRAFT_V3` Protokol İçeriği:** Kanonik SHA-256 `52d8e314781069d4c7a425d1b7591238052579ae1f70713d1faaba28555e6cde` (`UTF-8`, LF). 6 portföy, 180 gün (4320 saat), 168 saatlik dengeleme, 0.05 ölü bant ve yeni zaman damgalı yürütme/yedekleme bağlamalarını içerir.
- **KARAR B — Yürütme Sözleşmesi V3 Parametreleri:** Maksimum saat belirsizliği (`2000 ms`), teklif yaşı (`5000 ms`), karar-edinim gecikmesi (`30000 ms`), minimum tutar (`10 USDT`).
- **KARAR C — Maliyet Modeli:** Alışta `ask * 1.0005`, satışta `bid * 0.9995` (gözlenen spread + 5 bps ek kayma) ve `10 bps` komisyon.
- **KARAR D — Likidite, İptal ve Çoklu Varlık Eksik Dengeleme:** Varsayılan öneri: kısmi dolum yok, yetersiz likiditede iptal; çoklu varlıkta eksik bacak için 3 seçenekten biri (tümünü iptal / uygun bacakları uygula / duraklat).
- **KARAR E — Dış Yedekleme Sağlayıcısı:** Önerilen birincil sağlayıcı **Backblaze B2 Object Lock**, yedek sağlayıcı **Amazon S3 Object Lock**.
- **KARAR F — Saklama Süresi ve Checkpoint Yapılandırması:** Günlük yedek + haftalık/günlük checkpoint, 730 gün gözlem saklama, `CBE_GOV_BACKUP_DEST` & `CBE_GOV_BACKUP_KEY_ID` tanımlanması.
- **KARAR G — Seçenek B (Kontrollü Örtüşme) ve Dashboard Görünürlüğü:** Örtüşme kabulü + görünürlük düzeyi seçimi (veya Seçenek C erteleme).
- **KARAR H — Gelecek Sprint 70 Üretim Dağıtımı:** Sprint 68–69 kodlarının pasif modda üretime aktarılması için ayrı dağıtım izni.
