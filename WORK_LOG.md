# Çalışma günlüğü

## 2026-11-09 — Başlangıç ve mimari karar
- İstek ve kod tabanı incelendi: Flask, kullanıcı/profil/konu takibi, senkron arXiv; canlı arama cache'i ve Semantic Scholar yok.
- En küçük uyumlu geçiş: mevcut hesap ve HTML arayüzünü WSGI üzerinden koruyan tek FastAPI servisi; async arama, SQLite cache ve bildirim modülleri eklenecek.
- Varsayılan düşük kaynak hedefi: tek Uvicorn worker + kalıcı SQLite disk; mevcut PostgreSQL ve üç VM Terraform örnekleri eski kurulum olarak korunacak.
- Öncelik: provider adapter, normalizasyon/tekilleştirme/RRF, filtre/sıralama, cache/oturum/sayfalama, tolerans; ardından isteğe bağlı bildirim.
- Ücretli servis, bulut kaynağı, domain veya e-posta satın alınmayacak. API anahtarları environment üzerinden.
- Doğrulama: eski testler + odaklı yeni testler; gerçek sağlayıcı denemeleri ayrıca raporlanacak. İnsan etiketlemesi olmadan arama kalitesi metrikleri uydurulmayacak.

## 2026-11-09 — Arama ve arayüz
- Tek ASGI servis eklendi: mevcut Flask kullanıcı/profil/konu rotaları korunuyor; yeni arama FastAPI + paylaşılan `httpx.AsyncClient` kullanıyor.
- arXiv (200) ve S2 (100) relevance havuzları, sağlayıcıya özel pacing, sınırlı retry/backoff, 429/Retry-After ve bağımsız hata toleransı eklendi.
- Ortak modelde null metadata, DOI/arXiv ID ve temkinli başlık eşleştirmesi, metadata birleşimi ve RRF k=60 uygulandı.
- SQLite WAL/TTL, kullanıcıya bağlı cache/oturum, 20 sonuç/sayfa ve cursor ile havuz genişletme eklendi. Sadece görüntülenen sayfaların öneki sabit; diğer adaylar yeniden sıralanır.
- Tarih, arXiv kategori, akademik alan, OA ve minimum atıf filtreleri; newest/citations için uygun kaynak sorguları eklendi. S2 bulk sabit en fazla 1000 kayıt döndürebildiği için sorted başlangıç havuzu bu modlarda daha büyük olabilir.
- Eski arayüzde arama/filtre/sayfa/genişletme ve kayıtlı arama kontrolleri eklendi; hesap ve profil akışı korunuyor.
- Compose artık tek servis + kalıcı SQLite volume; systemd örneği tek Uvicorn worker. Eski üç VM Terraform yapısı değiştirilmedi/uygulanmadı.

## 2026-11-09 — İkinci aşama bildirimler
- İsteğe bağlı Resend adapter, e-posta ile ikinci onay, kayıtlı filtreler, abonelikten çıkma, e-posta değiştiğinde kapatma, scheduler Bearer endpoint'i eklendi.
- Varsayılan gönderim kapalı. Günlük/aylık 90/2700 muhafazakâr bütçe, kullanıcı+makale ledger'ı ve idempotent mail batch'leri var. Gerçek e-posta gönderilmedi.
- Resmî belgeler kontrol edildi: arXiv 3 sn / 2000 sayfa / 30000 erişim, S2 relevance 100 sayfa / 1000 erişim ve ticari genişletilmiş lisans, Resend 100/gün 3000/ay ve 24 saat idempotency.
- Uygun bölgelerde kalıcı diskli küçük Compute Engine VM tercih edildi. Cloud Run'ın geçici RAM dosya sistemi SQLite kalıcılığı için uygun değil; ücretli altyapı/domain/servis etkinleştirilmedi.

## 2026-11-09 — İlk doğrulama
- Eski 11 test geçti; arama/bildirim testleriyle toplam 21 test geçti (ilk tur). Birleşme sonrası görünen makale kimliğinin değişmesi testte yakalanıp düzeltildi.
- Gerçek API smoke: arXiv 3/3 kayıt, yaklaşık 751 ms, 1 HTTP çağrısı. S2 anahtarsız deneme 3 sınırlı girişimden sonra geçici sağlayıcı hatası; arXiv fallback'i kullanılabilir.
- 20 gerçek akademik sorgu için canlı toplama başlatıldı; sonuçlar ve performans ayrıca aşağıda kaydedilecek. İnsan ilgililik etiketleri olmadan Precision/nDCG hesaplanmayacak.

## 2026-11-09 — Tamamlanan ölçüm ve son kontroller
- 20 gerçek sorgu çalıştırıldı (`evaluation/queries.json`). arXiv: 20/20 HTTP denemesi başarılı. S2 anahtarsız: 58 HTTP denemesinde 2 başarı; 20 sorgunun yalnızca 2'si iki sağlayıcıyla tamamlandı. İki sağlayıcılı kalite karşılaştırması bu koşulda geçerli değil.
- Bu Mac/Python 3.11 ölçümü: ilk sonuç p50=2935.07 ms / p95=4356.89 ms; tamamlama p50=10185.26 ms / p95=10921.50 ms; cache tekrarı p50=2.74 ms / p95=10.69 ms. 20/20 tekrar cache hit. CPU=3.34 s; tepe RSS=97.69 MiB. Bunlar VM kapasite/yük testi değildir.
- Özet sürümlenebilir dosya: `evaluation/local-2026-11-09-performance.json`. Ham metadata, SQLite cache, ranking ve boş insan değerlendirme tablosu: `evaluation/runs/local-2026-11-09/` (gitignored).
- Precision@10/nDCG@10 sayısı üretilmedi. Skorlama komutu doldurulmamış ilgililik alanlarını reddetti; hem iki sağlayıcı başarılı bir yeni koşu hem bağımsız 0/1/2 etiketler gerekir.
- Gerçek Uvicorn HTTP akışı doğrulandı: kayıt 201, oturumlu HTML arama kontrolleri, 200 adaylık ilk arama (yaklaşık 661 ms), sağlayıcı hatasına rağmen 200 sonuç, tekrar sorguda cache hit ve OpenAPI 200.
- Son test turu: 23 test geçti. Eski 11 test dahil. Yeni kapsama: sağlayıcı parametre/limitleri, gerçek 3 sn pacing ile 429 retry, fallback/çift hata, unknown filtreleri, bridge tekilleştirme, RRF, sayfa tutarlılığı/genişletme/cache, kullanıcı izolasyonu, opt-in/opt-out, kota/idempotency, tekrarsız ardışık digest ve e-posta değişimi.
- JS syntax, Python compile ve git diff whitespace kontrolleri geçti. İzole wheel build geçti; ASGI/arama/bildirim modülleri ile HTML/static dosyaları pakette kontrol edildi. İlk `--no-build-isolation` denemesi ortamda wheel olmadığı için başarısızdı; standart izole build ile çözüldü.
- Docker CLI bu ortamda yok; container build/Compose ve gerçek GCP dağıtımı çalıştırılmadı. Tarayıcıda görsel kontrol yapılmadı; arayüz HTTP şablon kontrolleri ve JS syntax ile doğrulandı.
- Bilinen bağımlılık uyarıları: mevcut Starlette WSGI köprüsü ve TestClient'ın httpx desteği deprecated uyarısı veriyor; bu sürümde çalışıyor. Gelecek framework güncellemesinde köprü yeniden değerlendirilmeli.
- Bildirimler varsayılan kapalıdır. Resend domain/SPF/DKIM/key ve kullanıcı e-posta onayı olmadan gerçek bildirim gönderilmedi. 23 saati aşan belirsiz mail batch'leri manuel inceleme gerektirir. Çok geniş bildirim havuzları aday üst sınırıyla sınırlıdır; eksik taramada watermark ilerletilmez.
- Tek worker/replica şartı, S2 ticari lisans şartı, Cloud Run/SQLite kalıcılık sınırı ve çalıştırma komutları README'de açıklandı.
- Yerel `.env` yoksa rastgele SECRET_KEY/SCHEDULER_SECRET ile oluşturuldu (0600, gitignored); mevcut dosya korunur, anahtarlar loglanmaz.
- Sonradan görülen kullanıcıya ait `Agent.md` dosyasına dokunulmadı. Commit/push veya ücretli kaynak oluşturma yapılmadı.
- Uvicorn erişim logları önerilen tüm giriş noktalarında kapatıldı; URL'deki sorgu ve bildirim token'larının loglanmasını engeller. Reverse proxy'de de aynı politika uygulanmalı.
- Güncel yerel servis http://127.0.0.1:5100 üzerinde çalışır halde bırakıldı. Yeniden başlatma sonrası health=200, login gate=200, oturumsuz search=401, docs=200 doğrulandı.

## 2026-11-09 — OpenAlex + Crossref entegrasyonu
- Kullanıcının yeni talebi üzerine varsayılan kaynaklar arXiv + OpenAlex + Crossref oldu. Başlangıç havuzu 200 + 100 + 100 aday; S2 yalnız anahtarı varsa otomatik eklenir (test/eski kıyas için açık kaynak listesiyle de seçilebilir).
- `.env` içindeki `OPEN_ALEX_API_KEY` bulundu; mevcut ad ve standart `OPENALEX_API_KEY` desteklenir. Anahtarın içeriği yazdırılmadı, değiştirilmedi. Canlı key denemesi HTTP200; kullanım meta'sı normal arama için $0.001 gösterdi.
- OpenAlex adapter: 100'lük cursor sayfaları, kaynakta tarih/OA/minimum atıf filtreleri, relevance/newest/citations sorguları; ters özet indeksi metne dönüştürülür. Crossref adapter: anahtarsız arama, kaynakta tarih filtresi, DOI/metadata ve kendi kapsamındaki atıf sayısı, XML/JATS özet temizliği. Gereksiz reference listeleri aktarılmaması için `select` kullanılır.
- Ek bağımlılık eklenmedi. Mevcut `httpx.AsyncClient`, model, SQLite cache ve RRF katmanı genişletildi. Provider listesinin değişmesi için cache imzası sürümlendi; eski iki kaynaklı sonuçlar yeni aramaya karışmaz.
- Sıralama: ilk gelen kayıtlar önizleme; ilk tarama tamamlanana kadar ortak RRF/tarih/atıf sıralaması yerleşebilir. Önizlemede sayfalama kapalı. İlk taramadan sonra görülen sayfa öneki sabitlenir; genişletme bu öneki değiştirmez.
- Atıflar toplanmaz. Her kaynağın sayısı `citation_counts` içinde ayrı saklanır; görüntülenen sayı OpenAlex > S2 > Crossref sırasıyla seçilir. Kartta atıf kaynağı, tüm kaynak bağlantıları, yayın türü, OA durumu ve varsa ücretsiz okuma bağlantısı gösterilir. Eksik özet/OA/atıf bilinmiyor olarak kalır.
- Fallback: kaynaklar eşzamanlı ve bağımsız; hata/429/timeout kaynağa en az60 sn, kimlik hatası300 sn ara verir. Sorguya bağlı HTTP400 diğer sorgular için global kesinti yaratmaz. Tüm kaynaklar başarısızsa aynı kullanıcı/sorgunun en fazla24 saatlik eski cache'i yaşıyla gösterilir; en fazla60 sn yanıt cache'i, genişletme yok ve yeni makale e-postası yok. Eski cache yoksa boş sonuç + kaynak durumları döner.
- Maliyet/VM koruması: OpenAlex1 sn, Crossref0.5 sn ortak seri pacing; OpenAlex için SQLite'ta UTC günü bazlı varsayılan500 HTTP denemesi (retry dahil) limiti. Güncel normal arama fiyatında yaklaşık$0.50/gün; ücretsiz hesabın $1/gün bütçesi içinde kalmak için muhafazakâr yerel sınır. Aynı hesabın başka uygulamalardaki harcaması görülemez. Ücretli rerank/semantik arama/indirme/bakiye/plan etkinleştirilmedi.
- Canlı ilk test Crossref `published` + cursor birleşiminde HTTP400 verdi; API açıkça bu kombinasyonu desteklemediğini bildirdi. Newest için en fazla10000 sonuçluk offset sayfalamasına geçildi; relevance/citations cursor kullanır. Regresyon testi eklendi. Düzeltilen üç modlu gerçek testte bütün kaynaklar HTTP başarılı.
- Gerçek üç mod smoke: relevance400 aday/357 birleşmiş kayıt; newest303 aday/295 kayıt; citations400 aday/380 kayıt. Her modda3 kaynak çağrısı, tüm kaynaklar başarılı, tüm tekrarlar cache hit. Kanıt: `evaluation/catalogs-2026-11-09-smoke.json`. Bu dosya ilk 0.5 sn pencereyle sabitleme davranışının ölçümüdür; nihai önizleme davranışı HTTP testinde ayrıca doğrulanır.
- Ek testler: üç kaynak DOI/arXiv eşleşmesi, üçlü RRF, kaynak atıf önceliği, sayfalama ve800 adaya genişleme, kota/cooldown fallback, tamamı kesilince eski cache, kategori yetenekleri, tarih sayfalaması, kalıcı günlük sınır ve önizleme sonrası ortak sıralama. Toplam30 test geçti; mevcut11 smoke dahil. JS syntax/Python compile/diff whitespace kontrolleri geçti.
- Resmî kaynaklar kontrol edildi: https://help.openalex.org/api/authentication/ , https://help.openalex.org/api/paging/ , https://help.openalex.org/api/searching/ , https://help.openalex.org/access/example-costs/ , https://www.crossref.org/documentation/retrieve-metadata/rest-api/access-and-authentication .
- `.env` dosyasına eksik kaynak/pacing/bütçe ayarları eklendi; kullanıcının key'i ve diğer ayarları korundu. README ve `.memory/search.md` güncellendi. API servisi aynı yerel5100 portunda yeniden başlatıldı; ücretli kaynak, dış bildirim veya git push yapılmadı.
- Nihai gerçek HTTP kontrolü: ilk önizleme1116.72 ms, ardından `provisional=false`;400 aday/357 tekil sonuç; arXiv/OpenAlex/Crossref durumlarıok; ilk iki kart üç kaynaktan birleşmiş ve atıf kaynağıOpenAlex. Tekrar arama cache hit; ikinci sayfa20 sonuç. Özet: `evaluation/catalogs-2026-11-09-http.json`.
- Son regresyon turu31 test geçti; HTTP400'ün başka sorguları engellememesi ayrıca doğrulandı. Son JS değişikliği syntax kontrolünden geçti. Sunucu güncel kodla5100 üzerinde tekrar başlatıldı ve health200 doğrulandı. Mevcut Starlette/TestClient deprecation uyarıları önceki sürümden devam ediyor; yeni bağımlılık eklenmedi.

## 2026-11-09 — Resend yerel test hazırlığı
- Kullanıcı DNS/API ayarlarını tamamladığını bildirdi. `.env` içinde Resend key, notify.giydirstudio.com göndericisi, localhost:5100 base URL ve bildirimlerin etkin olduğu doğrulandı; key içeriği gösterilmedi.
- Salt-okunur Resend domain-list isteği `401 restricted_api_key` döndü: anahtar sending-only kapsamlı; domain yönetimi yetkisi olmaması gönderim hatası anlamına gelmez. Daha geniş anahtar istenmedi.
- Genel DNS'te notify alt domaininin DKIM kaydı ve send.notify alt domaininin SPF/MX kayıtları görüldü. Resend'in verified durumunu sending-only anahtarla okuyamıyoruz; gerçek gönderim testiyle doğrulanacak.
- Servis yeni environment ayarlarını yüklemek üzere yeniden başlatıldı. Gerçek alıcı adresi uydurulmadı; kullanıcının test için kendi e-posta adresi istendi. Bu aşamada e-posta gönderilmedi.
- Kullanıcı kendi test alıcı adresini verdi. Mevcut hesabıyla eşleştirildi (hesap bilgileri değiştirilmedi); `E-posta testi — Cloud computing` adlı açıkça etiketlenmiş kayıtlı arama oluşturuldu.
- Gerçek onay e-postası Resend'e gönderildi: HTTP200, sağlayıcı kabulü başarılı. Alıcının inbox teslimi henüz doğrulanmadı. Kullanıcının bağlantıdaki düğmeyle onaylaması bekleniyor; abonelik otomatik aktifleştirilmedi. Anahtar ve onay token'ı loglanmadı.
- Kullanıcı gerçek e-posta bağlantısını onayladı; test aboneliği enabled=1 olarak gözlendi.
- Diğer aktif abonelik olmadığı doğrulanarak yerel güvenli scheduler endpoint'i tek sefer çağrıldı. HTTP200, enabled=true, sent=1; yaklaşık1.68 sn. Gerçek yeni-makale digest'i Resend tarafından kabul edildi; onayla birlikte bu test için toplam2 mail batch'i kabul edilmiş durumda. Kullanıcıya ait37 paper/source tanımlayıcısı tekrar önleme ledger'ına kaydedildi.
- Digest20 makale içeriyor. Aynı kontrolün hemen tekrarı HTTP200/sent=0 döndü; ek mail gönderilmedi. Abonelikten çıkma GET sayfası HTTP200 ve onay formu gösteriyor; GET isteği tercihi değiştirmedi. Kullanıcının aboneliği aktif bırakıldı. Gerçek unsubscribe POST kullanıcının seçimine bırakıldı. Otomatik günlük cron/Scheduler henüz oluşturulmadı; bu kontroller elle tetiklendi.

## 2026-11-09 — Hızlı yeniden başlatma
- Kullanıcı uygulamanın hemen açılmasını istedi. 5100 portunda çalışan süreç olmadığı görüldü; FastAPI/Uvicorn tek worker ile yeniden başlatıldı.
- Başlangıç tamamlandı; health, ana sayfa ve API docs HTTP200 doğrulandı. Kodda bakım modu işareti bulunmadı; sorun durmuş sunucuydu.

## 2026-11-09 — Araştırma UI ve e-posta tasarımı
- Kullanıcının gösterdiği Explore papers alanı yenilendi: geniş ana arama, açılır filtreler, hızlı sıralama, takip edilen konu kısayolları, kaynak durumları, okunabilir makale kartları, sayfalama ve genişletme korundu.
- Alt bölümde ayrı araştırma rafı ve konuya özel e-posta abonelik kartı var. E-posta alanı profil adresiyle doldurulur, kullanıcı farklı bir abonelik adresi girebilir; profil adresi değişmez. Adres doğrulama ve ikinci onay korunur. Kayıtlı konularda çalıştırma, onay e-postasını tekrar isteme, e-postayı duraklatma ve kaldırma kontrolleri eklendi.
- Eski abonelikler için `follows_account_email` sütunu güvenli varsayılanla eklendi; mevcut onaylı abonelik korundu. Onay mesajları arasında60 sn koruma ve mevcut günlük/aylık mail bütçesi uygulanır.
- Arama JS'i yeni yerleşime uyarlandı: okunabilir özet, tam özeti aç/kapat, kaynak/atıf bilgisi, OA okuma bağlantısı; geç dönen eski sorguların yeni sonuçları ezmesi engellendi. Emaildeki araştırma bağlantısı konu/filtreleri ekranda açar.
- Marka ile uyumlu tablo tabanlı HTML onay ve digest e-postaları oluşturuldu. Başlık, yazarlar, tarih,600 karaktere kadar gerçek abstract özeti, kaynak bazlı atıf, OA ve makale/kaynak bağlantıları var. Düz metin alternatif korunur; HTML içeriği escape edilir, tehlikeli URL şemaları reddedilir. Ek bağımlılık/LLM eklenmedi.
- Onay/abonelikten çıkma sayfaları da sade Fieldnotes görünümüne alındı; GET tercih değiştirmez, POST gerekir.
- Yerel önizleme dosyaları: `artifacts/research-preview.html`, `artifacts/email-preview.html`, `artifacts/confirmation-preview.html`. Görsel örneklerde gerçek makale metadata'sı, temsili hesap kullanılır; önizleme e-posta göndermez.3 makalelik HTML digest yaklaşık7.3 KB.
- CUA üzerinden gerçek Chrome yerel araştırma ekranı görüntülendi; yeni arama/filtre/raf/abonelik alanları erişilebilirlik ağacında ve ekran görüntüsünde doğrulandı. Yerleşik tarayıcı hostu kullanılamadığından native Chrome kullanıldı. Kullanıcının açık ekranı kabul etmesi üzerine görsel değişiklikler sonlandırıldı.
- Kullanıcı son tasarımı kabul etti. Uygulama5100 portunda çalışır halde bırakıldı. Bu tasarım turunda yeni gerçek e-posta gönderilmedi; günlük otomasyon kurulmadı.
- Son doğrulama:34 test geçti (HTML escape/link güvenliği,20 kartlık e-posta boyutu, özel abonelik adresi/profil ayrımı, onay/duraklatma ve sahiplik dahil). JS syntax ve whitespace kontrolleri geçti; servis health200.

## 2026-11-09 — Takip düğmesinden doğrudan araştırma gönderimi
- Kullanıcı e-posta onayı adımının kaldırılmasını açıkça istedi; önceki çift onay davranışı bu talep doğrultusunda değiştirildi.
- Follow this topic tıklaması aboneliği anında açar ve mevcut konu/filtrelerin ilk araştırma özetini gönderir. İlk digest'te abonelik başlangıç tarihine göre daraltma yapılmaz; ekrandaki arama kullanılır. Konu adı dolu, arama boşsa konu adı sorgu olarak kullanılabilir.
- Formdaki ek onay kutusu, onay maili açıklaması ve onay bekleyen mesajları kaldırıldı. Duraklatılmış e-posta Resume email ile doğrudan açılır. Yeni akış onay e-postası üretmez; eski bağlantılar uyumluluk için çalışır.
- Aynı kullanıcı/adres/sorgu kaydı tekrar kullanılmaktadır.60 sn digest cooldown, kullanıcı/makale tekrar önleme ledger'ı, günlük/aylık bütçe, geçerli alıcı kontrolü ve unsubscribe korunur. Onay maili yakın zamanda gönderilmiş olması ilk araştırma digest'ini engellemez.
- UI gönderildi/önceden gönderildi/sonuç yok/kota/gönderim hatası durumlarını ayırır; başarısız gönderim başarılı gibi gösterilmez.
-35 test geçti: yeni test gerçek API rotasına yapılan tek takip isteğinin onay olmadan HTML digest gönderdiğini ve tekrar tıklamanın yeni mail/abonelik oluşturmadığını doğrular. JS syntax ve diff kontrolleri geçti. Servis güncel kodla5100 üzerinde yeniden başlatıldı. Testler mock Resend kullanır; bu turda ayrıca gerçek e-posta gönderilmedi.

## 2026-11-09 — Ekip paylaşımı ve Git dalı
- Kullanıcı push öncesinde paylaşım yöntemini görmek ve ayrı dal açmak istedi. `feat/research-search-notifications` dalı oluşturuldu; değişiklikler bu dala taşındı (çalışma ağacı korunarak).
- `.env` Git tarafından ignore ediliyor ve takip edilmiyor. Gerçek anahtarlar terminal çıktısına alınmadı. `.env.example` içinde gerçek credential bulunmadığı ve kullanılan tüm değişken adlarının yer aldığı kontrol edildi; OPEN_ALEX_API_KEY alias satırı eklendi.
- Önerilen paylaşım: kod ve boş anahtarlı örnek env Git'te; gerçek ortak anahtarlar ekiple özel/şifreli kanaldan veya ortak secret kasasından paylaşılır. Her geliştirici kendi yerel `.env` dosyasını oluşturur; uygulama SECRET_KEY/SCHEDULER_SECRET değerlerini yerel olarak üretir.
- Bu aşamada commit, push veya gerçek `.env` dosyasını Git'e ekleme yapılmadı; kullanıcıya push öncesi yöntem bildirilecek.

## 2026-11-09 — Kullanıcının onayıyla SQLite ve dalın push edilmesi
- Kullanıcı SQLite dosyalarını da Git'e ekleyip dalı pushlamamızı açıkça istedi. Repo private ve mevcut GitHub kimliğinin WRITE yetkisi olduğu kontrol edildi.
- Kullanıcının isteği doğrultusunda gerçek mevcut hesap/abonelik/cache verisinin tutarlı snapshot'ları `instance/accounts.sqlite` ve `instance/search.sqlite` yollarında paylaşılacak. Bu karar önceki temiz seed önerisinin yerini alır; mevcut yerel veriler silinmez/anonimleştirilmez.
- Ignore kuralları bu iki SQLite dosyasına izin verecek biçimde değiştirildi. `.env`/yerel env varyantları ve SQLite WAL/SHM/journal dosyaları dışarıda kalır. Anahtarlar Git'e eklenmeyecek.
- Çalışan DB üzerinde doğrudan dosya kopyalama yerine SQLite backup API kullanılacak; doğrulanmış snapshot'lar Git index'ine alınacak. Böylece WAL içindeki son veriler de tutarlı dahil edilir, çalışan yerel dosyalar değiştirilmez.
- README'de SQLite'ın yalnız ortak başlangıç kopyası sağladığı, canlı senkronizasyon yapmadığı ve private snapshot'ın hesap/abonelik verisi içerdiği açıklandı. Kullanıcıdan ek onay istenmedi; commit/push bu talep kapsamında yapılacak.
- SQLite backup snapshot'ları index'e alındı: accounts32768 byte, search6066176 byte; iki dosyada `PRAGMA integrity_check=ok`. Kullanıcı/abonelik verisi kullanıcının talebiyle korunmuştur.
-35 test, JS syntax ve staged whitespace kontrolü tamamlandı. Index'teki bütün dosyalar yerel gerçek API/session/scheduler anahtarlarının değerlerine karşı tarandı; eşleşme yok. Gerçek `.env` index'te bulunmuyor. Private repo dalına commit/push hazırlanıyor.
- Push başarılı: kod ve SQLite snapshot commit'i `8478d3d`, `origin/feat/research-search-notifications` dalına gönderildi; remote ref ile yerel commit eşleşmesi doğrulandı. Main dalına merge yapılmadı.
- Çalışan yerel SQLite dosyaları WAL/journal düzeni veya çalışma sırasında oluşan değişiklikler nedeniyle commit snapshot'ından farklı görünebilir; bunlar korunmuştur. Git'te tutarlı backup kopyaları vardır. `.env` gönderilmedi.


## 2026-11-13 — Multi-service Docker deployment
- Inspection-driven fixes were deferred at the user's request. Deployment/scaling changes preserve standalone SQLite mode and the existing account, ranking and email behavior.
- Deployed Nginx, two API replicas, two RQ search workers, one notification sender, one scheduler, PostgreSQL 17 and Redis 7.4 on the user's Docker daemon. A one-shot initializer runs before dependent services. All nine running containers are healthy; the app is available at http://localhost:5100.
- PostgreSQL now supplies shared account/search/subscription/delivery state for replicas. Redis coordinates queue admission, provider locks, pacing, Retry-After, cooldowns and provider counters. Worker count controls distributed concurrency; provider quotas remain global. The notification sender remains one process.
- Imported the read-only SQLite snapshots into a new persistent PostgreSQL volume: 2 users, 5 tags, 8 search snapshots, 4 subscriptions, 111 delivery aliases, 5 mail batches and 1 provider-usage row. Original SQLite files were not modified. Repeated initialization preserves the imported database. Secrets are generated once in ignored .env.docker with mode 0600; .env is preserved.
- The host firewall dropped Docker bridge forwarding and uses a NetBird resolver. Added runtime exceptions scoped to the dedicated br-paperagg bridge for internal traffic, web egress, replies and current DNS. The optional tools/docker_network.py helper reapplies these after reboot/firewall reload; policies and NetBird configuration were not changed. Local image builds use BUILD_NETWORK=host.
- Verified 40 tests inside the Python 3.11 image, including real PostgreSQL/Redis tests for cross-replica cookies/snapshots, RQ execution, atomic budgets, distributed pacing, shared queue limits and subscription/ledger access. Two existing Starlette deprecation warnings remain.
- Live search succeeded for all default providers: 400 candidates, 356 merged papers. Verified authenticated requests and saved searches across replicas, scaled to 3 API/3 workers, then stopped one API container and verified continued authenticated search access. Added a read-only gateway rediscovery retry for DNS peer-set changes during failover; writes are not replayed by that fallback. Returned to the 2 API/2 worker baseline.
- Verified API-to-notification-service delegation, pause/resume and disabled-delivery responses. Email remains disabled; no emails were sent. Removed all temporary verification accounts and their rows. Final durable counts remain 2 users, 4 subscriptions, 111 aliases and 5 mail batches.
- Deployment, scaling, backups, isolated tests, host firewall handling and singleton limits are documented in deploy/DOCKER.md. This is a scalable API/search tier on one Docker host; PostgreSQL, Redis and the gateway are not highly available. No commit or push was requested.


## 2026-11-13 — Move deployment into Docker Desktop
- The user reported that Docker did not show the containers. The CLI context had switched to desktop-linux, while the stack was running in the separate native default engine. Confirmed both daemons and the still-working application endpoint.
- Loaded the application and service images into Docker Desktop. Quiesced the native application services, confirmed the search queue was empty, and backed up the current PostgreSQL database to ignored backups/system-engine-cutover.sql (0600). Restored it into a new Desktop volume before initialization, preserving the current 3 accounts, 4 subscriptions, 111 delivery aliases and 5 mail batches, including data created since the initial deployment.
- Started the complete stack on desktop-linux with 2 API replicas and 2 search workers. All nine running containers are healthy and grouped as paper-aggregator in Docker Desktop. localhost:5100/ready succeeds and outbound provider HTTPS returns 200 from a Desktop API container.
- Stopped every native-engine stack service while retaining its volumes for rollback. Removed only the runtime host nftables exceptions previously added for that now-stopped native stack. Docker Desktop does not require them. Local .env.docker now uses BUILD_NETWORK=default; all existing secrets are preserved.
- Updated the deployment guide and memory to distinguish contexts. Email remains disabled. No unrelated containers were modified.


## 2026-11-27 — Kubernetes manifests prepared
- Added deploy/kubernetes with Kustomize-managed Namespace, ConfigMaps, five Deployments, five Services, PostgreSQL/Redis StatefulSets and persistent volume claims, bootstrap Job, API disruption budget and six ingress NetworkPolicies. API and search workers default to two replicas; notification sender and scheduler remain singleton Recreate deployments.
- Docker Hub application repository/tag placeholders are centralized in kustomization.yaml and substituted into all ten application/init-container image references. Added a separately applied Secret template with no real credentials; local Secret copies are gitignored. Public service images remain independently editable.
- Init containers wait for database/Redis readiness and the completed bootstrap marker. The bootstrap Job only waits for the data services, avoiding startup cycles. Kubernetes storage is independent from Docker; documented fresh initialization and restore of the current PostgreSQL database before bootstrap.
- Added optional Ingress/TLS and API HPA manifests, resource requests/limits, startup/readiness/liveness probes and worker shutdown allowance. The unprivileged Nginx gateway uses the Kubernetes API Service rather than Docker-specific DNS.
- Added setup, scaling, image-pull, configuration, storage, updates and troubleshooting instructions in deploy/kubernetes/README.md, linked from the project README.
- Validated offline: kubectl 1.35.0/Kustomize 5.7.1 renders the base; kubeconform strict Kubernetes 1.35.0 schemas validate all 27 resources including the Secret example and optional manifests (zero errors/skips). Additional checks confirmed selectors, Service ports, ConfigMap/Secret/volume references, singleton strategies, bootstrap script syntax and image substitutions. git diff --check passed.
- No Kubernetes resources were applied, no images were pushed and the running Docker deployment was not modified. Inspection fixes remain deferred.
