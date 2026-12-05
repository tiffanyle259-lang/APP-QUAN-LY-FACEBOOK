"""Chạy: python -m hoanbao_mkt <lệnh>

  xem-ke-hoach [--tuan 2026-10-12] [--ai]   Xem kế hoạch tuần (không đụng Drive/Sheet/Facebook)
  tao-tuan     [--tuan 2026-10-12]          AI viết bài + chọn ảnh, ghi vào Sheet duyệt
  len-lich                                  Lên lịch Facebook cho các bài trạng thái "Duyệt"
  phan-loai                                 Xếp ảnh/video thả vào _chua-phan-loai về thư mục con (AI xem ảnh)
  bang-dieu-khien [--ra file.html]          Xuất trang HTML xem lịch bài, trạng thái duyệt, kho ảnh
  dang-ky-webhook --url https://...         Nối Facebook với máy chủ chatbot (webhook)
  chan-doan --url https://...               Chẩn đoán chatbot: tin có tới không, lỗi ở đâu
  tao-thu-muc                               Tạo sẵn các thư mục con trong Kho-Marketing
  nhap-khach --file khach.csv               Nhập khách từ quảng cáo (CSV của Meta) vào tab Khách hàng
  bao-cao-tuan                              Báo cáo tương tác 7 ngày qua, lưu vào Sheet, gửi email
  kiem-tra                                  Kiểm tra kết nối Facebook, Drive, Sheet, Claude
"""

from __future__ import annotations

import argparse
import os
import re
import sys
import tempfile
from pathlib import Path
from datetime import date, datetime, timedelta

import anthropic

from .cau_hinh import CauHinh, ThieuCauHinh
from .du_lieu import DuLieuNen, doc_du_lieu, khung_phu
from .duyet_bai import (CHO_DUYET, DA_LEN_LICH, DUYET, LOI, SheetDuyet, doc_gio, doc_ngay,
                        drive_id_tu_link)
from .kho_anh import FileMedia, lech_noi_dung, ma_mo_rong
from .ke_hoach import BaiKeHoach, lap_ke_hoach, thu_hai_tuan_sau


def _google(cfg: CauHinh):
    from google.oauth2.service_account import Credentials
    from googleapiclient.discovery import build

    creds = Credentials.from_service_account_info(
        cfg.google_service_account(),
        scopes=["https://www.googleapis.com/auth/drive", "https://www.googleapis.com/auth/spreadsheets"],
    )
    return (build("drive", "v3", credentials=creds, cache_discovery=False),
            build("sheets", "v4", credentials=creds, cache_discovery=False))


def _kho(cfg: CauHinh, drive):
    from .kho_anh import KhoDrive

    return KhoDrive(drive, CauHinh.bien("DRIVE_KHO_ID"), cfg.get("nguon_chung") or [],
                    cfg.get("nguon_chung_loai_tru") or [], cfg.get("nguon_chung_video_tu") or [],
                    cfg.get("nguon_chung_anh_tu") or [], bool(cfg.get("chi_dung_nguon_chung")))


def _doc_du_lieu(cfg: CauHinh, drive=None) -> DuLieuNen:
    """Mặc định đọc file trong repo; nếu có DATA_DRIVE_FILE_ID thì đọc bản mới nhất trên Drive."""
    duong_dan = cfg.file_du_lieu
    file_id = CauHinh.bien("DATA_DRIVE_FILE_ID", bat_buoc=False)
    if file_id and drive is not None:
        from googleapiclient.http import MediaIoBaseDownload
        meta = drive.files().get(fileId=file_id, fields="mimeType", supportsAllDrives=True).execute()
        if meta["mimeType"] == "application/vnd.google-apps.spreadsheet":
            req = drive.files().export_media(
                fileId=file_id, mimeType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        else:
            req = drive.files().get_media(fileId=file_id, supportsAllDrives=True)
        with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as fh:
            dl, xong = MediaIoBaseDownload(fh, req), False
            while not xong:
                _, xong = dl.next_chunk()
        duong_dan = fh.name
    du_lieu = doc_du_lieu(duong_dan, cfg.get("cot_bo_qua"))
    du_lieu.lich = khung_phu(du_lieu.lich, cfg.get("khung_them") or [], cfg.get("khung_chu_nhat") or [])
    return du_lieu


def _tuan(cfg: CauHinh, tuan: str | None) -> date:
    if tuan:
        return date.fromisoformat(tuan)
    return thu_hai_tuan_sau(datetime.now(cfg.mui_gio).date())


def _in_ke_hoach(ds: list[BaiKeHoach]) -> None:
    for b in ds:
        sp = ", ".join(s.ma for s in b.san_pham) or "—"
        print(f"{b.ma_bai}  {b.thoi_diem:%H:%M}  {b.khung.loai_bai}")
        print(f"    Sản phẩm: {sp} | Nhóm khách: {b.nhom_khach.ten if b.nhom_khach else '—'}")
        print(f"    Thư mục media: {' → '.join(b.thu_muc) or '—'}{' (ưu tiên video)' if b.uu_tien_video else ''}")


def xem_ke_hoach(cfg: CauHinh, args) -> None:
    du_lieu = _doc_du_lieu(cfg)
    ds = lap_ke_hoach(du_lieu, _tuan(cfg, args.tuan), cfg["thu_muc"], cfg.mui_gio)
    _in_ke_hoach(ds)
    if args.ai:
        from .viet_bai import du_lieu_cua_bai, so_lieu_la, viet_ca_tuan
        bai_viet = viet_ca_tuan(ds, du_lieu, cfg["ai"]["model"], cfg["ai"]["effort"])
        for b in ds:
            bv = bai_viet.get(b.ma_bai)
            print(f"\n===== {b.ma_bai} – {b.khung.loai_bai} =====")
            if not bv:
                print("(AI không trả bài này)")
                continue
            print(bv.noi_dung)
            print(f"[từ khóa media: {', '.join(bv.tu_khoa_media)}]")
            from . import gia as _gia

        if [g for g in _gia.tim_gia(bv.noi_dung) if g not in _gia.SO_KHAC]:  # app không được tự ghi giá: giữ lại để người xem lại
            canh_bao.append("Bài có ghi giá tiền: app không được tự ghi giá, cần xem lại")
        if la := so_lieu_la(bv.noi_dung, du_lieu_cua_bai(b, du_lieu)):
                print(f"⚠ Số liệu không có trong file: {', '.join(la)}")


def tao_tuan(cfg: CauHinh, args) -> None:
    from .kho_anh import KhoDrive, chon_file
    from .viet_bai import du_lieu_cua_bai, so_lieu_la, viet_ca_tuan

    CauHinh.khoa_claude()  # báo lỗi sớm nếu khóa Claude dán sai
    drive, sheets = _google(cfg)
    sheet = SheetDuyet(sheets, CauHinh.bien("SHEET_DUYET_ID"))
    sheet.dam_bao_cau_truc(cfg["che_do_duyet"])
    can_duyet = sheet.che_do_duyet(cfg["che_do_duyet"])
    kho = _kho(cfg, drive)

    du_lieu = _doc_du_lieu(cfg, drive)
    da_co = {d.ma_bai for d in sheet.doc_tat_ca()}
    if getattr(args, "thang", None):  # cả tháng: mọi tuần chạm tháng đó, chỉ lấy bài có ngày trong tháng
        nam, thg = map(int, args.thang.split("-"))
        dau = date(nam, thg, 1)
        thu_hai_ds = []
        t = dau - timedelta(days=dau.weekday())
        while t.month != (thg % 12) + 1 or t.year != nam + (thg == 12):
            thu_hai_ds.append(t)
            t += timedelta(days=7)
        ds = [b for th in thu_hai_ds for b in lap_ke_hoach(du_lieu, th, cfg["thu_muc"], cfg.mui_gio)
              if (b.ngay.year, b.ngay.month) == (nam, thg)]
        mo_ta = f"tháng {thg}/{nam} ({len(thu_hai_ds)} tuần)"
    else:
        thu_hai = _tuan(cfg, args.tuan)
        ds = lap_ke_hoach(du_lieu, thu_hai, cfg["thu_muc"], cfg.mui_gio)
        mo_ta = f"tuần {thu_hai:%d/%m/%Y}"
    co_san = [b for b in ds if b.ma_bai in da_co]
    if co_san:  # bài đã có trong Sheet thì không nhờ AI viết lại (đỡ tốn tiền, không trùng)
        print(f"Bỏ {len(co_san)} bài đã có sẵn trong Sheet.")
        ds = [b for b in ds if b.ma_bai not in da_co]
    qua = [b for b in ds if b.thoi_diem < datetime.now(cfg.mui_gio) + timedelta(minutes=30)]
    if qua:  # tạo giữa tuần: bỏ các khung giờ đã qua, tránh bài báo lỗi "giờ đăng đã qua"
        print(f"Bỏ {len(qua)} khung giờ đã qua.")
        ds = [b for b in ds if b not in qua]
    print(f"Tạo {len(ds)} bài cho {mo_ta}. Chế độ duyệt: {'BẬT' if can_duyet else 'TẮT'}")
    if not ds:
        return
    mau: list[str] = []
    try:  # vòng học: lấy bài tương tác cao trong 4 tuần qua làm mẫu cho AI; lỗi ở đây không làm hỏng việc tạo bài
        from . import hoc
        from .facebook import Fanpage

        page = Fanpage(CauHinh.bien("FB_PAGE_ID"), CauHinh.bien("FB_PAGE_TOKEN"), cfg["facebook"]["graph_version"])
        ph = hoc.phan_tich(page.bai_da_dang(datetime.now(cfg.mui_gio) - timedelta(days=28)), sheet.doc_tat_ca())
        mau = hoc.bai_mau(ph)
        print("\n".join(hoc.tom_tat(ph)))
    except Exception as e:  # noqa: BLE001
        print(f"(Bỏ qua vòng học: {e})")
    hom_nay = datetime.now(cfg.mui_gio).date()
    da_chon: set[str] = set()
    dang_dung = {drive_id_tu_link(d.media) for d in sheet.doc_tat_ca() if d.media.strip() and d.trang_thai.strip() != "Bỏ"} - {None}
    # ẢNH TRƯỚC, BÀI THEO ẢNH (sếp chốt 05/12): chọn ảnh/video theo sản phẩm + từ khóa kế hoạch, rồi bắt AI viết đúng theo ảnh đó.
    from .kho_anh import nhom_ung_dung as _nhom
    ung_dung_ten = {"oto": "dán trần/nội thất ô tô", "laminate": "dán laminate", "bep": "tủ bếp", "sofa": "sofa/nệm/mút xốp",
                    "giay": "giày dép", "go": "gỗ/veneer", "alu": "bảng hiệu/tấm alu/acrylic", "ngoai troi": "công trình ngoài trời"}
    chon_truoc: dict[str, FileMedia] = {}
    anh_cho_ai: dict[str, tuple[str, list[str]]] = {}
    for b in ds:
        m = None
        for tm in b.thu_muc:
            m = chon_file(kho.file_trong(tm), b.tu_khoa_media, b.uu_tien_video, da_chon, hom_nay,
                          cfg.get("khong_lap_lai_trong_ngay", 28), dang_dung,
                          ma_mo_rong([sp.ma for sp in b.san_pham], cfg.get("ma_phu")), b.uu_tien_video)
            if m:
                break
        if m:
            da_chon.add(m.id)
            chon_truoc[b.ma_bai] = m
            anh_cho_ai[b.ma_bai] = (m.ten, [ung_dung_ten[g] for g in sorted(_nhom(m.ten))])
    bai_viet = viet_ca_tuan(ds, du_lieu, cfg["ai"]["model"], cfg["ai"]["effort"], bai_mau=mau, anh=anh_cho_ai)

    dong_moi = []
    for b in ds:
        bv = bai_viet.get(b.ma_bai)
        if not bv:
            print(f"  ! AI không trả bài {b.ma_bai}, bỏ qua.")
            continue
        canh_bao = []
        if la := so_lieu_la(bv.noi_dung, du_lieu_cua_bai(b, du_lieu)):
            canh_bao.append(f"Kiểm tra số liệu không có trong file: {', '.join(la)}")

        media = chon_truoc.get(b.ma_bai)
        for tm in ([] if media else b.thu_muc):
            media = chon_file(kho.file_trong(tm), b.tu_khoa_media + bv.tu_khoa_media, b.uu_tien_video,
                              da_chon, hom_nay, cfg.get("khong_lap_lai_trong_ngay", 28), dang_dung,
                              ma_mo_rong([sp.ma for sp in b.san_pham], cfg.get("ma_phu")), b.uu_tien_video,
                              noi_dung=bv.noi_dung)
            if media:
                break
        if media and lech_noi_dung(media, bv.noi_dung):
            canh_bao.append(f"Ảnh '{media.ten}' có vẻ khác ứng dụng trong bài, xem lại")
        if media:
            da_chon.add(media.id)
        else:
            canh_bao.append(f"Không có ảnh/video trong thư mục: {', '.join(b.thu_muc) or '(chưa cấu hình)'}")

        trang_thai = CHO_DUYET if (can_duyet or canh_bao) else DUYET
        ghi_chu = "; ".join(canh_bao) or (f"File: {media.ten}" if media else "")
        dong_moi.append([b.ma_bai, b.ngay.isoformat(), b.khung.gio_dang, b.khung.loai_bai,
                         bv.noi_dung, media.link if media else "", trang_thai, ghi_chu, ""])
        print(f"  {b.ma_bai}: {trang_thai}{' – ' + ghi_chu if canh_bao else ''}")

    print(f"Đã ghi {sheet.them(dong_moi)} bài mới vào Sheet.")
    if not can_duyet:
        len_lich(cfg, args, drive=drive, sheets=sheets)


def gan_anh(cfg: CauHinh, args) -> None:
    """Chọn ảnh/video từ kho cho các bài còn trống cột Ảnh/Video (bài tạo lúc kho chưa có ảnh)."""
    from .kho_anh import KhoDrive, chon_file

    drive, sheets = _google(cfg)
    sheet = SheetDuyet(sheets, CauHinh.bien("SHEET_DUYET_ID"))
    sheet.dam_bao_cau_truc(cfg["che_do_duyet"])
    kho = _kho(cfg, drive)
    du_lieu = _doc_du_lieu(cfg, drive)
    hom_nay = datetime.now(cfg.mui_gio).date()
    thieu = [d for d in sheet.doc_tat_ca()
             if not d.media.strip() and not d.facebook_id.strip() and d.trang_thai.strip() in (CHO_DUYET, DUYET)]
    print(f"{len(thieu)} bài chưa có ảnh/video.")
    doi_kho: set[str] = set()  # --doi-kho: bài chưa lên lịch đang dùng ảnh trong Kho-Marketing, chuyển sang ảnh nguồn chung
    if getattr(args, "doi_kho", False):
        ids_kho = {f["id"] for f in kho.liet_ke_de_quy(CauHinh.bien("DRIVE_KHO_ID"))}
        for d in sheet.doc_tat_ca():
            if (d.media.strip() and not d.facebook_id.strip() and d.trang_thai.strip() in (CHO_DUYET, DUYET)
                    and drive_id_tu_link(d.media) in ids_kho):
                thieu.append(d)
                doi_kho.add(d.ma_bai)
        print(f"{len(doi_kho)} bài chưa lên lịch đang dùng ảnh trong Kho-Marketing, sẽ chuyển sang ảnh nguồn chung.")
    ke_hoach: dict = {}
    da_chon: set[str] = set()
    dang_dung = {drive_id_tu_link(x.media) for x in sheet.doc_tat_ca() if x.media.strip() and x.trang_thai.strip() != "Bỏ"} - {None}
    for d in thieu:
        try:
            ngay = doc_ngay(d.ngay)
            thu_hai = ngay - timedelta(days=ngay.weekday())
            if thu_hai not in ke_hoach:
                ke_hoach[thu_hai] = {b.ma_bai: b for b in lap_ke_hoach(du_lieu, thu_hai, cfg["thu_muc"], cfg.mui_gio)}
            b = ke_hoach[thu_hai].get(d.ma_bai)
            if not b:
                print(f"  - {d.ma_bai}: không có trong kế hoạch tuần, bỏ qua.")
                continue
            media = None
            if d.ma_bai in doi_kho:
                media = chon_file(kho.file_nguon_chung(), b.tu_khoa_media, b.uu_tien_video, da_chon, hom_nay,
                                  cfg.get("khong_lap_lai_trong_ngay", 28), dang_dung, ma_mo_rong([sp.ma for sp in b.san_pham], cfg.get("ma_phu")), b.uu_tien_video,
                                  noi_dung=d.noi_dung)
            else:
                for tm in b.thu_muc:
                    media = chon_file(kho.file_trong(tm), b.tu_khoa_media, b.uu_tien_video, da_chon, hom_nay,
                                      cfg.get("khong_lap_lai_trong_ngay", 28), dang_dung, ma_mo_rong([sp.ma for sp in b.san_pham], cfg.get("ma_phu")), b.uu_tien_video,
                                  noi_dung=d.noi_dung)
                    if media:
                        break
            if not media:
                print(f"  - {d.ma_bai}: vẫn chưa có ảnh/video trong {', '.join(b.thu_muc)}.")
                continue
            da_chon.add(media.id)
            sheet.gan_media(d.dong, media.link, f"File: {media.ten}")
            print(f"  ✓ {d.ma_bai} → {media.ten}")
        except Exception as e:
            print(f"  ✗ {d.ma_bai}: {e}")


def len_lich(cfg: CauHinh, args, drive=None, sheets=None) -> None:
    from . import youtube
    from .facebook import Fanpage
    from .kho_anh import KhoDrive

    if drive is None:
        drive, sheets = _google(cfg)
    sheet = SheetDuyet(sheets, CauHinh.bien("SHEET_DUYET_ID"))
    sheet.dam_bao_cau_truc(cfg["che_do_duyet"])  # đặt lại danh sách chọn Trạng thái
    kho = _kho(cfg, drive)
    page = Fanpage(CauHinh.bien("FB_PAGE_ID"), CauHinh.bien("FB_PAGE_TOKEN"), cfg["facebook"]["graph_version"])

    cho = [d for d in sheet.doc_tat_ca() if d.trang_thai.strip() == DUYET and not d.facebook_id.strip()]
    print(f"{len(cho)} bài đã duyệt chờ lên lịch.")
    for d in cho:
        duong_dan = None
        try:
            if not d.noi_dung.strip():
                raise ValueError("Nội dung trống")
            thoi_diem = datetime.combine(doc_ngay(d.ngay), doc_gio(d.gio), tzinfo=cfg.mui_gio)
            if thoi_diem - datetime.now(cfg.mui_gio) > timedelta(days=28):
                print(f"  . {d.ma_bai}: còn quá xa (Meta chỉ nhận trong 29 ngày), giữ 'Duyệt', sẽ tự lên lịch khi tới hạn.")
                continue
            media_id = drive_id_tu_link(d.media)
            media = kho.thong_tin(media_id) if media_id else None
            if media and "video" in d.loai_bai.lower() and not media.la_video:
                # Bài video mà gắn ảnh là sai nội dung: không hẹn giờ, báo để gán đúng video.
                sheet.cap_nhat(d.dong, CHO_DUYET, "Bài video nhưng đang gắn ảnh: cần gán đúng video rồi duyệt lại", "")
                print(f"  ! {d.ma_bai}: bài video nhưng gắn ảnh, chuyển Chờ duyệt (không đăng).")
                continue
            duong_dan = kho.tai_ve(media.id) if media else None
            from . import gia as _g
            if _g.co_cau_cam(d.noi_dung):
                d.noi_dung = _g.lam_sach(d.noi_dung)
                sheet.dat_noi_dung(d.dong, d.noi_dung)
                print(f"  . {d.ma_bai}: đã tự bỏ câu Toluene chung/giá sỉ trước khi hẹn giờ.")
            fb_id = page.len_lich(d.noi_dung.strip(), thoi_diem, duong_dan,
                                  la_video=bool(media and media.la_video), ten_file=media.ten if media else "media")
            ghi_chu = f"Hẹn đăng {thoi_diem:%H:%M %d/%m/%Y}"
            if media and media.la_video:
                ghi_chu += f" | {getattr(page, 'loai_cuoi', 'video')}" + (
                    f" (không đăng Reel được: {page.ly_do_khong_reel})" if getattr(page, "ly_do_khong_reel", "") else "")
                page.ly_do_khong_reel = ""
            if media and media.la_video and youtube.da_cau_hinh():
                try:  # YouTube chỉ là phần thêm: lỗi ở đây không làm hỏng bài đã lên lịch Facebook
                    yt_id = youtube.KenhYouTube.tu_moi_truong().dang_video(
                        duong_dan, youtube.tieu_de_tu_noi_dung(d.noi_dung), d.noi_dung.strip(), thoi_diem, media.mime)
                    ghi_chu += f" | YouTube: https://youtu.be/{yt_id}"
                except Exception as e:
                    ghi_chu += f" | YouTube lỗi: {str(e)[:200]}"
                    print(f"    (YouTube lỗi: {e})")
            sheet.cap_nhat(d.dong, DA_LEN_LICH, ghi_chu, fb_id)
            print(f"  ✓ {d.ma_bai} → {fb_id}")
            if media:
                try:
                    kho.danh_dau_da_dung(media.id, thoi_diem)
                except Exception as e:  # không quan trọng: chỉ để tránh lặp ảnh
                    print(f"    (không ghi được ngày dùng ảnh: {e})")
        except Exception as e:
            sheet.cap_nhat(d.dong, LOI, str(e)[:500])
            print(f"  ✗ {d.ma_bai}: {e}")
        finally:
            if duong_dan:
                os.unlink(duong_dan)


def nhap_nhom(cfg: CauHinh, args) -> None:
    """Nhập danh sách nhóm Facebook từ file văn bản (mỗi dòng: Tên | link | ngành | luật | trạng thái) vào tab 'Nhóm'."""
    from hoanbao_bot.nhom import SoNhom, doc_van_ban

    rows, bo = doc_van_ban(Path(args.file).read_text(encoding="utf-8"))
    _, sheets = _google(cfg)
    them, cap_nhat = SoNhom(sheets, CauHinh.bien("SHEET_DUYET_ID")).nhap(rows)
    tam_dung = sum(1 for r in rows if r[7] == "Tạm dừng")
    print(f"Đã thêm {them} nhóm mới, cập nhật {cap_nhat} nhóm đã có, {tam_dung} nhóm để Tạm dừng, {len(bo)} dòng bị bỏ.")
    for b in bo:
        print("  -", b)


def bao_cao_tuan(cfg: CauHinh, args) -> None:
    """Lấy số liệu tương tác 7 ngày qua từ Facebook, lưu vào tab 'Báo cáo tuần', gửi email nếu đã cấu hình."""
    from datetime import timedelta

    from . import bao_cao
    from .facebook import Fanpage

    bay_gio = datetime.now(cfg.mui_gio)
    page = Fanpage(CauHinh.bien("FB_PAGE_ID"), CauHinh.bien("FB_PAGE_TOKEN"), cfg["facebook"]["graph_version"])
    ten = page.kiem_tra()
    _, sheets = _google(cfg)
    sheet_id = CauHinh.bien("SHEET_DUYET_ID")
    so = bao_cao.SoBaoCao(sheets, sheet_id)
    bai = page.bai_da_dang(bay_gio - timedelta(days=7))
    try:
        dong_khach = sheets.spreadsheets().values().get(
            spreadsheetId=sheet_id, range="'Khách hàng'!A2:A2000").execute().get("values", [])
    except Exception:
        dong_khach = []
    khach = bao_cao.dem_khach_moi(dong_khach, bay_gio - timedelta(days=7))
    dong = bao_cao.tinh(bai, page.so_nguoi_theo_doi(), so.nguoi_theo_doi_cuoi(), khach, bay_gio)
    so.ghi(dong)
    print(bao_cao.noi_dung_email(dong, ten))
    try:
        from hoanbao_bot.khach import email_da_cau_hinh, gui_email_chi_tiet

        if email_da_cau_hinh():
            ok, ly_do = gui_email_chi_tiet(bao_cao.noi_dung_email(dong, ten))
            print("Đã gửi email báo cáo." if ok else f"Không gửi được email: {ly_do}")
    except Exception as e:
        print(f"Bỏ qua email: {e}")


def nhap_khach(cfg: CauHinh, args) -> None:
    """Nhập file CSV khách từ quảng cáo Facebook vào tab 'Khách hàng' (không nhập trùng, không gửi email)."""
    from hoanbao_bot.khach import SoKhach

    from .nhap_khach import doc_csv_quang_cao

    rows = doc_csv_quang_cao(Path(args.file).read_text(encoding="utf-8-sig"))
    _, sheets = _google(cfg)
    them, da_co = SoKhach(sheets, CauHinh.bien("SHEET_DUYET_ID")).nhap_nhieu(rows)
    print(f"Đã thêm {them} khách mới từ quảng cáo, {da_co} khách đã có từ trước.")


def che_do_duyet(cfg: CauHinh, args) -> None:
    """Đặt chế độ duyệt bài: --dat BAT (duyệt tay) hoặc --dat TAT (bài sạch tự lên lịch)."""
    _, sheets = _google(cfg)
    sheet = SheetDuyet(sheets, CauHinh.bien("SHEET_DUYET_ID"))
    sheet.dat_che_do_duyet(args.dat == "BAT")
    print(f"Chế độ duyệt: {'BẬT (duyệt tay)' if sheet.che_do_duyet(True) else 'TẮT (bài sạch tự lên lịch)'}")


def don_bai(cfg: CauHinh, args) -> None:
    """--viec duyet | bo-qua-gio | dinh-dang. Thêm --thu để chỉ xem trước, không ghi."""
    from . import don_bai as db

    drive_, sheets = _google(cfg)
    sheet = SheetDuyet(sheets, CauHinh.bien("SHEET_DUYET_ID"))
    if args.viec == "thu-muc-drive":  # chỉ đọc: các thư mục Drive đã chia sẻ cho tài khoản dịch vụ
        kho_id = CauHinh.bien("DRIVE_KHO_ID", bat_buoc=False)
        print("Email tài khoản dịch vụ của app (chia sẻ thư mục Drive cho email này, quyền Biên tập viên): "
              + cfg.google_service_account().get("client_email", "?"))
        if args.ma.startswith("top:"):  # chỉ liệt kê tên các thư mục con cấp 1 và số mục bên trong
            for f in sorted(drive_.files().list(q=f"'{args.ma[4:].strip()}' in parents and trashed = false and "
                                                  "mimeType = 'application/vnd.google-apps.folder'",
                                                fields="files(id,name)", pageSize=200, includeItemsFromAllDrives=True,
                                                supportsAllDrives=True).execute().get("files", []), key=lambda x: x["name"]):
                con = drive_.files().list(q=f"'{f['id']}' in parents and trashed = false", fields="files(id,mimeType)", pageSize=500,
                                          includeItemsFromAllDrives=True, supportsAllDrives=True).execute().get("files", [])
                print(f"  [thư mục] {f['name']} | {len(con)} mục ({sum(1 for c in con if c['mimeType'].startswith('video/'))} video)")
            return
        if args.ma:  # xem bên trong một thư mục (tới 2 cấp), mã thư mục nhập ở ô "ma"
            def liet(fid, bac, toi):
                for f in drive_.files().list(q=f"'{fid}' in parents and trashed = false", fields="files(id,name,mimeType)", pageSize=200,
                                             includeItemsFromAllDrives=True, supportsAllDrives=True).execute().get("files", []):
                    la_tm = f["mimeType"] == "application/vnd.google-apps.folder"
                    print("  " * bac + ("[thư mục] " if la_tm else "") + f["name"] + (f" ({f['mimeType'].split('/')[-1]})" if not la_tm else ""))
                    if la_tm and bac < toi:
                        liet(f["id"], bac + 1, toi)
            liet(args.ma.strip(), 0, 2)
            return
        r = drive_.files().list(q="mimeType = 'application/vnd.google-apps.folder' and trashed = false and 'me' in owners or "
                                  "mimeType = 'application/vnd.google-apps.folder' and trashed = false and sharedWithMe",
                                fields="files(id,name,parents,owners(displayName),modifiedTime)", pageSize=200,
                                includeItemsFromAllDrives=True, supportsAllDrives=True).execute()
        ten_cha: dict[str, str] = {}
        for f in sorted(r.get("files", []), key=lambda x: x.get("modifiedTime", ""), reverse=True):
            cha = (f.get("parents") or [""])[0]
            n = len(drive_.files().list(q=f"'{f['id']}' in parents and trashed = false", fields="files(id)", pageSize=200,
                                        includeItemsFromAllDrives=True, supportsAllDrives=True).execute().get("files", []))
            print(f"  {f['name']} | id={f['id']} | {n} mục | sửa {f.get('modifiedTime', '')[:10]}" + (" | <- KHO-MARKETING" if f["id"] == kho_id else "")
                  + (" | nằm trong Kho" if cha == kho_id else ""))
        return
    if args.viec == "xem":  # chỉ đọc: in nội dung các bài đang Chờ duyệt để người duyệt xem trong log
        for b in sheet.doc_tat_ca():
            if b.trang_thai.strip() == CHO_DUYET:
                print(f"===== {b.ma_bai} ({b.ngay} {b.gio}) | {b.ghi_chu}\n{b.noi_dung}\n")
        return
    if args.viec == "bo-khung":  # bỏ các bài chưa đăng ở những khung giờ kém hiệu quả (--ma "07:30,08:30,..."), hủy lịch trên Facebook
        from .duyet_bai import BO
        from .facebook import Fanpage

        gio_bo = {g.strip() for g in args.ma.split(",") if g.strip()}
        page = Fanpage(CauHinh.bien("FB_PAGE_ID"), CauHinh.bien("FB_PAGE_TOKEN"), cfg["facebook"]["graph_version"])
        bay_gio = datetime.now(cfg.mui_gio)
        n = 0
        for d in sheet.doc_tat_ca():
            g = str(d.gio).strip()[:5]
            if g not in gio_bo or d.trang_thai.strip() not in (CHO_DUYET, DUYET, DA_LEN_LICH):
                continue
            if not d.ma_bai.endswith("_" + g.replace(":", "")):  # chỉ bài khung phụ, không đụng bài gốc theo Excel
                continue
            try:
                if datetime.combine(doc_ngay(d.ngay), doc_gio(d.gio), tzinfo=cfg.mui_gio) < bay_gio + timedelta(minutes=30):
                    continue
                if args.thu:
                    n += 1
                    continue
                if d.facebook_id.strip():
                    page.xoa(d.facebook_id.strip())
                sheet.cap_nhat(d.dong, BO, "Bỏ khung giờ kém hiệu quả theo số liệu tương tác", "")
                n += 1
            except Exception as e:  # noqa: BLE001
                print(f"  ✗ {d.ma_bai}: {str(e)[:150]}")
        print(f"{'XEM TRƯỚC: ' if args.thu else ''}{n} bài ở các khung {', '.join(sorted(gio_bo))} {'sẽ được bỏ' if args.thu else 'đã bỏ'}.")
        return
    if args.viec == "sua-cau-cam":  # bỏ câu 'cả nhà không chứa Toluene/Benzene' và dòng 'giá sỉ' trong bài CHƯA đăng (Sheet + bài đã hẹn giờ trên Facebook); --thu = chỉ xem
        from . import gia
        from .facebook import Fanpage

        page = Fanpage(CauHinh.bien("FB_PAGE_ID"), CauHinh.bien("FB_PAGE_TOKEN"), cfg["facebook"]["graph_version"])
        n = 0
        tat_ca = sheet.doc_tat_ca()
        from collections import Counter as _C
        print("Tổng", len(tat_ca), "bài:", dict(_C(x.trang_thai.strip() for x in tat_ca)), "| có câu cấm:", sum(gia.co_cau_cam(x.noi_dung) for x in tat_ca))
        for d in tat_ca:
            if d.trang_thai.strip() == "Bỏ" or not gia.co_cau_cam(d.noi_dung):
                continue
            try:  # bài đã tới giờ đăng = đã đăng: do sếp quyết, không đụng
                if datetime.combine(doc_ngay(d.ngay), doc_gio(d.gio), tzinfo=cfg.mui_gio) <= datetime.now(cfg.mui_gio):
                    continue
            except Exception:  # noqa: BLE001
                pass
            moi = gia.lam_sach(d.noi_dung)
            n += 1
            print(f"{'XEM TRƯỚC: ' if args.thu else ''}{d.ma_bai} ({d.ngay} {d.gio}, {d.trang_thai}): bỏ {len(d.noi_dung) - len(moi)} ký tự")
            if args.thu:
                continue
            sheet.dat_noi_dung(d.dong, moi)
            if d.facebook_id.strip():
                try:
                    page.sua_noi_dung(d.facebook_id.strip(), moi)
                    print("   đã sửa cả bài hẹn giờ trên Facebook")
                except Exception as e:  # noqa: BLE001
                    print(f"   ✗ Sheet đã sửa nhưng Facebook chưa: {str(e)[:150]}")
        print(f"{n} bài {'sẽ được sửa' if args.thu else 'đã sửa'}.")
        return
    if args.viec == "len-lai":  # --ma "mã1,mã2": hủy bài đã hẹn giờ trên Facebook rồi đặt lại 'Duyệt' để Lên lịch hẹn lại bằng nội dung hiện có trong Sheet
        from .duyet_bai import DUYET
        from .facebook import Fanpage

        page = Fanpage(CauHinh.bien("FB_PAGE_ID"), CauHinh.bien("FB_PAGE_TOKEN"), cfg["facebook"]["graph_version"])
        ds = {m.strip() for m in args.ma.split(",") if m.strip()}
        n = 0
        for d in sheet.doc_tat_ca():
            if d.ma_bai not in ds:
                continue
            try:
                if datetime.combine(doc_ngay(d.ngay), doc_gio(d.gio), tzinfo=cfg.mui_gio) < datetime.now(cfg.mui_gio) + timedelta(minutes=30):
                    print(f"  . {d.ma_bai}: còn dưới 30 phút hoặc đã qua giờ, không đụng.")
                    continue
                if args.thu:
                    n += 1
                    continue
                if d.facebook_id.strip():
                    page.xoa(d.facebook_id.strip())
                sheet.cap_nhat(d.dong, DUYET, "Hẹn lại sau khi bỏ câu sai (Toluene chung/giá sỉ)", "")
                n += 1
            except Exception as e:  # noqa: BLE001
                print(f"  ✗ {d.ma_bai}: {str(e)[:150]}")
        print(f"{n} bài {'sẽ được hẹn lại' if args.thu else 'đã hủy lịch cũ, chờ Lên lịch hẹn lại'}.")
        return
    if args.viec == "ra-gia":  # đối chiếu giá ghi trong bài (Sheet + đã đăng trên Page) với bảng giá chính thức, ghi vào tab "Kiểm tra giá"
        from . import gia
        from .facebook import Fanpage

        bang_gia = cfg["bang_gia"]
        ket_qua = []
        for d in sheet.doc_tat_ca():
            if d.trang_thai.strip() == "Bỏ":
                continue
            loi = gia.kiem_tra(d.noi_dung, bang_gia)
            if loi:
                ket_qua.append(["Sheet (chưa/đã hẹn giờ)", f"{d.ngay} {d.gio}", d.ma_bai, "/".join(gia.san_pham_trong_bai(d.noi_dung)),
                                "; ".join(loi), " ".join(d.noi_dung.split())[:160]])
        page = Fanpage(CauHinh.bien("FB_PAGE_ID"), CauHinh.bien("FB_PAGE_TOKEN"), cfg["facebook"]["graph_version"])
        da_dang = page.bai_da_dang(datetime.now(cfg.mui_gio) - timedelta(days=120), toi_da=800)
        co_gia = 0
        for p_ in da_dang:
            nd = p_.get("message") or ""
            if [g for g in gia.tim_gia(nd) if g not in gia.SO_KHAC]:
                co_gia += 1
            loi = gia.kiem_tra(nd, bang_gia)
            if loi:
                ket_qua.append(["Đã đăng trên Page", p_.get("created_time", "")[:16].replace("T", " "), p_.get("permalink_url", ""),
                                "/".join(gia.san_pham_trong_bai(nd)), "; ".join(loi), " ".join(nd.split())[:160]])
        ket_qua.sort(key=lambda r: (r[0], r[1]), reverse=True)
        tieu_de = ["Nguồn", "Ngày giờ", "Link / mã bài", "Sản phẩm", "Vấn đề về giá (so với bảng giá 19/10/2026)", "Trích đoạn bài"]
        svc = sheet.svc
        info = svc.get(spreadsheetId=sheet.id, fields="sheets.properties").execute()
        if not any(x["properties"]["title"] == "Kiểm tra giá" for x in info["sheets"]):
            svc.batchUpdate(spreadsheetId=sheet.id, body={"requests": [{"addSheet": {"properties": {"title": "Kiểm tra giá"}}}]}).execute()
        svc.values().clear(spreadsheetId=sheet.id, range="'Kiểm tra giá'!A1:F2000").execute()
        svc.values().update(spreadsheetId=sheet.id, range="'Kiểm tra giá'!A1", valueInputOption="RAW",
                            body={"values": [tieu_de] + ket_qua[:1900]}).execute()
        tren_page = sum(1 for r in ket_qua if r[0].startswith("Đã đăng"))
        print(f"Page: {len(da_dang)} bài (120 ngày), {co_gia} bài có ghi giá, {tren_page} bài SAI giá so với bảng giá.")
        print(f"Sheet: {len(ket_qua) - tren_page} bài chưa đăng sai giá.")
        print("Đã ghi danh sách vào tab 'Kiểm tra giá' trong Google Sheet.")
        for r in ket_qua[:12]:
            print(f"  - {r[1]} | {r[3]} | {r[4][:110]}")
        return
    if args.viec == "phan-tich":  # chỉ đọc: loại bài và khung giờ nào tương tác tốt nhất trong 28 ngày qua
        from . import hoc
        from .facebook import Fanpage

        page = Fanpage(CauHinh.bien("FB_PAGE_ID"), CauHinh.bien("FB_PAGE_TOKEN"), cfg["facebook"]["graph_version"])
        ph = hoc.phan_tich(page.bai_da_dang(datetime.now(cfg.mui_gio) - timedelta(days=28)), sheet.doc_tat_ca())
        print("\n".join(hoc.tom_tat(ph)))
        return
    if args.viec == "youtube-bu":  # đẩy lên YouTube các video đã hẹn giờ trên Facebook nhưng chưa có link YouTube (tối đa 5 video mỗi lần: hạn mức YouTube)
        from . import youtube

        if not youtube.da_cau_hinh():
            print("Chưa có khóa YouTube trong môi trường chạy, không làm được.")
            return
        kho = _kho(cfg, drive_)
        kenh = youtube.KenhYouTube.tu_moi_truong()
        bay_gio = datetime.now(cfg.mui_gio)
        da_up = 0
        for d in sheet.doc_tat_ca():
            if da_up >= 5:
                break
            if d.trang_thai.strip() != DA_LEN_LICH or "youtu.be/" in d.ghi_chu or "YouTube lỗi" in d.ghi_chu:
                continue
            fid = drive_id_tu_link(d.media)
            try:
                gio_dang = datetime.combine(doc_ngay(d.ngay), doc_gio(d.gio), tzinfo=cfg.mui_gio)
                if not fid or gio_dang < bay_gio + timedelta(minutes=30):
                    continue
                info = kho.thong_tin(fid)
                if not info.la_video:
                    continue
                duong_dan = kho.tai_ve(fid)
            except Exception:  # noqa: BLE001
                continue
            try:
                vid = kenh.dang_video(duong_dan, youtube.tieu_de_tu_noi_dung(d.noi_dung), d.noi_dung.strip(), gio_dang, info.mime)
                sheet.dat_ghi_chu(d.dong, (d.ghi_chu + f" | YouTube: https://youtu.be/{vid}").strip())
                da_up += 1
                print(f"  ✓ {d.ma_bai} ({d.ngay} {d.gio}) -> https://youtu.be/{vid}")
            except Exception as e:  # noqa: BLE001
                print(f"  ✗ {d.ma_bai}: {str(e)[:200]}")
            finally:
                os.unlink(duong_dan)
        print(f"Đã đẩy thêm {da_up} video lên YouTube.")
        return
    if args.viec == "xoa-dang-lai":  # xóa đúng MỘT bài sai đã đăng (nhận diện theo đầu nội dung) và đăng lại bằng video đúng sản phẩm
        from datetime import datetime as _dt

        from .duyet_bai import BO
        from .facebook import Fanpage
        from .kho_anh import chon_file

        page = Fanpage(CauHinh.bien("FB_PAGE_ID"), CauHinh.bien("FB_PAGE_TOKEN"), cfg["facebook"]["graph_version"])
        bay_gio = _dt.now(cfg.mui_gio)
        dau = args.ma.strip()
        khop = [p_ for p_ in page.bai_da_dang(bay_gio - timedelta(days=3)) if (p_.get("message") or "").strip().startswith(dau)]
        print(f"Tìm thấy {len(khop)} bài trên Page bắt đầu bằng '{dau[:40]}'.")
        if len(khop) != 1:
            print("Không đúng 1 bài nên KHÔNG xóa gì. Kiểm tra lại đoạn đầu nội dung.")
            return
        bai_sai = khop[0]
        print(f"  Bài: {bai_sai['id']} | {bai_sai.get('created_time', '')[:16]} | {bai_sai.get('permalink_url', '')}")
        if args.thu:
            print("XEM TRƯỚC: chưa xóa.")
            return
        dong_goc = next((d for d in sheet.doc_tat_ca() if " ".join(d.noi_dung.split()).startswith(" ".join(dau.split()))), None)
        page.xoa(bai_sai["id"])
        print("  Đã xóa bài sai trên Page.")
        if dong_goc:
            du_lieu = _doc_du_lieu(cfg, drive_)
            kho = _kho(cfg, drive_)
            dang_dung = {drive_id_tu_link(x.media) for x in sheet.doc_tat_ca() if x.media.strip() and x.trang_thai.strip() != "Bỏ"} - {None}
            video = chon_file(kho.file_nguon_chung(), [], True, set(), bay_gio.date(), cfg.get("khong_lap_lai_trong_ngay", 28),
                              dang_dung, ma_mo_rong(["HP-333"], cfg.get("ma_phu")), True)
            gio_moi = bay_gio + timedelta(minutes=30)
            gio_moi = gio_moi.replace(minute=(gio_moi.minute // 5 + 1) * 5 % 60, second=0, microsecond=0) if gio_moi.minute % 5 else gio_moi
            if video:
                sheet.dat_trang_thai(dong_goc.dong, BO)
                sheet.dat_ghi_chu(dong_goc.dong, "Đã xóa khỏi Page vì gắn sai ảnh; đăng lại bằng video đúng")
                sheet.them([[dong_goc.ma_bai + "_dang-lai", gio_moi.date().isoformat(), f"{gio_moi:%H:%M}", dong_goc.loai_bai,
                             dong_goc.noi_dung, video.link, DUYET, f"File: {video.ten} (đăng lại đúng video)", ""]])
                print(f"  Đăng lại lúc {gio_moi:%H:%M} với video {video.ten}")
            else:
                print("  Không có video HP-333 trong thư mục được phép, chưa đăng lại.")
        return
    if args.viec in ("kiem-anh", "sua-anh"):  # bài chưa đăng gán sai ảnh/video: kiem-anh chỉ xem, sua-anh hủy lịch và gán lại
        from . import sua_anh
        from .facebook import Fanpage

        du_lieu = _doc_du_lieu(cfg, drive_)
        page = Fanpage(CauHinh.bien("FB_PAGE_ID"), CauHinh.bien("FB_PAGE_TOKEN"), cfg["facebook"]["graph_version"])
        sua_anh.chay(cfg, drive_, sheet, _kho(cfg, drive_), du_lieu, page, args.viec == "sua-anh" and not args.thu,
                     lap_ke_hoach, drive_id_tu_link)
        return
    if args.viec == "doi-chieu-fb":  # chỉ đọc: so bài thật trên Facebook với Sheet
        from .facebook import Fanpage
        page = Fanpage(CauHinh.bien("FB_PAGE_ID"), CauHinh.bien("FB_PAGE_TOKEN"), cfg["facebook"]["graph_version"])
        bay_gio = datetime.now(cfg.mui_gio)
        da_dang = page.bai_da_dang(bay_gio - timedelta(days=9))
        hen = page.bai_hen_gio()
        print(f"Facebook: {len(da_dang)} bài đã đăng (9 ngày qua), {len(hen)} bài đang hẹn giờ.")
        for p_ in sorted(da_dang, key=lambda x: x["created_time"]):
            dong = next((x.strip() for x in (p_.get("message") or "").splitlines() if x.strip()), "(không có chữ)")
            print(f"  ĐÃ ĐĂNG {p_['created_time'][:16]} | {dong[:70]}")
        sheet_ds = [b for b in sheet.doc_tat_ca() if b.facebook_id.strip()]
        ids_fb = {str(p_["id"]) for p_ in da_dang} | {str(p_["id"]) for p_ in hen}
        thieu = [b for b in sheet_ds if b.trang_thai.strip() == DA_LEN_LICH and not any(
            b.facebook_id.strip() in i or i in b.facebook_id.strip() for i in ids_fb)]
        print(f"Sheet ghi 'Đã lên lịch' nhưng không thấy trên Facebook: {len(thieu)}")
        for b in thieu:
            print(f"  ! {b.ma_bai} ({b.ngay} {b.gio}) id={b.facebook_id}")
        return
    if args.viec == "youtube":  # chỉ đọc: liệt kê video đã đẩy lên YouTube và xem đã công khai chưa
        import re

        import requests as _rq
        tim = [(b, m.group(1)) for b in sheet.doc_tat_ca() if (m := re.search(r"youtu\.be/([\w-]{11})", b.ghi_chu or ""))]
        loi = [b for b in sheet.doc_tat_ca() if "YouTube lỗi" in (b.ghi_chu or "")]
        print(f"{len(tim)} bài có video YouTube, {len(loi)} bài YouTube lỗi.")
        for vid in [x for x in re.split(r"[,\s]+", args.ma) if x]:  # kiểm tra thêm mã video đã biết (vd bài bị ghi đè ghi chú)
            r = _rq.get("https://www.youtube.com/oembed", params={"url": f"https://youtu.be/{vid}", "format": "json"}, timeout=30)
            print(f"  (mã nhập tay) https://youtu.be/{vid} | " + ("CÔNG KHAI: " + r.json().get("title", "") if r.status_code == 200 else f"chưa công khai/riêng tư (mã {r.status_code})"))
        for b, vid in tim:
            r = _rq.get("https://www.youtube.com/oembed", params={"url": f"https://youtu.be/{vid}", "format": "json"}, timeout=30)
            tt = "CÔNG KHAI" if r.status_code == 200 else f"chưa công khai/riêng tư (mã {r.status_code})"
            print(f"  {b.ngay} {b.gio} | {b.ma_bai} | https://youtu.be/{vid} | {tt}")
        for b in loi:
            print(f"  LỖI {b.ma_bai}: {(b.ghi_chu or '')[-200:]}")
        return
    if args.viec == "duyet-ma":  # duyệt đúng một bài đã xem kỹ
        b = next((x for x in sheet.doc_tat_ca() if x.ma_bai == args.ma), None)
        if not b or b.trang_thai.strip() != CHO_DUYET:
            raise SystemExit(f"Không có bài '{args.ma}' đang Chờ duyệt.")
        if not args.thu:
            sheet.dat_trang_thai(b.dong, DUYET)
            sheet.dat_ghi_chu(b.dong, "Đã kiểm tra số liệu và duyệt")
        print(f"{'XEM TRƯỚC: ' if args.thu else ''}{b.ma_bai} -> {DUYET}")
        return
    if args.viec == "dinh-dang":
        print(f"Đã tô màu theo trạng thái ({sheet.dinh_dang_mau()} màu) trong tab Bài viết.")
        return
    bay_gio = datetime.now(cfg.mui_gio)
    doi, bo_qua = db.chon_bai(sheet.doc_tat_ca(), args.viec, bay_gio, cfg.mui_gio)
    moi = db.trang_thai_moi(args.viec)
    print(f"{'XEM TRƯỚC: ' if args.thu else ''}{len(doi)} bài sẽ chuyển sang '{moi}', {len(bo_qua)} bài giữ nguyên.")
    for b in doi:
        print(f"  - {b.ma_bai} ({b.ngay} {b.gio}) -> {moi}")
        if not args.thu:
            sheet.dat_trang_thai(b.dong, moi)
            if args.viec == "bo-qua-gio":
                sheet.dat_ghi_chu(b.dong, "Quá giờ đăng, đã bỏ khi dọn bài")
    for b, ly_do in bo_qua:
        print(f"  . {b.ma_bai} ({b.ngay} {b.gio}) giữ nguyên: {ly_do}")


def tao_thu_muc(cfg: CauHinh, args) -> None:
    """Tạo sẵn các thư mục con trong Kho-Marketing (chạy lại an toàn, không tạo trùng)."""
    from .kho_anh import KhoDrive

    drive, _ = _google(cfg)
    du_lieu = _doc_du_lieu(cfg, drive)
    ten = [sp.thu_muc for sp in du_lieu.san_pham if sp.thu_muc]
    thu_muc = cfg["thu_muc"]
    ten += [thu_muc["anh_chung"], *thu_muc["theo_nganh"].values()]
    ten += [m for k in du_lieu.lich for m in re.findall(r"thư mục ([a-z0-9]+(?:-[a-z0-9]+)+)", k.nguon_media.lower())]
    ten += ["video-demo", "khach-hang", "nha-may", "_chua-phan-loai", "_can-xem-lai"]
    moi = KhoDrive(drive, CauHinh.bien("DRIVE_KHO_ID")).tao_thu_muc_con(ten)
    print(f"Đã tạo {len(moi)} thư mục mới: {', '.join(moi) or '(không, đã đủ)'}")


def phan_loai_kho(cfg: CauHinh, args) -> None:
    """Xếp ảnh/video trong Kho-Marketing/_chua-phan-loai vào thư mục con bằng AI."""
    from . import phan_loai
    from .kho_anh import KhoDrive

    drive, _ = _google(cfg)
    try:  # Kho-Marketing đã bị xóa/vào thùng rác thì không còn gì để xếp: kết thúc êm, không báo lỗi
        meta = drive.files().get(fileId=CauHinh.bien("DRIVE_KHO_ID"), fields="id,trashed", supportsAllDrives=True).execute()
        kho_con = not meta.get("trashed")
    except Exception:  # noqa: BLE001
        kho_con = False
    if not kho_con:
        print("Kho-Marketing không còn (đã xóa hoặc trong thùng rác), bỏ qua bước xếp ảnh. Ảnh dùng từ thư mục nguồn chung.")
        return
    du_lieu = _doc_du_lieu(cfg, drive)
    client = anthropic.Anthropic()
    ai = cfg["ai"]
    bao_cao = phan_loai.chay(
        KhoDrive(drive, CauHinh.bien("DRIVE_KHO_ID")), du_lieu, cfg["thu_muc"],
        lambda anh, mo_ta: phan_loai.hoi_ai(client, ai["model"], anh, mo_ta),
        nguon_them=cfg.get("nguon_anh_them") or [])
    print("\n".join(bao_cao) or f"Không có file mới trong '{phan_loai.THU_MUC_CHO}'.")


def bang_dieu_khien(cfg: CauHinh, args) -> None:
    """Xuất bang-dieu-khien.html: trang xem lịch bài, trạng thái duyệt và kho ảnh."""
    from . import bang_dieu_khien as bdk
    from .facebook import Fanpage

    drive, sheets = _google(cfg)
    ten_page = ""
    try:
        ten_page = Fanpage(CauHinh.bien("FB_PAGE_ID"), CauHinh.bien("FB_PAGE_TOKEN"),
                           cfg["facebook"]["graph_version"]).kiem_tra()
    except Exception as e:  # không có tên page vẫn xuất được trang
        print(f"(không lấy được tên Fanpage: {e})")
    du_lieu = bdk.thu_thap(cfg, drive, sheets, CauHinh.bien("SHEET_DUYET_ID"), CauHinh.bien("DRIVE_KHO_ID"), ten_page)
    duong_dan = args.ra or "bang-dieu-khien.html"
    with open(duong_dan, "w", encoding="utf-8") as fh:
        fh.write(bdk.dung_html(du_lieu))
    print(f"Đã xuất {duong_dan}: {len(du_lieu['bai'])} bài, {len(du_lieu['kho'])} thư mục kho.")


def dang_ky_webhook(cfg: CauHinh, args) -> None:
    """Nối Facebook với máy chủ chatbot (Giai đoạn 2)."""
    from hoanbao_bot.dang_ky import LoiDangKy, dang_ky

    try:
        for dong in dang_ky(args.url, cfg["facebook"]["app_id"], CauHinh.bien("FB_APP_SECRET"),
                            CauHinh.bien("FB_VERIFY_TOKEN"), CauHinh.bien("FB_PAGE_ID"),
                            CauHinh.bien("FB_PAGE_TOKEN"), cfg["facebook"]["graph_version"]):
            print(dong)
    except LoiDangKy as e:
        print(f"✗ {e}")
        sys.exit(1)


def chan_doan_bot(cfg: CauHinh, args) -> None:
    from hoanbao_bot.chan_doan import chan_doan

    for dong in chan_doan(args.url, cfg["facebook"]["app_id"], CauHinh.bien("FB_APP_SECRET"),
                          CauHinh.bien("FB_VERIFY_TOKEN"), CauHinh.bien("FB_PAGE_ID"),
                          CauHinh.bien("FB_PAGE_TOKEN"), cfg["facebook"]["graph_version"]):
        print(dong)


def kiem_tra(cfg: CauHinh, args) -> None:
    ok = True

    def buoc(ten, ham):
        nonlocal ok
        try:
            print(f"✓ {ten}: {ham()}")
        except Exception as e:
            ok = False
            print(f"✗ {ten}: {e}")

    du_lieu = _doc_du_lieu(cfg)
    print(f"✓ File dữ liệu: {len(du_lieu.san_pham)} sản phẩm, {len(du_lieu.nhom_khach)} nhóm khách, "
          f"{len(du_lieu.lich)} ngày đăng/tuần")
    from .facebook import Fanpage
    from .kho_anh import KhoDrive

    buoc("Facebook", lambda: Fanpage(CauHinh.bien("FB_PAGE_ID"), CauHinh.bien("FB_PAGE_TOKEN"),
                                     cfg["facebook"]["graph_version"]).kiem_tra())
    try:
        drive, sheets = _google(cfg)
    except Exception as e:
        print(f"✗ Google: {e}")
        sys.exit(1)

    def kiem_kho():
        kho = _kho(cfg, drive)
        ten = {sp.thu_muc for sp in du_lieu.san_pham if sp.thu_muc}
        ds = lap_ke_hoach(du_lieu, _tuan(cfg, None), cfg["thu_muc"], cfg.mui_gio)
        ten |= {tm for b in ds for tm in b.thu_muc}
        thieu = sorted(t for t in ten if not kho.file_trong(t))
        return "đủ ảnh/video" if not thieu else f"thư mục trống hoặc chưa có: {', '.join(thieu)}"

    buoc("Kho Drive", kiem_kho)
    buoc("Sheet duyệt", lambda: SheetDuyet(sheets, CauHinh.bien("SHEET_DUYET_ID")).dam_bao_cau_truc(
        cfg["che_do_duyet"]) or "đọc/ghi được")
    def kiem_claude():
        CauHinh.khoa_claude()
        # Hỏi thông tin một mô hình: miễn phí, nhưng chứng minh khóa dùng được.
        return "khóa dùng được, mô hình " + anthropic.Anthropic().models.retrieve(cfg["ai"]["model"]).id

    buoc("Claude API", kiem_claude)
    sys.exit(0 if ok else 1)


def main(argv=None) -> None:
    p = argparse.ArgumentParser(prog="hoanbao_mkt", description="Tự động nội dung fanpage Golden Lion")
    sub = p.add_subparsers(dest="lenh", required=True)
    x = sub.add_parser("xem-ke-hoach")
    x.add_argument("--tuan", help="Ngày Thứ 2 của tuần, dạng 2026-10-12 (mặc định: tuần sau)")
    x.add_argument("--ai", action="store_true", help="Gọi AI viết thử (cần ANTHROPIC_API_KEY)")
    t = sub.add_parser("tao-tuan")
    t.add_argument("--tuan")
    t.add_argument("--thang", help="Tạo cả tháng, dạng 2026-11 (bỏ qua bài đã có)")
    sub.add_parser("len-lich")
    sub.add_parser("tao-thu-muc")
    db_ = sub.add_parser("don-bai")
    db_.add_argument("--viec", choices=["duyet", "bo-qua-gio", "dinh-dang", "xem", "duyet-ma", "doi-chieu-fb", "youtube", "thu-muc-drive", "kiem-anh", "sua-anh", "xoa-dang-lai", "youtube-bu", "phan-tich", "bo-khung", "ra-gia", "sua-cau-cam", "len-lai"], required=True)
    db_.add_argument("--thu", action="store_true")
    db_.add_argument("--ma", default="")
    cd2 = sub.add_parser("che-do-duyet")
    cd2.add_argument("--dat", choices=["BAT", "TAT"], required=True)
    nk = sub.add_parser("nhap-khach")
    nk.add_argument("--file", required=True)
    sub.add_parser("bao-cao-tuan")
    nn = sub.add_parser("nhap-nhom")
    nn.add_argument("--file", required=True)
    sub.add_parser("phan-loai")
    ga = sub.add_parser("gan-anh")
    ga.add_argument("--doi-kho", action="store_true", help="Chuyển bài chưa lên lịch từ ảnh Kho-Marketing sang ảnh nguồn chung")
    cd = sub.add_parser("chan-doan")
    cd.add_argument("--url", required=True)
    dk = sub.add_parser("dang-ky-webhook")
    dk.add_argument("--url", required=True, help="Địa chỉ máy chủ bot trên Render, ví dụ https://hoanbao-bot.onrender.com")
    bd = sub.add_parser("bang-dieu-khien")
    bd.add_argument("--ra", help="Đường dẫn file HTML xuất ra (mặc định bang-dieu-khien.html)")
    sub.add_parser("kiem-tra")
    args = p.parse_args(argv)

    cfg = CauHinh.doc()
    lenh = {"xem-ke-hoach": xem_ke_hoach, "tao-tuan": tao_tuan, "len-lich": len_lich,
            "tao-thu-muc": tao_thu_muc, "chan-doan": chan_doan_bot, "dang-ky-webhook": dang_ky_webhook, "bang-dieu-khien": bang_dieu_khien, "phan-loai": phan_loai_kho, "gan-anh": gan_anh, "kiem-tra": kiem_tra,
            "nhap-nhom": nhap_nhom, "bao-cao-tuan": bao_cao_tuan, "nhap-khach": nhap_khach, "che-do-duyet": che_do_duyet, "don-bai": don_bai}
    try:
        lenh[args.lenh](cfg, args)
    except ThieuCauHinh as e:
        print(f"Lỗi cấu hình: {e}")
        sys.exit(2)


if __name__ == "__main__":
    main()
