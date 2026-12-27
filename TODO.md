# SubtitleSync — Yapılacaklar

## Şu an

Uygulama, tek düzeltmeyle açıklanamayan güçlü zamanlama sıçramalarında **Olası kurgu farkı** uyarısı gösteriyor. Yeni kontrol yerel kesitlerdeki 6 yapay kesmenin 3'ünü buldu. Kesintisiz 3 yerel kontrolde uyarı vermedi.

Kesmenin iki yanına ayrı düzeltme uygulayan prototip benchmark'ta kalıyor.

| Deney | Sonuç |
| --- | --- |
| 10 sentetik sahne kesmesi | 10/10 tespit. Kesme sonrası ortalama hata 22,08 sn → 17,6 ms. |
| 90 sentetik kesintisiz örnek | Yanlış kesme yok. Zamanlama hataları referansla aynı. |
| Üç filmden 8'er dakikalık yerel kesitler | 24 ve 36 sn'lik toplam 6 kesmenin hiçbiri algılanmadı. Üç kesintisiz kontrolde yanlış tespit yok. |

Yerel deneyde Enough Said, St. Vincent ve Graduation kullanıldı. Kesme, gerçek sesten çıkarılan 100 ms RMS dizisine uygulandı. Yerel SRT'ler zamanlama referansı olarak kullanıldı.

## Sıradaki işler

- [ ] Yerel kesitlerde kaçan kurgu farkı uyarılarını incele. Pencere boyutunu ve her iki tarafta gereken eşleşme sayısını değerlendir.
- [ ] Yeni denemeyi aynı 6 yerel kesme ve 90 kesintisiz sentetik örnekte karşılaştır. Kesmenin iki tarafında MAE/P95, yanlış tespit ve çalışma süresini ölç.
- [ ] Yerel sonuçlar iyileşirse önizlemede kesilen sahneye denk gelen satırları işaretle. Bu satırları otomatik silmeden, sıralamayı ve süreleri koruyarak dışa aktarmayı doğrula.

## Tamamlananlar

- [x] v1.0.0 yayımlandı. Otomatik RMS senkronu, FPS ve drift düzeltmesi, Türkçe önizleme, iptal ve UTF-8 SRT dışa aktarma hazır. Windows başlatıcısı mevcut Python ortamını kullanıyor.
- [x] v1.0.0 RMS referansı sabitlendi. Dokuz sentetik senaryo, 10 tohum ve tekrar edilebilir hata/süre ölçümü hazır.
- [x] Silero VAD yerel kesitlerde karşılaştırıldı. Sonuçlar tutarlı kazanım göstermediği için RMS varsayılan kaldı.
- [x] Tek kesmeli sentetik senaryo, parçalı RMS prototipi ve iki regresyon testi eklendi. İlk yerel deneme tamamlandı.

## Daha sonra

- [ ] Ses kanalı ve karışımını doğrula. Gürültü, müzik ve seyrek diyalogda normalizasyonu ve yerel eşleşme güvenini iyileştir.
- [ ] Farklı dillerde ve türlerde, elle doğrulanmış altyazı zamanlarıyla ölçümü genişlet.
- [ ] Sahne ekleme ve birden çok kesmeyi değerlendir. Gerekirse sınırlı DTW dene.
- [ ] Bağımsız Windows paketi, temiz ortam testi, FFmpeg hata mesajı, sürüm bilgisi ve ikon.
- [ ] Manuel offset/drift ayarı ve sonuç grafiği. GitHub Actions, sürüm yayımlama ve lisans seçimi.

Sentetik RMS referansı için `python benchmark_engine.py`, kesme karşılaştırması için `python benchmark_engine.py --scene-cut`, otomatik testler için `python -m unittest -v`.
