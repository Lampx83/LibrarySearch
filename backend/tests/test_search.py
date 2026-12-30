"""python -m unittest discover -s tests — chạy trong thư mục backend, dùng dữ liệu nhỏ tạo tạm."""
import os
import sys
import tempfile
import unittest

import pandas as pd

TMP = tempfile.mkdtemp()
os.environ["LIBRARY_DATA_DIR"] = TMP
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
pd.DataFrame([
    ["Cha giàu, cha nghèo", "Kiyosaki", "Kinh tế; Vĩ nhân; Mô hình", "2015"],
    ["Hỏi đáp về kinh tế vĩ mô", "Trần, Văn Bình", "Kinh tế vĩ mô", "2001"],
    ["Kinh tế vĩ mô", "Nguyễn, Văn Ngọc", "Kinh tế vĩ mô", "2007"],
    ["Kinh tế vĩ mô", "Lê, Thị Hoa", "Kinh tế vĩ mô", "2020"],
    ["Kinh tế vi mô", "Nguyễn, Văn Ngọc", "Kinh tế vi mô", "2010"],
    ["Văn hoá doanh nghiệp", "Nguyễn, Thị Mai", "Văn hóa", "2012"],
    ["C++ cơ bản", "Phạm, An", "Lập trình (C++)", "2011"],
] + [[f"Sách nền {i}", "Nguyễn, Khác", "Khác", "1999"] for i in range(200)],
    columns=["Nhan đề", "Tác giả", "Chủ đề", "Năm XB"]).to_excel(os.path.join(TMP, "Sách in thử.xlsx"), index=False)

import main  # noqa: E402


def titles(d):
    return [x["Nhan đề"] for x in d["results"]]


class T(unittest.TestCase):
    def test_nhan_de_khop_sat_len_truoc(self):
        d = main.search(q="kinh tế vĩ mô", source=None, limit=100)
        self.assertEqual(titles(d)[:3], ["Kinh tế vĩ mô", "Kinh tế vĩ mô", "Hỏi đáp về kinh tế vĩ mô"])
        self.assertEqual(d["results"][0]["Năm XB"], "2020")
        self.assertEqual(titles(d)[-1], "Cha giàu, cha nghèo")
        self.assertNotIn("Kinh tế vi mô", titles(d))

    def test_go_khong_dau(self):
        t = titles(main.search(q="kinh te vi mo", source=None, limit=100))
        self.assertIn("Kinh tế vĩ mô", t[:3])
        self.assertIn("Kinh tế vi mô", t[:3])

    def test_hai_kieu_dat_dau(self):
        for q in ("văn hoá", "văn hóa", "van hoa"):
            self.assertEqual(titles(main.search(q=q, source=None, limit=100)), ["Văn hoá doanh nghiệp"])

    def test_ky_tu_dac_biet(self):
        self.assertEqual(titles(main.search(q="c++", source=None, limit=100)), ["C++ cơ bản"])
        self.assertEqual(main.search(q="xyzkhongco", source=None, limit=100)["total"], 0)

    def test_goi_y_khong_dau_va_bat_dau_len_truoc(self):
        s = main.suggest(q="kinh te", limit=5)["suggestions"]
        self.assertTrue(s[0].lower().startswith("kinh tế"))

    def test_sach_lien_quan_dung_tac_gia(self):
        sid = next(iter(main._load_sources()))
        t = titles(main.related(source_id=sid, author="Nguyễn, Văn Ngọc", subject="", title="Kinh tế vĩ mô", limit=8))
        self.assertEqual(t, ["Kinh tế vi mô"])
        t = titles(main.related(source_id=sid, author="", subject="Kinh tế vĩ mô", title="Kinh tế vĩ mô", limit=8))
        self.assertEqual(t, ["Hỏi đáp về kinh tế vĩ mô"])


class DuLieu(unittest.TestCase):
    """Dữ liệu thật đóng gói trong image."""

    def test_sach_in_khong_mat_dau(self):
        thu_muc = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data")
        ten = [f for f in os.listdir(thu_muc) if f.startswith("Sách in") or f.endswith(".csv")]
        self.assertTrue(ten)
        for f in ten:
            self.assertFalse(f.endswith(".csv"), f"{f}: tệp CSV cũ mất dấu tiếng Việt, đừng đưa lại")
            df = pd.read_excel(os.path.join(thu_muc, f)).fillna("").astype(str)
            self.assertIn("Nhan đề", df.columns)
            self.assertFalse(df["Nhan đề"].str.contains(r"\w\?\w|\?\?", regex=True).any(), f)
            self.assertFalse(df["Barcode"].duplicated().any(), f)


if __name__ == "__main__":
    unittest.main()
