# Panduan Belajar: Pipeline Data Gempa Indonesia

Panduan ini untuk kamu, pemilik proyek. Tujuannya supaya kamu **paham setiap bagian** dan bisa menjelaskannya saat wawancara. Bacalah per tahap setelah tahap itu selesai dibangun, lalu kerjakan latihannya.

Rujukan kode ditulis sebagai `file:baris`, misalnya `src/quake/raw.py:119`. Buka file itu di editor dan lompat ke baris tersebut.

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
| M2 | Warehouse (PostGIS) + model dbt + tes dbt | ✅ selesai |
| M3 | Orkestrasi dengan Apache Airflow | ✅ selesai |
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
| `tests/` | 55 tes `pytest`. Tes database memakai database terpisah, `quake_test`, sehingga data pipeline tidak pernah tersentuh (`tests/conftest.py`) |

### Cara menjalankan

```bash
docker compose up -d db        # nyalakan database (port 5433, hanya bisa diakses dari laptop ini)
uv sync                        # pasang dependency Python
uv run pytest                  # jalankan semua tes (memakai database terpisah quake_test)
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

- **ETL** (*Extract, Transform, Load*): data diambil, diubah dulu, baru disimpan. Yang masuk ke penyimpanan hanya hasil olahan, kecuali tim sengaja menyimpan salinan mentahnya juga. Kalau logika transformasinya salah dan salinan mentah tidak ada, data harus diambil ulang dari sumber. Itu tidak mungkin untuk sumber seperti BMKG, yang tidak menyimpan riwayat.
- **ELT** (*Extract, Load, Transform*): data diambil, **disimpan apa adanya**, baru diubah di dalam warehouse. Ini pola modern karena penyimpanan murah dan data asli bisa diproses ulang kapan saja.

Proyek ini memakai **ELT**. Data mentah disimpan di dua tempat:
- **File di landing zone** berisi **respons API lengkap**, disimpan byte demi byte (`src/quake/raw.py:119`).
- **Kolom `payload`** di tabel raw berisi **JSON asli dari setiap gempa**, satu item per baris (`src/quake/raw.py:143`). Isinya bukan respons lengkap.

Transformasi yang sesungguhnya baru dilakukan di M2 dengan dbt. Karena itu raw sengaja **tidak menyaring magnitudo** (`src/quake/usgs.py:13`): menyaring termasuk transformasi.

Ada sedikit "T" di awal, yaitu validasi dan konversi tipe dengan pydantic. Tujuannya supaya data rusak ketahuan sedini mungkin. Ini disebut **validasi di batas sistem**.

### Konsep 2: Landing zone dan replay

`data/raw/<sumber>/<tanggal UTC>/<HHMMSS>_<nama>_<hash>.json` adalah **landing zone**, tempat pertama data mendarat. Database tidak pernah diisi langsung dari API, selalu dari file ini (`src/quake/raw.py:143`). Keuntungannya:
- **Replay.** Kalau tabel rusak atau logikanya berubah, jalankan `uv run quake reload` untuk membangun ulang tabel gempa dari file. Awalan jam (`HHMMSS`) membuat file terurut sesuai waktu pengambilan, jadi replay memuat snapshot lama dulu, lalu yang baru, dan versi terakhir yang menang. Ada dua catatan:
  - Checkpoint (Konsep 6) **tidak** ikut dibangun ulang. Setelah reload ke database kosong, jalankan `uv run quake backfill` sekali untuk membuatnya.
  - Dua respons berbeda untuk feed yang sama **dalam detik yang sama** diurutkan menurut hash, bukan waktu. Ini bisa terjadi kalau dua run berjalan bersamaan, atau kalau perintah dijalankan manual dua kali dalam satu detik. Jadwal BMKG setiap 10–15 menit di M3 menghindari kasus ini.
- **Lineage.** Setiap baris di tabel raw punya kolom `source_file`, jadi kita tahu baris itu berasal dari file mana.
- **Penulisan atomik.** File ditulis ke file sementara dengan nama unik dulu, baru diganti namanya (`src/quake/raw.py:139`). Kalau proses mati di tengah penulisan, tidak akan ada file `.json` setengah jadi, walau ada dua proses yang menulis sekaligus.

### Konsep 3: Idempotency (paling penting!)

**Idempotent** artinya: menjalankan sesuatu sekali atau sepuluh kali hasilnya sama. Di dunia nyata pipeline sering diulang, misalnya karena error, jaringan putus, atau backfill dijalankan ulang. Kalau tidak idempotent, datanya jadi ganda dan semua angka di dashboard salah.

Di proyek ini idempotency dijamin di dua tempat:
1. **File** (`src/quake/raw.py:132`): nama file memuat *hash* (sidik jari) isinya. Kalau respons baru **sama persis dengan file terakhir** untuk feed itu di hari yang sama (tanggal UTC), file lama dipakai ulang dan tidak ada file baru. Ini biasa terjadi kalau belum ada gempa baru. Kalau feed berubah A → B lalu kembali ke A, A yang kedua disimpan sebagai file baru, supaya replay juga berakhir di A. Setelah pukul 00.00 UTC (07.00 WIB), respons yang sama disimpan lagi sekali di folder tanggal baru.
2. **Tabel:** setiap tabel punya *primary key*, yaitu `event_id` untuk USGS (`src/quake/raw.py:25`) dan `(feed, event_time_utc)` untuk BMKG (`src/quake/raw.py:56`). Data dimasukkan dengan **upsert** (lihat Konsep 4), bukan `INSERT` biasa.

Buktinya ada di tes `tests/test_raw.py:57`: pemuatan pertama harus menambah semua baris, dan pemuatan kedua harus menambah **nol** baris.

### Konsep 4: Upsert (insert atau update)

**Upsert** artinya: kalau barisnya belum ada, *insert*; kalau sudah ada, *update*. Di PostgreSQL ditulis `INSERT ... ON CONFLICT ... DO UPDATE` (`src/quake/raw.py:77`).

Kasus nyatanya: USGS sering **merevisi** gempa. Magnitudo 4,3 bisa diubah jadi 4,5 beberapa jam kemudian, dan setiap revisi menaikkan kolom `updated`. Di proyek ini:
- Revisi menimpa baris lama, bukan menambah baris baru.
- Ada syarat `where t.updated_utc < excluded.updated_utc` (`src/quake/raw.py:83`): data hanya ditimpa kalau versinya **lebih baru**. Jadi saat replay file lama, revisi terbaru tidak tertimpa versi usang.

Tes: `tests/test_raw.py:64`.

### Konsep 5: Backfill dan batas API

**Backfill** artinya mengisi data masa lalu. USGS punya riwayat bertahun-tahun, tapi satu query maksimal 20.000 event. Dari 2016 sampai sekarang ada 23.905 event, jadi satu query pasti **ditolak**.

Solusinya: pecah rentang waktu menjadi **jendela per tahun kalender** (`src/quake/usgs.py:86`). Setiap tahun berisi sekitar 2.000 event. Kalau satu tahun ternyata tetap lebih dari 20.000 (misalnya ada rentetan gempa susulan besar), jendela itu **dibelah dua** terus sampai cukup kecil (`src/quake/usgs.py:104`). Teknik ini disebut *bisection*, mirip binary search. Ada juga rem pengaman: jendela 1 detik tidak dibelah lagi, supaya prosesnya tidak berputar tanpa akhir (`src/quake/usgs.py:108`).

Setiap jendela di-*commit* sendiri (`src/quake/__main__.py:51`). Kalau backfill mati di tahun 2021, data 2016–2020 tetap aman, dan menjalankan ulang aman karena prosesnya idempotent.

Tes: `tests/test_usgs.py:28` mensimulasikan API dengan satu tahun berisi 70.000 gempa.

### Konsep 6: Incremental load dan checkpoint

Setelah backfill, kita tidak perlu mengambil ulang 10 tahun data setiap jam. Cukup ambil **yang berubah sejak terakhir kali**. Ini disebut **incremental load**.

Caranya pakai **checkpoint** (juga disebut *watermark*), yaitu penanda "sampai kapan data sudah aman kita punya". Checkpoint disimpan di tabel `raw.ingest_state` (`src/quake/raw.py:60`) dan dikirim ke USGS sebagai parameter `updatedafter`. USGS lalu hanya mengirim event yang baru atau yang direvisi.

> **Penjelasan sederhana: seperti "terakhir dibaca" di WhatsApp.**
> Saat membuka grup yang ramai, Anda tidak membaca ulang semua pesan sejak grup dibuat. WhatsApp ingat sampai mana Anda terakhir membaca, lalu menunjukkan "15 pesan belum dibaca". Setiap run, pipeline melakukan hal yang sama:
> 1. baca catatan: "terakhir dicek 22.13";
> 2. tanya USGS: "kirim yang baru atau berubah sejak 22.13 saja";
> 3. kalau run sukses, perbarui catatan ke jam sekarang.
>
> Catatan **tetap maju walau USGS menjawab 0 gempa**, karena yang dicatat adalah "kapan terakhir mengecek", bukan "kapan terakhir ada data baru". Jangan tertukar dengan kolom `updated_utc` di setiap gempa: itu jam milik USGS, kapan USGS terakhir merevisi gempa tersebut.
>
> **Kenapa mundur 1 jam?** Seperti membaca buku: Anda berhenti di halaman 50, lalu besok mulai dari halaman 49 supaya tidak ada yang terlewat. Kalau checkpoint 23.30, pipeline bertanya "sejak 22.30". Data di rentang 1 jam itu memang terambil lagi, tapi **tidak jadi ganda** karena disimpan dengan upsert (Konsep 4). Mundur 1 jam mencegah data terlewat, dan upsert mencegah data ganda. Keduanya harus ada.
>
> Coba sendiri: jalankan `uv run quake usgs`, lalu `select * from raw.ingest_state;`, dan ulangi beberapa menit kemudian.

Ada **dua mode**, dan masing-masing punya checkpoint sendiri (`src/quake/__main__.py:27`):

| Perintah | Jadwal (M3) | Yang diperiksa |
|---|---|---|
| `uv run quake usgs` | tiap jam | gempa 30 hari terakhir yang baru atau berubah |
| `uv run quake usgs --full` | tiap minggu | **seluruh** riwayat sejak 2016, tapi hanya yang berubah |

Kenapa checkpoint-nya dipisah? Kalau keduanya memakai checkpoint yang sama, run per jam akan terus memajukannya. Akibatnya run mingguan hanya melihat perubahan satu jam terakhir, dan revisi gempa lama tidak pernah tertangkap. Bug ini sempat ada dan ditemukan saat review kedua. Tesnya: `tests/test_cli.py:79`.

Aturan penting lainnya, semuanya berasal dari review kode:
1. **Checkpoint hanya maju kalau seluruh run sukses** (`src/quake/__main__.py:123`). Kalau run gagal di tengah, checkpoint tetap di posisi lama, jadi run berikutnya mengulang dari sana. Ini aman karena prosesnya idempotent. Tes: `tests/test_cli.py:61`.
2. **Checkpoint tidak pernah mundur** (`src/quake/raw.py:114`), walau run yang lebih lama selesai belakangan.
3. **Sedikit tumpang tindih.** Yang ditanyakan ke USGS adalah "berubah sejak checkpoint dikurangi 1 jam" (`src/quake/__main__.py:30`). Ini menyerap selisih jam laptop vs server USGS, atau keterlambatan indeks, **sampai 1 jam**. Selisih yang lebih besar tetap bisa membuat perubahan terlewat. Data yang terambil dua kali tidak jadi ganda berkat upsert.
4. **Rentang waktu dihitung dari checkpoint**, bukan dari hari ini (`src/quake/__main__.py:121`). Kalau pipeline mati 40 hari, run berikutnya tetap mengambil gempa yang terjadi selama 40 hari itu.
5. **Hanya backfill penuh (sejak 2016 sampai sekarang) yang memulai checkpoint** (`src/quake/__main__.py:127`). Backfill sebagian, misalnya untuk memperbaiki beberapa bulan, tidak boleh membuat sistem mengira riwayatnya sudah lengkap. Tes: `tests/test_cli.py:47`.

### Konsep 7: Sumber tanpa riwayat (BMKG) = snapshot

BMKG hanya menampilkan sekitar 15 gempa terbaru, dan yang lama hilang dari daftar. Supaya punya riwayat, kita **memotret (snapshot)** feed BMKG secara rutin, lalu menggabungkannya. Karena dua snapshot berurutan sebagian besar berisi gempa yang sama, idempotency (Konsep 3) mencegah duplikat.

Kolom `first_loaded_at` dan `last_loaded_at` mencatat kapan baris itu **pertama dan terakhir dimuat** ke database. Saat ingest langsung, nilainya kira-kira sama dengan waktu snapshot. Saat `reload` ke tabel yang sudah berisi data, `first_loaded_at` tetap, sedangkan `last_loaded_at` berubah menjadi waktu reload. Saat reload ke database kosong, keduanya menjadi waktu reload. Waktu snapshot yang sebenarnya ada di nama file (`HHMMSS`) yang dirujuk kolom `source_file`.

Karena BMKG tidak punya ID, dua gempa berbeda di detik yang sama akan berbagi kunci. Kasus ini belum pernah terlihat. Penanganannya:
- Kalau terjadi **dalam satu snapshot**, file itu ditolak dan dikarantina (`src/quake/raw.py:161`), supaya tidak ada gempa yang hilang diam-diam. Akibatnya, gempa lain di snapshot itu juga belum masuk sampai file diperiksa. Biasanya gempa-gempa itu tetap tertangkap dari snapshot berikutnya.
- Kalau dua gempa itu muncul di **snapshot yang berbeda**, yang terakhir akan menimpa yang pertama, karena tidak bisa dibedakan dari revisi BMKG. Ini keterbatasan yang diterima.

### Konsep 8: Validasi skema dan UTC

Data dari luar tidak bisa dipercaya begitu saja. BMKG mengirim teks seperti `"3.00 LU"`, `"10 km"`, dan `"5.4"`. Model pydantic `BmkgEvent` (`src/quake/bmkg.py:57`):
- mengubah `"8.89 LS"` menjadi `-8.89` dan `"10 km"` menjadi `10.0` (`src/quake/bmkg.py:32`, `src/quake/bmkg.py:49`);
- memeriksa **sumbu**: lintang hanya boleh LU/LS dan bujur hanya BT/BB. Jadi `"8.33 BT"` di kolom lintang ditolak, begitu juga angka yang sudah bertanda seperti `"-8.33 LS"`;
- menolak `NaN` dan tak hingga (`src/quake/bmkg.py:60`);
- **gagal keras** kalau formatnya berubah. Lebih baik pipeline berhenti dengan error yang jelas daripada diam-diam menyimpan data salah.

Respons USGS juga dicek: harus berisi daftar `features` (`src/quake/usgs.py:57`). Daftar kosong `[]` sah, artinya memang tidak ada gempa.

**Semua waktu disimpan dalam UTC:**
- USGS memberi waktu dalam milidetik sejak 1970 (`src/quake/usgs.py:42`).
- BMKG memberi teks ISO dengan zona waktu. Waktu tanpa zona **ditolak** (`AwareDatetime`, `src/quake/bmkg.py:62`).
- Konversi ke WIB hanya dilakukan saat ditampilkan, di dashboard nanti.

Kenapa? Indonesia punya 3 zona waktu dan USGS memakai UTC. Kalau zona waktu dicampur, pencocokan gempa USGS dengan BMKG di M2 akan meleset berjam-jam.

### Konsep 9: Kegagalan harus terlihat

Pipeline yang gagal diam-diam lebih berbahaya daripada pipeline yang mati dengan jelas. Karena itu:
- **Respons rusak dikarantina.** Contohnya halaman HTML "blocked" yang dikirim dengan status 200, atau kolom yang tiba-tiba berisi `null`. File seperti ini tidak dimuat, melainkan diganti namanya menjadi `*.json.bad` (`src/quake/__main__.py:56`). Byte-nya tetap ada untuk diperiksa, dan `reload` tidak tersandung lagi oleh file itu.
- **Data rusak dibedakan dari masalah lain.** Hanya masalah data yang **kita kenali** yang dikarantina (`src/quake/__main__.py:33`):
  - JSON tidak valid;
  - format atau nilai yang ditolak validasi parser;
  - nilai yang ditolak PostgreSQL sebagai data tidak sah (kelas error SQL 22), misalnya karakter `\u0000` di dalam JSON (`src/quake/raw.py:175`).

  Error lain, seperti database mati, disk penuh, atau bug di kode kita, langsung menghentikan program tanpa mengarantina apa pun. Kalau tidak dibedakan, satu bug kecil bisa membuat semua file bagus ikut dikarantina. Karena alasan yang sama, `reload` hanya melaporkan file rusak tanpa mengganti namanya.
- **Satu feed BMKG yang rusak tidak menghentikan dua feed lainnya.** `reload` juga tetap memuat file lain kalau ada satu file rusak.
- **Di akhir, perintah keluar dengan kode error** kalau ada yang gagal (`src/quake/__main__.py:138`). Orkestrator seperti Airflow (M3) membaca kode ini untuk menandai run sebagai gagal dan mengirim peringatan.

Tes: `tests/test_raw.py:103` dan `tests/test_cli.py:87`.

### Konsep 10: Sopan pada API publik

API gratis bisa memblokir klien yang membanjiri server. Karena itu:
- ada jeda 1 detik antar-request USGS (`src/quake/usgs.py:16`);
- percobaan ulang (retry) hanya untuk error koneksi;
- `User-Agent` mengidentifikasi proyek ini.

Database juga hanya dibuka untuk laptop ini (`127.0.0.1:5433` di `docker-compose.yml`). Kata sandinya sengaja sederhana untuk pengembangan lokal, jadi jangan sampai bisa diakses dari jaringan.

### Latihan M1

1. **Buktikan idempotency sendiri.** Jalankan `uv run quake bmkg` tiga kali. Setiap kali, hitung `select count(*) from raw.bmkg_events`. Lalu lihat folder `data/raw/bmkg/<tanggal hari ini>/`: kenapa jumlah file tidak bertambah? Kapan file baru akan muncul?
2. **Lihat upsert bekerja.** Jalankan query berikut, lalu jelaskan kenapa sebagian besar baris punya `updated_utc` beberapa jam atau hari setelah `event_time_utc`:
   ```sql
   select event_id, magnitude, event_time_utc, updated_utc
   from raw.usgs_events order by updated_utc desc limit 10;
   ```
3. **Rusak datanya.** Di `tests/fixtures/bmkg_autogempa.json`, ubah `"Lintang":"8.33 LS"` menjadi `"8.33 BT"` (salah sumbu), lalu jalankan `uv run pytest`. Tes mana yang gagal, dan kenapa itu hal yang baik? Setelah itu kembalikan dengan `git checkout tests/fixtures`.
4. **Uji batas.** Buka `tests/test_usgs.py:28`. Tahun padat berisi 70.000 gempa, dan tes mengharapkan tahun itu terbelah menjadi **4** bagian (70.000 → 35.000 → 17.500). Ubah menjadi `150_000`. Sebelum menjalankan tes, tebak dulu: jadi berapa bagian? Ubah angka `== 4` sesuai tebakanmu, lalu jalankan `uv run pytest tests/test_usgs.py`.
5. **Lihat checkpoint.** Jalankan `uv run quake usgs`, lalu `select * from raw.ingest_state;`. Baris mana yang berubah, `usgs_updated_after` atau `usgs_full_updated_after`? Kenapa keduanya harus dipisah? Kenapa checkpoint tidak boleh maju kalau run gagal di tengah?
6. **Pertanyaan pikir:** BMKG tidak punya ID gempa, jadi kita memakai `(feed, event_time_utc)` sebagai kunci. Apa yang terjadi kalau BMKG merevisi **waktu** sebuah gempa beberapa detik? (Jawabannya akan kita tangani di M2.)

### Pertanyaan wawancara (M1)

**1. "Apa beda ETL dan ELT? Proyekmu pakai yang mana?"**
ELT. Respons API lengkap saya simpan apa adanya di landing zone, dan JSON asli setiap gempa ikut tersimpan di kolom `payload`. Transformasinya dilakukan di warehouse dengan dbt. Keuntungannya, kalau logika transformasi berubah, saya cukup replay dari data mentah. Ini penting karena BMKG tidak menyimpan riwayat, jadi data yang terlewat tidak bisa diambil ulang.

**2. "Apa itu idempotent dan bagaimana kamu menjaminnya?"**
Menjalankan pipeline berkali-kali hasilnya sama dengan sekali. Saya menjaminnya di dua level. Pertama, file disimpan dengan nama berbasis hash isinya, jadi respons yang sama pada hari yang sama hanya ditulis sekali. Kedua, tabel memakai primary key + upsert. Tesnya memastikan pemuatan pertama menambah semua baris dan pemuatan kedua menambah nol.

**3. "Bagaimana menangani data yang direvisi di sumber?"**
USGS merevisi magnitudo dan menaikkan `updated`. Saya pakai `INSERT ... ON CONFLICT DO UPDATE` dengan syarat hanya menimpa kalau `updated` lebih baru. Jadi revisi masuk, tapi replay file lama tidak menimpa data terbaru. Di raw saya juga tidak menyaring magnitudo, supaya revisi yang menurunkan magnitudo tetap tertangkap.

**4. "API membatasi hasil per query. Bagaimana kamu mengambil seluruh riwayat?"**
USGS maksimal 20.000 event per query, sedangkan 2016–sekarang ada 23.905. Saya memecah rentang waktu menjadi jendela per tahun. Kalau satu jendela masih kelebihan, jendela itu dibelah dua secara rekursif. Setiap jendela di-commit sendiri, jadi kalau proses mati di tengah, cukup jalankan ulang.

**5. "Apa beda full load, incremental load, dan backfill? Bagaimana incremental-mu tahu harus mulai dari mana?"**
- *Full load* mengambil semua data setiap kali.
- *Backfill* mengisi riwayat masa lalu, biasanya sekali atau saat ada perbaikan.
- *Incremental* hanya mengambil yang berubah sejak checkpoint.

Checkpoint saya simpan di tabel tersendiri dan **hanya dimajukan setelah seluruh run sukses**. Ada tumpang tindih 1 jam untuk menyerap selisih jam, dan rentang waktunya dihitung dari checkpoint, sehingga run yang gagal atau pipeline yang sempat mati tidak membuat data terlewat. Run per jam dan run mingguan (seluruh riwayat) punya checkpoint masing-masing. Kalau tidak dipisah, run per jam akan "menghabiskan" perubahan sebelum run mingguan sempat melihatnya. Ini bug yang sempat saya buat dan ditemukan lewat code review.

**6. "Bagaimana mengumpulkan riwayat dari sumber yang hanya menampilkan data terbaru?"**
Dengan snapshot berkala. Feed BMKG difoto rutin, dan setiap snapshot di-upsert dengan kunci alami `(feed, waktu gempa)`. Nama file diawali jam pengambilan, sehingga replay memuat snapshot sesuai urutan waktu dan versi terakhir yang menang.

**7. "Kenapa menyimpan waktu dalam UTC?"**
Sumber memakai zona berbeda: USGS UTC, BMKG menampilkan WIB. Indonesia sendiri punya 3 zona. Satu standar mencegah salah hitung saat join dan agregasi per hari. Waktu tanpa zona saya tolak saat validasi. Konversi ke zona lokal hanya dilakukan di lapisan presentasi.

**8. "Apa yang terjadi kalau sumber mengirim data rusak?"**
Validasi pydantic menolaknya. File rusak dikarantina sebagai `.bad`, jadi tidak dimuat tapi tidak hilang. Feed lain tetap jalan. Di akhir, perintah keluar dengan kode error supaya orkestrator menandai run sebagai gagal. Prinsipnya: lebih baik gagal dengan jelas daripada diam-diam menyimpan data salah.

**9. "Ceritakan bug yang pernah kamu temukan."** Pakai pola masalah → dampak → solusi → bukti:
"Pipeline saya punya dua jadwal: per jam untuk data baru dan mingguan untuk memeriksa revisi data lama. Awalnya keduanya berbagi satu checkpoint. Jadwal per jam hanya mengecek gempa 30 hari terakhir, tapi terus memajukan checkpoint itu. Akibatnya, revisi gempa lama terlewat oleh jadwal mingguan, **tanpa error apa pun**. Bug ini ditemukan saat code review. Saya memberi tiap jadwal checkpoint sendiri yang hanya maju kalau run sukses, lalu membuat tes yang mensimulasikan run gagal di tengah dan diulang (`tests/test_cli.py`)."
Pertanyaan lanjutan yang mungkin muncul:
- "Kenapa tidak pakai `max(updated)` dari tabel?" Karena nilainya bisa maju walau sebagian data gagal masuk.
- "Kalau run gagal?" Checkpoint tidak maju, run berikutnya mengulang, dan upsert mencegah data ganda.
- "Kalau jam server beda?" Ada tumpang tindih 1 jam. Selisih lebih dari itu adalah keterbatasan yang sudah ditulis.

*(Pertanyaan untuk M2–M5 akan ditambahkan setelah tahap itu selesai, sehingga totalnya 15–20.)*

---

## M2: Warehouse, dbt, dan skema bintang

### Apa yang dibangun

| File / folder | Isi |
|---|---|
| `src/quake/boundaries.py` | Pemuat peta: 34 provinsi (geoBoundaries) dan batas negara (Natural Earth), dengan pola yang sama seperti M1 |
| `transform/` | Proyek **dbt**: semua transformasi ditulis sebagai file SQL |
| `transform/models/staging/` | Satu view bersih per sumber (`stg_*`) |
| `transform/models/intermediate/` | Gabung feed BMKG, cocokkan USGS ↔ BMKG, satukan, tentukan lokasi (`int_*`) |
| `transform/models/marts/` | Skema bintang: `fct_earthquakes` + `dim_province`, `dim_date`, `dim_source` |
| `transform/seeds/` | Tabel kecil buatan sendiri (CSV): nama provinsi Indonesia dan daftar sumber data |
| `transform/tests/` | Tes khusus untuk aturan bisnis |

### Cara menjalankan

```bash
uv run quake boundaries                                # sekali saja: muat peta provinsi dan negara
uv run quake transform                                 # dbt build: semua model + semua tes
uv run quake transform --full-refresh                  # sama, tapi hitung ulang semuanya dari nol (±6 menit)
cd transform
uv run dbt docs generate --profiles-dir .              # buat dokumentasi + diagram lineage
uv run dbt docs serve --profiles-dir . --port 8081     # buka http://localhost:8081
```

`quake transform` menjalankan `dbt build` sambil memegang **kunci warehouse** (lihat M3, Konsep 5). Jadi untuk membangun model, pakai perintah itu, bukan `dbt build` langsung. `dbt docs` boleh langsung, karena hanya membaca.

Hasil saat dibangun (17 Des 2026): `dbt build` lolos semua, yaitu 12 model, 2 seed, dan **68 tes data** (65 tes penghalang + 3 tes peringatan), dan `fct_earthquakes` berisi **23.916 gempa**.

### Konsep 1: Tiga lapisan transformasi

Kalau dibandingkan dengan pandas yang sudah Anda kuasai:

| Lapisan | Mirip di pandas | Isinya di proyek ini |
|---|---|---|
| **staging** (`stg_`) | `rename`, `astype` | Nama kolom dirapikan, kolom tambahan diambil dari `payload`. Satu view per sumber, belum ada logika bisnis |
| **intermediate** (`int_`) | `drop_duplicates`, `merge` | Feed BMKG digabung, USGS ↔ BMKG dicocokkan, lokasi ditentukan |
| **marts** | tabel akhir siap `groupby` | Skema bintang yang dibaca dashboard |

Kenapa dipisah? Setiap lapisan punya satu tugas. Kalau angka di dashboard aneh, Anda bisa menelusuri ke belakang lapisan demi lapisan sampai ketemu sumbernya.

### Konsep 2: Apa itu dbt?

dbt adalah alat untuk **menulis transformasi sebagai kumpulan file `SELECT`**. dbt yang mengurus sisanya:
- **Urutan.** Model memanggil model lain dengan `{{ ref('nama_model') }}`, dan tabel mentah dengan `{{ source('raw', 'usgs_events') }}`. Dari situ dbt tahu urutan pembangunannya. Ini disebut **DAG** (konsep yang sama nanti dipakai Airflow di M3).
- **Pembuatan tabel.** Anda hanya menulis `SELECT`, dan dbt yang membuat `CREATE TABLE`/`VIEW`. Staging dibuat sebagai *view* (ringan, selalu segar), sedangkan intermediate dan marts sebagai *table* karena perhitungannya berat (`transform/dbt_project.yml`).
- **Tes dan dokumentasi.** Ditulis di file `.yml` di samping modelnya.
- **Lineage.** `dbt docs` menggambar diagram dari tabel raw sampai mart.

Aturan yang bisa diubah, misalnya batas pencocokan, ditulis sebagai `vars` di `transform/dbt_project.yml`, bukan angka yang tersebar di SQL.

### Konsep 3: Skema bintang (*star schema*)

```
        dim_province          dim_date
              \                 /
               fct_earthquakes
                      |
                  dim_source
```

- **Tabel fakta** (`fct_`) berisi **kejadian yang diukur**: satu baris per gempa, dengan angka seperti magnitudo dan kedalaman.
- **Tabel dimensi** (`dim_`) berisi **konteks untuk mengelompokkan**: provinsi (nama, pulau, luas), tanggal (bulan, tahun, nama bulan Indonesia), dan sumber data.

Hal pertama yang harus diputuskan adalah **grain**: satu baris di tabel fakta mewakili apa? Di proyek ini **satu gempa**. Gempa yang tercatat di USGS dan BMKG digabung menjadi satu baris, supaya tidak terhitung dua kali.

Dengan bentuk ini, pertanyaan "berapa gempa M5+ per provinsi per bulan?" cukup dijawab dengan `JOIN` + `GROUP BY` yang sederhana.

Tanggal di `dim_date` memakai **WIB**, karena laporan di Indonesia memakai tanggal lokal. Waktu aslinya tetap disimpan dalam UTC (`event_time_utc`). Rentang tanggalnya mengikuti data: kalau suatu saat backfill dimulai sebelum 2016, `dim_date` ikut melebar, sehingga tidak ada gempa yang kehilangan tanggalnya.

Hati-hati dengan arti kolom: `has_felt_report = false` **tidak** berarti gempa itu tidak dirasakan. Artinya hanya "tidak ada laporan yang sampai ke USGS atau BMKG". Nama kolomnya sengaja dibuat begitu supaya tidak disalahartikan.

### Konsep 4: Tes data di dbt

Ada dua jenis tes, dan semuanya berjalan otomatis setiap `dbt build`:

**Tes bawaan** (ditulis di `.yml`):
- `unique` / `not_null`: setiap gempa punya ID, dan tidak ada yang ganda;
- `relationships`: setiap `province_iso` di tabel fakta memang ada di `dim_province`;
- `accepted_values`: `location_type` hanya boleh `land`, `sea`, `foreign`, atau `open_ocean`.

**Tes khusus** (`transform/tests/*.sql`): sebuah query yang **mencari baris yang salah**. Kalau hasilnya kosong, tes lolos. Contohnya:
- setiap gempa BMKG muncul **tepat satu kali** di tabel fakta (tidak hilang, tidak ganda saat digabung);
- magnitudo di antara −1 dan 10, posisi di dalam kotak wilayah. Nilai di luar itu berarti ada salah parsing;
- harus ada tepat **34 provinsi**. `JOIN` dengan nama provinsi akan **diam-diam membuang** provinsi yang kodenya tidak cocok, dan tes inilah yang menangkapnya;
- tidak ada gempa USGS yang tersimpan dengan dua ID berbeda.

Kalau satu tes penghalang gagal, hanya model yang **bergantung** pada model yang dites yang tidak dibangun. Tapi hati-hati: model yang dites itu sendiri **sudah** dibangun ulang sebelum tesnya berjalan. Jadi kalau tes pada `fct_earthquakes` gagal, tabelnya sudah terlanjur berisi data baru. Cara mencegah dashboard membaca tabel yang gagal tes akan dibahas di M4.

Ada juga **tes peringatan** (*warn*, file `transform/tests/warn_*.sql`). Tes ini tidak menghentikan build, tapi melaporkan kasus yang perlu dilihat manusia. Contohnya dua gempa BMKG yang sangat berdekatan waktu dan tempatnya: bisa jadi satu gempa yang waktunya direvisi, bisa juga dua gempa sungguhan. Daripada model menebak, kasusnya dilaporkan. Sejauh ini belum pernah muncul.

### Konsep 5: Mencocokkan USGS ↔ BMKG (*entity matching*)

Tidak ada ID bersama. Jadi aturannya adalah **"gempa yang sama kalau waktunya dekat dan lokasinya dekat"** (`transform/models/intermediate/int_usgs_bmkg__matches.sql`).

Batasnya **ditentukan dari data, bukan ditebak**. Pada 16 Des 2026:

| Kelompok | Selisih waktu | Jarak |
|---|---|---|
| 17 gempa BMKG yang punya pasangan USGS | 0,4–5,8 detik | 4–39 km |
| 11 gempa BMKG lainnya (M 2,6–3,8) | tidak ada gempa USGS dalam ±10 menit | – |

Karena dua kelompok itu terpisah sangat jauh, batas **±60 detik dan ≤ 100 km** aman. Tapi ingat, batas ini ditentukan dari **sampel kecil** (17 pasangan dari beberapa hari data BMKG). Ia perlu dicek ulang setelah data BMKG terkumpul lebih banyak. Aturan tambahan: **satu-lawan-satu**. Setiap gempa hanya boleh punya satu pasangan, yaitu kandidat terdekat di kedua arah. Kalau dua gempa "berebut" satu pasangan (misalnya dua gempa beruntun dalam satu menit), yang kalah tidak dipasangkan. Kasus ini dilaporkan oleh tes peringatan, bukan diselesaikan dengan algoritma yang rumit.

Di sisi BMKG, satu gempa dikenali dari **waktu kejadiannya**, dan versi terbaru dipilih menurut **waktu snapshot** (dari nama file di landing zone), bukan waktu dimuat. Dengan begitu, replay file lama tidak membuat versi lama menang.

Temuan menarik:
- magnitudo BMKG **rata-rata 0,19 lebih tinggi** daripada USGS untuk gempa yang sama (maksimum selisih 0,6);
- gempa kecil yang dirasakan warga sering **hanya** tercatat di BMKG.

### Konsep 6: Spatial join, atau "gempa ini di provinsi mana?"

Data gempa hanya punya koordinat. Nama provinsinya didapat dari **peta batas provinsi** di PostGIS (`transform/models/intermediate/int_earthquakes__located.sql`). Masalahnya, **84% gempa terjadi di laut**, di luar poligon provinsi mana pun. Aturannya:

| Kondisi | `location_type` | Provinsi |
|---|---|---|
| Di dalam poligon provinsi | `land` | provinsi itu |
| Di daratan negara lain | `foreign` | – (diisi kode negara) |
| Di laut, lebih dari 370 km dari daratan mana pun | `open_ocean` | – |
| Di laut, lebih dekat ke daratan negara lain | `foreign` | – (diisi kode negara) |
| Di laut, daratan terdekat adalah Indonesia | `sea` | provinsi terdekat |

Aturannya diperiksa **dari atas ke bawah**, dan urutan ini penting. Versi pertama memeriksa "lebih dekat ke negara lain" sebelum batas 370 km, sehingga 3 gempa yang berjarak lebih dari 500 km dari daratan dicap `foreign`. Review menemukannya.

Angka 370 km = **200 mil laut**, yaitu lebar zona ekonomi eksklusif. Hasilnya: 78% `sea`, 16% `land`, 6% `foreign`, dan 0,1% `open_ocean`.

**"Terdekat" harus diukur dalam km.** Indeks spasial mengurutkan poligon menurut derajat lintang/bujur. Cara ini cepat, tapi kadang menempatkan poligon yang sedikit lebih jauh di urutan pertama. Contoh nyata: gempa `us70005x4r` sempat diberi NTB (73,4 km), padahal NTT lebih dekat (73,1 km). Caranya sekarang:
1. poligon terdekat menurut derajat dipakai sebagai **batas atas** jarak dalam meter;
2. `ST_DWithin` versi geography (permukaan bumi yang melengkung) mengambil **semua** poligon dalam batas itu, dengan bantuan indeks geography;
3. semua kandidat itu diukur dalam km, dan yang terdekat dipilih.

Kuncinya, penyaring di langkah 2 dan pengukur di langkah 3 memakai **ukuran jarak yang sama**, jadi tidak mungkin ada kandidat yang terlewat.

Ada pelajaran di sini. Versi sebelumnya menyaring dengan kotak lintang/bujur di peta datar. Hasilnya cocok dengan cek 1.000 gempa acak, tapi review menunjukkan kasus tepi yang bisa lolos: di bumi yang melengkung, sisi poligon sedikit melengkung keluar dari kotak datar itu. Selisihnya hanya puluhan meter, tapi klaim "tepat" harus benar-benar tepat. **Lolos tes pada data yang ada belum berarti benar untuk semua kasus.**

Provinsi dengan gempa terbanyak adalah Maluku, Maluku Utara, dan Sulawesi Utara, yang berada di sekitar Laut Maluku, salah satu zona tektonik paling aktif di dunia.

Catatan jujur:
- Peta terbuka yang tersedia masih **34 provinsi (batas 2017)**. Sejak 2022 Indonesia punya 38 provinsi karena Papua dimekarkan. Gempa di Papua Selatan, Papua Tengah, Papua Pegunungan, dan Papua Barat Daya masih tercatat sebagai "Papua" atau "Papua Barat".
- Aturan "lebih dekat ke negara lain" hanya perkiraan batas laut, bukan garis batas resmi. Contohnya, gempa jauh di selatan Jawa yang lebih dekat ke Pulau Christmas tercatat sebagai `foreign` (wilayah Australia).
- Dua peta yang berbeda tidak selalu sepakat di perbatasan. Ada 138 gempa di dalam poligon "Indonesia" milik Natural Earth yang tidak masuk poligon provinsi mana pun dari geoBoundaries (137 tercatat `sea`, 1 tercatat `foreign`). Aturannya: **peta provinsi yang dipakai**, dan poligon Indonesia dari Natural Earth tidak dipakai sama sekali.
- **Peta baru boleh menambah wilayah, tapi tidak boleh diam-diam menghapusnya.** Kalau file peta baru tidak memuat wilayah yang sudah tersimpan, misalnya karena unduhan terpotong atau kode provinsi berganti, file itu **ditolak** dan peta lama tetap utuh. Kalau sumbernya memang menghapus suatu wilayah, penghapusannya dilakukan dengan sengaja (manual) sebelum memuat. Pada pemuatan pertama belum ada wilayah tersimpan untuk dibandingkan, jadi hanya ada **kontrak kelengkapan minimum** (`src/quake/boundaries.py`):
  - peta provinsi harus berisi tepat 34 provinsi;
  - peta negara harus memuat tetangga yang saat ini benar-benar dipakai aturan lokasi. Daftar ini minimum: negara lain di jangkauan model, misalnya Thailand, tidak diwajibkan pada pemuatan pertama, tapi setelah tersimpan ikut dilindungi.

  Snapshot dengan kode ganda, atau poligon yang menjadi kosong setelah diperbaiki PostGIS, juga ditolak di dalam transaksi. Kalau suatu saat ada peta 38 provinsi, kontraknya diubah dengan sengaja.

### Konsep 7: SCD (*Slowly Changing Dimension*)

Dimensi juga bisa berubah, hanya saja pelan. Contoh nyatanya ada di proyek ini: **pemekaran Papua tahun 2022**. Ada beberapa cara menanganinya:

| Tipe | Caranya | Akibatnya |
|---|---|---|
| **SCD tipe 1** | Timpa data lama dengan data baru | Riwayat hilang. Semua gempa, termasuk tahun 2016, ikut masuk ke provinsi baru |
| **SCD tipe 2** | Simpan **dua versi** baris, masing-masing dengan `valid_from` dan `valid_to` | Gempa 2018 masuk ke "Papua (lama)", gempa 2023 masuk ke "Papua Tengah". Riwayat terjaga |

Di proyek ini `dim_province` hanya punya satu versi (batas 2017), karena peta 38 provinsi yang terbuka belum ditemukan. Kalau nanti ada, cara yang benar adalah **SCD tipe 2**. Ini jawaban yang bagus untuk pertanyaan wawancara tentang SCD.

### Konsep 8: Performa, dari lebih dari 10 menit menjadi 99 detik

Versi pertama model lokasi tidak selesai setelah 10 menit. Saya cari penyebabnya dengan melihat **query mana yang sedang berjalan** di `pg_stat_activity`. Ada tiga masalah:
1. Jarak setiap gempa dihitung ke **241 negara di seluruh dunia**, padahal yang relevan hanya tetangga Indonesia.
2. Jarak juga dihitung untuk gempa di daratan, padahal lokasinya sudah pasti.
3. Tabel poligon dibungkus CTE yang dipakai dua kali. PostgreSQL lalu menyimpannya sebagai tabel sementara, sehingga **indeks spasial tidak terpakai**.

Setelah diperbaiki: 99 detik. Pelajarannya, query yang lambat hampir selalu karena **terlalu banyak pekerjaan yang tidak perlu**. Kurangi pekerjaannya dulu, baru cari cara lain.

Setelah perbaikan "terdekat dalam km" (Konsep 6), waktunya naik lagi ke sekitar 260 detik (seluruh `dbt build` ±5,5 menit), karena setiap gempa laut kini diukur ke semua poligon di sekitarnya, bukan hanya 1. Ini **trade-off yang disengaja**: akurasi lebih penting daripada 2 menit. Ada juga percobaan yang gagal: `ST_DWithin` versi geography sempat tidak selesai dalam 10 menit. Penyebabnya, tabel peta hanya punya indeks **geometry** (derajat), sedangkan `geom::geography` butuh **indeks ekspresi geography** sendiri. Tanpa indeks itu, jarak penuh dihitung ke setiap poligon. Setelah indeksnya dibuat (`src/quake/raw.py`), cara ini cukup cepat sekaligus tepat. Pelajarannya, indeks hanya membantu kalau bentuk ekspresi di query **sama persis** dengan bentuk yang diindeks. Di M3 model ini dibuat **incremental**, sehingga run biasa hanya menghitung lokasi gempa yang baru atau berubah: 3 detik, bukan 5 menit (lihat M3, Konsep 7).

### Latihan M2

1. **Lihat lineage.** Jalankan `dbt docs generate` lalu `dbt docs serve` (perintah di atas), buka `fct_earthquakes`, dan klik ikon lineage. Telusuri dari `raw.usgs_events` sampai `fct_earthquakes`.
2. **Jawab pertanyaan bisnis dengan SQL.** Berapa gempa M5+ per pulau (`region`) per tahun?
   ```sql
   select p.region, d.year, count(*)
   from analytics_marts.fct_earthquakes f
   join analytics_marts.dim_province p using (province_iso)
   join analytics_marts.dim_date d on d.date_day = f.event_date_wib
   where f.magnitude >= 5
   group by 1, 2 order by 1, 2;
   ```
3. **Rusak seed-nya.** Di `transform/seeds/province_names.csv`, ubah `ID-BA` menjadi `ID-XX`, lalu jalankan `uv run quake transform`. Tes mana yang gagal? Kenapa tanpa tes itu Bali akan **hilang diam-diam** dari `dim_province`? Kembalikan dengan `git checkout transform/seeds`.
4. **Ubah aturan.** Di `transform/dbt_project.yml`, ubah `match_max_seconds` menjadi `1`, lalu jalankan `uv run quake transform`. Berapa pasangan USGS ↔ BMKG yang tersisa? (Hitung dengan `select count(*) from analytics_intermediate.int_usgs_bmkg__matches`.) Kembalikan ke 60.
5. **Pertanyaan pikir:** kenapa grain tabel fakta adalah "satu gempa", bukan "satu catatan per sumber"? Apa yang salah kalau gempa yang tercatat di USGS dan BMKG dihitung dua kali?

### Pertanyaan wawancara (M2)

**10. "Jelaskan model datamu."**
"Saya memakai skema bintang. Tabel fakta `fct_earthquakes` punya grain satu gempa: catatan USGS dan BMKG untuk gempa yang sama digabung. Dimensinya provinsi, tanggal (dalam WIB), dan sumber data. Transformasinya bertingkat di dbt: staging untuk merapikan, intermediate untuk menggabung dan mencocokkan, marts untuk tabel akhir."

**11. "Bagaimana kamu menjamin mutu data?"**
"Ada 74 tes data di setiap `dbt build`. Tes bawaan memeriksa keunikan, nilai kosong, relasi antar-tabel, dan nilai yang diizinkan. Tes khusus memeriksa aturan bisnis, misalnya setiap gempa BMKG muncul tepat sekali setelah digabung, setiap baris fakta berasal dari satu sumber, dan jumlah provinsi tepat 34 supaya `JOIN` tidak diam-diam membuang data. Tiga tes berstatus peringatan, untuk kasus yang butuh penilaian manusia. Kalau satu tes penghalang gagal, model sesudahnya tidak dibangun."

**12. "Bagaimana mencocokkan data dari dua sumber tanpa ID bersama?"**
"Dengan aturan jendela waktu dan jarak. Saya tentukan batasnya dari data: pasangan yang benar berselisih paling jauh 6 detik dan 39 km, sedangkan yang tidak punya pasangan tidak punya kandidat dalam 10 menit. Jadi batas 60 detik dan 100 km aman. Pencocokannya satu-lawan-satu, dan ada tes yang memastikan tidak ada pasangan ganda."

**13. "Apa itu SCD?"**
"Slowly Changing Dimension, yaitu dimensi yang berubah pelan-pelan. Contoh di proyek saya: Papua dimekarkan tahun 2022. Dengan SCD tipe 1, data lama ditimpa dan riwayat hilang. Dengan SCD tipe 2, kedua versi disimpan dengan tanggal berlaku, jadi gempa 2018 tetap masuk provinsi lama. Proyek saya masih memakai batas 2017 karena belum ada peta 38 provinsi yang terbuka, dan itu saya tulis sebagai keterbatasan."

**14. "Pernah menangani query yang lambat?"**
"Pernah. Model spatial join saya tidak selesai dalam 10 menit. Saya lihat `pg_stat_activity` untuk tahu query mana yang macet. Ternyata jarak dihitung ke 241 negara, juga untuk gempa di darat, dan indeks spasialnya tidak terpakai karena CTE. Setelah pekerjaan yang tidak perlu dibuang, waktunya turun ke 99 detik. Lalu saya sengaja menukar sebagian kecepatan itu dengan akurasi (provinsi terdekat diukur dalam km), dan rencananya model ini dibuat incremental supaya tetap cepat."

---

## M3: Orkestrasi dengan Apache Airflow

### Apa yang dibangun

| File | Isi |
|---|---|
| `dags/quake_pipeline.py` | 4 DAG: setup sekali, BMKG tiap 10 menit, USGS tiap jam, USGS mingguan |
| `airflow/Dockerfile` | Image Airflow 3.4.1 + virtualenv terpisah berisi kode pipeline dan dbt |
| `docker-compose.yml` | Warehouse + Airflow (database metadata, scheduler, dag-processor, web UI) |
| `transform/models/intermediate/int_earthquakes__located.sql` | Sekarang **incremental**: hanya gempa baru atau yang berubah yang dihitung lokasinya |

### Cara menjalankan

```bash
docker compose up -d          # warehouse + Airflow; pipeline langsung berjalan sendiri
```

Buka **http://localhost:8080** (user `airflow`, password `airflow`, hanya untuk pengembangan lokal):

![Daftar DAG di Airflow](img/airflow-dags.png)

Beberapa perintah berguna:

```bash
docker compose exec airflow-scheduler airflow dags list                        # daftar DAG
docker compose exec airflow-scheduler airflow dags list-runs quake_usgs_hourly # riwayat run
docker compose exec airflow-scheduler airflow dags trigger quake_usgs_hourly   # jalankan sekarang
docker compose down           # matikan semua (data tetap tersimpan di volume Docker)
```

### Konsep 1: Komponen Airflow

Airflow bukan satu program, tapi beberapa layanan yang bekerja sama:

| Layanan | Tugasnya | Analogi dapur |
|---|---|---|
| **dag-processor** | Membaca file `dags/*.py` dan memahami isinya | Membaca buku resep |
| **scheduler** | Memutuskan kapan setiap DAG jalan, lalu menjalankan tasknya | Manajer yang melihat jam dan menyuruh koki |
| **api-server** | Web UI di `localhost:8080` | Papan pesanan |
| **airflow-db** | Mencatat semua run, status task, dan pengguna | Buku catatan manajer |

Ada dua keputusan di sini:
- **LocalExecutor**: task dijalankan langsung oleh scheduler. Untuk satu laptop ini cukup, dan tidak perlu Redis atau worker terpisah seperti di file resmi Airflow (CeleryExecutor). Di perusahaan dengan banyak pipeline, task biasanya dibagi ke banyak worker.
- **`parallelism` = 4** (bawaan 32). LocalExecutor langsung menyiapkan sebanyak itu proses worker, masing-masing sebuah proses Python. Karena setiap langkah `quake` memegang kunci warehouse, hanya satu yang benar-benar bekerja pada satu waktu, jadi 4 sudah cukup. Hasil ukur: RAM scheduler turun dari 634 MB menjadi 348 MB.
- **Database metadata Airflow terpisah dari warehouse.** Data bisnis dan catatan internal Airflow tidak dicampur, sesuai praktik di perusahaan.

### Konsep 2: DAG, task, dan operator

- **DAG** (*Directed Acyclic Graph*) adalah satu alur kerja: kumpulan task dan urutannya. *Acyclic* berarti tidak boleh berputar balik.
- **Task** adalah satu langkah, misalnya "ambil data USGS".
- **Operator** adalah jenis task. Di proyek ini cukup satu: **BashOperator**, yang menjalankan perintah terminal.

Contoh DAG per jam (`dags/quake_pipeline.py`):

```python
ingest("ingest_usgs", "usgs") >> dbt_build()
```

Tanda `>>` berarti "sesudahnya". `dbt build` hanya jalan kalau pengambilan data **sukses**.

Airflow **tidak berisi logika data sama sekali**. Ia hanya memanggil perintah yang sudah ada: `python -m quake usgs` dan `dbt build`. Jadi pipeline tetap bisa dijalankan manual tanpa Airflow, dan setiap bagian bisa dites terpisah.

### Konsep 3: Jadwal, `catchup`, dan `max_active_runs`

| DAG | `schedule` | Arti |
|---|---|---|
| `quake_setup` | `@once` | sekali saja, saat Airflow pertama kali hidup |
| `quake_bmkg_snapshot` | `*/10 * * * *` | setiap 10 menit |
| `quake_usgs_hourly` | `5 * * * *` | setiap jam, menit ke-5 |
| `quake_usgs_weekly_full` | `30 3 * * 0` | setiap Minggu pukul 03.30 UTC |

Format `* * * * *` disebut **cron**: menit, jam, tanggal, bulan, hari dalam minggu. Semua jadwal memakai UTC.

**`catchup=False`**: kalau Airflow mati 3 hari, Airflow **tidak** menjalankan ulang 72 slot per jam yang terlewat satu per satu. Pipeline USGS sudah punya **checkpoint** (M1), jadi satu run setelah hidup lagi sudah mengambil semua perubahan USGS selama mati. BMKG berbeda: setiap run hanya melihat sekitar 15 gempa yang sedang ditampilkan BMKG saat itu, jadi gempa yang sudah keluar dari daftar selama Airflow mati **tidak bisa diambil lagi**, dengan atau tanpa catchup.

**`max_active_runs=1`**: run berikutnya tidak dimulai selama run sebelumnya belum selesai, supaya dua run tidak saling tumpang tindih.

### Konsep 4: Kalau ada yang gagal

- Perintah `quake` keluar dengan **kode error** kalau gagal (M1, Konsep 9). Airflow membaca kode itu: kode 0 berarti hijau (sukses), kode 99 berarti *skipped* (lihat di bawah), dan kode lain berarti merah (gagal).
- **`retries`** dan **`retry_delay`**: gangguan jaringan sesaat biasanya hilang sendiri, jadi task dicoba ulang dulu sebelum dinyatakan gagal. Umumnya 2 kali dengan jeda 5 menit, kecuali BMKG: 1 kali dengan jeda 2 menit, karena run berikutnya toh datang 10 menit lagi.
- **Kode 99 = "lewati kali ini", bukan gagal.** BashOperator membaca kode 99 sebagai **skipped** (abu-abu/merah muda), dan `dbt_build` sesudahnya ikut ter-skip. Ada dua situasi:
  - **Belum ada checkpoint USGS.** Checkpoint baru ada setelah backfill penuh di DAG setup. Sebelum itu `quake usgs` keluar dengan kode 99, jadi DAG reguler menunggu tanpa menghasilkan run merah. Kalau **setup gagal sebelum backfill selesai**, run setup itu sendiri merah di web UI, dan run USGS terus skip sampai setup di-trigger ulang dan sukses. Kalau setup gagal **sesudah** backfill (misalnya di `dbt_build`), checkpoint sudah ada, jadi run per jam berjalan normal dan `dbt build`-nya ikut membangun tabel. Jadi pantau dulu DAG `quake_setup` setelah start pertama.
  - **Warehouse sibuk terlalu lama.** Snapshot BMKG menunggu kunci paling lama 5 menit, lalu skip. Snapshot berikutnya datang 10 menit lagi, jadi tidak ada task yang macet sampai timeout.
- **`execution_timeout`**: task yang macet dihentikan, tidak dibiarkan menggantung selamanya.
- Semua log task bisa dibaca di web UI. Run yang gagal **terlihat merah**, tidak hilang diam-diam.

### Konsep 5: Satu kunci untuk warehouse

Beberapa langkah tidak boleh berjalan bersamaan. Kalau backfill USGS menulis data mentah **sementara** `dbt build` sedang membacanya, dbt bisa memakai dua versi data sekaligus. Misalnya pasangan USGS ↔ BMKG dihitung dari koordinat lama, tapi lokasi dari koordinat baru. Dua `dbt build` bersamaan juga bisa saling menimpa.

**Versi pertama memakai pool Airflow** (`dbt` dan `usgs`, masing-masing 1 slot). Review menemukan dua kelemahannya:
1. Pool hanya mengatur task **di dalam Airflow**. `dbt build` yang dijalankan manual di terminal tidak ikut antre.
2. Pool `dbt` dan pool `usgs` terpisah, sehingga backfill (pool `usgs`) tetap bisa berjalan bersamaan dengan dbt mingguan (pool `dbt`). Ini benar-benar terjadi pada start pertama: dbt mingguan mulai pukul 19.13.45, sementara backfill setup baru selesai 19.14.12.

**Solusinya: satu kunci di database** (`pg_advisory_lock`, `src/quake/__main__.py`). **Setiap** perintah `quake` (bmkg, usgs, backfill, boundaries, reload, transform) memegang kunci yang sama selama berjalan. Siapa pun yang datang belakangan **menunggu**, dan di log tertulis "another pipeline step is using the warehouse; waiting". Karena kuncinya ada di database, aturannya berlaku untuk Airflow **dan** untuk perintah manual. Kunci dilepas otomatis saat koneksi ditutup, termasuk kalau program crash.

Inilah alasan dbt sekarang dijalankan lewat `quake transform`, bukan `dbt build` langsung: supaya dbt juga ikut memegang kunci. `quake transform` juga memberi dbt alamat database yang **sama** dengan koneksi yang memegang kunci. Alamat itu diambil dari koneksinya yang benar-benar tersambung (`conn.info`), bukan dari teks URL. Jadi kalau `DATABASE_URL` tidak menyebut port dan PostgreSQL memakai `PGPORT`, dbt tetap mendapat port yang sama. Review sempat menemukan celah persis di situ.

Keterbatasannya: kunci ini bersifat **kooperatif**. Hanya program yang ikut aturan (`quake ...`) yang menunggu, sedangkan `dbt build` langsung atau query SQL manual tidak ikut antre. Selain itu, dbt berjalan sebagai proses anak. Menghentikan task secara normal (dari Airflow, atau Ctrl+C) mematikan keduanya, tapi mematikan *hanya* pembungkusnya dengan `kill -9` akan melepas kunci sementara dbt masih berjalan. Pelajarannya, aturan "jangan bersamaan" harus dipasang **di tempat yang dilewati semua orang** (di sini: database), bukan di salah satu alat saja.

### Konsep 6: Image dan virtualenv terpisah

Airflow dan dbt sama-sama punya banyak paket Python, dan versinya bisa bentrok. Solusinya (`airflow/Dockerfile`): **dependency** pipeline (httpx, pydantic, psycopg, dbt) dipasang di **virtualenv sendiri** (`/opt/quake-venv`), terpisah dari Airflow. Versinya diambil dari `uv.lock`, sama persis dengan yang dipakai di laptop.

Kode `quake` sendiri tidak dipasang ke image. Seluruh proyek **di-mount** di `/opt/project`, dan Python membacanya dari `src/` (`PYTHONPATH`). Mengubah kode atau DAG tidak perlu build ulang image. Build ulang hanya perlu kalau dependency berubah.

Di Linux, container perlu menulis ke folder proyek (`data/raw`, `transform/target`) dengan ID pengguna yang sama seperti pemilik folder. Karena itu sekali saja **tambahkan** baris `AIRFLOW_UID=<hasil perintah id -u>` ke file `.env`. Tambahkan, jangan menimpa file, karena `.env` bisa berisi pengaturan lain. Docker Desktop di Windows/macOS tidak membutuhkannya.

Semua layanan yang berjalan terus memakai `restart: unless-stopped`: setelah Docker di-restart, semuanya hidup lagi sendiri, tapi tetap mati kalau Anda sengaja menghentikannya dengan `docker compose stop`. Pengecualiannya `airflow-init` (`restart: "no"`), karena ia hanya pekerjaan sekali jalan. Ini sudah teruji: Docker Desktop sempat mati, dan setelah dinyalakan lagi semua layanan hidup sendiri serta run berikutnya sukses.

### Konsep 7: Model incremental di dbt

Model lokasi adalah bagian build yang paling lambat (±5 menit), karena menghitung jarak ke poligon untuk 24 ribu gempa. Padahal setiap jam paling hanya ada beberapa gempa baru. Sekarang modelnya **incremental**:
- run pertama, atau `--full-refresh`, menghitung semua gempa;
- run berikutnya **hanya** menghitung gempa yang baru, yang **koordinatnya berubah**, atau yang lokasinya dihitung dengan **peta atau aturan lain** (`is_incremental()`), lalu menyimpannya dengan kunci `earthquake_id`;
- gempa yang sudah tidak ada (misalnya gempa BMKG yang ID-nya berubah karena kini cocok dengan USGS) dihapus oleh *post-hook*.

Hasilnya, `dbt build` biasa turun dari **322 detik menjadi 71 detik**, dan model lokasinya dari **301 detik menjadi 3 detik**.

Ada tiga pengaman:
1. Tabel fakta menggabungkan lokasi dengan kunci **ID dan koordinat**, sehingga lokasi lama tidak mungkin tertempel ke koordinat baru.
2. Setiap hasil lokasi menyimpan **sidik jari aturan** (`rules_version`, `transform/macros/location_rules_version.sql`), yaitu hash dari **kode dan geometri setiap provinsi dan negara** ditambah batas 370 km. (Versi sebelumnya memakai nama file peta, dan review menunjukkan provinsi yang dihapus manual tidak terdeteksi.) Kalau peta diganti atau batasnya diubah, sidik jarinya berubah dan **semua** gempa otomatis dihitung ulang pada run berikutnya. Versi pertama tidak punya ini, dan review menunjukkan akibatnya: kalau batas 370 km diubah menjadi 100 km, 2.173 gempa lama akan tetap memakai aturan lama sampai full refresh mingguan.
3. Tes `assert_every_quake_located` memastikan **setiap** gempa punya lokasi untuk koordinat, peta, dan aturan yang sekarang, dan tidak ada lokasi "yatim" untuk gempa yang sudah tidak ada.

`--full-refresh` masih perlu kalau **kolom** model lokasi diubah. Run biasa sengaja gagal dengan pesan yang jelas: tabel lama tanpa `rules_version` diberi pesan "run `quake transform --full-refresh` once", dan perubahan kolom lain ditangkap `on_schema_change='fail'`. DAG setup dan DAG mingguan selalu memakai `--full-refresh` sebagai jaring pengaman: setiap full refresh yang **sukses** menghitung ulang semuanya dari nol.

### Latihan M3

1. **Jelajahi web UI.** Buka `http://localhost:8080`, pilih `quake_usgs_hourly`, lalu buka tampilan **Graph**. Lihat dua task dan panahnya. Klik satu run, lalu buka log task `ingest_usgs`. Berapa gempa baru yang masuk?
2. **Jalankan manual.** Klik tombol ▶ (*Trigger*) pada `quake_bmkg_snapshot`. Perhatikan statusnya berubah dari *queued* → *running* → *success*.
3. **Pause.** Matikan (*pause*) `quake_bmkg_snapshot` selama 30 menit, lalu hidupkan lagi. Apakah Airflow menjalankan 3 run yang terlewat? Kenapa tidak? (Petunjuk: `catchup`.)
4. **Lihat kunci bekerja.** Jalankan `uv run quake transform --full-refresh` di terminal (±6 menit). Sementara itu, klik *Trigger* pada `quake_bmkg_snapshot` di web UI. Buka log task-nya: ada tulisan "waiting"? Kapan task BMKG itu selesai?
5. **Pertanyaan pikir:** kenapa `dbt build` tidak dijalankan setiap 10 menit bersama BMKG?

### Pertanyaan wawancara (M3)

**15. "Apa peran Airflow di pipelinemu?"**
"Airflow adalah orkestrator: ia menjadwalkan, mengurutkan, mencoba ulang, dan memantau langkah-langkah pipeline. Ada empat DAG: setup sekali, snapshot BMKG tiap 10 menit, USGS tiap jam yang diikuti `dbt build`, dan pemeriksaan revisi seluruh riwayat tiap minggu. Airflow sengaja tidak berisi logika data. Ia hanya memanggil CLI dan dbt, jadi setiap bagian tetap bisa dites dan dijalankan tanpa Airflow."

**16. "Apa itu catchup, dan kenapa kamu mematikannya?"**
"Dengan catchup, Airflow menjalankan ulang setiap slot jadwal yang terlewat. Ingestion USGS saya incremental berbasis checkpoint, bukan berbasis tanggal jadwal, jadi satu run sudah mengambil gempa baru selama mati dan revisi 30 hari terakhir, sedangkan revisi yang lebih tua ditangkap run mingguan. Menjalankan ulang 72 slot per jam hanya mengulang pekerjaan yang sama. Untuk BMKG, catchup memang tidak membantu: sumbernya hanya menampilkan sekitar 15 gempa terbaru."

**17. "Bagaimana pipelinemu menangani kegagalan dan pekerjaan yang bersamaan?"**
"Setiap perintah keluar dengan kode error kalau gagal. Airflow mencoba ulang dengan jeda, memakai timeout supaya task tidak menggantung, dan menandai run merah kalau tetap gagal. Kode 99 berarti 'belum siap', dan ditampilkan sebagai skipped. Karena ingestion idempotent dan checkpoint hanya maju saat run sukses, mengulang run selalu aman. Supaya ingestion dan dbt tidak pernah berjalan bersamaan, setiap langkah memegang satu advisory lock di PostgreSQL. Awalnya saya memakai pool Airflow, tapi pool tidak mengatur perintah yang dijalankan manual."

**18. "Apa itu model incremental, dan kapan perlu full refresh?"**
"Model incremental hanya memproses baris yang baru atau berubah, bukan seluruh tabel. Model lokasi saya turun dari 5 menit ke 3 detik. Perubahannya dideteksi dari ID, koordinat, dan sidik jari peta serta aturan yang dipakai. Jadi peta baru otomatis membuat semua lokasi dihitung ulang. Full refresh tetap perlu kalau struktur kolomnya berubah, dan DAG mingguan saya selalu melakukannya sebagai jaring pengaman."

---

## M4: Dashboard dan analisis

### Apa yang dibangun

| File | Isi |
|---|---|
| `docs/design-thinking-dashboard.md` | 5 tahap design thinking: persona, masalah, ide, prototipe, dan hasil uji |
| `src/quake/dashboard.py` | Semua query dan hitungan dashboard (angka, format Indonesia, WIB, status kesegaran), tanpa Streamlit |
| `dashboard/app.py` | Tampilan Streamlit: kartu angka, peta, gempa terbaru, dan 5 tab |
| `dashboard/Dockerfile` | Image kecil khusus dashboard (Streamlit + Plotly saja) |
| `src/quake/__main__.py` | `quake transform` kini **menerbitkan** marts ke schema `published` setelah semua tes penghalang lolos |
| `transform/analyses/*.sql` | 3 query analisis: gempa M5+ dangkal per wilayah per tahun, bulan paling ramai, selisih magnitudo BMKG vs USGS |

### Cara menjalankan

```bash
docker compose up -d                 # warehouse + Airflow + dashboard
```

Buka **http://localhost:8501**. Untuk menjalankan tanpa Docker (butuh warehouse yang sudah hidup):

```bash
uv run streamlit run dashboard/app.py
```

Query analisis dikompilasi oleh dbt (Jinja `ref()` diganti nama tabel asli), lalu SQL hasilnya bisa dijalankan di klien database mana pun:

```bash
cd transform
uv run dbt compile --profiles-dir . --select "path:analyses"
# hasilnya di target/compiled/quake/analyses/*.sql
```

![Lapisan atas dashboard](img/dashboard-ringkasan.png)

### Konsep 1: Dashboard hanya membaca data yang lolos tes

Kalau dashboard membaca langsung tabel `analytics_marts`, ada dua masalah:
1. Saat `dbt build` berjalan, tabel sedang dibangun ulang, sehingga pembaca bisa melihat setengah data lama dan setengah data baru.
2. Kalau ada tes yang **gagal**, model sebelumnya sudah terlanjur diganti. Data yang salah langsung tampil.

Solusinya: schema **`published`** (`src/quake/__main__.py:162`). Setelah `dbt build` **lolos semua tes penghalang**, `quake transform` menyalin keempat tabel marts ke `published` dalam **satu transaksi**. Kalau build gagal, langkah ini tidak dijalankan (`src/quake/__main__.py:237`), dan dashboard tetap menampilkan data terakhir yang lolos. Pembaca selalu melihat set lama **atau** set baru, tidak pernah campuran, karena di PostgreSQL perintah `create table` / `drop table` juga ikut transaksi.

Di perusahaan pola ini disebut **write-audit-publish (WAP)**: tulis ke tempat tersembunyi, periksa, baru terbitkan.

Kode keluar 0 saja **belum cukup** sebagai bukti. Review menemukan dua celah, dan keduanya sudah ditutup (`checked_results`, `src/quake/__main__.py:142`):
- **Build yang tidak lengkap.** Build yang tesnya dikecualikan (misalnya lewat `DBT_EXCLUDE_RESOURCE_TYPES=test`) juga keluar dengan 0. Karena itu setiap model, seed, dan tes di `manifest.json` harus punya hasil di `run_results.json`, dan tidak boleh ada yang gagal atau dilewati.
- **File hasil dari perintah lain.** `run_results.json` di `transform/target` ditimpa oleh perintah dbt apa pun, termasuk `dbt compile` yang dijalankan manual. Ini benar-benar terjadi saat membuat query analisis: file itu berisi hasil `compile`, bukan `build`. Sekarang setiap build menulis hasilnya ke **folder sementara miliknya sendiri** (`--target-path`), dan folder itu dihapus setelah publikasi.

Tes berstatus **peringatan** (`warn_*.sql`) memang boleh terbit. Tes itu menandai kasus yang perlu dilihat manusia, bukan data yang salah, dan jumlahnya ditampilkan di dashboard.

Ikut disimpan `published.build_info`: kapan diterbitkan, versi dbt, jumlah model, dan jumlah tes yang lolos. Isinya ditampilkan di tab "Kesehatan data".

Sisi pembaca juga harus konsisten. Dashboard membaca fakta, peta provinsi, dan `build_info` sebagai **satu paket**, dalam **satu transaksi** (`load_snapshot`, `src/quake/dashboard.py:60`). Selama transaksi itu berjalan, PostgreSQL memegang kunci baca pada setiap tabel yang sudah dibaca, sehingga publikasi baru harus menunggu sampai pembacaan selesai. Hasilnya, fakta baru tidak pernah tampil di atas peta lama.

**Urutan bacanya juga penting.** Versi pertama membaca `build_info` lebih dulu, sedangkan publisher mengganti `build_info` paling akhir. Review menemukan akibatnya: pembaca memegang `build_info` sambil menunggu tabel fakta, dan publisher memegang tabel fakta sambil menunggu `build_info`. Keduanya saling menunggu (**deadlock**), dan PostgreSQL membatalkan salah satunya. Tes dengan dua koneksi (`tests/test_cli.py`, `test_dashboard_reads_in_the_publishers_lock_order`) benar-benar menghasilkan `DeadlockDetected` dengan urutan lama. Sekarang pembaca memakai urutan yang sama dengan publisher (fakta → provinsi → `build_info`). Aturan umumnya: semua pihak yang mengunci beberapa tabel harus menguncinya **dalam urutan yang sama**.

### Konsep 2: Logika dipisah dari tampilan

`dashboard/app.py` hanya **menyusun tampilan**. Semua angka dihitung di `src/quake/dashboard.py`: `kpis()` untuk kartu, `monthly_counts()` untuk tren (bulan tanpa gempa tetap muncul dengan nilai 0), `province_counts()`, `source_comparison()`, dan seterusnya. Karena fungsi-fungsi itu tidak bergantung pada Streamlit, mereka bisa dites dengan pytest biasa (`tests/test_dashboard.py`): format "23.916", "Magnitudo 5,4 (BMKG)", jam WIB, filter tanggal, gempa terbesar yang seri, dan status kesegaran.

Ini bukan khusus dashboard: memisahkan **logika** dari **lapisan tampilan atau I/O** adalah cara utama membuat kode bisa dites.

### Konsep 3: Cache dan TTL

Setiap klik di Streamlit menjalankan ulang seluruh file `app.py` dari atas. Tanpa cache, setiap klik berarti query 24 ribu baris ke database. `@st.cache_data` menyimpan hasil fungsi dan memakainya lagi selama kuncinya sama.

Ada dua cara menentukan kapan cache dianggap basi:
- **TTL** (*time to live*): hasil dibuang setelah waktu tertentu. Status kesehatan memakai `ttl=60` (`dashboard/app.py:42`), karena harus cepat memberi tahu kalau ada masalah.
- **Kunci versi**: paket data (gempa, peta provinsi, info build) di-cache dengan kunci **waktu publikasi terakhir** (`snapshot(version)`, `dashboard/app.py:35`). Selama tidak ada publikasi baru, paketnya tidak pernah dibaca ulang. Begitu ada publikasi baru, kuncinya berubah dan paket dibaca lagi. Ini lebih tepat daripada TTL, karena data hanya berubah saat dipublikasikan.

Hasilnya: buka pertama 3,7 detik, buka berikutnya 2,0 detik.

Cache saja tidak cukup untuk halaman yang **dibiarkan terbuka**. TTL hanya berlaku saat halaman dijalankan ulang, dan tanpa klik tidak ada yang menjalankannya. Karena itu kartu status dan tab Kesehatan data dibungkus `@st.fragment(run_every="60s")` (`dashboard/app.py:107`): hanya bagian itu yang dijalankan ulang setiap menit, sehingga status berubah menjadi kuning atau merah walaupun tidak ada yang menyentuh halaman. Kalau bagian itu melihat ada publikasi yang lebih baru daripada data yang sedang tampil, **seluruh halaman** dijalankan ulang (`checked_health`, `dashboard/app.py:95`). Jadi status "segar" tidak pernah tampil di atas data lama.

### Konsep 4: Kesegaran data (*data freshness*)

Pipeline yang **diam-diam berhenti** lebih berbahaya daripada yang gagal dengan error: dashboard tetap terlihat normal, padahal datanya sudah basi. Karena itu dashboard memeriksa tiga waktu (`src/quake/dashboard.py:243`):

| Bagian | Diambil dari | 🟡 Terlambat setelah | 🔴 Berhenti setelah |
|---|---|---|---|
| BMKG | snapshot live terakhir yang berhasil, dihitung dari **feed terburuk** di antara tiga feed | 30 menit | 2 jam |
| USGS | checkpoint USGS | 2 jam | 6 jam |
| Data terbit | waktu `published` terakhir diisi | 2 jam | 6 jam |

Untuk BMKG, setiap feed mencatat "detak jantung" sendiri (`bmkg_<feed>_snapshot` di `raw.ingest_state`, `src/quake/__main__.py:249`), hanya saat diambil dan dimuat **langsung dari BMKG**. Versi pertama memakai waktu muat terbaru dari tabel BMKG, dan review menemukan dua celahnya: satu feed yang berhasil sudah cukup untuk membuat status hijau walaupun dua feed lain terus gagal, dan `quake reload` (memuat ulang file lama) juga ikut memperbarui waktu itu.

Batasnya diturunkan dari jadwal Airflow: BMKG jalan tiap 10 menit, jadi 30 menit berarti sudah 3 run terlewat. Kartu "Data terakhir masuk" di lapisan atas memakai status **terburuk** dari ketiganya: satu bagian bermasalah sudah cukup untuk memberi peringatan. Status selalu berupa ikon **dan** tulisan, tidak hanya warna, supaya terbaca oleh orang buta warna.

Di perusahaan, pemeriksaan seperti ini biasanya dipasang juga di pipeline (misalnya `dbt source freshness`) dan dihubungkan ke alarm. Di proyek ini cukup ditampilkan di dashboard.

### Konsep 5: Design thinking sebelum menulis kode

Sebelum membuat grafik, ditentukan dulu **siapa** yang membaca dan **apa** yang ingin mereka ketahui dalam 10 detik (`docs/design-thinking-dashboard.md`). Hasilnya empat pertanyaan: di mana paling sering gempa, gempa terbaru apa, bagaimana trennya, dan apakah datanya bisa dipercaya. Keempatnya harus terjawab **tanpa scroll**. Hal-hal lain masuk ke tab.

Beberapa keputusan yang lahir dari sini:
- **Bahasa dan format orang Indonesia**: "23.916", "Magnitudo 5,4", jam WIB, nama provinsi dalam bahasa Indonesia.
- **Warna kedalaman satu keluarga biru** (terang = dangkal, gelap = dalam), diperiksa dengan alat validasi buta warna, bukan dikira-kira.
- **Animasi hanya kalau diminta** (sakelar), karena animasi memperlambat buka pertama dan tidak menjawab pertanyaan utama.

Uji otomatisnya mengubah setiap pertanyaan menjadi syarat yang bisa dicek: angka dashboard = hasil SQL, peta terlihat di layar 1440×900, tidak ada yang terpotong di layar HP 390 px. Dua masalah terbesar (tema gelap dan urutan di HP) baru ketahuan setelah dashboard benar-benar dibuka di browser, bukan dari membaca kode.

### Konsep 6: Container dashboard yang dibatasi

Layanan `dashboard` di `docker-compose.yml` memakai beberapa pembatas:
- folder proyek di-mount **read-only** (`.:/opt/project:ro`, `docker-compose.yml:72`): dashboard hanya perlu membaca kode;
- port hanya dibuka untuk laptop sendiri (`127.0.0.1:8501`), tidak untuk jaringan Wi-Fi;
- berjalan sebagai pengguna `nobody`, bukan root (`dashboard/Dockerfile`);
- image-nya berisi dependency inti proyek (termasuk dbt, karena dicatat sebagai dependency utama) ditambah Streamlit dan Plotly. Sebaliknya, image Airflow tidak berisi Streamlit (`uv sync --no-default-groups`).

*Healthcheck* memanggil `/_stcore/health` milik Streamlit, sehingga `docker compose ps` menunjukkan apakah server Streamlit sudah siap, bukan sekadar prosesnya hidup. Healthcheck ini **tidak** memeriksa apakah datanya sudah ada. Pada instalasi baru, dashboard sudah bisa dibuka sebelum publikasi pertama selesai. Karena itu halaman menampilkan "Data pertama sedang disiapkan…" dan memeriksa lagi setiap 30 detik (`dashboard/app.py:53`), bukan menampilkan error.

### Konsep 7: Query analisis di dbt (`analyses/`)

File di `transform/analyses/` adalah SQL biasa yang memakai `ref()`, tapi **tidak** dibuat menjadi tabel. dbt hanya mengompilasinya. Gunanya: query eksplorasi ikut tersimpan di repo, ikut lineage, dan otomatis memakai nama tabel yang benar. Contoh hasilnya (17 Des 2026):
- `busiest_months.sql`: Agustus 2026 (608 gempa, 357 di antaranya di Nusa Tenggara Timur) adalah bulan paling ramai, hampir 4 kali median bulanan (164);
- `bmkg_vs_usgs_magnitude.sql`: untuk 17 gempa yang ada di kedua katalog, magnitudo BMKG rata-rata sedikit lebih tinggi daripada USGS (0,21 untuk tipe `mb`, 0,10 untuk `mww`). Sampelnya masih kecil, jadi ini belum kesimpulan;
- `m5_shallow_per_region_per_year.sql`: Bali dan Nusa Tenggara biasanya punya 5–16 gempa M5+ dangkal per tahun, kecuali dua lonjakan: 47 pada 2018 (rangkaian gempa Lombok) dan 77 pada 2026 (54 di antaranya di Nusa Tenggara Timur pada Agustus 2026).

### Latihan M4

1. **Cocokkan angka.** Di dashboard, set magnitudo minimum ke 5. Lalu jalankan `select count(*) from published.fct_earthquakes where magnitude >= 5;` di database. Apakah sama dengan kartu "Jumlah gempa"?
2. **Simulasikan data basi.** Matikan DAG `quake_bmkg_snapshot` (*pause*) selama 40 menit, lalu buka tab Kesehatan data. Status BMKG menjadi apa? Hidupkan lagi sesudahnya.
3. **Uji gerbang kualitas.** Baca `src/quake/__main__.py:206-216`. Kalau satu tes dbt gagal, apa yang terjadi pada schema `published`? Apa yang dilihat pengguna dashboard?
4. **Tulis query analisis sendiri.** Buat `transform/analyses/deepest_quakes.sql`: 10 gempa terdalam beserta provinsinya. Kompilasi dengan `dbt compile`, lalu jalankan SQL hasilnya.
5. **Pertanyaan pikir:** kenapa status kesehatan memakai TTL 60 detik, sedangkan data gempa memakai kunci versi tanpa TTL? Dan kenapa cache saja tidak cukup untuk halaman yang dibiarkan terbuka?

### Pertanyaan wawancara (M4)

**19. "Bagaimana kamu memastikan dashboard tidak menampilkan data yang salah?"**
"Dashboard hanya membaca schema `published`. Setelah `dbt build` lolos semua tes penghalang (tes berstatus peringatan dilaporkan, tidak menghalangi), marts disalin ke `published` dalam satu transaksi. Kalau ada tes gagal, penerbitan dibatalkan dan dashboard tetap menampilkan data terakhir yang lolos. Polanya write-audit-publish. Selain itu, tab Kesehatan data menampilkan kapan data terakhir diterbitkan dan berapa tes yang lolos."

**20. "Bagaimana pengguna tahu kalau pipelinenya berhenti?"**
"Dashboard memeriksa kesegaran tiga bagian: snapshot BMKG, checkpoint USGS, dan waktu terbit terakhir. Batasnya diturunkan dari jadwal, misalnya BMKG terlambat kalau lebih dari 30 menit, karena jadwalnya tiap 10 menit. Status terburuk tampil di lapisan atas sebagai ikon dan teks. Pipeline yang diam-diam berhenti lebih berbahaya daripada yang error, karena dashboard tetap terlihat normal."

**21. "Bagaimana kamu menentukan isi dashboard?"**
"Saya mulai dari design thinking: tiga persona dan satu operator, lalu empat pertanyaan yang harus terjawab dalam 10 detik tanpa scroll. Yang tidak menjawab pertanyaan itu masuk ke tab. Pengujiannya otomatis: angka di dashboard harus sama dengan hasil SQL, dan tampilan dicek lewat screenshot di layar laptop dan HP. Dua masalah terbesar justru baru ketahuan dari screenshot, bukan dari kode."

**22. "Bagaimana kamu mengetes dashboard?"**
"Semua hitungan ada di modul Python terpisah tanpa Streamlit, jadi bisa dites dengan pytest: format angka Indonesia, jam WIB, filter, bulan kosong bernilai 0, gempa terbesar yang seri, status kesegaran. Lalu saya cocokkan angka di halaman dengan query langsung ke database, dan memeriksa tampilan di dua ukuran layar."

**23. "Kenapa Streamlit, bukan Metabase atau Power BI?"**
"Untuk portofolio, Streamlit membuat semuanya berupa kode: bisa di-review, dites, dan dijalankan dengan satu `docker compose up` tanpa lisensi atau akun. Kekurangannya, pengguna bisnis tidak bisa membuat grafik sendiri. Di perusahaan dengan banyak analis, alat BI seperti Metabase lebih cocok, dan tabel `published` saya bisa langsung dihubungkan ke sana."

---

## M5: README portofolio dan CI

### Apa yang dibangun

| File | Isi |
|---|---|
| `README.md` | Halaman depan proyek dalam bahasa Inggris, untuk perekrut: masalah, arsitektur (mermaid), cara menjalankan, model data, keputusan dan trade-off, keterbatasan, screenshot, atribusi |
| `.github/workflows/ci.yml` | CI di GitHub Actions: lint, pytest, muat data sampel dua kali, `dbt build` |
| `tests/fixtures/ci/` | Peta sampel untuk CI (34 provinsi dan 10 negara tetangga, disederhanakan) dan skrip yang menaruh semua sampel ke landing zone |
| `pyproject.toml` | Aturan lint `ruff` |

### Konsep 1: CI (*Continuous Integration*)

CI adalah **pemeriksaan otomatis setiap kali kode dikirim** ke GitHub. Di proyek ini, setiap `git push` membuat GitHub menyalakan mesin Linux baru yang kosong, lalu menjalankan langkah-langkah di `.github/workflows/ci.yml` satu per satu:

1. menyalakan PostgreSQL + PostGIS sebagai *service* (image yang sama dengan `docker-compose.yml`);
2. memasang dependency persis dari `uv.lock`;
3. **lint** dengan `ruff`;
4. **pytest** (123 tes);
5. memuat **data sampel**, lalu memuatnya **sekali lagi**. Setiap kali, jumlah baris per sumber harus **persis** 5 USGS, 15/15/1 per feed BMKG, dan 6 InaTEWS (`tests/fixtures/ci/check_counts.py`). Angka persis, bukan sekadar "sama dengan sebelumnya": review menunjukkan bahwa muatan yang gagal total juga "sama" (0 = 0);
6. **`dbt build`** lengkap dengan 74 tes data, lalu publikasi, dan pemeriksaan bahwa `published` berisi persis 34 gempa sampel.

Kalau satu langkah gagal, commit itu ditandai ❌ merah di GitHub. Gunanya: kesalahan ketahuan **sebelum** sampai ke pipeline yang berjalan, dan orang lain (termasuk perekrut) bisa melihat bahwa proyek ini benar-benar teruji, bukan hanya "jalan di laptop saya".

Karena mesin CI selalu baru dan kosong, CI juga membuktikan bahwa proyek bisa dipasang dari nol. Satu tes sempat lolos di laptop tapi gagal di Linux saat simulasi CI: nama database tes ditulis mati di dalam tes. Hal seperti ini hanya ketahuan di lingkungan yang bersih.

### Konsep 2: Data sampel untuk CI

CI **tidak memanggil USGS atau BMKG**. Alasannya ada tiga: tes harus memberi hasil yang sama setiap kali (data API selalu berubah), tes tidak boleh gagal hanya karena server orang lain sedang mati, dan API publik tidak boleh dibanjiri request dari setiap push.

Jadi CI memakai file contoh di `tests/fixtures/`: 5 gempa USGS, tiga feed BMKG, dan peta. Peta sampel lama hanya berisi 2 provinsi, padahal tes dbt `assert_34_provinces` mewajibkan 34. Solusinya, peta asli **disederhanakan** dengan PostGIS (`ST_SimplifyPreserveTopology`, sekitar 3 km untuk provinsi), sehingga ukurannya hanya 186 KB tetapi tetap lengkap. Dengan begitu **semua** tes dbt ikut berjalan di CI, tidak ada yang dilewati.

### Konsep 3: Lint

*Lint* adalah pemeriksaan kode tanpa menjalankannya: import yang tidak dipakai, variabel yang tidak ada, baris terlalu panjang, pola yang sering menjadi bug. Proyek ini memakai `ruff` dengan aturan yang umum (`E`, `W`, `F`, `I`, `B`, `UP`; lihat `pyproject.toml`). Contoh temuan yang diperbaiki: `zip()` tanpa `strict=` (bisa diam-diam memotong data kalau panjangnya beda).

Aturan bawaan ruff versi terbaru lebih banyak, dan beberapa di antaranya bertentangan dengan keputusan desain. Misalnya `TRY004` meminta `TypeError`, padahal pipeline ini sengaja memakai `ValueError` untuk **semua** input rusak (M1, Konsep 9). Memilih aturan lint juga keputusan, dan alasannya ditulis di `pyproject.toml`.

### Konsep 4: Uji "clone bersih"

"Jalan di laptop saya" belum tentu jalan di laptop orang lain. Laptop pengembang biasanya punya file yang tidak ter-commit (`.env`, data, cache). Uji clone bersih menjawabnya: `git clone` ke folder baru (hanya berisi yang ter-commit), lalu `docker compose up`, dan lihat apakah pipeline benar-benar berjalan sampai dashboard terisi. Pada uji ini, dashboard juga terlihat menampilkan "Data pertama sedang disiapkan…" selama backfill berjalan, bukan error.

### Konsep 5: Rahasia dan data pribadi

Repo publik dibaca siapa saja, dan **riwayat** git ikut terbaca, bukan hanya versi terakhir. Jadi sebelum publikasi diperiksa:
- tidak ada password, token, atau kunci asli. Yang ada di `docker-compose.yml` dan `.env.example` hanya nilai bawaan untuk pengembangan lokal, dan dituliskan begitu;
- tidak ada path laptop (`C:/Users/...`), email, atau nama server;
- file yang hanya untuk internal tidak ikut terbit.

Pemindaiannya memakai `git grep` di semua file, dan `git log -S` untuk mencari di riwayat.

### Latihan M5

1. **Baca workflow CI.** Buka `.github/workflows/ci.yml`. Langkah mana yang membuktikan idempotency? Apa yang terjadi kalau `pytest` gagal: apakah `dbt build` tetap dijalankan?
2. **Rusak lint dengan sengaja.** Tambahkan `import os` yang tidak dipakai di `src/quake/raw.py`, lalu jalankan `uv run ruff check .`. Apa pesannya? Kembalikan lagi.
3. **Clone bersih sendiri.** `git clone` proyek ini ke folder lain, matikan stack yang sedang jalan (`docker compose stop`), lalu `docker compose up -d` di folder baru. Berapa menit sampai dashboard terisi?
4. **Pertanyaan pikir:** kenapa CI memakai data sampel, bukan data asli dari API?

### Pertanyaan wawancara (M5)

**24. "Apa yang dicek CI di proyekmu?"**
"Setiap push menjalankan lint dengan ruff, 123 tes pytest terhadap PostGIS sungguhan, memuat data sampel dua kali untuk membuktikan tidak ada baris ganda, lalu `dbt build` lengkap dengan 74 tes data. CI tidak memanggil API; datanya file sampel, termasuk peta asli yang disederhanakan supaya tes 34 provinsi tetap berjalan."

**25. "Bagaimana orang lain menjalankan proyekmu?"**
"Satu perintah: `docker compose up`. Itu menyalakan warehouse, Airflow, dan dashboard. DAG setup otomatis mengunduh peta, backfill USGS sejak 2016, dan menjalankan dbt. Saya mengujinya dari clone bersih, karena laptop pengembang sering punya file yang tidak ter-commit."

**26. "Kalau proyek ini dipakai sungguhan di perusahaan, apa yang akan kamu ubah?"**
"Password diambil dari secret manager, bukan nilai bawaan; alarm ke chat atau email saat status kesegaran merah; landing zone di object storage seperti S3, bukan disk lokal; Airflow dengan executor yang bisa dibagi ke beberapa mesin; dan dashboard di belakang login. Logika datanya sendiri tidak perlu diubah, karena sudah idempotent, teruji, dan terpisah dari orkestrator."

---

## Masalah nyata yang dihadapi data engineer

Delapan kelompok masalah yang paling sering muncul di perusahaan, dan contohnya di proyek ini. Bagian ini berguna untuk pertanyaan wawancara "masalah apa yang pernah kamu hadapi?".

| # | Masalah | Contoh di perusahaan | Di proyek ini |
|---|---|---|---|
| 1 | Data ganda atau hilang | Pipeline diulang, transaksi tercatat dua kali | Idempotency, upsert, bug checkpoint (M1) |
| 2 | Sumber berubah diam-diam (*schema drift*) | Kolom `price` diganti `amount`, dashboard kosong | Alamat BMKG me-redirect; validasi pydantic (M1) |
| 3 | Data kotor | Tiga format tanggal, "Jakarta" vs "DKI Jakarta" | `"8.89 LS"`, `"10 km"`, gempa sama di beberapa feed (M1–M2) |
| 4 | Data terlambat (*freshness*) | Job gagal sejak Jumat, baru ketahuan Senin | Kode error saat gagal (M1), cek kesegaran (M4) |
| 5 | Waktu dan zona waktu | Transaksi 23.30 WIB masuk tanggal berikutnya | Semua waktu UTC, waktu tanpa zona ditolak (M1) |
| 6 | Mencocokkan banyak sumber | Pelanggan sama, email vs nomor HP | Gempa sama di USGS dan BMKG tanpa ID bersama (M2) |
| 7 | Volume dan batas sistem | Query 10 detik jadi 2 jam | Batas 20.000 event per query USGS (M1) |
| 8 | Arti data dan komunikasi | "Pelanggan aktif" beda definisi antar-tim | "SR" vs magnitudo, flag `tsunami` USGS (M2, M4) |

Ada satu masalah lagi yang sering paling berbahaya: **bug yang tidak menimbulkan error**. Program tetap jalan, tapi hasilnya diam-diam salah. Karena itu perusahaan memakai tes, code review, dan pemantauan.

---

## Memahami data gempa

Data engineer harus paham **arti** datanya, bukan hanya memindahkannya. Angka per 16 Des 2026 dari `raw.usgs_events`:

- **Waktu kejadian** (*origin time*): disimpan dalam UTC.
- **Lokasi**: lintang, bujur, dan **kedalaman**. Gempa dangkal lebih merusak. Di data kita: 61,2% dangkal (< 70 km), 33,3% menengah (70–300 km), 5,6% dalam (≥ 300 km).
- **Magnitudo dan jenisnya**: `mb` 22.415 gempa, `mww` (moment magnitude) 1.462, `ml` (tipe Richter) hanya 4. Jenis magnitudo yang berbeda adalah salah satu alasan angka BMKG dan USGS bisa berbeda.
- **Magnitudo ≠ intensitas.** Magnitudo adalah kekuatan di sumber gempa (satu angka per gempa). Intensitas (skala MMI, I–XII) adalah seberapa kuat guncangan terasa di suatu tempat, contohnya BMKG `"III Kab. Manggarai"`.
- **Flag `tsunami` USGS** (26 gempa) hanya menandai gempa besar di laut, **bukan** tanda tsunami benar-benar terjadi.
- **Status** `reviewed`/`automatic` dan **`updated`** (kapan direvisi), serta ukuran mutu pengukuran seperti `nst` (jumlah stasiun) dan `gap`.

**Keputusan tampilan magnitudo** (diputuskan bersama, dipakai di M4): angka **tidak dikonversi ke SR**. Yang disebut media sebagai "5,4 SR" adalah magnitudo BMKG itu sendiri. Dashboard menulis **"Magnitudo 5,4"** (koma desimal) dengan keterangan kecil "di berita biasa disebut SR". Angka utama memakai BMKG kalau gempanya tercatat di BMKG, dan USGS beserta jenisnya kalau tidak, misalnya "M 4,6 (USGS, mb)".

---

## Tambahan: katalog InaTEWS BMKG (17 Des 2026)

### Apa yang dibangun

Feed terbuka BMKG hanya berisi 15 gempa M5+ dan 15 gempa dirasakan. Peta di inatews.bmkg.go.id memakai file lain, `live30event.xml`, yang berisi semua gempa yang sudah **dikonfirmasi analis BMKG** selama sekitar 7 hari terakhir, mulai sekitar magnitudo 2. Saat dicek pada 17 Des 2026 ada 199 gempa, 170 di antaranya di sekitar Indonesia.

- `src/quake/inatews.py`: mengambil dan memvalidasi XML (model pydantic `InatewsEvent`).
- `quake bmkg` sekarang memotret empat sumber: tiga feed terbuka dan katalog InaTEWS. Kalau satu gagal, yang lain tetap jalan, dan masing-masing punya heartbeat sendiri.
- Landing zone menyimpan file InaTEWS apa adanya sebagai `.xml` di `data/raw/inatews/`. Tabel raw-nya `raw.inatews_events`, dengan kunci ID dari BMKG sendiri (misalnya `bmg2026yqfb`).
- dbt: `stg_inatews__events`, lalu `int_bmkg__events` menggabungkan katalog dengan feed terbuka.

### Konsep 1: Buktikan dulu, jangan menebak

Sebelum dipakai, ada dua hal yang dicek dengan data, bukan dengan asumsi:

1. **Zona waktu.** File ini tidak menyebut zona waktunya. Waktunya dibandingkan dengan 13 gempa yang juga ada di feed terbuka (yang jelas UTC): selisihnya 0 sampai 3 detik. Jadi waktunya UTC.
2. **Apakah angkanya sama dengan feed terbuka.** Ternyata tidak persis: magnitudo bisa beda sekitar 0,2 dan kedalaman bisa beda puluhan km, karena BMKG menghitungnya terpisah. Jadi gempa yang sama **tidak bisa** digabung hanya berdasarkan detik yang sama.

### Konsep 2: Entity matching di dalam satu lembaga

Karena angkanya berbeda, katalog InaTEWS dicocokkan dengan feed terbuka memakai aturan yang sama dengan USGS ↔ BMKG (M2, Konsep 5): saling paling dekat, selisih maksimal 60 detik dan 100 km. Kalau cocok, **angka feed terbuka yang dipakai**, karena itu yang dipublikasikan BMKG dan dikutip media. Katalog hanya menambahkan ID-nya. Gempa yang hanya ada di katalog menjadi baris BMKG sendiri, dengan ID berawalan `inatews-` supaya tidak mungkin sama dengan ID feed terbuka (`bmkg-...`), apa pun format ID dari BMKG, dan tidak sama dengan ID USGS (yang berbentuk seperti `us7000abcd`).

Urutannya penting: kembaran dicocokkan dulu di seluruh katalog, baru sisanya disaring ke area proyek. Kalau disaring dulu, gempa feed terbuka tepat di tepi area bisa kehilangan kembarannya di katalog (ID InaTEWS-nya hilang), karena kembaran itu kebetulan tercatat sedikit di luar batas.

Tes penghalang baru `assert_every_inatews_quake_appears_once` memastikan setiap gempa katalog muncul paling banyak sekali, dan di dalam area proyek tepat sekali, entah sebagai baris sendiri atau sebagai kembaran gempa feed terbuka.

Satu lagi dari review Codex: snapshot lama tidak boleh menimpa yang baru. Setiap baris menyimpan waktu snapshot (dari nama file), dan upsert hanya mengganti baris kalau snapshot yang dimuat tidak lebih tua. Jadi memutar ulang arsip lama, atau `reload` yang terhenti di tengah, tidak membatalkan revisi BMKG yang lebih baru.

### Konsep 3: Sumber yang tidak terdokumentasi

File ini **tidak tercantum** di daftar data terbuka BMKG. Artinya BMKG bisa mengubah atau menghapusnya kapan saja. Risikonya dibatasi:
- formatnya divalidasi ketat, jadi perubahan format menghasilkan file karantina (`.bad`), bukan data salah;
- kegagalannya terlihat di status kesegaran dashboard, sementara sumber lain tetap jalan;
- keterbatasannya ditulis di README.

### Konsep 4: Data baru bisa mengubah arti grafik

Sebelumnya, sekitar 180 gempa per bulan (hampir semuanya dari USGS, magnitudo sekitar 4 ke atas). Dengan katalog InaTEWS, mulai Desember 2026 ada ratusan gempa kecil tambahan per bulan. Grafik "jumlah gempa per bulan" akan melonjak, padahal **bumi tidak berubah; yang berubah adalah kemampuan kita mencatat**. Di seismologi ini disebut *magnitude of completeness*: katalog hanya lengkap di atas magnitudo tertentu. Dashboard menjelaskannya di keterangan grafik dan menyarankan filter magnitudo minimum 4,0 untuk membandingkan antartahun.

### Pertanyaan wawancara (tambahan)

**27. "Kenapa jumlah gempa di dashboard Anda melonjak sejak Desember 2026?"**
"Karena sejak itu saya menambahkan katalog InaTEWS BMKG, yang mencatat gempa sampai sekitar magnitudo 2, sedangkan USGS untuk Indonesia umumnya baru lengkap sekitar magnitudo 4. Lonjakannya berasal dari sumber data, bukan dari aktivitas gempa. Untuk membandingkan antartahun, saya memfilter magnitudo 4 ke atas supaya kelengkapan datanya setara, dan ini ditulis di dashboard."
