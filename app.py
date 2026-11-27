import hashlib
import struct
import numpy as np
import streamlit as st
from reedsolo import RSCodec, ReedSolomonError

NSYM = 32  # jumlah simbol paritas per blok

# ---------- Format file paritas ----------
MAGIC = b"IRPR"
VERSI = 1
FORMAT_HEADER = ">4sBBQ32s"
UKURAN_HEADER = struct.calcsize(FORMAT_HEADER)  # 46 byte


# ---------- Inti Reed-Solomon ----------
def encode(data: bytes, nsym: int = NSYM) -> bytes:
    """Menghasilkan data paritas saja (foto asli tidak diubah)."""
    k = 255 - nsym
    rsc = RSCodec(nsym)
    parity = bytearray()
    for i in range(0, len(data), k):
        blok = data[i:i + k]
        parity += rsc.encode(blok)[-nsym:]
    return bytes(parity)


def decode(data_rusak: bytes, parity: bytes, nsym: int = NSYM):
    """Mengembalikan: (data pulih, byte diperbaiki, blok gagal)."""
    k = 255 - nsym
    rsc = RSCodec(nsym)
    hasil = bytearray()
    diperbaiki = 0
    gagal = 0
    for n, i in enumerate(range(0, len(data_rusak), k)):
        blok = data_rusak[i:i + k]
        par = parity[n * nsym:(n + 1) * nsym]
        try:
            pulih, _, errata = rsc.decode(blok + par)
            hasil += pulih
            diperbaiki += len(errata)
        except ReedSolomonError:
            hasil += blok
            gagal += 1
    return bytes(hasil), diperbaiki, gagal


# ---------- SHA-256 dan persentase ----------
def hash_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def persen_kerusakan(diperbaiki: int, total: int) -> float:
    if total == 0:
        return 0.0
    return diperbaiki / total * 100


def kemiripan(a: bytes, b: bytes) -> float:
    total = max(len(a), len(b))
    if total == 0:
        return 100.0
    n = min(len(a), len(b))
    x = np.frombuffer(a[:n], dtype=np.uint8)
    y = np.frombuffer(b[:n], dtype=np.uint8)
    return int(np.sum(x == y)) / total * 100


# ---------- File paritas ----------
def buat_file_paritas(data: bytes, nsym: int = NSYM) -> bytes:
    parity = encode(data, nsym)
    header = struct.pack(
        FORMAT_HEADER, MAGIC, VERSI, nsym, len(data),
        hashlib.sha256(data).digest(),
    )
    return header + parity


def baca_file_paritas(isi: bytes) -> dict:
    if len(isi) < UKURAN_HEADER:
        raise ValueError("File terlalu pendek, bukan file paritas.")
    magic, versi, nsym, ukuran, hash_raw = struct.unpack(
        FORMAT_HEADER, isi[:UKURAN_HEADER]
    )
    if magic != MAGIC:
        raise ValueError("Bukan file paritas ImageRecover yang valid.")
    if versi != VERSI:
        raise ValueError("Versi file paritas tidak dikenali.")
    parity = isi[UKURAN_HEADER:]
    k = 255 - nsym
    jumlah_blok = -(-ukuran // k)
    if len(parity) != jumlah_blok * nsym:
        raise ValueError("File paritas rusak atau terpotong.")
    return {
        "nsym": nsym,
        "ukuran": ukuran,
        "hash": hash_raw.hex(),
        "parity": parity,
    }


# ---------- Tampilan ----------
def format_ukuran(n: int) -> str:
    if n < 1024:
        return f"{n} B"
    if n < 1024 ** 2:
        return f"{n / 1024:.1f} KB"
    return f"{n / 1024 ** 2:.2f} MB"


def halaman_beranda():
    st.title("ImageRecover")
    st.write(
        "Aplikasi untuk melindungi dan memulihkan foto digital "
        "menggunakan kode koreksi error Reed-Solomon."
    )
    st.subheader("Cara pakai")
    st.markdown(
        "1. **Lindungi**: unggah foto yang masih utuh, lalu simpan file paritas yang dihasilkan.\n"
        "2. Simpan file paritas **terpisah** dari fotonya.\n"
        "3. Kalau suatu hari foto rusak, buka **Pulihkan**, unggah foto rusak dan file paritas."
    )


def halaman_lindungi():
    st.header("Mode Lindungi")
    st.write(
        "Unggah foto yang **masih utuh**. Aplikasi akan membuat file paritas. "
        "Foto aslimu tidak diubah sama sekali."
    )

    berkas = st.file_uploader("Unggah foto", type=["jpg", "jpeg", "png"])
    if berkas is None:
        return

    data = berkas.getvalue()
    st.image(data, caption=berkas.name, width=300)
    st.write(f"Ukuran foto: **{format_ukuran(len(data))}**")

    if st.button("Buat File Paritas"):
        with st.spinner("Menghitung paritas..."):
            isi = buat_file_paritas(data)
        st.session_state["lindungi"] = {
            "nama": berkas.name,
            "isi": isi,
            "hash": hash_bytes(data),
            "ukuran": len(data),
        }

    hasil = st.session_state.get("lindungi")
    if hasil and hasil["nama"] == berkas.name:
        st.success("File paritas berhasil dibuat.")
        c1, c2, c3 = st.columns(3)
        c1.metric("Ukuran foto", format_ukuran(hasil["ukuran"]))
        c2.metric("Ukuran file paritas", format_ukuran(len(hasil["isi"])))
        c3.metric("Rasio paritas", f"{len(hasil['isi']) / hasil['ukuran'] * 100:.1f}%")

        st.write("SHA-256 foto asli:")
        st.code(hasil["hash"])

        st.download_button(
            "Unduh file paritas (.par)",
            data=hasil["isi"],
            file_name=hasil["nama"] + ".par",
            mime="application/octet-stream",
        )
        st.warning(
            "Simpan file paritas di tempat **terpisah** dari fotonya "
            "(misalnya Google Drive atau flashdisk lain)."
        )


def halaman_pulihkan():
    st.header("Mode Pulihkan")
    st.write(
        "Unggah **foto yang rusak** dan **file paritas (.par)** "
        "yang dibuat saat foto masih utuh."
    )

    foto = st.file_uploader("Foto yang rusak", type=["jpg", "jpeg", "png"], key="foto_rusak")
    par = st.file_uploader("File paritas (.par)", type=["par"], key="file_par")
    if foto is None or par is None:
        return

    data_rusak = foto.getvalue()

    # 1. Baca file paritas
    try:
        info = baca_file_paritas(par.getvalue())
    except ValueError as e:
        st.error(str(e))
        return

    # 2. Cek ukuran
    if len(data_rusak) != info["ukuran"]:
        st.error(
            f"Ukuran foto ({len(data_rusak)} byte) berbeda dari ukuran foto asli "
            f"yang tercatat ({info['ukuran']} byte). Reed-Solomon hanya bisa "
            "memperbaiki byte yang berubah, bukan yang hilang atau bertambah, "
            "jadi pemulihan tidak dapat dilakukan."
        )
        return

    # 3. Cek apakah foto sebenarnya masih utuh
    if hash_bytes(data_rusak) == info["hash"]:
        st.success("Foto ini **masih utuh**: SHA-256-nya sama dengan foto asli. Tidak perlu dipulihkan.")
        return

    st.warning("SHA-256 foto tidak cocok dengan foto asli, artinya foto **sudah rusak**.")

    if st.button("Pulihkan Foto"):
        with st.spinner("Memperbaiki data..."):
            pulih, diperbaiki, gagal = decode(
                data_rusak, info["parity"], info["nsym"]
            )
        st.session_state["pulih"] = {
            "nama": foto.name,
            "data": pulih,
            "diperbaiki": diperbaiki,
            "gagal": gagal,
            "cocok": hash_bytes(pulih) == info["hash"],
            "hash_asli": info["hash"],
            "hash_pulih": hash_bytes(pulih),
        }

    h = st.session_state.get("pulih")
    if not h or h["nama"] != foto.name:
        return

    total = len(data_rusak)
    c1, c2, c3 = st.columns(3)
    c1.metric("Byte diperbaiki", h["diperbaiki"])
    c2.metric("Tingkat kerusakan", f"{persen_kerusakan(h['diperbaiki'], total):.4f}%")
    c3.metric("Blok gagal", h["gagal"])

    st.write("SHA-256 foto asli (dari file paritas):")
    st.code(h["hash_asli"])
    st.write("SHA-256 foto hasil pemulihan:")
    st.code(h["hash_pulih"])

    if h["cocok"]:
        st.success("**Pemulihan berhasil.** Kedua SHA-256 sama, jadi foto hasil pemulihan identik dengan foto asli.")
        nama_unduh = "pulih_" + foto.name
    else:
        st.error(
            "**Pemulihan tidak sepenuhnya berhasil.** Ada blok yang kerusakannya "
            f"melebihi kemampuan koreksi ({info['nsym'] // 2} byte per blok), "
            "sehingga SHA-256 tidak cocok."
        )
        nama_unduh = "sebagian_" + foto.name

    try:
        st.image(h["data"], caption="Hasil pemulihan", width=300)
    except Exception:
        st.info("Foto hasil tidak dapat ditampilkan karena masih rusak.")

    st.download_button(
        "Unduh foto hasil pemulihan",
        data=h["data"],
        file_name=nama_unduh,
    )


def halaman_tentang():
    st.header("Tentang")
    st.write(
        "ImageRecover memakai kode Reed-Solomon dengan "
        f"{NSYM} simbol paritas per blok 255 byte, sehingga tiap blok "
        f"dapat memperbaiki sampai {NSYM // 2} byte yang salah."
    )

def terapkan_gaya():
    st.markdown(
        """
        <style>
        /* Animasi masuk halaman */
        @keyframes munculNaik {
            from {opacity: 0; transform: translateY(18px);}
            to   {opacity: 1; transform: translateY(0);}
        }
        .block-container {animation: munculNaik 0.6s ease-out;}

        /* Bintik leopard di latar halaman */
        .stApp {
            background-image:
                radial-gradient(circle at 15% 22%, transparent 0 10px, rgba(43,26,14,.13) 11px 16px, transparent 17px),
                radial-gradient(circle at 15% 22%, rgba(43,26,14,.10) 0 4px, transparent 5px),
                radial-gradient(circle at 68% 58%, transparent 0 12px, rgba(43,26,14,.12) 13px 19px, transparent 20px),
                radial-gradient(circle at 68% 58%, rgba(43,26,14,.09) 0 5px, transparent 6px),
                radial-gradient(circle at 40% 85%, transparent 0 8px, rgba(43,26,14,.12) 9px 13px, transparent 14px);
            background-size: 260px 260px;
        }

        /* Judul gradasi emas-cokelat */
        h1 {
            background: linear-gradient(90deg, #8B4513, #D9A441);
            -webkit-background-clip: text;
            -webkit-text-fill-color: transparent;
        }

        /* Kotak angka (metric) */
        div[data-testid="stMetric"] {
            background: rgba(181, 101, 29, 0.15);
            border: 2px solid #B5651D;
            border-radius: 16px;
            padding: 14px;
            transition: transform 0.2s ease, box-shadow 0.2s ease;
        }
        div[data-testid="stMetric"]:hover {
            transform: translateY(-4px) rotate(-0.5deg);
            box-shadow: 0 8px 20px rgba(139, 69, 19, 0.35);
        }

        /* Tombol */
        .stButton > button, .stDownloadButton > button {
            border-radius: 12px;
            border: 2px solid #2B1A0E;
            transition: transform 0.15s ease, box-shadow 0.15s ease;
        }
        .stButton > button:hover, .stDownloadButton > button:hover {
            transform: translateY(-2px) scale(1.02);
            box-shadow: 0 6px 16px rgba(139, 69, 19, 0.4);
        }

        /* Kotak unggah */
        section[data-testid="stFileUploaderDropzone"] {
            border: 2px dashed #8B4513;
            border-radius: 14px;
            transition: background 0.2s ease;
        }
        section[data-testid="stFileUploaderDropzone"]:hover {
            background: rgba(217, 164, 65, 0.25);
        }
        </style>
        """,
        unsafe_allow_html=True,
    )
st.set_page_config(page_title="ImageRecover", page_icon="🐆")
terapkan_gaya()
menu = st.sidebar.radio("Menu", ["Beranda", "Lindungi", "Pulihkan", "Tentang"])

if menu == "Beranda":
    halaman_beranda()
elif menu == "Lindungi":
    halaman_lindungi()
elif menu == "Pulihkan":
    halaman_pulihkan()
else:
    halaman_tentang()
