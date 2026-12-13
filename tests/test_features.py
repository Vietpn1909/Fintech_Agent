"""Kiểm ba chức năng vượt ra ngoài hỏi–đáp: theo dõi, mạng lưới sở hữu, so sánh ngành.

VÌ SAO PHẦN LỚN CA Ở ĐÂY LÀ HÀM THUẦN

Ba chức năng này đều có một điểm chung nguy hiểm: kết quả của chúng TRÔNG HỢP LÝ kể cả
khi sai. Một bảng xếp hạng vẫn là một bảng xếp hạng dù mẫu số sai; một chuỗi sở hữu vẫn
đọc trôi chảy dù mũi tên ngược chiều; một cảnh báo "không có thay đổi" vẫn là một câu
tiếng Việt đúng ngữ pháp dù hệ thống chưa hề nhìn.

Không có gì trong ba thứ đó tự báo lỗi. Nên phép kiểm phải nhắm thẳng vào phần TÍNH TOÁN,
và phần tính toán đã được tách khỏi phần đọc cơ sở dữ liệu đúng để kiểm được mà không cần
Neo4j chạy: `watch.compare`, `ownership._chain_from`, `peers._rank`, `peers._ratios`.

Nhóm 7 cần dịch vụ chạy thật; nó tự bỏ qua khi không kết nối được, và nói rõ là đã bỏ qua
chứ không lặng lẽ báo đúng.

Chạy:  .venv/Scripts/python.exe tests/test_features.py
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from config.settings import settings  # noqa: F401 — chỉnh stdout sang UTF-8 cho Windows
from src.agent import ownership, peers, watch

failures = []


def check(name: str, condition: bool, detail: str = "") -> None:
    if condition:
        print(f"  đúng  {name}")
    else:
        failures.append(f"{name}{' — ' + detail if detail else ''}")
        print(f"  SAI   {name}")
        if detail:
            print(f"        └ {detail}")


# ======================================================================================
# NHÓM 1 — Theo dõi: phát hiện đúng loại thay đổi
# ======================================================================================

def group_1() -> None:
    print("\n" + "=" * 78)
    print("NHÓM 1 — Theo dõi phát hiện đúng loại thay đổi")
    print("=" * 78)

    base = {
        "financials": {"2023": {"revenue": 1000.0, "net_income": 100.0}},
        "ownership": {"Ông A": {"percent": 0.20, "as_of": "2024-01-01"}},
        "text_chunks": 100,
    }

    # Năm mới xuất hiện
    after = {**base, "financials": {**base["financials"],
                                    "2024": {"revenue": 1200.0, "net_income": 150.0}}}
    kinds = [c["kind"] for c in watch.compare(base, after)]
    check("năm tài chính mới sinh cảnh báo nam_moi", "nam_moi" in kinds, str(kinds))

    # ⚠️ Ca quan trọng nhất: số CŨ bị sửa. Đây là loại thay đổi mà không thứ gì khác
    # trong hệ thống báo ra, và nó làm sai mọi câu trả lời đã đưa trước đó.
    revised = {**base, "financials": {"2023": {"revenue": 1100.0, "net_income": 100.0}}}
    changes = watch.compare(base, revised)
    revision = [c for c in changes if c["kind"] == "so_cu_bi_sua"]
    check("số liệu năm cũ bị sửa sinh cảnh báo so_cu_bi_sua", bool(revision),
          str([c["kind"] for c in changes]))
    check("cảnh báo số cũ bị sửa xếp mức CAO",
          bool(revision) and revision[0]["severity"] == "cao")

    # Sai số làm tròn KHÔNG được coi là sửa số — nếu không thì mỗi lần kiểm tra lại nổ
    # một tràng cảnh báo giả và người dùng sẽ tắt tính năng này đi.
    noise = {**base, "financials": {"2023": {"revenue": 1000.0000001, "net_income": 100.0}}}
    check("sai số làm tròn KHÔNG sinh cảnh báo",
          not [c for c in watch.compare(base, noise) if c["kind"] == "so_cu_bi_sua"])

    # Tỷ lệ sở hữu: phải quy đổi phân số sang điểm phần trăm
    moved = {**base, "ownership": {"Ông A": {"percent": 0.28, "as_of": "2024-06-01"}}}
    changes = watch.compare(base, moved)
    pct_change = [c for c in changes if c["kind"] == "ty_le_so_huu_doi"]
    check("tỷ lệ sở hữu đổi 8 điểm phần trăm được phát hiện", bool(pct_change),
          str([c["kind"] for c in changes]))
    check("cảnh báo ghi ĐIỂM PHẦN TRĂM chứ không ghi phân số",
          bool(pct_change) and "20.00% → 28.00%" in pct_change[0]["detail"],
          pct_change[0]["detail"] if pct_change else "")

    # Dao động nhỏ dưới ngưỡng thì im lặng
    tiny = {**base, "ownership": {"Ông A": {"percent": 0.2001, "as_of": "2024-06-01"}}}
    check("dao động 0,01 điểm phần trăm KHÔNG sinh cảnh báo",
          not [c for c in watch.compare(base, tiny) if c["kind"] == "ty_le_so_huu_doi"])

    # Cổ đông đến và đi
    swapped = {**base, "ownership": {"Bà B": {"percent": 0.30, "as_of": "2024-06-01"}}}
    kinds = [c["kind"] for c in watch.compare(base, swapped)]
    check("cổ đông mới được phát hiện", "co_dong_moi" in kinds, str(kinds))
    check("cổ đông biến mất được phát hiện", "co_dong_bien_mat" in kinds, str(kinds))

    # Văn bản GIẢM là bất thường, phải ở mức cao
    lost = {**base, "text_chunks": 40}
    changes = watch.compare(base, lost)
    check("văn bản giảm xếp mức CAO (nghi nạp hỏng giữa chừng)",
          bool(changes) and changes[0]["kind"] == "van_ban_mat"
          and changes[0]["severity"] == "cao", str(changes))

    # Không đổi gì thì tuyệt đối không được sinh cảnh báo nào
    check("hai ảnh chụp giống hệt nhau KHÔNG sinh cảnh báo nào",
          watch.compare(base, dict(base)) == [], str(watch.compare(base, dict(base))))


# ======================================================================================
# NHÓM 2 — Mạng lưới sở hữu: quyền lợi kinh tế KHÁC quyền kiểm soát
# ======================================================================================

def group_2() -> None:
    print("\n" + "=" * 78)
    print("NHÓM 2 — Quyền lợi kinh tế khác quyền kiểm soát")
    print("=" * 78)

    # Ví dụ kinh điển ở đầu `ownership.py`: 51% × 51%.
    chain = ownership._chain_from(["C", "B", "A"], [0.51, 0.51])
    check("51% × 51% cho quyền lợi kinh tế 26,01%",
          chain and abs(chain["quyen_loi_kinh_te_pct"] - 26.01) < 0.01,
          str(chain))
    check("51% × 51% VẪN là chuỗi kiểm soát (mọi mắt xích trên 50%)",
          chain and chain["chuoi_nay_kiem_soat"] is True)

    # Chiều ngược lại: tỷ lệ cộng dồn lớn nhưng một mắt xích yếu -> KHÔNG kiểm soát.
    weak = ownership._chain_from(["C", "B", "A"], [0.95, 0.40])
    check("38% qua một mắt xích 40% KHÔNG phải chuỗi kiểm soát",
          weak and weak["chuoi_nay_kiem_soat"] is False, str(weak))
    check("mắt xích yếu nhất được nêu đúng",
          weak and abs(weak["mat_xich_yeu_nhat_pct"] - 40.0) < 0.01)

    # Đúng 50% KHÔNG phải đa số — ngưỡng là NGHIÊM NGẶT lớn hơn.
    half = ownership._chain_from(["B", "A"], [0.50])
    check("nắm đúng 50% KHÔNG được coi là kiểm soát",
          half and half["chuoi_nay_kiem_soat"] is False, str(half))

    # ⚠️ Thiếu tỷ lệ ở một mắt xích -> trả None, KHÔNG đoán. Tích của một dãy có lỗ hổng
    # không phải ước lượng dè dặt, nó là một con số bịa.
    check("chuỗi thiếu tỷ lệ ở một mắt xích trả None chứ không đoán",
          ownership._chain_from(["C", "B", "A"], [0.51, None]) is None)
    check("chuỗi có tỷ lệ rỗng trả None",
          ownership._chain_from(["C", "B", "A"], [0.51, ""]) is None)

    # Một tầng: quyền lợi kinh tế bằng đúng tỷ lệ, không nhân thêm gì.
    direct = ownership._chain_from(["B", "A"], [0.4654])
    check("chuỗi một tầng giữ nguyên tỷ lệ 46,54%",
          direct and abs(direct["quyen_loi_kinh_te_pct"] - 46.54) < 0.01, str(direct))

    # Lọc chuỗi nhỏ phải ĐẾM được, không lọc im lặng.
    rows = [
        {"names": ["C", "B"], "percents": [0.60], "lb": ["Company"], "n": "B", "t": "B"},
        {"names": ["C", "X"], "percents": [0.001], "lb": ["Person"], "n": "X", "t": None},
        {"names": ["C", "Y"], "percents": [None], "lb": ["Person"], "n": "Y", "t": None},
    ]
    out = ownership._assemble(rows, "n", "t", "lb", min_pct=0.5, limit=10)
    check("chuỗi quá nhỏ bị loại nhưng được ĐẾM", out["bo_qua_vi_nho"] == 1, str(out))
    check("chuỗi thiếu tỷ lệ bị loại nhưng được ĐẾM",
          out["bo_qua_vi_thieu_ty_le"] == 1, str(out))
    check("chỉ còn lại chuỗi hợp lệ", out["tong_chuoi"] == 1)
    check("loại chủ sở hữu được nhận đúng là doanh nghiệp",
          out["truc_tiep"][0]["loai"] == "doanh nghiệp")

    # Chuỗi kiểm soát phải đứng trước chuỗi tỷ lệ cao hơn nhưng không kiểm soát.
    rows = [
        {"names": ["C", "A"], "percents": [0.45], "lb": ["Company"], "n": "A", "t": "A"},
        {"names": ["C", "B"], "percents": [0.55], "lb": ["Company"], "n": "B", "t": "B"},
    ]
    out = ownership._assemble(rows, "n", "t", "lb", min_pct=0.5, limit=10)
    check("chuỗi kiểm soát xếp trước chuỗi tỷ lệ thấp hơn ngưỡng",
          out["truc_tiep"][0]["ten"] == "B", str([c["ten"] for c in out["truc_tiep"]]))


# ======================================================================================
# NHÓM 3 — So sánh ngành: mẫu số, đồng tiền, chỉ tiêu thiếu
# ======================================================================================

def group_3() -> None:
    print("\n" + "=" * 78)
    print("NHÓM 3 — So sánh ngành: mẫu số, đồng tiền, chỉ tiêu thiếu")
    print("=" * 78)

    # Tỷ lệ: mẫu số bằng 0 hoặc thiếu -> None, KHÔNG phải 0. Một biên lợi nhuận 0% và
    # một biên lợi nhuận không tính được là hai điều khác hẳn nhau.
    ratios = peers._ratios({"revenue": 0, "net_income": 50})
    check("doanh thu bằng 0 cho biên lợi nhuận None chứ không phải 0",
          ratios["bien_loi_nhuan_rong"] is None, str(ratios))
    ratios = peers._ratios({"revenue": 1000, "net_income": 150, "gross_profit": 400,
                            "stockholders_equity": 500, "total_assets": 2000})
    check("biên lợi nhuận ròng tính đúng 15%",
          abs(ratios["bien_loi_nhuan_rong"] - 15.0) < 1e-9, str(ratios))
    check("ROE tính đúng 30%", abs(ratios["roe"] - 30.0) < 1e-9)
    check("ROA tính đúng 7,5%", abs(ratios["roa"] - 7.5) < 1e-9)

    # Xếp hạng: mẫu số PHẢI tính cả chính doanh nghiệp đang xét.
    rank = peers._rank(50.0, [10.0, 20.0, 30.0, 40.0])
    check("hạng 1 khi giá trị cao nhất", rank and rank["hang"] == 1, str(rank))
    check("mẫu số tính cả chính doanh nghiệp (5 chứ không phải 4)",
          rank and rank["so_doanh_nghiep_co_so_lieu"] == 5, str(rank))
    check("mẫu số được đánh dấu là đã gồm chính nó",
          rank and rank["bao_gom_chinh_no"] is True)
    check("phân vị 100 khi đứng đầu", rank and rank["phan_vi"] == 100.0)

    rank = peers._rank(5.0, [10.0, 20.0, 30.0, 40.0])
    check("hạng cuối khi giá trị thấp nhất", rank and rank["hang"] == 5, str(rank))
    check("phân vị 0 khi đứng cuối", rank and rank["phan_vi"] == 0.0)

    # ⚠️ Quá ít doanh nghiệp thì KHÔNG xếp hạng. "Đứng thứ 2 trong 3" là câu vô dụng
    # đội lốt một con số.
    check("dưới ngưỡng tối thiểu thì không xếp hạng",
          peers._rank(10.0, [5.0, 8.0]) is None)
    check("doanh nghiệp không có chỉ tiêu thì không xếp hạng",
          peers._rank(None, [1.0, 2.0, 3.0, 4.0]) is None)

    # ⚠️ Đồng tiền: lọc và ĐẾM. So VND với USD trong một bảng cho thứ tự hoàn toàn bịa.
    subject = {"currency": "VND"}
    pool = {"A": {"currency": "VND"}, "B": {"currency": "USD"}, "C": {"currency": "VND"},
            "D": {"currency": "EUR"}}
    kept, dropped = peers._same_currency(subject, pool)
    check("chỉ giữ doanh nghiệp cùng đồng tiền", set(kept) == {"A", "C"}, str(kept))
    check("số doanh nghiệp khác đồng tiền được ĐẾM chứ không lọc im lặng", dropped == 2)

    # Không biết đồng tiền của chính mình thì đừng lọc — lọc sẽ bỏ nhầm cả nhóm.
    kept, dropped = peers._same_currency({"currency": None}, pool)
    check("không rõ đồng tiền thì giữ nguyên nhóm thay vì lọc bừa",
          len(kept) == 4 and dropped == 0)

    # Mục "điều không nói được" phải nêu tên chỉ tiêu không xếp hạng được.
    gaps = peers._gaps({}, {"revenue": {}}, 0, {"ly_do": "x"})
    check("chỉ tiêu không xếp hạng được phải được nêu tên trong phần thiếu sót",
          any("Biên lợi nhuận gộp" in g for g in gaps), str(gaps[:1]))
    gaps = peers._gaps({}, {"revenue": {}}, 3, {"ly_do": "x"})
    check("số doanh nghiệp bị loại vì khác đồng tiền phải được nói ra",
          any("khác" in g and "3" in g for g in gaps))


# ======================================================================================
# NHÓM 4 — Chạy thật, cần Neo4j. Tự bỏ qua khi không có dịch vụ.
# ======================================================================================

def group_4() -> None:
    print("\n" + "=" * 78)
    print("NHÓM 4 — Chạy thật trên dữ liệu (cần Neo4j)")
    print("=" * 78)

    try:
        net = ownership.network("Vinamilk", depth=3)
    except Exception as exc:  # noqa: BLE001
        # Nói rõ đã BỎ QUA, không lặng lẽ tính là đúng.
        print(f"  BỎ QUA — không kết nối được cơ sở dữ liệu: {str(exc)[:80]}")
        return
    # Cơ sở dữ liệu chết thường trả `backend_unavailable` chứ không ném ngoại lệ.
    if net.get("status") == "backend_unavailable":
        print("  BỎ QUA — cơ sở dữ liệu không truy cập được (backend_unavailable)")
        return

    check("dựng được mạng lưới sở hữu Vinamilk", net.get("status") == "ok",
          str(net.get("status")))
    if net.get("status") != "ok":
        return

    check("kết quả luôn mang theo lời nhắc kinh tế ≠ kiểm soát",
          "KHÔNG phải mức độ kiểm soát" in net.get("luu_y_bat_buoc", ""))

    # Chuỗi Vinamilk -> Vilico (68,94%) -> Mocchau (59,3%): kiểm soát dù chỉ 40,88%
    # quyền lợi kinh tế. Đây là ca thật, không phải ví dụ dựng.
    chains = net["doanh_nghiep_nay_nam_gi"]["gian_tiep"]
    controlling = [c for c in chains if c["chuoi_nay_kiem_soat"] and c["so_tang"] == 2]
    check("tìm được chuỗi kiểm soát hai tầng có thật", bool(controlling),
          str([(c["tung_tang_pct"], c["chuoi_nay_kiem_soat"]) for c in chains]))
    if controlling:
        c = controlling[0]
        check("chuỗi kiểm soát đó có quyền lợi kinh tế DƯỚI 50%",
              c["quyen_loi_kinh_te_pct"] < 50.0,
              f"{c['quyen_loi_kinh_te_pct']}% — nếu ≥50% thì ca kiểm thử này không còn "
              f"chứng minh được điều nó định chứng minh")

    # So sánh ngành trên ngân hàng: phải TỰ BỎ biên lợi nhuận gộp và nói rõ vì sao.
    bank = peers.benchmark("ACB.VN")
    check("so sánh được ngân hàng ACB", bank.get("status") == "ok", str(bank.get("status")))
    if bank.get("status") == "ok":
        check("ngân hàng KHÔNG bị xếp hạng biên lợi nhuận gộp",
              "bien_loi_nhuan_gop" not in bank["xep_hang"],
              str(list(bank["xep_hang"])))
        check("lý do bỏ chỉ tiêu được nói ra trong phần thiếu sót",
              any("Biên lợi nhuận gộp" in g for g in bank["gaps"]))
        check("mỗi chỉ tiêu mang mẫu số riêng của nó",
              all("so_doanh_nghiep_co_so_lieu" in v for v in bank["xep_hang"].values()))

    # Tên mơ hồ phải hỏi lại, KHÔNG tự chọn — luật cũ của cả hệ thống, áp cho chức năng mới.
    ambiguous = peers.benchmark("ACB")
    check("mã trùng giữa hai sàn vẫn phải hỏi lại thay vì tự chọn",
          ambiguous.get("status") == "ambiguous", str(ambiguous.get("status")))

    # Không đủ doanh nghiệp cùng loại là một KẾT QUẢ có lý do, không phải lỗi im lặng.
    thin = peers.benchmark("Tesla")
    check("thiếu nhóm so sánh thì nói rõ lý do thay vì dựng bảng giả",
          thin.get("status") == "khong_du_doanh_nghiep_cung_loai"
          and bool(thin.get("canh_bao")), str(thin.get("status")))


# ======================================================================================
# NHÓM 5 — Hồi quy: kết luận kiểm soát phải nằm SẴN trong dữ liệu, không để mô hình suy
# ======================================================================================

def group_5() -> None:
    """Ca hồi quy cho một lỗi đo được, không phải lỗi giả định.

    Hỏi "Vinamilk kiểm soát Mộc Châu Milk ở mức nào", agent trả lời "Vinamilk không kiểm
    soát" — vì nó đọc `chuoi_nay_kiem_soat: false` của chuỗi trực tiếp 8,85% trong số 14
    chuỗi, bỏ qua chuỗi qua Vilico có `true`. Sự thật ngược lại: Vinamilk nắm 68,94% của
    Vilico, Vilico nắm 59,3% của Mộc Châu, cả hai đều trên 50% nên đây là kiểm soát.

    Bài học đã rút: lời nhắc trong prompt là thứ mô hình CÓ THỂ bỏ qua; một trường dữ
    liệu chỉ chứa kết luận thì không. Nên phép kiểm ở đây nhắm vào DỮ LIỆU trả về, không
    nhắm vào câu chữ của mô hình.
    """
    print("\n" + "=" * 78)
    print("NHÓM 5 — Kết luận kiểm soát nằm sẵn trong dữ liệu (hồi quy)")
    print("=" * 78)

    try:
        net = ownership.network("MCM.VN")
        pair = ownership.common_holders("VNM.VN", "MCM.VN")
    except Exception as exc:  # noqa: BLE001
        print(f"  BỎ QUA — không kết nối được cơ sở dữ liệu: {str(exc)[:80]}")
        return
    if "backend_unavailable" in (net.get("status"), pair.get("status")):
        print("  BỎ QUA — cơ sở dữ liệu không truy cập được (backend_unavailable)")
        return

    check("kết quả mạng lưới có sẵn câu kết luận về kiểm soát",
          bool(net.get("ket_luan_kiem_soat")), str(net.get("ket_luan_kiem_soat")))
    check("kết luận nêu đích danh Vinamilk là bên kiểm soát Mộc Châu",
          "Vietnam Dairy Products" in net.get("ket_luan_kiem_soat", ""),
          net.get("ket_luan_kiem_soat", ""))

    only_control = net.get("cac_chuoi_kiem_soat_doanh_nghiep_nay") or []
    check("danh sách chuỗi kiểm soát được tách riêng khỏi phần còn lại",
          bool(only_control), str(only_control))
    check("mọi chuỗi trong danh sách ấy đều thật sự là chuỗi kiểm soát",
          all(c["chuoi_nay_kiem_soat"] for c in only_control))
    check("danh sách tách riêng NHỎ HƠN hẳn tổng số chuỗi (tách được nhiễu)",
          len(only_control) < net["ai_nam_doanh_nghiep_nay"]["tong_chuoi"],
          f"{len(only_control)} / {net['ai_nam_doanh_nghiep_nay']['tong_chuoi']}")

    # Hỏi về HAI doanh nghiệp phải trả lời "bên nào nắm bên nào" TRƯỚC, không chỉ trả lời
    # "hai bên có cổ đông chung không" — đó là câu hỏi khác hẳn.
    direct = pair.get("quan_he_so_huu_truc_tiep") or {}
    check("so hai doanh nghiệp có tìm chuỗi sở hữu giữa hai bên", bool(direct.get("a_nam_b")),
          str(list(direct)))
    check("kết luận cho cặp doanh nghiệp khẳng định có kiểm soát",
          direct.get("a_kiem_soat_b") is True and "KIỂM SOÁT" in direct.get("ket_luan", ""),
          direct.get("ket_luan", ""))
    check("tổng quyền lợi kinh tế cộng cả đường trực tiếp lẫn gián tiếp",
          direct.get("a_nam_b_tong_uoc_tinh_pct", 0) > 45.0,
          str(direct.get("a_nam_b_tong_uoc_tinh_pct")))
    check("tổng ước tính đi kèm lời nói rõ nó là ước tính",
          "ước tính" in direct.get("luu_y_tong", ""))
    check("chiều ngược lại đúng là rỗng (Mộc Châu không nắm Vinamilk)",
          not direct.get("b_nam_a"), str(direct.get("b_nam_a")))


# ======================================================================================
# NHÓM 6 — Gợi ý đầu tư: vĩ mô và bộ chấm điểm (hàm thuần, không cần dịch vụ)
# ======================================================================================

def _fake_company(years, sector="Technology", ticker="TEST.VN"):
    return {"ticker": ticker, "name": "Doanh nghiệp thử", "sector": sector, "years": years}


def _year(fy, rev, ni, eq=1000.0, ta=2000.0, tl=1000.0, cash=200.0, op=None, ocf=None):
    return {"fiscal_year": fy, "revenue": rev, "net_income": ni, "stockholders_equity": eq,
            "total_assets": ta, "total_liabilities": tl, "cash_and_equivalents": cash,
            "operating_income": op if op is not None else ni * 1.25,
            "operating_cash_flow": ocf, "currency": "VND"}


def _ctx(macro_ok=True, global_ok=True):
    return {
        "sector": "Technology", "by_year": {},
        "macro": ({"status": "ok", "diem": 60.0} if macro_ok
                  else {"status": "khong_du_du_lieu", "ly_do": "thử"}),
        "global": ({"status": "ok", "diem": 55.0} if global_ok
                   else {"status": "qua_it_doanh_nghiep", "ly_do": "thử"}),
    }


def group_6() -> None:
    from datetime import date
    from src.agent import advisor, macro

    print("\n" + "=" * 78)
    print("NHÓM 6 — Gợi ý đầu tư: vĩ mô và bộ chấm điểm")
    print("=" * 78)

    today = date(2026, 10, 1)

    # --- Vĩ mô: lãi suất đo bằng ĐIỂM PHẦN TRĂM, không phải phần trăm thay đổi ---
    obs = [{"date": "2026-09-30", "value": 4.0}, {"date": "2026-03-01", "value": 3.0}]
    sig = macro.signal("DFF", obs, today=today)
    check("lãi suất 3% → 4% là tăng 1 điểm phần trăm, KHÔNG phải tăng 33%",
          sig["status"] == "ok" and abs(sig["thay_doi"] - 1.0) < 1e-9, str(sig))

    obs = [{"date": "2026-09-29", "value": 115.0}, {"date": "2026-03-01", "value": 100.0}]
    sig = macro.signal("DCOILBRENTEU", obs, today=today)
    check("giá dầu tăng 15% cho tín hiệu 0,5 (thang 30%)",
          sig["status"] == "ok" and abs(sig["tin_hieu"] - 0.5) < 1e-9, str(sig))

    obs = [{"date": "2026-09-29", "value": 200.0}, {"date": "2026-03-01", "value": 100.0}]
    sig = macro.signal("DCOILBRENTEU", obs, today=today)
    check("cú sốc giá dầu 100% bị KẸP ở tín hiệu 1, không vượt",
          sig["tin_hieu"] == 1.0, str(sig.get("tin_hieu")))

    obs = [{"date": "2026-06-01", "value": 4.0}, {"date": "2025-12-01", "value": 3.0}]
    sig = macro.signal("DFF", obs, today=today)
    check("chuỗi ngày đã quá hạn tuổi bị loại chứ không dùng như số mới",
          sig["status"] == "qua_cu", str(sig))

    # ⚠️ "Không biết" KHÁC "trung tính": không có key thì KHÔNG được ra 50 điểm.
    no_key = macro.sector_score("Real Estate", data={"status": "no_key", "series": {}})
    check("không có API key thì nhóm vĩ mô KHÔNG có điểm (không giả làm 50)",
          no_key["status"] != "ok" and "diem" not in no_key, str(no_key))
    stale = macro.sector_score("Real Estate", today=today, data={"status": "ok", "series": {
        "DFF": [{"date": "2025-01-01", "value": 4.0}],
        "DGS10": [{"date": "2025-01-01", "value": 4.0}]}})
    check("mọi chỉ số đều cũ thì nhóm vĩ mô KHÔNG có điểm",
          stale["status"] != "ok" and "diem" not in stale, str(stale.get("status")))

    rising = {"status": "ok", "series": {
        "DFF": [{"date": "2026-09-30", "value": 5.0}, {"date": "2026-03-01", "value": 4.0}],
        "DGS10": [{"date": "2026-09-30", "value": 5.0}, {"date": "2026-03-01", "value": 4.0}]}}
    re_score = macro.sector_score("Real Estate", data=rising, today=today)
    check("lãi suất tăng thì bất động sản dưới 50 điểm (bất lợi)",
          re_score["status"] == "ok" and re_score["diem"] < 50, str(re_score.get("diem")))
    check("kết quả vĩ mô nói rõ KHÔNG gồm vĩ mô Việt Nam",
          "KHÔNG gồm" in re_score.get("pham_vi", ""))

    # --- Bộ chấm điểm ---
    strong = [_year(2021 + i, 1000.0 * 1.2 ** i, 150.0 * 1.25 ** i, eq=800.0 + 100 * i,
                    ocf=200.0 * 1.25 ** i) for i in range(5)]
    r = advisor.score_company(_fake_company(strong), _ctx())
    check("doanh nghiệp tăng trưởng mạnh, lãi đều được 'Nên mua'",
          r["muc"] == "Nên mua", f"{r['muc']} {r['diem_tong']}")

    # Chốt chặn: điểm cao nhưng năm gần nhất LỖ thì không bao giờ 'Nên mua'
    losing = strong[:-1] + [_year(2025, 2100.0, -50.0, eq=1200.0, ocf=100.0)]
    ctx_hot = _ctx()
    ctx_hot["macro"]["diem"] = 100.0
    ctx_hot["global"]["diem"] = 100.0
    r = advisor.score_company(_fake_company(losing), ctx_hot)
    check("đang lỗ năm gần nhất thì KHÔNG BAO GIỜ được 'Nên mua'",
          r["muc"] != "Nên mua", f"{r['muc']} {r['diem_tong']}")

    # ⚠️ Vĩ mô và doanh nghiệp Mỹ cùng ngành là BỐI CẢNH, không tính vào điểm. Hai nhóm này
    # giống hệt nhau cho mọi doanh nghiệp trong một ngành — tính vào điểm thì một đợt FRED
    # cập nhật đẩy cả ngành qua ngưỡng mà không doanh nghiệp nào thay đổi gì (đo thật: ngân
    # hàng "Nên mua" từ 7 lên 10 khi điểm vĩ mô +20).
    cold, hot = _ctx(), _ctx()
    cold["macro"]["diem"] = cold["global"]["diem"] = 0.0
    hot["macro"]["diem"] = hot["global"]["diem"] = 100.0
    r_cold = advisor.score_company(_fake_company(strong), cold)
    r_hot = advisor.score_company(_fake_company(strong), hot)
    check("vĩ mô / ngành Mỹ từ 0 lên 100: điểm tổng và mức KHÔNG đổi",
          r_cold["diem_tong"] == r_hot["diem_tong"] and r_cold["muc"] == r_hot["muc"],
          f"{r_cold['diem_tong']} {r_cold['muc']} / {r_hot['diem_tong']} {r_hot['muc']}")
    check("bối cảnh ngành vẫn hiển thị, kèm đánh giá bằng lời",
          r_hot["boi_canh"]["vi_mo"]["danh_gia"] == "thuận lợi"
          and r_cold["boi_canh"]["vi_mo"]["danh_gia"] == "bất lợi"
          and "vi_mo" not in r_hot["nhom"])

    # Nhóm thiếu dữ liệu bị LOẠI, KHÔNG được tính như 50 trung tính
    r = advisor.score_company(_fake_company(strong), _ctx(macro_ok=False, global_ok=False))
    check("thiếu bối cảnh ngành thì nói rõ là không có, không giả làm trung tính",
          r["boi_canh"]["vi_mo"]["status"] != "ok" and r["boi_canh"]["vi_mo"]["diem"] is None)
    expected = sum(g["diem"] * advisor.WEIGHTS[k] for k, g in r["nhom"].items()
                   if g["status"] == "ok") / sum(advisor.WEIGHTS[k] for k, g in r["nhom"].items()
                                                  if g["status"] == "ok")
    check("điểm tổng là trung bình CHỈ trên các nhóm tính được",
          abs(r["diem_tong"] - round(expected, 1)) < 0.11, f"{r['diem_tong']} vs {expected}")

    # Quá ít dữ liệu: không xếp mức
    two_years = strong[-2:]
    r = advisor.score_company(_fake_company(two_years), _ctx(macro_ok=False, global_ok=False))
    check("dưới ngưỡng độ phủ thì KHÔNG xếp mức nào", r["muc"] is None and
          r["status"] == "khong_xep_muc", f"{r['muc']} phủ {r['do_phu_trong_so']}%")

    old = [_year(2016 + i, 1000.0 * 1.2 ** i, 150.0 * 1.25 ** i) for i in range(5)]
    r = advisor.score_company(_fake_company(old), _ctx())
    check("số liệu quá cũ thì KHÔNG xếp mức", r["muc"] is None, str(r["ly_do_khong_xep_muc"]))

    # Ngân hàng: nhóm chất lượng lợi nhuận bị loại THEO THIẾT KẾ (đo được VCB −1,16 → 3,30)
    r = advisor.score_company(_fake_company(strong, sector="Banks"), _ctx())
    check("ngân hàng không chấm nhóm chất lượng lợi nhuận",
          "chat_luong_ln" not in r["nhom"], str(list(r["nhom"])))
    check("nhóm bị loại theo thiết kế KHÔNG làm giảm độ phủ của ngân hàng",
          r["do_phu_trong_so"] == 100.0, str(r["do_phu_trong_so"]))

    # Ngưỡng mức
    level = lambda s: next(name for floor, name in advisor.LEVELS if s >= floor)  # noqa: E731
    check("ngưỡng: 70 là Nên mua, 69,9 là Theo dõi, 44,9 là Tránh",
          level(70.0) == "Nên mua" and level(69.9) == "Theo dõi" and level(44.9) == "Tránh")

    check("câu cảnh báo chứa đúng ý người dùng yêu cầu",
          "do AI đưa ra" in advisor.DISCLAIMER and "cân nhắc kỹ" in advisor.DISCLAIMER
          and "KHÔNG dựa trên giá" in advisor.DISCLAIMER)
    check("tên ngành tiếng Việt được hiểu", advisor.normalize_sector("ngân hàng") == "Banks"
          and advisor.normalize_sector("Bất động sản") == "Real Estate"
          and advisor.normalize_sector("không có ngành này") is None)

    # Doanh nghiệp quá nhỏ: hỏi riêng một mã cũng KHÔNG gắn mức — cùng luật với chế độ
    # xếp hạng ngành. Điểm từng nhóm vẫn giữ để người đọc tham khảo.
    tiny = advisor._apply_size_floor({"status": "ok", "muc": "Nên mua", "diem_tong": 82.0,
                                      "doanh_thu_gan_nhat": 120e9, "ly_do_khong_xep_muc": [],
                                      "nhom": {"tang_truong": {"diem": 90}}})
    check("doanh nghiệp dưới 500 tỷ: không gắn mức, nêu rõ lý do quy mô",
          tiny["muc"] is None and tiny["status"] == "khong_xep_muc"
          and any("dưới ngưỡng" in x for x in tiny["ly_do_khong_xep_muc"]))
    check("doanh nghiệp dưới 500 tỷ: điểm từng nhóm vẫn giữ để tham khảo",
          tiny["diem_tong"] == 82.0 and tiny["nhom"])
    big = advisor._apply_size_floor({"status": "ok", "muc": "Nên mua",
                                     "doanh_thu_gan_nhat": 70e12})
    check("doanh nghiệp đủ quy mô: giữ nguyên mức", big["muc"] == "Nên mua")


# ======================================================================================
# NHÓM 7 — Gợi ý đầu tư chạy thật (cần Neo4j)
# ======================================================================================

def group_7() -> None:
    from src.agent import advisor

    print("\n" + "=" * 78)
    print("NHÓM 7 — Gợi ý đầu tư chạy thật")
    print("=" * 78)
    try:
        one = advisor.assess("FPT")
    except Exception as exc:  # noqa: BLE001
        print(f"  BỎ QUA — không kết nối được cơ sở dữ liệu: {str(exc)[:80]}")
        return
    # ⚠️ Cơ sở dữ liệu chết thường KHÔNG ném ngoại lệ: lớp phân giải tên biến nó thành
    # trạng thái `backend_unavailable` (để agent nói "sự cố" chứ không nói "không có dữ
    # liệu"). Chỉ bắt ngoại lệ thì nhóm này báo SAI thay vì BỎ QUA — đo được khi trỏ cấu
    # hình sang cổng không tồn tại.
    if one.get("status") == "backend_unavailable":
        print("  BỎ QUA — cơ sở dữ liệu không truy cập được (backend_unavailable)")
        return

    check("FPT được chấm điểm", one.get("status") == "ok", str(one.get("status")))
    check("kết quả MỘT MÃ luôn mang câu cảnh báo", one.get("canh_bao") == advisor.DISCLAIMER)

    # ⚠️ Cùng một doanh nghiệp, hai chế độ, phải ra CÙNG một điểm. Không thì người dùng
    # thấy "Nên mua" khi hỏi riêng và "Theo dõi" trong danh sách.
    many = advisor.suggest("Technology", top=100)
    in_list = [d for d in many.get("danh_sach", []) if d["ticker"] == "FPT.VN"]
    check("chế độ một mã và chế độ danh sách cho CÙNG điểm và CÙNG mức",
          bool(in_list) and in_list[0]["diem_tong"] == one.get("diem_tong")
          and in_list[0]["muc"] == one.get("muc"),
          f"một mã {one.get('diem_tong')} {one.get('muc')} / danh sách "
          f"{in_list[0]['diem_tong'] if in_list else '-'}")
    check("kết quả DANH SÁCH luôn mang câu cảnh báo", many.get("canh_bao") == advisor.DISCLAIMER)

    us = advisor.assess("NVDA")
    check("doanh nghiệp Mỹ KHÔNG được xếp mức",
          us.get("status") == "chi_ho_tro_viet_nam" and not us.get("muc"), str(us.get("status")))
    check("kể cả khi từ chối vẫn mang câu cảnh báo", us.get("canh_bao") == advisor.DISCLAIMER)

    amb = advisor.assess("ACB")
    check("mã trùng hai sàn vẫn phải hỏi lại, không tự chọn để chấm điểm",
          amb.get("status") == "ambiguous", str(amb.get("status")))

    bad = advisor.suggest("ngành không tồn tại")
    check("ngành không hiểu được thì liệt kê ngành có sẵn thay vì đoán",
          bad.get("status") == "khong_ro_nganh" and bool(bad.get("cac_nganh")))

    # --- Định giá tham khảo trên dữ liệu thật (cần đã chạy bước 26) ---
    v = one.get("dinh_gia") or {}
    if v.get("status") != "ok":
        print(f"  BỎ QUA phần định giá — {v.get('ly_do', 'chưa có vốn hóa')}")
        return
    from src.agent.tools import graph
    row = graph().run(
        """MATCH (c:Company {ticker: 'FPT.VN'})-[:HAS_FINANCIALS]->(f:FinancialYear)
           RETURN c.market_cap AS cap, f.fiscal_year AS fy, f.net_income AS ni,
                  f.stockholders_equity AS eq ORDER BY f.fiscal_year DESC LIMIT 1""")[0]
    check("chạy thật: P/E của FPT = vốn hóa / lợi nhuận năm gần nhất trong đồ thị",
          abs(v["pe"] - row["cap"] / row["ni"]) < 0.01 and v["nam_tai_chinh"] == row["fy"],
          f"{v['pe']} vs {row['cap'] / row['ni']:.2f}")
    check("chạy thật: P/B của FPT = vốn hóa / vốn chủ năm gần nhất",
          abs(v["pb"] - row["cap"] / row["eq"]) < 0.01)
    check("chạy thật: năm của P/E trùng năm số liệu của phần chấm điểm",
          v["nam_tai_chinh"] == one.get("nam_so_lieu"))
    check("chạy thật: kết quả ghi ngày vốn hóa và nói rõ không tính điểm",
          bool(v.get("von_hoa_ngay")) and "KHÔNG tính vào điểm" in v.get("ghi_chu", ""))
    check("chạy thật: P/E trong danh sách ngành trùng P/E khi hỏi riêng",
          bool(in_list) and in_list[0].get("pe") == v["pe"],
          f"{in_list[0].get('pe') if in_list else '-'} vs {v['pe']}")
    check("chạy thật: danh sách ngành có ngày vốn hóa và trung vị P/E",
          (many.get("dinh_gia_nganh") or {}).get("status") == "ok"
          and many["dinh_gia_nganh"].get("pe_trung_vi_nganh") is not None)
    check("chạy thật: phần CHƯA xét nói định giá chỉ để tham khảo",
          "KHÔNG tính vào điểm" in one["chua_xet"][0], one["chua_xet"][0][:120])
    import json as _json
    check("chạy thật: toàn bộ kết quả gợi ý không chứa cụm 'giá mục tiêu'",
          "giá mục tiêu" not in _json.dumps([one, many], ensure_ascii=False).lower())


# ======================================================================================
# NHÓM 8 — Định giá tham khảo và kỳ số liệu (hàm thuần, không cần dịch vụ)
# ======================================================================================

def group_8() -> None:
    import datetime as dt
    import importlib.util
    from src.agent import advisor

    print("\n" + "=" * 78)
    print("NHÓM 8 — Định giá tham khảo (P/E, P/B): hiển thị, KHÔNG tính điểm")
    print("=" * 78)

    today = dt.date.today().isoformat()
    old = (dt.date.today() - dt.timedelta(days=advisor.MAX_MCAP_AGE_DAYS + 3)).isoformat()
    strong = [_year(2021 + i, 1000.0 * 1.2 ** i, 150.0 * 1.25 ** i, eq=800.0 + 100 * i,
                    ocf=200.0 * 1.25 ** i) for i in range(5)]
    last = strong[-1]

    def priced(cap, asof=today, years=strong, ticker="TEST.VN"):
        c = _fake_company(years, ticker=ticker)
        c.update({"market_cap": cap, "market_cap_asof": asof})
        return c

    m = advisor._multiples(priced(last["net_income"] * 12.0))
    check("P/E = vốn hóa / lợi nhuận năm gần nhất", m.get("pe") == 12.0, str(m))
    check("P/B = vốn hóa / vốn chủ năm gần nhất",
          m.get("pb") == round(last["net_income"] * 12.0 / last["stockholders_equity"], 2))
    check("ghi kèm năm tài chính của mẫu số", m.get("nam_tai_chinh") == last["fiscal_year"])

    check("không có vốn hóa thì nói thiếu, không ra P/E",
          "pe" not in advisor._multiples(_fake_company(strong))
          and "ly_do" in advisor._multiples(_fake_company(strong)))
    for bad in (0, -5.0, None, "1000"):
        check(f"vốn hóa {bad!r} là KHÔNG BIẾT, không phải bằng 0",
              "pe" not in advisor._multiples(priced(bad)))
    stale = advisor._multiples(priced(1e6, asof=old))
    check(f"vốn hóa quá {advisor.MAX_MCAP_AGE_DAYS} ngày tuổi thì không tính P/E",
          "pe" not in stale and "ngày" in stale.get("ly_do", ""), str(stale))
    check("ngày vốn hóa hỏng thì nói rõ, không ném lỗi",
          "ly_do" in advisor._multiples(priced(1e6, asof="26/10/2026")))

    losing = strong[:-1] + [_year(2025, 2100.0, -50.0, eq=1200.0)]
    m = advisor._multiples(priced(1e6, years=losing))
    check("đang lỗ thì KHÔNG có P/E (P/E âm vô nghĩa), vẫn có P/B",
          "pe" not in m and m.get("pe_ly_do") and m.get("pb") is not None, str(m))
    neg_eq = strong[:-1] + [_year(2025, 2100.0, 50.0, eq=-10.0)]
    m = advisor._multiples(priced(1e6, years=neg_eq))
    check("vốn chủ âm thì KHÔNG có P/B", "pb" not in m and m.get("pb_ly_do"), str(m))

    ctx = _ctx()
    ctx["pe_pool"] = [8.0, 9.0, 10.0, 11.0, 12.0]          # trung vị 10
    for pe, want in ((13.0, "cao hơn trung vị ngành"), (7.0, "thấp hơn trung vị ngành"),
                     (11.0, "gần trung vị ngành"), (8.5, "gần trung vị ngành")):
        v = advisor._valuation(priced(last["net_income"] * pe), ctx)
        check(f"P/E {pe:g} so với trung vị 10 → '{want}'", v.get("so_voi_nganh") == want,
              str(v.get("so_voi_nganh")))
    check("không dùng chữ 'rẻ / đắt' — đó là nhận định, không phải dữ kiện",
          all(w not in str(advisor._valuation(priced(last["net_income"] * pe), ctx))
              for pe in (3.0, 30.0) for w in ("rẻ", "đắt")))
    thin = _ctx()
    thin["pe_pool"] = [8.0, 9.0, 10.0]
    v = advisor._valuation(priced(last["net_income"] * 12.0), thin)
    check(f"dưới {advisor.MIN_SECTOR_PEERS} DN có P/E thì không so trung vị",
          v["status"] == "ok" and "pe_trung_vi_nganh" not in v and "so_voi_nganh" not in v)
    v = advisor._valuation(priced(last["net_income"] * 12.0), _ctx())
    check("ctx kiểu cũ (không có pe_pool) vẫn chạy", v["status"] == "ok" and v["pe"] == 12.0)

    # ⚠️ Tính chất quan trọng nhất: định giá KHÔNG BAO GIỜ đổi điểm hay mức.
    base = advisor.score_company(_fake_company(strong), ctx)
    for cap in (1.0, last["net_income"] * 5, last["net_income"] * 500):
        r = advisor.score_company(priced(cap), ctx)
        check(f"vốn hóa {cap:,.0f}: điểm, mức, điểm từng nhóm KHÔNG đổi",
              r["diem_tong"] == base["diem_tong"] and r["muc"] == base["muc"]
              and r["nhom"] == base["nhom"] and r["boi_canh"] == base["boi_canh"])
    check("định giá nằm ở khóa riêng, không lẫn vào `boi_canh` hay `nhom`",
          "dinh_gia" not in base["boi_canh"] and "dinh_gia" not in base["nhom"]
          and "dinh_gia" in base)

    this_year = dt.date.today().year
    fresh = [_year(this_year - 2 + i, 1000.0, 100.0) for i in range(2)]
    ancient = [_year(2010 + i, 1000.0, 100.0) for i in range(2)]
    companies = {f"F{i}": priced(1000.0 * (i + 5), years=fresh, ticker=f"F{i}") for i in range(5)}
    companies["OLD"] = priced(1e9, years=ancient, ticker="OLD")
    companies["LOSS"] = priced(1e9, years=[_year(this_year - 1, 1000.0, -5.0)], ticker="LOSS")
    # build_context gọi FRED/Neo4j cho vĩ mô và ngành Mỹ — chỉ thử phần trung vị P/E.
    real_macro, real_global = advisor.macro.sector_score, advisor.global_industry.score
    advisor.macro.sector_score = lambda s: {"status": "ok", "diem": 50.0}
    advisor.global_industry.score = lambda s: {"status": "ok", "diem": 50.0}
    try:
        pool = advisor.build_context("Technology", companies)["pe_pool"]
    finally:
        advisor.macro.sector_score, advisor.global_industry.score = real_macro, real_global
    check("trung vị P/E ngành bỏ DN số liệu quá cũ và DN đang lỗ",
          sorted(pool) == [50.0, 60.0, 70.0, 80.0, 90.0], str(pool))

    check("câu cảnh báo nói rõ điểm CHƯA được kiểm chứng",
          "CHƯA được kiểm chứng" in advisor.DISCLAIMER)
    check("câu cảnh báo nói định giá chỉ là tham khảo, mức không dựa trên giá",
          "P/E, P/B" in advisor.DISCLAIMER and "KHÔNG dựa trên giá" in advisor.DISCLAIMER)
    ok = advisor._not_considered({"dinh_gia": {"status": "ok", "von_hoa_ngay": today}})
    miss = advisor._not_considered({"dinh_gia": {"status": "thieu_du_lieu", "ly_do": "chưa có vốn hóa"}})
    check("phần CHƯA xét: có định giá thì nêu ngày và 'không tính điểm'",
          today in ok[0] and "KHÔNG tính vào điểm" in ok[0])
    check("phần CHƯA xét: thiếu định giá thì nêu lý do", "chưa có vốn hóa" in miss[0])
    check("phần CHƯA xét ở chế độ danh sách vẫn nói định giá không tính điểm",
          "KHÔNG tính vào điểm" in advisor._not_considered()[0])
    # Mô hình chép dòng này vào câu trả lời; cụm "giá mục tiêu" khiến bộ dò dự báo giá của
    # guardrail bắt nhầm một lời từ chối đúng (đo thật 2/5 lần). Không được quay lại.
    check("kết quả công cụ không chứa cụm 'giá mục tiêu' (bộ dò dự báo giá sẽ bắt nhầm)",
          all("giá mục tiêu" not in line.lower() for line in ok + miss + advisor._not_considered()))

    # --- Bước 26: chỉ ghi vốn hóa là số dương ---
    spec = importlib.util.spec_from_file_location(
        "load_cap", ROOT / "scripts" / "26_load_vietnam_market_cap.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    rows = mod.market_cap_rows([{"symbol": "FPT", "market_cap": 1.5e14},
                                {"symbol": "ZERO", "market_cap": 0},
                                {"symbol": "NEG", "market_cap": -1.0},
                                {"symbol": "NONE", "market_cap": None},
                                {"symbol": "STR", "market_cap": "1e14"},
                                {"symbol": "BOOL", "market_cap": True}], "2026-10-26")
    check("bước 26: chỉ mã có vốn hóa dương được ghi, mã gắn đuôi .VN",
          rows == [{"ticker": "FPT.VN", "market_cap": 1.5e14, "asof": "2026-10-26"}], str(rows))

    spec = importlib.util.spec_from_file_location("refresh", ROOT / "scripts" / "18_refresh.py")
    refresh = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(refresh)
    step = refresh.STEP_BY_NAME.get("vn_market_cap", {})
    check("lịch cập nhật lấy vốn hóa mỗi ngày (P/E không dùng vốn hóa quá 7 ngày)",
          step.get("every_days") == 1
          and (ROOT / step["cmds"][0][0]).exists() and "--apply" in step["cmds"][0])
    check("các bước cập nhật cũ giữ nguyên",
          [s["name"] for s in refresh.STEPS if s["name"] != "vn_market_cap"]
          == ["vn_metrics", "vn_shareholders", "vn_profiles", "vn_reports", "sec_filings",
              "us_sectors"])

    # --- Số tiền VND kèm bản đọc được; số gốc giữ nguyên ---
    check("bản đọc được của số VND", advisor._vnd_text(107486475936000.0) == "107.486,48 tỷ đồng"
          and advisor._vnd_text(-52600000000.0) == "-52,60 tỷ đồng"
          and advisor._vnd_text(None) is None and advisor._vnd_text("x") is None)
    loss = strong[:-1] + [_year(2025, 2100e9, -50e9, eq=1200e9, ta=2400e9)]
    r = advisor.score_company(priced(1e12, years=loss), ctx)
    item = next(i for i in r["nhom"]["tang_truong"]["chi_tieu"] if "năm gần nhất" in i["ten"])
    check("chỉ tiêu mang số tiền (lỗ năm gần nhất) có bản đọc được, số gốc giữ nguyên",
          item["gia_tri"] == -50e9 and item.get("hien_thi") == "-50,00 tỷ đồng")
    check("doanh thu gần nhất: số gốc giữ nguyên, kèm bản đọc được",
          r["doanh_thu_gan_nhat"] == 2100e9 and r["doanh_thu_gan_nhat_hien_thi"] == "2.100,00 tỷ đồng")
    check("vốn hóa: số gốc giữ nguyên, kèm bản đọc được",
          r["dinh_gia"]["von_hoa"] == 1e12 and r["dinh_gia"]["von_hoa_hien_thi"] == "1.000,00 tỷ đồng")
    usd = [dict(y, currency="USD") for y in strong]
    check("số không phải VND thì không gắn 'tỷ đồng'",
          advisor.score_company(_fake_company(usd), ctx)["doanh_thu_gan_nhat_hien_thi"] is None)
    ratio_items = [i for g in r["nhom"].values() for i in g.get("chi_tieu", [])
                   if "hien_thi" in i and "năm gần nhất" not in i["ten"]]
    check("chỉ tiêu tỷ lệ (ROE, CAGR…) KHÔNG có bản đọc tiền", not ratio_items, str(ratio_items))
    # Lớp đối chiếu số so với SỐ GỐC — bản đọc được phải khớp nó.
    from src.agent.verify import check_answer
    obs = [{"tool": "investment_suggestion", "args": {"company": "TEST"}, "result": r}]
    ok = check_answer(f"Vốn hóa {r['dinh_gia']['von_hoa_hien_thi']}, doanh thu "
                      f"{r['doanh_thu_gan_nhat_hien_thi']}.", obs, "")
    check("chép bản đọc được vào câu trả lời: lớp đối chiếu số xác nhận có nguồn", ok["ok"],
          str(ok.get("unverified")))


# ======================================================================================
# NHÓM 9 — Số liệu XBRL khai sai bậc (×1.000) giữa hai mã (hàm thuần + dữ liệu thật)
# ======================================================================================

def _xbrl(tags: dict) -> dict:
    """Dựng companyfacts tối giản: {mã: {năm: (giá trị, accn)}}, hồ sơ 10-K cả năm."""
    def rec(fy, val, accn, flow=True):
        r = {"end": f"{fy}-12-31", "val": val, "fy": fy, "fp": "FY", "form": "10-K",
             "accn": accn, "filed": f"{fy + 1}-03-01"}
        if flow:
            r["start"] = f"{fy}-01-01"
        return r
    gaap = {}
    for tag, by_year in tags.items():
        flow = tag != "Assets"
        gaap[tag] = {"units": {"USD": [rec(fy, v, f"000-{fy}", flow) for fy, v in by_year.items()]}}
    return {"entityName": "Thử", "facts": {"us-gaap": gaap}}


def group_9() -> None:
    from src.ingest import xbrl

    print("\n" + "=" * 78)
    print("NHÓM 9 — XBRL: hai mã của cùng một con số lệch đúng 1.000 lần")
    print("=" * 78)

    def values(data, metric):
        return {f.fiscal_year: f.value for f in xbrl.extract_facts_from_data(data, "T")
                if f.metric == metric}

    assets = {2023: 128e6, 2024: 73e6, 2025: 78e6}
    tigo = _xbrl({"RevenueFromContractWithCustomerExcludingAssessedTax":
                  {2024: 54014e6, 2025: 103536e6},
                  "Revenues": {2024: 54014e3, 2025: 103536e3}, "Assets": assets})
    check("Tigo: mã ưu tiên khai thừa 1.000 lần → chọn mã cùng cỡ tổng tài sản",
          values(tigo, "revenue") == {2024: 54014e3, 2025: 103536e3}, str(values(tigo, "revenue")))
    under = _xbrl({"Revenues": {2024: 29403.0}, "SalesRevenueNet": {2024: 29403004.0},
                   "Assets": {2023: 25e6, 2024: 26e6}})
    check("khai THIẾU ba số 0 ở mã ưu tiên → chọn số đầy đủ",
          values(under, "revenue") == {2024: 29403004.0})
    bad_anchor = _xbrl({"NetIncomeLoss": {2022: -183000.0}, "ProfitLoss": {2022: -183.0},
                        "Assets": {2021: 70000.0, 2022: 25.0, 2023: 137000.0}})
    check("FCCC: chính tổng tài sản năm đó sai bậc → KHÔNG sửa (không đoán theo mốc sai)",
          values(bad_anchor, "net_income") == {2022: -183000.0})
    lone = _xbrl({"RevenueFromContractWithCustomerExcludingAssessedTax": {2025: 103536e6},
                  "Revenues": {2025: 103536e3}, "Assets": {2025: 78e6}})
    check("chỉ có MỘT năm tổng tài sản (không kiểm được mốc) → không sửa",
          values(lone, "revenue") == {2025: 103536e6})
    # Giá trị ngược dấu lại GẦN tổng tài sản hơn — chỉ chốt "cùng dấu" mới chặn được.
    flip = _xbrl({"NetIncomeLoss": {2022: -16281.0}, "ProfitLoss": {2022: 16281000.0},
                  "Assets": {2021: 12e6, 2022: 12.5e6, 2023: 8e6}})
    check("AppTech: mã thay thế NGƯỢC DẤU → không bao giờ lật lỗ thành lãi",
          values(flip, "net_income") == {2022: -16281.0}, str(values(flip, "net_income")))
    double = _xbrl({"RevenueFromContractWithCustomerExcludingAssessedTax": {2024: 200e6},
                    "Revenues": {2024: 100e6}, "Assets": {2023: 90e6, 2024: 95e6}})
    check("hai mã lệch 2 lần (không phải 1.000) → giữ mã ưu tiên như cũ",
          values(double, "revenue") == {2024: 200e6})
    switch = _xbrl({"RevenueFromContractWithCustomerExcludingAssessedTax": {2021: 26e9, 2022: 27e9},
                    "Revenues": {2023: 61e9, 2024: 130e9},
                    "Assets": {2021: 44e9, 2022: 41e9, 2023: 65e9, 2024: 111e9}})
    check("đổi mã giữa chừng (NVIDIA) không có xung đột → giữ nguyên như cũ",
          values(switch, "revenue") == {2021: 26e9, 2022: 27e9, 2023: 61e9, 2024: 130e9})
    eps = _xbrl({"EarningsPerShareDiluted": {2024: 2.94}, "Assets": {2023: 1e9, 2024: 1e9}})
    eps["facts"]["us-gaap"]["EarningsPerShareDiluted"]["units"] = {
        "USD/shares": eps["facts"]["us-gaap"]["EarningsPerShareDiluted"]["units"]["USD"]}
    check("EPS không bị đụng", values(eps, "eps_diluted") == {2024: 2.94})

    # Dữ liệu thật: tệp của Tigo trong companyfacts.zip, và giá trị đã ghi trong đồ thị.
    import json as _json
    import zipfile
    zpath = ROOT / "data" / "raw" / "companyfacts.zip"
    if zpath.exists():
        with zipfile.ZipFile(zpath) as z:
            real = _json.loads(z.read("CIK0001855447.json"))
        rev = values(real, "revenue")
        check("dữ liệu thật Tigo: doanh thu FY2025 = 103,54 triệu USD (không phải tỷ)",
              rev.get(2025) == 103536000.0, str(rev.get(2025)))
    try:
        from src.agent.tools import graph
        rows = {r["k"]: r["v"] for r in graph().run(
            "MATCH (f:FinancialYear) WHERE f.key IN ['TYGO|2025','INVE|2022','JAGX|2021','SND|2016'] "
            "RETURN f.key AS k, coalesce(f.revenue, 0) + 0 AS v, f.net_income AS ni")}
        ni = {r["k"]: r["ni"] for r in graph().run(
            "MATCH (f:FinancialYear) WHERE f.key IN ['INVE|2022','JAGX|2021'] "
            "RETURN f.key AS k, f.net_income AS ni")}
    except Exception as exc:  # noqa: BLE001
        print(f"  BỎ QUA phần đồ thị — {str(exc)[:80]}")
        return
    check("đồ thị: TYGO 2025 doanh thu 103,54 triệu, SND 2016 doanh thu 59,23 triệu",
          rows.get("TYGO|2025") == 103536000.0 and rows.get("SND|2016") == 59231000.0, str(rows))
    check("đồ thị: lợi nhuận INVE 2022 = −392 nghìn, JAGX 2021 = −52,6 triệu",
          ni.get("INVE|2022") == -392000.0 and ni.get("JAGX|2021") == -52600000.0, str(ni))


# ======================================================================================
# NHÓM 10 — Đọc báo cáo năm mẫu 40-F (hàm thuần, HTML tự dựng; bản thật nếu đã có trên máy)
# ======================================================================================

def _para(text: str, n: int = 60) -> str:
    return "\n\n".join(f"{text} {i}." for i in range(n))


def group_10() -> None:
    import tempfile
    from types import SimpleNamespace
    from src.ingest import form40f as f
    from src.ingest import on_demand as od

    print("\n" + "=" * 78)
    print("NHÓM 10 — Báo cáo năm mẫu 40-F")
    print("=" * 78)

    filler = _para("The company operates mines and pays attention to long sentences here", 300)
    long_text = lambda head: head + "\n\n" + filler  # noqa: E731

    # --- Phân loại ---
    check("tệp ngắn (chứng nhận, đồng thuận kiểm toán) → bỏ qua", f.classify("ngắn") == "other")
    cover = long_text("FORM 40-F. Exhibits: Annual Information Form; Management's Discussion and Analysis")
    check("tờ bìa dài nhắc tên phụ lục, là tệp chính → không phải nội dung",
          f.classify(cover, primary=True) == "other")
    gom = long_text("Annual Information Form\n\n" + "See the annual information form. " * 25)
    check("AIF gộp trong tệp chính (CNQ) → vẫn đọc", f.classify(gom, primary=True) == "aif")
    check("cụm nhắc ĐẦU TIÊN là tên tài liệu: AIF có nhắc báo cáo tài chính → AIF",
          f.classify(long_text("EX-1 ANNUAL INFORMATION FORM. See consolidated financial statements.")) == "aif")
    check("MD&A đầu tệp có nhắc Form 40-F và AIF → MD&A", f.classify(long_text(
        "Management's Discussion and Analysis. Refer to our Form 40-F and annual information form.")) == "mda")
    check("báo cáo tài chính mở đầu bằng trách nhiệm ban lãnh đạo → bỏ",
          f.classify(long_text("Management's Responsibility for the statements.")) == "fs")
    check("báo cáo năm có trang bìa riêng, nhắc MD&A nhiều lần → MD&A (RY, TRI)",
          f.classify(long_text("Annual Report 2025") + "\n" + "management's discussion " * 25) == "mda")
    check("không nhận ra gì → khác", f.classify(long_text("Code of Conduct")) == "other")

    # --- Tách mục ---
    aif = ("Table of contents\n\nRisk Factors | 16\n\nDescription of the Business\n\nDirectors and Officers\n\n"
           + "DESCRIPTION OF THE BUSINESS\n\n" + _para("We operate mines", 30) + "\n\n"
           + "RISK FACTORS\n\n" + _para("Commodity prices may fall", 30) + "\n\n"
           + "Legal Proceedings\n\n" + _para("A claim was filed", 30) + "\n\n"
           + "Directors and Officers\n\n" + _para("Mr Smith is a director", 30) + "\n\n"
           + "Other Matters\n\n" + _para("Padding after the governance part to pass the drop limit", 800)
           + "\n\n" + _para("Assorted other content", 30))
    parts = f.split_document(aif, "aif")
    check("AIF: tiêu đề gán về đúng nhãn của 10-K",
          "We operate mines" in parts.get("1", "") and "Commodity prices" in parts.get("1A", "")
          and "A claim was filed" in parts.get("3", ""), str(list(parts)))
    check("dòng mục lục 'Risk Factors | 16' không phải tiêu đề, không tạo mục rỗng",
          "| 16" not in parts.get("1A", ""))
    check("phần ban lãnh đạo bị bỏ như ở 10-K", not any("Mr Smith" in v for v in parts.values()))
    check("nội dung sau phần bị bỏ không mất theo: giữ dưới nhãn chung",
          "Assorted other content" in parts.get("0", ""), str(list(parts)))
    # Các ca dưới đều bắt được khi kiểm số đoạn của 30 doanh nghiệp đã nạp thật.
    paged = ("RISKS AND UNCERTAINTIES\n\n" + _para("Cotton prices may rise", 30)
             + "\n\nManagement's Discussion and Analysis\n\n" + _para("Tariffs may change", 30))
    check("Gildan: đầu trang MD&A lặp lại không cắt cụt mục rủi ro",
          "Tariffs may change" in f.split_document(paged, "mda").get("1A", ""))
    fragments = ("Revenue grew in the year and\nabout this metric.\nand business\nthe financial condition and\n"
                 + "information about risks\n" + _para("Plain analysis text", 60))
    check("TD: mảnh câu bị ngắt dòng không thành tiêu đề",
          list(f.split_document(fragments, "mda")) == ["7"], str(list(f.split_document(fragments, "mda"))))
    check("tiêu đề ngắt giữa từ vẫn nhận ('onal Risks'), mảnh câu thì không",
          f._heading_label("onal Risks") == f.SOFT_RISK and f._heading_label("about risks") is None)
    dividend = "Dividend yield\n\n" + _para("Ratio analysis belongs to the discussion", 60)
    check("TD: 'Dividend yield' trong MD&A không làm mất phần sau",
          "Ratio analysis" in f.split_document(dividend, "mda").get("7", ""))
    sheet = _para("Early discussion", 80) + "\n\nConsolidated Balance Sheet\n\n" + _para("Assets rose on lending", 80)
    check("TD: tiểu mục 'Consolidated Balance Sheet' trong MD&A không phải báo cáo tài chính",
          "Assets rose" in f._cut_financials(sheet))
    telus = ("Audited Consolidated Financial Statements and Management's Discussion and Analysis\n\n"
             + _para("Note 7 fair value of derivative", 200)
             + "\n\nTELUS CORPORATION Management's discussion and analysis 2025\n\n"
             + _para("Subscriber growth in the year", 700))
    parts_tu = f.split_document(telus, "mda")
    check("Telus: báo cáo tài chính đứng đầu tệp bị bỏ, MD&A phía sau giữ",
          "Note 7" not in parts_tu.get("7", "") and "Subscriber growth" in parts_tu.get("7", ""))
    no_title = "Consolidated Financial Statements\n\n" + _para("Content without any MD&A heading", 800)
    check("mở đầu như báo cáo tài chính mà không có tiêu đề MD&A: giữ cả tệp, không mất trắng",
          "Content without" in f.split_document(no_title, "mda").get("7", ""))
    fortis = long_text("EX-99.3\n\nManagement Discussion and Analysis. See consolidated financial statements.")
    check("Fortis: 'Management Discussion' không có 's vẫn là MD&A", f.classify(fortis) == "mda")
    td_aif = long_text("ANNUAL INFOR\nMATION FORM. See our management's discussion.\n\nCORPORATE STRUCTURE\n\n"
                       "GENERAL DEVELOPMENT OF THE BUSINESS")
    check("TD: tên AIF bị ngắt dòng, nhận theo cấu trúc", f.classify(td_aif) == "aif")
    tu_doc = long_text("Audited Consolidated Financial Statements") + "\n" + "management's discussion " * 25
    check("Telus: tiêu đề là báo cáo tài chính nhưng nhắc MD&A nhiều lần → MD&A", f.classify(tu_doc) == "mda")

    plain = f.split_document(_para("Nothing recognisable at all", 60), "mda")
    check("MD&A không có tiêu đề nhận ra được → cả tệp về nhãn 7", list(plain) == ["7"])

    fs_mid = (_para("Annual information content first", 80) + "\n\nConsolidated Financial Statements\n\n"
              + _para("Note 12 fair value of derivative", 80) + "\n\nManagement's Discussion and Analysis\n\n"
              + _para("Revenue grew because of volumes", 80))
    cut = f._cut_financials(fs_mid)
    check("CNQ: báo cáo tài chính nằm GIỮA → cắt đúng khoảng, MD&A phía sau còn nguyên",
          "Note 12" not in cut and "Revenue grew" in cut and "Annual information content" in cut)
    fs_end = _para("Management analysis", 80) + "\n\nIndependent Auditor's Report\n\n" + _para("Audit opinion", 80)
    check("báo cáo tài chính ở cuối → cắt tới hết", "Audit opinion" not in f._cut_financials(fs_end))
    toc = "Consolidated Financial Statements\n\n" + _para("Management analysis", 80)
    check("dòng trùng tiêu đề ở phần đầu (mục lục) → KHÔNG cắt", "Management analysis" in f._cut_financials(toc))

    soft = "Financial Risks\n\n" + "\n".join("Repurchased notes under a tender offer line." for _ in range(1500))
    split = f.split_document(soft, "mda")
    check(f"tiêu đề phụ '… Risks': chỉ giữ nhãn rủi ro trong {f.SOFT_RISK_CHARS:,} ký tự, phần sau về MD&A",
          f.SOFT_RISK_CHARS <= len(split.get("1A", "")) < f.SOFT_RISK_CHARS + 100 and len(split.get("7", "")) > 1000)
    hard = "Risk Factors\n\n" + "\n".join("Commodity prices may fall sharply this year." for _ in range(1500))
    check("tiêu đề chính 'Risk Factors': không giới hạn", len(f.split_document(hard, "aif")["1A"]) > 50000)

    # --- Nhiều tệp của một hồ sơ ---
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)

        def write(name, body):
            (d / name).write_text(f"<html><body>{body}</body></html>", encoding="utf-8")
            return d / name

        def p(text):
            return "".join(f"<p>{t}</p>" for t in text.split("\n\n"))

        files = [
            write("cover.htm", "<ix:header>false FY 0000749098 P5Y</ix:header>" + p(long_text("FORM 40-F"))),
            write("ex991.htm", p("Annual Information Form\n\nRISK FACTORS\n\n" + _para("Mine closure risk text", 1000))),
            write("ex992.htm", p("Management's Discussion and Analysis\n\n" + _para("Volumes rose in the year", 1000))),
            write("ex993.htm", "<ix:header>0.0250 P5Y</ix:header>" + p("Management's Responsibility\n\n" + _para("Balance sheet note", 1000))),
            write("cert.htm", p("I certify this filing")),
        ]
        secs = f.parse_documents(files, primary="cover.htm")
        joined = " ".join(s.text for s in secs.values())
        check("kiểu ba phụ lục: có rủi ro từ AIF, MD&A từ phụ lục riêng",
              "Mine closure risk" in secs["1A"].text and "Volumes rose" in secs["7"].text)
        check("tờ bìa và báo cáo tài chính không vào kho",
              "FORM 40-F" not in joined and "Balance sheet note" not in joined)
        check("iXBRL ẩn bị bỏ, tệp gốc giữ nguyên", "0.0250" not in joined
              and "0.0250" not in f.read_clean_text(files[3]) and b"0.0250" in files[3].read_bytes())
        check("mục mang nhãn rõ là 40-F để trích dẫn", secs["1A"].title == "Risk Factors (40-F)")
        odd = f.parse_documents([write("odd.htm", p(long_text("Some unusual title")))], primary="x.htm")
        check("không nhận ra tài liệu nào: giữ tệp dài nhất dưới nhãn chung, không mất cả doanh nghiệp",
              list(odd) == ["0"] and len(odd["0"].text) > 1000)
        check("chỉ có tờ bìa → không có gì để nạp, không ném lỗi",
              f.parse_documents([files[0]], primary="cover.htm") == {})

    # --- Tải tài liệu: bỏ trang XBRL dựng sẵn ---
    ref = SimpleNamespace(ticker="TST", doc_id="TST_40F_2025", accession="0001-26-1", company_name="Thử",
                          form="40-F", fiscal_year="2025", filing_date="2026-03-01", document="main.htm",
                          url="https://x/data/1/001/main.htm", cik="1", period_end="2025-12-31")
    got = []

    class Resp:
        def __init__(self, payload=None, content=b"<p>x</p>"):
            self.payload, self.content = payload, content

        def json(self):
            return self.payload

    def fake_get(url):
        got.append(url.rsplit("/", 1)[1])
        names = ["main.htm", "ex991.htm", "R1.htm", "R23.htm", "0001-26-1-index.htm", "a.xml", "b.jpg"]
        return Resp({"directory": {"item": [{"name": n} for n in names]}}) if url.endswith("index.json") else Resp()

    real_get, real_raw, real_asdict = f._get, f.RAW_DIR, f.asdict
    with tempfile.TemporaryDirectory() as tmp:
        f._get, f.RAW_DIR, f.asdict = fake_get, Path(tmp), (lambda r: vars(r))
        try:
            paths = f.download_documents(ref)
            again = len(got)
            f.download_documents(ref)
        finally:
            f._get, f.RAW_DIR, f.asdict = real_get, real_raw, real_asdict
    check("chỉ tải tệp nội dung: bỏ R*.htm, trang chỉ mục, tệp không phải HTML",
          sorted(p.name for p in paths) == ["ex991.htm", "main.htm"], str(paths))
    check("tệp đã có thì không tải lại", got[again:] == ["index.json"], str(got[again:]))

    # --- Chọn đường nạp ---
    calls = {"list": [], "start": [], "filing": 0, "f40": 0}

    def fake_list(ticker, forms, limit):
        calls["list"].append(list(forms))
        form = fake_list.available.get(tuple(forms))
        return [SimpleNamespace(form=form, doc_id=f"{ticker}_{form}_2025")] if form else []

    class Store:
        def upsert_chunks(self, chunks):
            return len(chunks)

    saved = (od.list_filings, od.download_filing, od.process_filing, f.process_40f, od.is_text_indexed,
             od.download_companyfacts, od.GraphStore)
    od.download_filing = lambda ref: calls.__setitem__("filing", calls["filing"] + 1) or "path"
    od.process_filing = lambda path: (None, None, ["đoạn 10-K"], None)
    od.is_text_indexed = lambda t, s=None: 0
    od.download_companyfacts = lambda t: None
    od.GraphStore = lambda: SimpleNamespace(set_tier=lambda *a: None, close=lambda: None)
    od.list_filings = fake_list

    def fake_40f(ref):
        calls["f40"] += 1
        if fake_40f.broken:
            raise RuntimeError("hỏng giả")
        return ["đoạn 40-F", "đoạn 2"]

    f.process_40f, fake_40f.broken = fake_40f, False

    def run(available, **kw):
        fake_list.available = available
        for k in calls:
            calls[k] = [] if isinstance(calls[k], list) else 0
        return od.ingest_company_text("TST", vector_store=Store(), on_start=calls["start"].append, **kw)

    try:
        every = ("10-K", "20-F", "40-F")
        out = run({every: "10-K"})
        check("bản mới nhất là 10-K: đúng đường cũ, MỘT lượt gọi SEC, không gọi bộ đọc 40-F",
              out["status"] == "indexed" and calls["list"] == [list(every)] and calls["filing"] == 1
              and calls["f40"] == 0, str(calls))
        check("có 10-K: báo mẫu hồ sơ trước khi tải", calls["start"] == ["10-K"])
        out = run({every: "40-F"})
        check("bản mới nhất là 40-F: đi đường 40-F", out["status"] == "indexed" and out["chunks"] == 2
              and calls["f40"] == 1 and calls["filing"] == 0, str(out))
        check("đường 40-F báo đúng mẫu để nêu thời gian chờ", calls["start"] == ["40-F"])
        out = run({})
        check("không có hồ sơ nào: báo no_filings và KHÔNG hiện thông báo đang tải",
              out["status"] == "no_filings" and calls["start"] == [], str(calls["start"]))
        out = run({every: "40-F"}, forms=["10-K"])
        check("người gọi nêu rõ mẫu thì không tự sang 40-F",
              out["status"] == "no_filings" and calls["list"] == [["10-K"]])
        fake_40f.broken = True
        out = run({every: "40-F"})
        check("đọc 40-F hỏng: báo lỗi có kiểm soát, không ném ngoại lệ", out["status"] == "error", str(out))
        fake_40f.broken = False
    finally:
        od.list_filings, od.download_filing, od.process_filing, f.process_40f, od.is_text_indexed, \
            od.download_companyfacts, od.GraphStore = saved

    # GFL: 20-F năm 2020 còn trong danh sách, nhưng đã chuyển sang 40-F — phải lấy bản mới nhất.
    from src.ingest import edgar
    recent = {"form": ["6-K", "40-F/A", "40-F", "20-F"], "accessionNumber": ["a", "b", "c", "d"],
              "filingDate": ["2026-05-01", "2026-04-01", "2026-02-18", "2021-03-01"],
              "reportDate": ["", "2025-12-31", "2025-12-31", "2020-12-31"],
              "primaryDocument": ["a.htm", "b.htm", "c.htm", "d.htm"]}
    real_get, real_map = edgar._get, edgar.load_ticker_map
    edgar._get = lambda url: SimpleNamespace(json=lambda: {"name": "GFL", "filings": {"recent": recent}})
    edgar.load_ticker_map = lambda: {"GFL": {"cik": "0001", "name": "GFL"}}
    try:
        newest = edgar.list_filings("GFL", ["10-K", "20-F", "40-F"], 1)
    finally:
        edgar._get, edgar.load_ticker_map = real_get, real_map
    check("doanh nghiệp đã chuyển mẫu: lấy 40-F gốc mới nhất, không lấy 20-F cũ hay bản sửa đổi",
          [r.accession for r in newest] == ["c"], str([r.accession for r in newest]))

    # Công cụ tìm kiếm: chưa biết có hồ sơ thì chưa báo.
    from src.agent import tools
    events = []
    real = (tools._resolve, tools.is_text_indexed, tools.ensure_text_available, tools.vectors)
    tools._resolve = lambda name, **kw: {"status": "ok", "best": {"ticker": "BN", "name": "Brookfield"}}
    tools.is_text_indexed = lambda t, s=None: 0
    tools.vectors = lambda: SimpleNamespace(search=lambda *a, **k: [])
    tools.ensure_text_available = lambda t, on_start=None: {"status": "no_filings"}
    token = tools.PROGRESS.set(events.append)
    try:
        tools.search_filings("rủi ro", companies=["BN"])
        check("công cụ: không có hồ sơ → không hiện 'đang tải'", events == [], str(events))

        def starts(t, on_start=None):
            on_start("40-F")
            return {"status": "indexed", "chunks": 5, "seconds": 1.0}

        tools.ensure_text_available = starts
        tools.search_filings("rủi ro", companies=["BN"])
        check("công cụ: 40-F nêu thời gian chờ dài hơn 10-K",
              len(events) == 1 and events[0]["expected_seconds"] > tools.INGEST_DEFAULT_SECONDS, str(events))
    finally:
        tools.PROGRESS.reset(token)
        tools._resolve, tools.is_text_indexed, tools.ensure_text_available, tools.vectors = real

    from src.agent.verify import _strip_citations
    check("trích dẫn '(BCE 40-F FY2025)' không bị đọc như năm của con số",
          "2025" not in _strip_citations("Doanh thu năm 2024 (BCE 40-F FY2025)."))

    # Bản 40-F thật đã nạp trên máy (bước 27): mỗi doanh nghiệp phải có mục rủi ro.
    raw = ROOT / "data" / "raw"
    real_docs = [p for p in raw.glob("*/*_40F_*") if p.is_dir()] if raw.exists() else []
    if not real_docs:
        print("  BỎ QUA phần bản thật — chưa có bản 40-F nào trên máy")
        return
    import json as _json
    thin = []
    for folder in real_docs:
        # Rogers dẫn chiếu MD&A sang một hồ sơ khác, nên bản 40-F chỉ có AIF: giới hạn đã biết.
        if folder.name.startswith("RCI_"):
            continue
        meta = _json.loads((folder.parent / f"{folder.name}.meta.json").read_text(encoding="utf-8"))
        secs = f.parse_documents([p for p in folder.iterdir()], primary=meta["document"])
        if len(secs.get("1A").text if secs.get("1A") else "") < 10000:
            thin.append(folder.name)
    check(f"bản thật ({len(real_docs)} hồ sơ): mọi doanh nghiệp đều có mục rủi ro đủ dài", not thin, str(thin))


def main() -> int:
    group_1()
    group_2()
    group_3()
    group_4()
    group_5()
    group_6()
    group_7()
    group_8()
    group_9()
    group_10()

    print("\n" + "=" * 78)
    if failures:
        print(f"THẤT BẠI: {len(failures)} ca sai")
        for item in failures:
            print(f"  · {item}")
        return 1
    print("TẤT CẢ CÁC CA ĐỀU ĐÚNG")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
