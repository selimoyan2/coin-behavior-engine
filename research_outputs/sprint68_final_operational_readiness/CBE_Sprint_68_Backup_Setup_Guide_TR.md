# CBE Sprint 68 — Şifreli Dış Yedekleme (Off-Host Backup) Operatör Kurulum Rehberi

1. **Sağlayıcı Seçimi:** S3 Object Lock (versiyonlama + silme koruması) destekleyen bir dış depolama seçin (örn. Amazon S3 veya Backblaze B2; satın alma öncesi Object Lock desteğini doğrulayın).
2. **Ayrı Bucket ve Kısıtlı Yetki:** Yalnızca yedek yükleme (`PutObject`) yapabilen ayrı bir kimlik ve yalnızca geri yükleme (`GetObject`) yapabilen ayrı bir kimlik oluşturun.
3. **İstemci Taraflı Şifreleme Anahtarı:** Sunucu dışında güvenli bir `age` veya GPG anahtarı üretin; özel anahtarı kesinlikle Git'e veya sohbete yapıştırmayın.
4. **Sunucu Yapılandırması:** Coolify / sunucu gizli değişkenleri üzerinden `CBE_GOV_BACKUP_DEST` ve `CBE_GOV_BACKUP_KEY_ID` değerlerini tanımlayın (değerleri loglara yazdırmayın).
5. **İlk Doğrulama:** İlk şifreli yedeği alın, izole geçici bir dizine geri yükleyin, `PRAGMA integrity_check` ve hash-chain doğrulamasını kontrol edin.
