from datetime import date

from hoanbao_mkt.kho_anh import FileMedia, chon_file, lech_noi_dung

BAI = "Keo phun 339 chịu nhiệt dán trần nội thất ô tô, bám chắc, bền."


def _f(i, ten, dung=None):
    return FileMedia(i, ten, "image/jpeg", lan_dung_cuoi=dung, nhom="339", can_khop=True)


def test_khong_chon_anh_laminate_bep_cho_bai_o_to():
    ds = [_f("1", "339 dan laminate thi cong bep.jpg"), _f("2", "keo phun dan tran o to 339.jpg", date(2026, 12, 1))]
    assert lech_noi_dung(ds[0], BAI)
    m = chon_file(ds, ["tran"], False, set(), date(2026, 12, 5), 28, ma_bat_buoc=["339"], noi_dung=BAI)
    assert m.id == "2"  # đúng ứng dụng dù mới dùng gần đây


def test_ten_file_trung_tinh_van_dung_duoc():
    ds = [_f("1", "339_1200x1200_vuong.jpg")]
    m = chon_file(ds, [], False, set(), date(2026, 12, 5), 28, ma_bat_buoc=["339"], noi_dung=BAI)
    assert m.id == "1"


def test_yeu_cau_ai_viet_theo_anh_da_chon():
    from types import SimpleNamespace as N

    from hoanbao_mkt.viet_bai import _dong_anh

    b = N(ma_bai="x", uu_tien_video=False)
    s = _dong_anh(b, {"x": ("keo phun dan tran o to 339.jpg", ["dán trần/nội thất ô tô"])})
    assert "ĐÃ CHỌN SẴN" in s and "CHỈ viết về đúng ứng dụng" in s
    assert "lấy từ kho" in _dong_anh(b, {})
