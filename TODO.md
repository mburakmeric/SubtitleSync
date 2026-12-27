# SubtitleSync — Yapılacaklar

## Bir sonraki odak

Öncelik, videodan sahne çıkarıldığında oluşan ani altyazı kaymasını düzeltmek.
İlk çalışma, aşağıdaki v1.2 parçalı senkron hedefinin tek kesmeli senaryosuna odaklanacak.

- [ ] Benchmark'a ortasından tek sahne çıkarılmış, kesme noktası ve doğru zaman damgaları bilinen bir sentetik senaryo ekle.
- [ ] Mevcut RMS ile kesme noktasını tahmin et ve öncesine ve sonrasına ayrı zaman kaymaları uygulayan bir prototip dene.
- [ ] Prototipi tek dönüşümlü RMS referansıyla karşılaştır. Kesme sonrasındaki zamanlama hatası düşerse ve mevcut kesintisiz senaryolarda hata artmazsa uygulamaya entegrasyonu değerlendir.

## v1.0.0 — Mevcut durum

- [x] Tek video ve tek SRT ile otomatik senkronizasyon
- [x] FFmpeg ile ses çıkarma, orijinal ses kanalı seçimi ve 5.1 merkez kanal desteği
- [x] 100 ms RMS özellikleri, FFT çapraz korelasyon ve robust doğrusal regresyon
- [x] Sabit gecikme, doğrusal drift ve yaygın FPS farklılıklarının giderilmesi
- [x] Türkçe masaüstü arayüzü, önizleme, iptal ve UTF-8 SRT dışa aktarma
- [x] Sentetik testler ve bir gerçek film üzerinde uçtan uca doğrulama
- [x] GitHub public repo ve v1.0.0 etiketi/release
- [x] Konsol açmayan Windows EXE başlatıcısı (mevcut Python ortamını kullanır)

## v1.1 — Ölçüm, VAD ve eşleştirme iyileştirmeleri

### P0 — Benchmark altyapısı
- [x] RMS referansını `v1.0.0` etiketinde (`2e197f2981fbd8f3915529964f411dd683fcd685`) sabitle.
- [x] Sabit kayma, iki yönde FPS dönüşümü, küçük/büyük doğrusal drift, gürültü, eksik altyazı, müzik baskınlığı ve seyrek diyalog için tekrarlanabilir sentetik referans seti oluştur.
- [ ] Farklı dil ve türlerde, izinli veya yerel test videolarıyla doğrula; film ve altyazı dosyalarını GitHub'a yükleme.
- [x] Başlangıç/bitiş MAE, birleşik MAE, RMSE, P95 mutlak hata, başarısız eşleşme oranı ve medyan çalışma süresini ölç.
- [ ] Her algoritma değişikliğini aynı referans veri setinde karşılaştır; regresyon testleri ekle.

#### v1.0.0 RMS referans sonuçları

`python benchmark_engine.py` komutu her senaryo için 2026–2035 tohumlarıyla
10 örnek üretir ve her örneği üç kez zamanlar. Aynı ölçümü ileride v1.0.0
üzerinde tekrarlamak için benchmark dosyasını etiketin ayrı bir çalışma
kopyasına koyup oradan çalıştır. Aşağıdaki ölçüm Windows 11 x64, Python
3.12.16, NumPy 2.5.5 ve SciPy 1.18.1 ile alındı.

Sentetik veri, yaklaşık 24 dakikalık zaman çizelgelerinde konuşma sınırları
bir miktar oynatılmış 100 ms RMS dB karelerinden oluşur. Gürültü örneklerine
yükseltilmiş taban seviyesi ve rastgele ses patlamaları eklenir. Eksik altyazı
örneklerinde satırların yaklaşık %35'i rastgele çıkarılır ve ayrıca 120
saniyelik bir aralık boş bırakılır. Çıkarılan satırların aktivitesi seste
kalır, hata yalnızca mevcut zaman damgalarında ölçülür.
Müzik baskınlığı, RMS düzeyinde 25–42 saniyelik yüksek enerjili ritmik arka
plan bloklarıyla temsil edilir. Seyrek diyalogda konuşma ve altyazı iki
dakikada bir, konumu rastgele belirlenen 12 saniyelik kümelerle sınırlıdır.

Hatalar her örneğin ilk çalıştırmasından alınır. Birleşik MAE, RMSE ve P95
başlangıç ve bitiş hatalarını birlikte kullanır. Bir örneğin P95 hatası 500 ms'yi
aşarsa veya geçerli dönüşüm elde edilemezse örnek başarısız sayılır.
Sonuç üreten başarısız örnekler hata istatistiklerine dahildir.
Medyan süre ısınma sonrası 30 `fit_alignment` çağrısından hesaplanır.
FFmpeg, SRT dosya işlemleri ve arayüz süreleri ölçüm dışında kalır.

| Senaryo | Başlangıç MAE (ms) | Bitiş MAE (ms) | MAE (ms) | RMSE (ms) | P95 (ms) | Başarısız | Sonuç yok | Medyan süre (ms) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Sabit gecikme | 25.8 | 25.9 | 25.8 | 31.8 | 55.6 | 0/10 (%0) | 0 | 9.92 |
| FPS 24 → 25 | 0.2 | 0.2 | 0.2 | 0.3 | 0.5 | 0/10 (%0) | 0 | 9.59 |
| FPS 25 → 24 | 0.3 | 0.3 | 0.3 | 0.3 | 0.5 | 0/10 (%0) | 0 | 8.41 |
| Küçük doğrusal drift | 22.1 | 22.1 | 22.1 | 25.7 | 45.9 | 0/10 (%0) | 0 | 9.91 |
| Büyük doğrusal drift | 13.8 | 13.8 | 13.8 | 17.2 | 33.9 | 0/10 (%0) | 0 | 10.25 |
| Gürültü | 22.9 | 22.9 | 22.9 | 27.5 | 49.8 | 0/10 (%0) | 0 | 9.31 |
| Eksik altyazı | 23.1 | 23.1 | 23.1 | 28.7 | 58.2 | 0/10 (%0) | 0 | 9.23 |
| Müzik baskınlığı | 30.7 | 30.7 | 30.7 | 34.6 | 55.1 | 0/10 (%0) | 0 | 9.78 |
| Seyrek diyalog | 132.0 | 132.1 | 132.0 | 154.7 | 275.0 | 0/10 (%0) | 0 | 6.67 |

#### Yerel video karşılaştırması

`python benchmark_media.py VIDEO REFERANS.srt --track SES_INDEKSI --model MODEL.onnx`
aynı video, ses kanalı ve altyazıyla RMS ve Silero VAD'ı karşılaştırır.
`--model` verilmediğinde yalnız RMS ölçülür. Silero deneyi için
`onnxruntime==1.24.4` ve `silero-vad==6.2.0` paketindeki
`silero_vad/data/silero_vad.onnx` dosyası kullanıldı. Model ve bağımlılıklar
deney ortamında yerel kalır. [Silero VAD model ve çalışma zamanı bilgisi](https://github.com/snakers4/silero-vad)

Her yerel SRT'ye oranı 1,00035 ve kayması −11,25 saniye olan bir düzeltmenin
tersi uygulanır. İki yöntem aynı bozulmuş SRT'yi işler. Kaydedilen sonuç,
başlangıç ve bitiş zamanlarında orijinal SRT'yle karşılaştırılır. Yerel
SRT'ler vekil referanstır. Bu ölçüm eklenen kaymanın geri alınmasını sınar.
Süre, FFprobe'u, FFmpeg ile ses çözmeyi, özellik çıkarmayı, hizalamayı ve
SRT yazmayı kapsar. ONNX oturumunun ilk kurulumu ölçüm dışında kalır.
Silero konuşma olasılıkları 100 ms karelere ortalanır ve aynı hizalama
motoruna ölçeklenerek verilir. Başarısızlık eşiği örnek başına 500 ms P95'tir.

Film başına ilk 960 saniyenin seçili ses akışı yeniden kodlanmadan geçici
Matroska ses dosyasına kopyalandı (`ffmpeg -i VIDEO -map 0:SES_INDEKSI -t 960 -c copy KESIT.mka`).
SRT'de sonu 959. saniyeye kadar olan satırlar kullanıldı. Tablo bu kesitlerin
işlem süresini gösterir. Kesit hazırlama süresi ve tam video dosyasını okuma
maliyeti ölçüm dışında kalır.

| Film kesiti | Ses | Satır | Yöntem | MAE (ms) | RMSE (ms) | P95 (ms) | Başarısız | Süre (s) |
| --- | --- | ---: | --- | ---: | ---: | ---: | ---: | ---: |
| Enough Said | İngilizce, 5.1 | 278 | RMS | 37.8 | 43.3 | 75.0 | 0/1 | 6.45 |
| Enough Said | İngilizce, 5.1 | 278 | Silero VAD | 79.0 | 79.0 | 81.0 | 0/1 | 6.44 |
| St. Vincent | İngilizce, 5.1 | 195 | RMS | 265.7 | 266.6 | 299.0 | 0/1 | 6.50 |
| St. Vincent | İngilizce, 5.1 | 195 | Silero VAD | 182.8 | 186.5 | 240.6 | 0/1 | 6.66 |
| Graduation | Romence, stereo | 152 | RMS | 393.9 | 397.3 | 479.0 | 0/1 | 0.71 |
| Graduation | Romence, stereo | 152 | Silero VAD | 311.2 | 311.3 | 322.0 | 0/1 | 2.92 |

Silero üç kesitin ikisinde MAE ve P95'i düşürdü. İki yöntem de üç kesitte
500 ms eşiğini karşıladı. Her yöntemin süresi kesit başına tek çalıştırmadan
alındı; RMS önce çalıştı. RMS varsayılan olarak kalıyor. Silero'yu
varsayılan yapma kararı için zamanlaması doğrulanmış referanslar ve tekrarlı
süre ölçümleri gerekiyor.

#### Konuşma sınırlarıyla bağımsız ön kontrol

Üç yerel filmden dokuz adet 100 saniyelik kesit incelendi. Faster Whisper
`base.en` (CPU INT8, beam 5) sözcük zamanlarını altyazıdan bağımsız olarak
sesten tahmin etti. Yalnızca en az üç sözcüğü aynen eşleşen, tek bir zaman
aralığına bağlanabilen ve sözcük güveni en az 0,60 olan satırlar kullanıldı.
İlk sözcüğün başlangıcı ve son sözcüğün bitişi referans alındı.
[Faster Whisper](https://github.com/SYSTRAN/faster-whisper)

Dört kesitte toplam 23 satır değerlendirmeye girdi. Yeterli eşleşme
bulunamayan kesitler Sideways 02:00 ve 12:00, In the Bedroom 02:00,
The Only Living Pickpocket in New York 02:00 ve 12:00 idi. Her kabul edilen
kesit −9,4 ve +6,1 saniye düzeltme gerektirecek biçimde iki ayrı kez
kaydırıldı. Gürültülü koşulda aynı sese sabit tohumlu Gauss gürültüsü eklendi
(16 bit PCM'de standart sapma 850). Temiz ses üzerinden çıkarılan referans
zamanları iki koşulda da aynı kaldı.

| Kesit | Satır | RMS P95 (ms) | Silero P95 (ms) | Gürültülü RMS P95 (ms) | Gürültülü Silero P95 (ms) |
| --- | ---: | ---: | ---: | ---: | ---: |
| In the Bedroom 06:00 | 5 | 457.4 | 557.4 | 457.4 | 557.4 |
| The Only Living Pickpocket in New York 06:00 | 5 | 723.7 | 841.1 | 723.7 | 841.1 |
| Sideways 06:00 | 7 | 965.6 | 1017.5 | 965.6 | 1017.5 |
| In the Bedroom 12:00 | 6 | 1490.7 | 47307.0 | 1490.7 | 48190.7 |

Temiz koşulda birleşik MAE/RMSE RMS için 373,2/494,8 ms, Silero için
6.429,8/16.813,8 ms oldu. Kesit başına çözme, özellik çıkarma ve
hizalama medyanı RMS için 0,12 sn, Silero için 0,38 sn idi. Her iki koşulda
da sekiz hizalamanın altısı RMS, sekizi Silero için 500 ms P95 eşiğini aştı.
Silero'nun In the Bedroom 12:00 kesitindeki büyük kayması birleşik
ortalamayı belirgin biçimde yükseltti.

Bu ön kontrolde tutarlı Silero kazanımı görülmedi; uygulamadaki RMS yöntemi
korundu ve seçenek eklenmedi. Konuşma zamanları model tahminidir. Elle
doğrulanmış zamanlar ve sözcük eşleşmesi yeterli seyrek diyalog kesitleri
hâlâ açık çalışma kalemidir. Ayrıca altyazı gösterim süresi, konuşmanın
bitişinden daha uzun olabildiğinden 500 ms eşiği burada katı bir ölçüttür.

### P1 — Ses özellikleri
- [x] RMS bazlı referans ile Silero VAD konuşma olasılığı serisinin ilk yerel karşılaştırmasını yap.
- [x] Silero VAD için CPU/ONNX prototipini çalıştır; model ve bağımlılıkları yerel tut.
- [ ] Zamanlaması doğrulanmış referanslarla karşılaştırmayı genişlet ve süreleri tekrarlı ölç.
- [ ] Stereo, mono ve çok kanallı seslerde uygun kanal/mix seçimini doğrula.
- [ ] Konuşma dışı müzik ve çevresel seslere karşı normalizasyon ve filtrelemeyi iyileştir.
- [ ] Çok çözünürlüklü özellik çıkarımı: kaba 500 ms, hassas 100 ms, gerektiğinde 20–32 ms.

### P2 — Optimizasyon ve güvenilirlik
- [ ] FFT çapraz korelasyonda örtüşme duyarlı normalizasyon ve birden çok güçlü aday değerlendirmesi.
- [ ] Aktivite, konuşma başlangıcı ve bitişi için ayrı ağırlıklı amaç fonksiyonu.
- [ ] Robust yerel eşleştirme, aykırı değer eleme ve doğrusal drift tahmini.
- [ ] Güven skoru: skorun rakip adaylardan farkı, bölüm tutarlılığı, kapsama, artık hata ve konuşma yoğunluğu.
- [ ] Düşük güven durumunda yanlış bir düzeltmeyi kesin sonuç olarak sunma.

## v1.2 — Farklı video kurguları ve parçalı senkron

- [ ] Yerel offset serisinde change point detection ile sahne ekleme/çıkarma kaynaklı sıçramaları tespit et.
- [ ] Parçalı doğrusal zaman dönüşümü uygula; kronolojik monotonluğu koru.
- [ ] Gerektiğinde sınırlı DTW veya dinamik programlama kullan; aşırı esnemeyi ve yanlış hizalamayı cezalandır.
- [ ] Altyazı sürelerini, okunabilirliği ve zaman damgalarının sırasını koru.
- [ ] Eşleşemeyen veya çıkarılmış sahneleri kullanıcıya işaretle; otomatik silme yapma.
- [ ] Sentetik kesme/ekleme testleriyle v1.0 ve v1.1 karşılaştırması yap.

## Dağıtım ve kullanıcı deneyimi

- [ ] Python ve bağımlılıklarını içeren bağımsız Windows EXE/dağıtım paketi üret (PyInstaller veya alternatif).
- [ ] EXE paketini temiz bir Windows ortamında doğrula; FFmpeg bulunamazsa anlaşılır hata göster.
- [ ] Uygulamaya versiyon bilgisi ve uygun ikon ekle.
- [ ] İsteğe bağlı manuel offset/drift ince ayarı ve sonuç grafiği.
- [ ] GitHub Actions ile otomatik test ve sürüm derleme sürecini değerlendir.
- [ ] GitHub CLI erişimi sağlandığında yerel depoyu origin/main ile eşitle; yeni sürümleri ayrı branch/tag/release ile yayımla.
- [ ] Lisans tercihini netleştir; kullanıcı onayı olmadan lisans ekleme.

## Başarı kriteri

Yeni algoritma v1.0'a göre aynı test setinde daha düşük MAE ve P95 hata,
daha az başarısız eşleşme ve kabul edilebilir işlem süresi sağlamalı.
Düşük güvenli sonuçlar açıkça belirtilmeli; kaynak video ve altyazı dosyaları
hiçbir zaman değiştirilmemeli.
