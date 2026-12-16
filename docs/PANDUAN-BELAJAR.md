# Panduan Belajar: Pipeline Data Gempa Indonesia

Panduan ini untuk kamu, pemilik proyek. Tujuannya supaya kamu **paham setiap bagian** dan bisa menjelaskannya saat wawancara. Bacalah per tahap setelah tahap itu selesai dibangun, lalu kerjakan latihannya.

Rujukan kode ditulis sebagai `file:baris`, misalnya `src/quake/raw.py:92`. Buka file itu di editor dan lompat ke baris tersebut.

---

## Gambaran besar: apa kerja data engineer?

Data scientist atau analis bertanya: *"Provinsi mana yang paling sering gempa bulan ini?"* Agar pertanyaan itu bisa dijawab dengan cepat dan benar **setiap hari**, harus ada sistem yang:

1. **mengambil** data dari sumbernya secara rutin (*ingestion*);
2. **menyimpan** data itu dengan rapi di satu tempat (*warehouse*);
3. **membersihkan dan menyusun** data menjadi tabel yang siap dianalisis (*transformation*);
4. **menjalankan semuanya otomatis sesuai jadwal** dan memberi tahu kalau ada yang gagal (*orchestration* + *monitoring*);
5. **menjaga mutu data**: tidak ganda, tidak bolong, dan tidak basi (*data quality*).

Sistem inilah yang disebut **pipeline data**, dan membangun serta merawatnya adalah pekerjaan utama data engineer. Proyek ini membangun semua langkah tersebut untuk data gempa Indonesia.

### Alur pipeline

![Alur pipeline data gempa](img/pipeline.png)

Label hijau **built** berarti sudah dibangun. Label abu-abu **planned** berarti belum. Gambar ini dibuat dari kode (`docs/make_pipeline_diagram.py`), jadi angka dan statusnya diperbarui setiap tahap selesai:

```bash
uv run --with matplotlib python docs/make_pipeline_diagram.py
```

**Arti simbol** (simbol standar di diagram data engineering):

| Simbol | Artinya |
|---|---|
| Rak server | Sumber data berupa API |
| Tumpukan dokumen `{ }` | File JSON mentah di landing zone |
| **Tabung (cylinder)** | Database atau tabel di dalam warehouse |
| Monitor dengan grafik | Dashboard untuk pengguna |
| Pita jam di atas | Orkestrator yang menjalankan semuanya sesuai jadwal |

Cara membacanya, dari kiri ke kanan:

1. **SOURCES.** USGS punya riwayat sejak 2016 dan datanya bisa direvisi. BMKG hanya menampilkan sekitar 15 gempa terbaru.
2. **EXTRACT.** Python mengambil data dari kedua API dan menyimpannya apa adanya sebagai file di **landing zone**.
3. **LOAD.** File divalidasi, lalu di-upsert ke tabung **raw** di PostgreSQL. Menjalankan ulang tidak membuat data ganda.
4. **TRANSFORM.** dbt mengubah **raw → staging → marts**:
   - di **staging**, data dirapikan, setiap gempa diberi provinsi, dan gempa yang sama di USGS dan BMKG dicocokkan;
   - **marts** adalah tabel akhir berbentuk skema bintang, siap dianalisis.
   - Tes mutu data menjaga supaya data rusak tidak lolos.
5. **SERVE.** Dashboard Streamlit membaca dari tabel marts.
6. **Apache Airflow** (pita atas) menjalankan langkah 2–5 otomatis sesuai jadwal. **CI** (bawah) mengetes setiap perubahan kode.

**ETL atau ELT?** Urutan di gambar adalah **E → L → T**: data dimuat dulu, baru diubah di dalam warehouse. Itu disebut **ELT**, varian modern dari ETL. Bedanya dijelaskan di Konsep 1 di bawah. Saat wawancara, "pipeline ETL" tetap dipakai sebagai istilah umum.

| Tahap | Isi | Status |
|---|---|---|
| M1 | Ingestion BMKG + USGS ke lapisan raw | ✅ selesai |
| M2 | Warehouse (PostGIS) + model dbt + tes dbt | belum |
| M3 | Orkestrasi dengan Apache Airflow | belum |
| M4 | Dashboard + data quality | belum |
| M5 | README portfolio + CI | belum |

---

## M1: Ingestion ke lapisan raw

### Apa yang dibangun

| File | Isi |
|---|---|
| `src/quake/bmkg.py` | Mengambil 3 feed BMKG dan memvalidasi isinya |
| `src/quake/usgs.py` | Mengambil data USGS per jendela waktu (backfill dan incremental) |
| `src/quake/raw.py` | Menyimpan respons ke file, lalu memuatnya ke tabel `raw.*` di Postgres |
| `src/quake/__main__.py` | Perintah `uv run quake ...` |
| `docker-compose.yml` | Database PostgreSQL + PostGIS di Docker |
| `tests/` | 20 tes `pytest` |

### Cara menjalankan

```bash
docker compose up -d db        # nyalakan database (port 5433 di laptop)
uv sync                        # pasang dependency Python
uv run pytest                  # jalankan semua tes
uv run quake bmkg              # ambil snapshot BMKG
uv run quake backfill          # ambil riwayat USGS sejak 2016 (sekali saja, ±30 detik)
uv run quake usgs              # ambil perubahan USGS terbaru (incremental)
uv run quake reload            # bangun ulang tabel raw dari semua file di data/raw
```

Lihat isi database:

```bash
docker compose exec db psql -U quake -d quake -c "select count(*) from raw.usgs_events"
```

Hasil saat dibangun (16 Des 2026):
- `raw.usgs_events` berisi **23.905** gempa (2016 sampai sekarang).
- `raw.bmkg_events` berisi **31** baris.
- Menjalankan ulang perintah apa pun tidak menambah baris ganda.

### Konsep 1: ETL vs ELT

- **ETL** (*Extract, Transform, Load*): data diambil, diubah dulu, baru disimpan. Data aslinya hilang. Kalau ada salah logika transformasi, data harus diambil ulang dari sumber, padahal sumber seperti BMKG tidak menyimpan riwayat.
- **ELT** (*Extract, Load, Transform*): data diambil, **disimpan apa adanya**, baru diubah di dalam warehouse. Ini pola modern karena penyimpanan murah dan data asli bisa diproses ulang kapan saja.

Proyek ini memakai **ELT**:
- Respons API disimpan byte demi byte ke `data/raw/` (`src/quake/raw.py:92`).
- Isi JSON aslinya juga ikut tersimpan di kolom `payload` setiap tabel raw.
- Transformasi yang sesungguhnya baru dilakukan di M2 dengan dbt.

Ada sedikit "T" di awal, yaitu validasi dan konversi tipe dengan pydantic. Tujuannya supaya data rusak ketahuan sedini mungkin. Ini disebut **validasi di batas sistem**.

### Konsep 2: Landing zone dan replay

`data/raw/<sumber>/<tanggal>/<nama>_<hash>.json` adalah **landing zone**, tempat pertama data mendarat. Database tidak pernah diisi langsung dari API, selalu dari file ini (`src/quake/raw.py:103`). Keuntungannya:
- Kalau tabel rusak atau logikanya berubah, jalankan `uv run quake reload` untuk membangun ulang semuanya dari file. Ini disebut **replay**.
- Setiap baris di tabel raw punya kolom `source_file`, jadi kita tahu baris itu berasal dari file mana. Ini disebut **lineage**.

### Konsep 3: Idempotency (paling penting!)

**Idempotent** artinya: menjalankan sesuatu sekali atau sepuluh kali hasilnya sama. Di dunia nyata pipeline sering diulang, misalnya karena error, jaringan putus, atau backfill dijalankan ulang. Kalau tidak idempotent, datanya jadi ganda dan semua angka di dashboard salah.

Di proyek ini idempotency dijamin di dua tempat:
1. **File** (`src/quake/raw.py:92`): nama file memuat *hash* (sidik jari) isinya. Respons BMKG yang sama persis, yang biasa terjadi kalau belum ada gempa baru, hanya disimpan sekali.
2. **Tabel:** setiap tabel punya *primary key*, yaitu `event_id` untuk USGS (`src/quake/raw.py:23`) dan `(feed, event_time_utc)` untuk BMKG (`src/quake/raw.py:53`). Data dimasukkan dengan **upsert** (lihat Konsep 4), bukan `INSERT` biasa.

Buktinya ada di tes `tests/test_raw.py:56`: file dimuat dua kali dan jumlah baris tidak bertambah.

### Konsep 4: Upsert (insert atau update)

**Upsert** artinya: kalau barisnya belum ada, *insert*; kalau sudah ada, *update*. Di PostgreSQL ditulis `INSERT ... ON CONFLICT ... DO UPDATE` (`src/quake/raw.py:66`).

Kasus nyatanya: USGS sering **merevisi** gempa. Magnitudo 4,3 bisa diubah jadi 4,5 beberapa jam kemudian, dan setiap revisi menaikkan kolom `updated`. Di proyek ini:
- Revisi menimpa baris lama, bukan menambah baris baru.
- Ada syarat `where t.updated_utc < excluded.updated_utc` (`src/quake/raw.py:72`): data hanya ditimpa kalau versinya **lebih baru**. Jadi saat replay file lama, revisi terbaru tidak tertimpa versi usang.

Tes: `tests/test_raw.py:66`.

### Konsep 5: Backfill dan batas API

**Backfill** artinya mengisi data masa lalu. USGS punya riwayat bertahun-tahun, tapi satu query maksimal 20.000 event. Dari 2016 sampai sekarang ada 23.905 event, jadi satu query pasti **ditolak**.

Solusinya: pecah rentang waktu menjadi **jendela per tahun kalender** (`src/quake/usgs.py:79`). Setiap tahun berisi sekitar 2.000 event. Kalau satu tahun ternyata tetap lebih dari 20.000 (misalnya ada rentetan gempa susulan besar), jendela itu **dibelah dua** terus sampai cukup kecil (`src/quake/usgs.py:97`). Teknik ini disebut *bisection*, mirip binary search.

Satu hal lagi: setiap jendela di-*commit* sendiri (`src/quake/__main__.py:36`). Kalau backfill mati di tahun 2021, data 2016–2020 tetap aman, dan menjalankan ulang aman karena prosesnya idempotent.

Tes: `tests/test_usgs.py:24` mensimulasikan API dengan tahun yang "terlalu padat".

### Konsep 6: Incremental load dan watermark

Setelah backfill, kita tidak perlu mengambil ulang 10 tahun data setiap jam. Cukup ambil **yang berubah sejak terakhir kali**. Ini disebut **incremental load**.

Caranya pakai **watermark**, yaitu penanda sejauh mana data sudah kita punya: nilai `updated` terbesar di tabel (`src/quake/__main__.py:74`). Nilai ini dikirim ke USGS sebagai parameter `updatedafter`, sehingga USGS hanya mengirim event yang baru atau yang direvisi.

Watermark diambil dari data USGS sendiri, bukan dari jam laptop, supaya tidak meleset kalau jam laptop salah.

Keterbatasannya ditulis jujur di `src/quake/__main__.py:22`: incremental hanya melihat 30 hari terakhir. Revisi atas gempa yang lebih tua baru tertangkap kalau backfill dijalankan ulang. Di M3, Airflow akan menjadwalkan backfill ulang secara berkala.

### Konsep 7: Sumber tanpa riwayat (BMKG) = snapshot

BMKG hanya menampilkan sekitar 15 gempa terbaru, dan yang lama hilang dari daftar. Supaya punya riwayat, kita **memotret (snapshot)** feed BMKG secara rutin, lalu menggabungkannya. Karena dua snapshot berurutan sebagian besar berisi gempa yang sama, idempotency (Konsep 3) mencegah duplikat.

Kolom `first_loaded_at` dan `last_loaded_at` mencatat kapan gempa pertama dan terakhir terlihat.

### Konsep 8: Validasi skema dan UTC

Data dari luar tidak bisa dipercaya begitu saja. BMKG mengirim teks seperti `"3.00 LU"`, `"10 km"`, dan `"5.4"`. Model pydantic `BmkgEvent` (`src/quake/bmkg.py:40`):
- mengubah `"8.89 LS"` menjadi `-8.89` (`src/quake/bmkg.py:21`) dan `"10 km"` menjadi `10.0` (`src/quake/bmkg.py:28`);
- **gagal keras** kalau formatnya berubah, misalnya muncul arah mata angin yang tidak dikenal. Lebih baik pipeline berhenti dengan error yang jelas daripada diam-diam menyimpan data salah.

**Semua waktu disimpan dalam UTC:**
- USGS memberi waktu dalam milidetik sejak 1970 (`src/quake/usgs.py:40`).
- BMKG memberi teks ISO dengan zona waktu. Waktu tanpa zona **ditolak** (`AwareDatetime`, `src/quake/bmkg.py:43`).
- Konversi ke WIB hanya dilakukan saat ditampilkan, di dashboard nanti.

Kenapa? Indonesia punya 3 zona waktu dan USGS memakai UTC. Kalau zona waktu dicampur, pencocokan gempa USGS dengan BMKG di M2 akan meleset berjam-jam.

### Konsep 9: Sopan pada API publik

API gratis bisa memblokir klien yang membanjiri server. Karena itu:
- ada jeda 1 detik antar-request USGS (`src/quake/usgs.py:14`);
- percobaan ulang (retry) hanya untuk error koneksi;
- `User-Agent` mengidentifikasi proyek ini.

### Latihan M1

1. **Buktikan idempotency sendiri.** Jalankan `uv run quake bmkg` tiga kali. Setiap kali, hitung `select count(*) from raw.bmkg_events`. Lalu lihat folder `data/raw/bmkg/`: kenapa jumlah file tidak bertambah?
2. **Lihat upsert bekerja.** Jalankan query berikut, lalu jelaskan kenapa sebagian besar baris punya `updated_utc` beberapa jam atau hari setelah `event_time_utc`:
   ```sql
   select event_id, magnitude, event_time_utc, updated_utc
   from raw.usgs_events order by updated_utc desc limit 10;
   ```
3. **Rusak datanya.** Di `tests/fixtures/bmkg_autogempa.json`, ubah `"Lintang":"8.33 LS"` menjadi `"8.33 XX"`, lalu jalankan `uv run pytest`. Tes mana yang gagal, dan kenapa itu hal yang baik? Setelah itu kembalikan dengan `git checkout tests/fixtures`.
4. **Uji batas.** Buka `tests/test_usgs.py:24`. Ubah tahun padat menjadi `n = 50_000`. Berapa kali jendela itu harus dibelah? Jalankan tesnya.
5. **Pertanyaan pikir:** BMKG tidak punya ID gempa, jadi kita memakai `(feed, event_time_utc)` sebagai kunci. Apa yang terjadi kalau BMKG merevisi **waktu** sebuah gempa beberapa detik? (Jawabannya akan kita tangani di M2.)

### Pertanyaan wawancara (M1)

**1. "Apa beda ETL dan ELT? Proyekmu pakai yang mana?"**
ELT. Respons API saya simpan apa adanya ke landing zone dan ke kolom `payload`, lalu transformasi dilakukan di warehouse dengan dbt. Keuntungannya, kalau logika transformasi berubah, saya cukup replay dari data mentah. Ini penting karena BMKG tidak menyimpan riwayat, jadi data yang terlewat tidak bisa diambil ulang.

**2. "Apa itu idempotent dan bagaimana kamu menjaminnya?"**
Menjalankan pipeline berkali-kali hasilnya sama dengan sekali. Saya menjaminnya di dua level: file disimpan dengan nama berbasis hash isinya, dan tabel memakai primary key + upsert. Ada tes yang memuat file yang sama dua kali dan memastikan jumlah baris tidak berubah.

**3. "Bagaimana menangani data yang direvisi di sumber?"**
USGS merevisi magnitudo dan menaikkan `updated`. Saya pakai `INSERT ... ON CONFLICT DO UPDATE` dengan syarat hanya menimpa kalau `updated` lebih baru. Jadi revisi masuk, tapi replay file lama tidak menimpa data terbaru.

**4. "API membatasi hasil per query. Bagaimana kamu mengambil seluruh riwayat?"**
USGS maksimal 20.000 event per query, sedangkan 2016–sekarang ada 23.905. Saya memecah rentang waktu menjadi jendela per tahun. Kalau satu jendela masih kelebihan, jendela itu dibelah dua secara rekursif. Setiap jendela di-commit sendiri, jadi kalau proses mati di tengah, cukup jalankan ulang.

**5. "Apa beda full load, incremental load, dan backfill?"**
- *Full load* mengambil semua data setiap kali.
- *Backfill* mengisi riwayat masa lalu, biasanya sekali atau saat ada perbaikan.
- *Incremental* hanya mengambil yang berubah sejak watermark terakhir. Saya memakai `max(updated)` sebagai watermark dan parameter `updatedafter` di USGS.

**6. "Bagaimana mengumpulkan riwayat dari sumber yang hanya menampilkan data terbaru?"**
Dengan snapshot berkala. Feed BMKG difoto rutin, setiap snapshot di-upsert dengan kunci alami `(feed, waktu gempa)`, dan dicatat kapan pertama dan terakhir terlihat.

**7. "Kenapa menyimpan waktu dalam UTC?"**
Sumber memakai zona berbeda: USGS UTC, BMKG menampilkan WIB. Indonesia sendiri punya 3 zona. Satu standar mencegah salah hitung saat join dan agregasi per hari. Waktu tanpa zona saya tolak saat validasi. Konversi ke zona lokal hanya dilakukan di lapisan presentasi.

*(Pertanyaan untuk M2–M5 akan ditambahkan setelah tahap itu selesai, sehingga totalnya 15–20.)*
