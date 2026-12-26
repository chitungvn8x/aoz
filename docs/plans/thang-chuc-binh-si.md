# Thăng chức binh sĩ (việc con của Nhiệm vụ hàng ngày) - ĐÃ CODE, ĐÃ CHẠY THỬ TRÊN PHONE 4

Trạng thái 2026-12-26: code ở `soldier_promotion.py`, test phát lại trên ảnh thật qua.
Đã chạy thật trên phone 4 tối 26/12 bằng `tools/live_soldier_promotion.py` (mỗi đợt 3 hoặc 9 lính): cổng trống, có lính chờ nhận,
đang thăng chức, không có lính cấp I/II. Vàng không đổi. Chưa thử: chạy qua app, đợt đủ số lượng, thiếu tài nguyên, danh sách dài
phải cuộn, máy S10+.

## Bản ghi (Note10+, 400x822)
- `recordings/20261226_224404_thang_chuc_binh_si_p4`: cổng trống. Gửi 2 lính súng máy I -> III.
- `recordings/20261226_224601_thang_chuc_binh_si_p4_path_2`: có lính chờ nhận. Nhận, rồi gửi 1 dũng sĩ I -> III.
- `recordings/20261226_224931_thang_chuc_binh_si_p4_path_3`: đang thăng chức 6 dũng sĩ, không làm được gì.
- `recordings/20261226_183719_thang_chuc_binh_si_p5`: "Hiện không có binh sĩ nào có thể thăng chức".

## Luật người dùng
- Chỉ chọn binh sĩ cấp I và II. Không chọn cấp III trở lên.
- Không tiêu vàng.
- Chỉ chọn loại binh sĩ rồi bấm "Thăng chức". KHÔNG chỉnh số lượng: để nguyên số game điền sẵn. Các bước kéo thanh, bấm + / - trong
  bản ghi là người dùng cố ý giảm quân để thử bài sau, bỏ qua.

## Màn hình (tọa độ khung 400 px)
1. Thẻ "Thăng chức binh sĩ" (+15) -> "Tiếp tục". Popup: 250 đơn vị, mỗi 50 đơn vị được 3 điểm, "Đã hoàn thành: n/5".
2. Game về thành phố, đưa cổng "Quản lý bộ đội" vào giữa (khoảng 200, 365). Ba trạng thái:
   - TRỐNG: bấm cổng (199, 372) -> vòng menu "Đạo quân xuất chinh" | "Thăng chức binh sĩ" (248, 438).
   - CHỜ NHẬN: bong bóng hình vũ khí trên cổng (khoảng 200, 311). Bấm cổng (197, 359) = nhận, chưa mở gì; bong bóng đổi thành
     lính + mũi tên xanh. Bấm bong bóng đó (197, 311) = mở thẳng trang thăng chức.
   - ĐANG LÀM: thanh đếm ngược "mm:ss, tên lính (số)" dưới cổng (khoảng 200, 430). Menu: "Dùng vàng tăng tốc" (CẤM BẤM),
     "Tăng tốc chiêu mộ", "Đạo quân xuất chinh"; không có "Thăng chức binh sĩ".
3. Trang "Thăng chức binh sĩ": lưới 2 cột, số La Mã ở góc icon = cấp, viền vàng = đang chọn. Loại đầu tiên được chọn sẵn, kéo sẵn
   số tối đa. Khung giữa: cấp trước >>>> cấp sau. Dưới: tài nguyên "đang có / cần", thanh kéo, - / +, ô số, thời gian.
   - Thanh kéo x khoảng 65..283, y 724; - (35, 724), + (311, 724); ô số (359, 722).
   - Nút xanh dương bên trái (88, 790) = làm xong ngay bằng VÀNG: CẤM BẤM. Nút xanh lá bên phải (311, 790) = "Thăng chức".
   - Số 0: hai nút màu xám. Bấm + quá nhanh bị mất lần bấm (4 lần bấm trong 0,5 giây).
4. Bấm "Thăng chức" -> về thành phố, thanh đếm ngược hiện dưới cổng.

## Số đo
- I -> III khoảng 25 giây/lính (1224 lính 08:30:01); 250 lính khoảng 1 giờ 45. II -> IV khoảng 33 giây/lính; 250 lính khoảng 2 giờ 20.
- Tốn: súng máy I 38 lương thực + 38 dầu; dũng sĩ I 54 + 22; bắn tỉa II khoảng 43 + 81.
- Chưa thấy trong ảnh: tiến độ tăng lúc nào (bấm / xong / nhận), thiếu tài nguyên, thẻ khi đủ 5/5, danh sách dài phải cuộn, màn S10+.

## Cách làm (người dùng bổ sung 2026-12-26: vào thẳng cổng, chạy 0 hay nhiều lần trong ngày tùy có lính)
- Ô chọn `enable_soldier_promotion`, mặc định tắt. Chạy sau phế tích và chợ đen, ở mỗi lần thức dậy; không đánh thức máy riêng.
- Vào thẳng cổng: đưa thành phố về vị trí gốc, kéo LÊN 250, sang PHẢI 80, tìm cổng bằng ảnh mẫu. Không thấy mới thử qua thẻ nhiệm vụ.
- Giờ xong đọc trên trang thăng chức trước khi bấm gửi, trước giờ đó không ra xem lại. Có thanh đếm ngược dưới cổng: không bấm cổng,
  thoát ra (chữ số trên thanh đọc hay sai nên chỉ nhận dạng thanh). Chờ nhận: bấm cổng nhận rồi gửi đợt mới.
- Chọn cấp I trước, rồi cấp II; cùng cấp chọn loại đông nhất. Đọc lại cấp ở khung giữa trước khi bấm. Danh sách dài thì cuộn.
- Không có lính cấp I/II: ESC ra, coi như xong lượt này. Nút xám hoặc hiện cửa sổ lạ: ESC, thử loại khác.
- Không tăng tốc, không vàng, không chỉnh số lượng.
