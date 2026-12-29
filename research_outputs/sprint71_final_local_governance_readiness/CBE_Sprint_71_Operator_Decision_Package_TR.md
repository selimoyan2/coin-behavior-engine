# CBE Master Sprint 71 — Operatör Karar Paketi (Türkçe)

1. **`DRAFT_V5` Özeti (`9280f716918d2269cf965f1db28d29f4729cc7a2d41e3009c27525450276ef9b`):** Backblaze/S3 zorunluluğu kaldırıldı, 8 kalıcı artık risk (`R71-01..R71-08`) kayıt altına alındı, 5 protokol kuralı netleştirildi, `G10_V2` / `G12_V2` yerel yönetişim profilleri tanımlandı ve 16 dosyalık geçişli bağlama manifestosu oluşturuldu.
2. **Yerel Yedekleme Ne Sağlar / Ne Sağlamaz?** SQLite Online Backup (WAL dahil), SHA-256 manifesto, yerel zincirli checkpoint ve 14 noktalı izole geri yükleme sağlar; ancak tam VPS kaybı, fiziksel disk arızası veya root sunucu ele geçirilmesine karşı bağımsız WORM koruması **sağlamaz** (`LOCAL_DURABILITY_WITHOUT_INDEPENDENT_IMMUTABILITY`).
3. **Kalan Ayrı Operatör Kararları (Birleştirilmeden Ayrı Onaylanır):**
   - **Karar 1 (Teknik Dağıtım):** Sprint 71 pasif kodlarının üretime aktarılması ve yerel yedekleme dizinlerinin doğrulanması (`G10_V2`/`G12_V2` üretim kabulü).
   - **Karar 2 (İstatistiksel Sözleşme):** 4 birincil karşılaştırma (`C vs B`, `D vs B`, `E vs D`, `F vs C`), `B=2000`, `L=7`, Holm-Bonferroni, `|ΔSharpe| >= 0.15`, `>= 120` geçerli gün eşiğinin onayı.
   - **Karar 3 (Portföy B Başarısız İlk Alım):** Portföy B'nin başlangıç BTC alımı başarısız olursa nakitte kalıp kalmayacağı (plansız tekrar alım yok).
   - **Karar 4 (Resmi Protokol Onayı — G03 & G08):** `DRAFT_V5` içeriğinin resmi onayı.
   - **Karar 5 (Seçenek B Nihai Yönetişim Onayı — G11):** Operasyonel sağlık görünürlüğü ve örtüşme taahhüdünün resmi onayı.
   - **Karar 6 (Resmi Protokol Kilidi — G04):** Onaylı protokolün kilitlenmesi.
   - **Karar 7 (Ayrı Gözlem Aktivasyonu — G14):** 180 günlük sanal portföy gözleminin başlatılması (ayrı yetki).
