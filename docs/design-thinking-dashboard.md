# Design thinking: dashboard gempa (M4)

Dokumen ini dibuat **sebelum** dashboard dibangun. Tujuannya supaya isi dan tampilan dashboard lahir dari kebutuhan penggunanya, bukan dari "grafik apa yang bisa dibuat". Setiap tahap boleh diulang kalau tahap berikutnya menemukan masalah.

Keputusan pemilik (17 Des 2026):
- penggunanya **campuran, tanpa prioritas**;
- **empat pertanyaan** harus terjawab dalam ±10 detik;
- pengujian dilakukan **otomatis**, tanpa penguji manusia.

---

## 1. Empathize: siapa penggunanya?

Persona di bawah ini adalah **asumsi yang beralasan**, bukan hasil wawancara pengguna. Itu batasan yang jujur dari proyek portfolio ini. Dasarnya adalah data yang kita punya dan percakapan selama proyek, misalnya bahwa masyarakat Indonesia mengenal "SR" dan bahwa banyak gempa kecil hanya tercatat di BMKG karena dirasakan warga.

| | **Rina, warga Mataram** | **Budi, analis kebencanaan** | **Sari, perekrut / tech lead** | **Anda, operator pipeline** |
|---|---|---|---|---|
| Siapa | Pernah merasakan gempa Lombok 2018. Buka dashboard dari HP setelah merasakan guncangan | Bekerja di instansi seperti BPBD. Membuat laporan bulanan | Menilai portfolio data engineer dalam beberapa menit | Data engineer yang merawat pipeline |
| Yang ingin diketahui | "Barusan gempa? Di mana, seberapa kuat? Daerah saya sering gempa?" | "Provinsi mana paling aktif? Trennya naik? Berapa yang M5+ dan dangkal?" | "Datanya nyata? Pipeline-nya serius? Insight-nya apa?" | "Data masih masuk? Tes lolos? Ada yang macet?" |
| Bahasa yang dipahami | Sehari-hari: "SR", WIB, nama kota/provinsi | Teknis: magnitudo, kedalaman, kelas magnitudo | Teknis data: freshness, tes, sumber | Teknis pipeline |
| Hal yang mengganggu | Istilah asing, angka tanpa konteks, peta yang sulit dibaca di HP | Angka tanpa sumber atau definisi, data yang tidak bisa difilter | Dashboard cantik tapi tanpa bukti kualitas data | Masalah yang baru ketahuan setelah berhari-hari |
| Waktu yang dimiliki | < 30 detik | 5–15 menit | 1–2 menit | Sekilas, beberapa kali sehari |

Temuan penting dari tahap ini: **keempat persona butuh jawaban cepat di bagian atas**. Bedanya ada di seberapa dalam mereka menggali setelah itu.

---

## 2. Define: masalah apa yang dijawab?

### Pernyataan masalah (*point of view*)

- **Rina** perlu tahu dengan cepat gempa terbaru dan apakah daerahnya sering gempa, **karena** setelah merasakan guncangan ia ingin merasa yakin, tanpa membaca istilah teknis.
- **Budi** perlu melihat sebaran dan tren gempa per provinsi yang bisa difilter dan jelas sumbernya, **karena** laporannya harus bisa dipertanggungjawabkan.
- **Sari** perlu melihat dalam satu-dua menit bahwa data ini nyata, segar, dan teruji, **karena** ia menilai kemampuan data engineering, bukan hanya grafik.
- **Anda** perlu tahu kalau pipeline berhenti atau datanya basi, **karena** kegagalan yang diam-diam lebih berbahaya daripada yang terlihat.

### "Bagaimana kita bisa…?" (*How might we*)

1. …menjawab empat pertanyaan utama (**di mana paling sering**, **gempa terbaru**, **tren**, **bisa dipercaya?**) dalam 10 detik pertama, tanpa scroll?
2. …melayani orang awam dan analis sekaligus tanpa membuat dashboard ramai?
3. …membuat orang memercayai angkanya dengan menunjukkan sumber, kesegaran, dan hasil tes?
4. …jujur soal keterbatasan data tanpa membuat dashboard terasa ragu?

### Prinsip desain (dipakai untuk memilih ide di tahap 3)

1. **Berlapis.** Lapisan atas berisi jawaban singkat untuk semua orang; detail ada di tab berikutnya. Ini cara melayani pengguna campuran.
2. **Bahasa Indonesia sederhana.** Istilah teknis selalu disertai penjelasan singkat. Magnitudo ditulis "Magnitudo 5,4", dengan keterangan "di berita biasa disebut SR" (keputusan M1–M2). Waktu memakai WIB, dan angka memakai koma desimal.
3. **Setiap angka bisa ditelusuri** ke sumber (USGS/BMKG) dan ke definisinya.
4. **Hanya data yang lolos tes** yang ditampilkan, dan kesegaran data selalu terlihat.
5. **Jujur soal batasan.** Ditampilkan di tempat yang relevan, bukan disembunyikan: 34 provinsi (batas 2017), sampel BMKG–USGS yang masih kecil, dan arti "tidak ada laporan dirasakan".
6. **Tenang, bukan heboh.** Ini data bencana. Tidak memakai warna menakutkan atau animasi yang terus bergerak.

---

## 3. Ideate: ide-ide dan pilihannya

Semua ide dicatat dulu, lalu dinilai dengan prinsip di atas. N = nilai bagi pengguna, U = usaha membangun (Tinggi/Sedang/Rendah).

| # | Ide | Untuk siapa | N | U | Keputusan |
|---|---|---|---|---|---|
| 1 | Kartu angka di atas: total, M5+, terbesar, **data terakhir masuk** | Semua | T | R | ✅ Pilih: menjawab 4 pertanyaan sekaligus |
| 2 | Peta titik gempa (ukuran = magnitudo, warna = kedalaman) | Semua | T | S | ✅ Pilih |
| 3 | Daftar gempa terbaru dengan label "Magnitudo 5,4 (BMKG)" atau "(USGS, mb)" dan WIB | Rina, semua | T | R | ✅ Pilih, ditaruh di lapisan atas |
| 4 | Grafik tren per bulan | Budi, Sari | T | R | ✅ Pilih |
| 5 | Peta provinsi berwarna (choropleth) + peringkat | Budi, Rina | T | S | ✅ Pilih |
| 6 | Tabel provinsi × tahun (lonjakan Lombok 2018 terlihat) | Budi | S | R | ✅ Pilih, di tab detail |
| 7 | BMKG vs USGS: grafik magnitudo berpasangan | Budi, Sari | S | R | ✅ Pilih, dengan catatan sampel kecil |
| 8 | Tab "Kesehatan data": freshness per sumber, hasil tes dbt, jumlah baris | Sari, Anda | T | S | ✅ Pilih: pembeda portfolio data engineer |
| 9 | Filter: tanggal, magnitudo minimum, pulau, sumber | Budi | T | R | ✅ Pilih, di sidebar |
| 10 | Tombol ▶ "Putar 2016–2026" (peta bulan demi bulan) | Sari, presentasi | S | S | ✅ Pilih sebagai opsi, tidak berjalan sendiri |
| 11 | Cari lokasi: "gempa dekat kota saya" | Rina | T | T | ⏸ Ditunda: butuh data kota/geocoding, di luar cakupan M4 |
| 12 | Notifikasi otomatis gempa baru (email/WA) | Rina | T | T | ❌ Tidak: ini sistem peringatan, tanggung jawabnya ada di BMKG |
| 13 | "Prediksi gempa berikutnya" | – | – | – | ❌ Tidak: secara ilmiah tidak valid dan bisa menyesatkan |
| 14 | Konversi magnitudo ke "SR" | Rina | – | – | ❌ Tidak: sudah diputuskan, cukup label |
| 15 | Globe 3D berputar / animasi terus-menerus | – | R | S | ❌ Tidak: melanggar prinsip 6, informasinya tidak bertambah |
| 16 | Gempa per jam dalam sehari | Budi | R | R | ⏸ Ditunda: menarik, tapi bukan pertanyaan utama |
| 17 | Penjelasan istilah (kedalaman, magnitudo vs intensitas) dalam ikon "?" | Rina | S | R | ✅ Pilih |

### Susunan hasil ide (arsitektur informasi)

```
LAPISAN ATAS  (tanpa scroll, menjawab 4 pertanyaan)
  [kartu]  Total gempa | M5+ | Terbesar | Data terakhir masuk (🟢/🟡/🔴)
  [peta titik]                         [5 gempa terbaru, WIB, "Magnitudo x,y"]
  [tren per bulan]

TAB DETAIL
  Per provinsi      peta berwarna, peringkat, tabel provinsi × tahun     (Budi, Rina)
  BMKG vs USGS      magnitudo berpasangan, hanya-di-satu-sumber          (Budi, Sari)
  Gempa terbaru     tabel lengkap 50 gempa terakhir                      (Rina)
  Kesehatan data    freshness, hasil tes dbt, jumlah baris, batasan      (Sari, Anda)

SIDEBAR           filter tanggal, magnitudo minimum, pulau, sumber
```

---

## 4. Prototype: bagaimana versi kasarnya dibuat

Dibangun bertahap, dan setiap tahap dicek sebelum lanjut:

1. **Wireframe** (sudah ada di atas, susunan teks). Murah untuk diubah.
2. **Prototipe pertama di Streamlit dengan data asli**: lapisan atas saja (kartu, peta, gempa terbaru, tren). Lapisan ini yang menjawab empat pertanyaan, jadi diuji paling dulu.
3. **Tab detail** ditambahkan setelah lapisan atas lolos uji.
4. **Animasi dan penjelasan istilah** paling akhir, karena nilainya ada tapi tidak kritis.

Aturan teknis prototipe:
- dashboard hanya membaca tabel **marts** yang sudah lolos tes dbt;
- query untuk setiap angka ditulis sebagai fungsi terpisah, supaya bisa dites dengan pytest (angka di dashboard = angka dari SQL);
- warna mengikuti palet yang aman untuk buta warna.

---

## 5. Test: bagaimana mengujinya (otomatis)

Karena tidak ada penguji manusia, setiap pertanyaan utama diubah menjadi **tugas yang bisa dicek otomatis**: lewat screenshot browser, isi halaman, dan pytest. Hasilnya dicatat di bagian "Hasil uji" setelah prototipe jadi.

| Pertanyaan / kebutuhan | Tugas uji | Lolos kalau |
|---|---|---|
| Di mana paling sering gempa? | Buka dashboard, baca lapisan atas | Peta terlihat tanpa scroll di layar 1440×900, dan provinsi teratas di tab Per provinsi sama dengan hasil query SQL |
| Gempa terbaru apa? | Baca daftar gempa terbaru | Gempa terbaru di dashboard = baris terbaru `fct_earthquakes`; waktu dalam WIB; format "Magnitudo x,y" |
| Bagaimana trennya? | Lihat grafik tren | Total semua bulan = total gempa pada filter yang sama; lonjakan NTB 2018 terlihat di tabel provinsi × tahun |
| Apakah datanya bisa dipercaya? | Buka tab Kesehatan data | Waktu "terakhir masuk" per sumber sama dengan database; status 🔴 muncul kalau data dibuat seolah-olah basi |
| Bahasa sederhana | Pindai teks halaman | Tidak ada istilah teknis tanpa penjelasan di lapisan atas; semua angka berformat Indonesia |
| Filter bekerja | Ubah magnitudo minimum ke 5 | Kartu "Total" = jumlah gempa M5+ dari SQL |
| Layar HP | Buka pada lebar 390 px | Tidak ada konten terpotong; peta dan daftar gempa terbaru tetap terbaca |
| Aksesibilitas warna | Cek palet | Lolos pemeriksaan buta warna |
| Kecepatan | Ukur waktu buka pertama | Lapisan atas tampil dalam < 5 detik |

Kalau ada tugas yang gagal, kembali ke tahap 3 atau 4, perbaiki, lalu uji lagi. Hasil dan perbaikannya dicatat di bawah.

### Hasil uji

#### Prototipe tahap 1: lapisan atas (17 Des 2026)

![Lapisan atas dashboard](img/dashboard-ringkasan.png)

| Tugas uji | Hasil pertama | Perbaikan | Hasil akhir |
|---|---|---|---|
| Peta terlihat tanpa scroll (1440×900) | ❌ Peta mulai di tengah layar, Sumatera bagian barat terpotong | Header lebih ringkas, zoom peta diubah | ✅ |
| Keempat pertanyaan terjawab tanpa scroll | ❌ Grafik tren baru terlihat setelah scroll | Grafik mini (sparkline) per bulan di kartu "Jumlah gempa" | ✅ |
| Teks terbaca | ❌ Tema gelap mengikuti browser, judul legenda tak terbaca; kartu "Gempa terbesar" terpotong | Tema dikunci ke terang (palet divalidasi di permukaan terang); kartu menjadi "Magnitudo terbesar: 7,8" | ✅ |
| Gempa terbesar tidak ambigu | ❌ Ada 3 gempa M7,8; yang tampil dipilih acak | Pilih yang terbaru, dan sebutkan "3 gempa dengan magnitudo ini" | ✅ |
| Angka = SQL | ✅ 23.916 gempa, 2.453 M5+, terbesar 7,8 (3 seri), gempa terbaru `us7000u6gp` 16 Des 09.36 WIB, semuanya sama dengan query langsung ke `published` | – | ✅ |
| Format Indonesia + WIB, label "Magnitudo x,y" | ✅ "23.916", "Magnitudo 4,4 (USGS, mb)", "16 Des 2026, 09.36 WIB", "Laut, dekat Maluku", "Filipina" | – | ✅ |
| Layar HP (390 px) | ⚠️ Tidak ada yang terpotong, tapi peta muncul sebelum daftar gempa terbaru, padahal persona Rina butuh daftar itu dulu | Kolom ditukar: gempa terbaru dulu, baru peta | ✅ ([screenshot](img/dashboard-hp.png)) |
| Aksesibilitas warna | ✅ Palet kedalaman (3 tingkat biru) lolos validator: urutan terang→gelap, selisih terlihat, kontras ≥ 2:1 | – | ✅ |
| Kecepatan | ✅ 4,3 detik sampai "Gempa terbaru" tampil (data sudah ter-cache) | Waktu buka pertama diukur lagi di Docker | ✅ (lihat tahap 2–3) |
| Logika dashboard | ✅ 15 tes pytest: format angka, WIB, filter (termasuk tanggal WIB), gempa terbesar seri, bulan kosong = 0, status kesegaran | – | ✅ |

Pelajaran dari tahap ini: dua masalah terbesar (tema gelap dan urutan di HP) **tidak akan ketahuan dari kode saja**. Keduanya baru terlihat setelah dashboard benar-benar dibuka, di dua ukuran layar.

#### Prototipe tahap 2–3: tab detail dan animasi (17 Des 2026)

| Tugas uji | Hasil pertama | Perbaikan | Hasil akhir |
|---|---|---|---|
| Provinsi teratas = SQL | ✅ Maluku 5.115, Maluku Utara 3.879, Sulawesi Utara 3.350, sama dengan query langsung ke `published` | – | ✅ |
| Lonjakan NTB 2018 terlihat | ✅ Tabel provinsi × tahun: NTB 213 gempa pada 2018, tahun lain 28–61 | – | ✅ |
| Total semua bulan = total gempa | ✅ Jumlah grafik bulanan 23.916 = jumlah baris fakta | – | ✅ |
| Tab BMKG vs USGS = SQL | ✅ 17 pasangan, 23.888 hanya USGS, 11 hanya BMKG, rata-rata selisih magnitudo BMKG − USGS 0,19 | – | ✅ |
| Kolom "Dirasakan" terbaca | ❌ Tertulis "None" untuk gempa tanpa laporan | Fungsi `felt_text` yang aman untuk nilai kosong, plus tes pytest | ✅ |
| Format angka Indonesia di grafik | ❌ Grafik Plotly memakai format Inggris ("5,115", "0.5") | Pemisah `",."` di semua grafik, format colorbar dan label batang diatur | ✅ |
| Jam di kaki halaman | ❌ Masih UTC | Diubah ke WIB | ✅ |
| Animasi peta per bulan | ✅ Hanya muncul kalau sakelar dinyalakan, jadi tidak memperlambat buka pertama; tombol putar berjalan | – | ✅ |
| Tab Kesehatan data | ✅ Tiga status kesegaran (BMKG, USGS, data terbit), info build dbt (12 model, 68 tes lolos), daftar keterbatasan data | – | ✅ |
| Kecepatan di Docker | ✅ 3,7 detik buka pertama, 2,0 detik buka berikutnya | – | ✅ |
| Logika dashboard | ✅ 16 tes pytest | – | ✅ |

Status 🔴 untuk data basi diuji lewat pytest (fungsi `freshness` dengan waktu buatan), bukan dengan membuat database benar-benar basi.

#### Review Codex M4 (17 Des 2026)

Review kode menemukan 8 masalah MAJOR yang tidak terlihat dari uji di atas, karena semuanya muncul hanya pada keadaan tertentu:

| Masalah | Kapan terjadi | Perbaikan |
|---|---|---|
| Data bisa terbit walaupun tes tidak lengkap | Build dengan tes dikecualikan, atau `run_results.json` milik perintah dbt lain | Setiap model/seed/tes di manifest harus lolos; artefak build di folder sementara sendiri |
| Fakta dan peta dari dua publikasi berbeda | Publikasi baru di tengah masa cache | Fakta, peta, dan info build dibaca dan di-cache sebagai satu paket |
| Error saat instalasi baru | Dashboard dibuka sebelum publikasi pertama | Pesan "Data pertama sedang disiapkan", periksa ulang tiap 30 detik |
| Status tetap hijau di halaman terbuka | Pipeline berhenti setelah halaman dibuka | Kartu status dan tab Kesehatan diperbarui sendiri tiap menit |
| Status BMKG hijau padahal feed gagal | Satu feed sukses, dua gagal; atau `reload` | Detak jantung per feed, hanya dari snapshot live; status = feed terburuk |
| "Semua" magnitudo membuang data | Magnitudo kosong atau negatif | "Semua" berarti tanpa filter magnitudo |
| Halaman crash | Gempa USGS tanpa kedalaman | Kedalaman "tidak diketahui" (warna abu-abu) |
| Animasi crash | Filter hanya berisi satu bulan | Sakelar animasi nonaktif kalau kurang dari dua bulan |

Setiap perbaikan diberi tes pytest (100 tes lolos), dan perilaku halaman dicek dengan Streamlit AppTest: angka 23.916 / 2.453 / 7,8, filter "semua", sakelar animasi untuk satu dan dua bulan, serta pesan saat schema `published` belum ada dan saat database tidak bisa dihubungi.

Pemeriksaan ulang menemukan 2 MAJOR lagi, keduanya akibat perbaikan di atas:
- **Deadlock.** Dashboard membaca `build_info` lebih dulu, sedangkan publisher menggantinya paling akhir. Dengan dua koneksi, PostgreSQL benar-benar melaporkan `DeadlockDetected`. Perbaikan: dashboard membaca dalam urutan yang sama dengan publisher, dan tes dua koneksi menjaga urutan itu.
- **Status baru, data lama.** Pada halaman yang dibiarkan terbuka, status diperbarui setiap menit tapi datanya tidak. Perbaikan: paket data di-cache per waktu publikasi, dan halaman dijalankan ulang begitu ada publikasi baru.

#### Penyempurnaan visual (17 Des 2026)

Prototipe masih terlihat seperti tema bawaan Streamlit (font Source Sans, slider dan radio merah, kartu tanpa latar). Perubahannya, tanpa mengubah isi atau urutan:

| Bagian | Sebelum | Sesudah |
|---|---|---|
| Tema (`.streamlit/config.toml`) | bawaan, aksen merah | aksen biru yang sama dengan grafik, teks slate, latar abu sangat muda, sudut membulat |
| Font | Source Sans | Plus Jakarta Sans (Tokotype, foundry Indonesia) |
| Kartu | garis tipis di latar putih | kartu putih dengan bayangan halus di atas latar abu muda (`dashboard/style.css`) |
| Status kesegaran | emoji 🟢🟡🔴 | titik berwarna dari palet status yang divalidasi, selalu disertai kata |
| Gempa terbaru | teks tebal biasa | daftar dengan badge magnitudo (gelap untuk M5+) |
| Grafik Plotly | tema Streamlit | satu template: font halaman, sumbu redup, tooltip putih |
| Legenda peta | di atas peta, menutupi peta di HP | HTML di atas peta, membungkus di layar sempit |

Dicek ulang di 1440×900 (peta terlihat tanpa scroll) dan 390 px (daftar gempa terbaru tetap sebelum peta). Angka tetap sama dengan SQL (AppTest: 23.917 / 2.453 / 7,8), dan 100 tes pytest lolos.

#### Penilaian situs publik dan perbaikannya (24–29 Des 2026)

Dua agen AI diminta menilai situs publik di laptop (1440×900), tablet (820×1180), dan HP (390×844), termasuk filter yang hasilnya sedikit atau kosong. Uji sebelumnya tidak mencakup tablet dan filter seperti itu, jadi masalah berikut terlewat:

| Masalah | Kapan terjadi | Perbaikan |
|---|---|---|
| Angka utama terpotong menjadi "2…" | Tablet dengan panel filter terbuka | Kartu empat sejajar atau dua-dua, tidak pernah lebih sempit; daftar, peta, dan peringkat bertumpuk kalau kolomnya terlalu sempit |
| Sumatera dan Papua di luar peta; dengan filter, peta tampak kosong padahal ada gempa | HP dan tablet kecil, karena pusat dan zoom peta tetap | Peta titik menyesuaikan diri dengan gempa yang tampil; peta provinsi memakai zoom yang cukup jauh untuk tablet kecil, dan lebih jauh lagi di HP |
| Daftar gempa terbaru baru terlihat setelah menggulir | HP | Kartu dua-dua dan lebih ringkas, jadi daftar sudah mulai di layar pertama |
| Isi halaman lewat di bawah tombol filter yang tanpa tulisan | HP saat digulir | Bilah padat dengan tombol "Filter" |
| Peta polos, sumbu kosong, dan tabel bertuliskan "empty" | Tidak ada hasil, atau wilayah "Di luar provinsi Indonesia" | Pesan yang menyebut alasannya di setiap tab |
| Sumbu "0,2 gempa", batang raksasa, skala "1 1 1 1" | Hanya beberapa gempa | Langkah sumbu bilangan bulat, tinggi grafik dan tabel mengikuti jumlah baris |
| Titik bulan sebelumnya tertinggal di peta animasi | Bulan tanpa gempa di salah satu kelas kedalaman | Setiap bulan memuat semua kelas kedalaman |
| Tidak ada nama pembuat, tautan ke kode, atau judul saat tautan dibagikan | Selalu | Nama dan tautan di kepala halaman, cara kerja di kaki halaman, judul dan gambar pratinjau tautan |
| Magnitudo BMKG tidak ikut diperbarui: gempa 18 Des 2026 tampil 6,8, padahal katalog BMKG sudah menulis 6,3 | Gempa yang direvisi BMKG setelah pertama kali terbit | Angka mengikuti katalog BMKG, dengan keterangan bahwa angkanya bisa berbeda dari berita pertama |
| Gempa yang baru terasa belum ada di daftar: separuh gempa baru tampil 39 menit atau lebih setelah terjadi | Selalu, karena data BMKG menunggu publikasi per jam | Data baru dari BMKG langsung dites dan diterbitkan: 89% gempa tampil dalam 20 menit |
| Kartu "Segar" hanya berarti sumbernya sudah dicek: data yang gagal terbit tetap tampak segar sampai 2 jam | Publikasi gagal atau macet | Kartu langsung menyebut kalau ada data yang masuk tapi belum tampil; kuning setelah menunggu 30 menit, merah setelah 2 jam |
| Jumlah gempa melonjak di Desember 2026, seolah-olah gempanya yang bertambah | Sejak katalog BMKG ikut dihitung | Gempa yang hanya tercatat BMKG diberi warna sendiri di grafik tren, dengan garis penanda dan keterangan |

![Tablet dan HP setelah perbaikan](img/dashboard-tablet-hp.png)

Dicek ulang di ketiga ukuran layar. Enam tes di `tests/test_dashboard_page.py` menjalankan halaman ini dengan Streamlit AppTest di CI: angka dan nama pembuat, data yang belum tampil, gempa yang hanya tercatat BMKG, filter tanpa hasil, wilayah di luar provinsi, dan animasi.

#### Poin-poin kecil dari penilaian yang sama (30 Des 2026)

| Masalah | Kapan terjadi | Perbaikan |
|---|---|---|
| "Di mana paling sering?" tidak benar-benar terjawab: 24 ribu titik saling menutupi | Tanpa filter | Peta dibuka dengan kotak-kotak setengah derajat (sekitar 55 km): makin gelap = makin sering. Tombol "Setiap gempa" menampilkan titiknya; dengan paling banyak 1.000 gempa, titik langsung tampil. Kotak tersibuk juga disebut dengan kata-kata, untuk yang tidak bisa mengarahkan kursor. (Kotaknya diganti segi enam pada 1 Jan 2027, lihat di bawah) |
| Gempa dangkal, yang paling terasa, justru paling pucat dan tertutup gempa yang lebih dalam | Peta titik dan animasi | Urutan warna dibalik (gelap = dangkal), dan gempa dangkal digambar paling atas. Kontrasnya terhadap laut naik dari 1,25:1 ke 4,6:1, dihitung termasuk transparansi titiknya. Uji warna sebelumnya memakai warna tanpa transparansi |
| "Laut, dekat Maluku" tidak memberi tahu seberapa dekat | Selalu | Jarak dan arah dari kota terdekat, misalnya "59 km selatan Masohi". Data kota yang dulu membuat ide 11 ditunda sekarang ada; pencarian "dekat kota saya" sendiri belum dibuat |
| Angka terbaca seperti angka semua gempa, padahal filter aktif | HP, karena panel filter tertutup | Baris "Filter aktif: …" di bawah judul |
| Dengan filter USGS, angka yang tampil bisa angka BMKG | Gempa yang tercatat di keduanya | Kedua angka disebut: "BMKG; USGS 5,1" |
| Hampir semua provinsi berwarna sama | Peta provinsi, karena Maluku punya ribuan gempa dan Kalimantan hanya sedikit | Skala warna akar kuadrat, dengan angka di skalanya |
| 82 gempa terlihat hanya sebagai 59 titik | Grafik BMKG vs USGS | Titik lebih besar kalau beberapa gempa punya pasangan angka yang sama |
| Nama bulan berbahasa Inggris, dan angka per bulan hanya terbaca dengan kursor | Grafik tren | Nama bulan Indonesia, dan tabel "Angka per bulan" di bawah grafik |
| Lombok dan Palu disebut sebagai contoh walaupun tidak ada di grafik | Dengan filter | Hanya disebut kalau semua gempa tampil |
| Arti hijau, kuning, dan merah hanya muncul saat kursor diarahkan | HP dan papan ketik | Ditulis di tab Kesehatan data |
| Tulisan biru pada pengaturan filter agak pucat (3,6–4,1:1) | Selalu | Biru yang lebih tua, minimal 6:1 |

Yang belum bisa diperbaiki: pembaca layar membacakan tombol "Filter" sebagai "Expand sidebar", nama bawaan Streamlit yang tidak bisa diganti lewat pengaturan.

Dicek ulang di laptop (1440×900 dan 1280×800), tablet, dan HP, juga dengan papan ketik. Dua tes baru di `tests/test_dashboard_page.py` menjaga kedua tampilan peta dan baris filter aktif.

#### Peta "Paling sering" dikira rusak (1 Jan 2027)

Petanya tampil di Chrome, Edge, Firefox, dan mesin Safari, di laptop maupun ukuran HP. Angkanya juga benar. Tapi bentuknya terlihat seperti gambar yang gagal dimuat:

| Masalah | Kapan terjadi | Perbaikan |
|---|---|---|
| Kotak-kotak kecil yang menempel terlihat seperti gambar pecah | Selalu; di HP satu kotak hanya 3 piksel | Segi enam selebar satu derajat (sekitar 110 km) dengan garis tipis di antaranya; di HP sekitar 6 piksel |
| Kotaknya menutupi pulau. Dengan filter "Jawa", Pulau Jawa sendiri tidak terlihat | Di semua daerah yang sering gempa | Garis pantai dan batas provinsi digambar di atas segi enam |
| Datanya berhenti di garis lurus di utara dan selatan, seperti peta yang terpotong | Selalu, karena data USGS diambil untuk wilayah Indonesia dan sekitarnya | Bingkai putus-putus di batas wilayah data, dijelaskan di bawah peta |
| Biru paling muda agak samar di atas laut (1,9:1) | Selalu | Sedikit lebih tua, 2,06:1 |

Peta panas (*heatmap*) juga dicoba. Di laptop bagus, tapi di HP hampir semuanya menjadi merah tua, dan jumlah gempanya tidak bisa dibaca dari warnanya. Garis provinsi disederhanakan (sekitar 2 km), jadi walaupun dikirim untuk dua peta, halamannya tidak lebih berat.
