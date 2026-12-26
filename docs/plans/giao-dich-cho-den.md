# Giao dịch chợ đen (trong Nhiệm vụ hàng ngày)

Chốt với người dùng ngày 2026-12-26. **Chưa code.**

## Nguồn
- `recordings/20261226_184640_giao_dich_cho_den_p5` (phone 5, lần đầu trong ngày).
- `recordings/20261226_ref_market_p5/mua_1.png`: ảnh gốc tab Mua sau khi làm mới (Kinh nghiệm nhân vật, Tăng tốc chữa trị 2 giờ).

## Người dùng đã nói
- Hàng tự làm mới sau 8 giờ, tối đa khoảng 3 lượt/ngày. Không dùng vàng để làm mới hay để mua.
- Lượt đầu vào qua Nhiệm vụ; từ lượt 2 kéo màn hình tới khu nhà kho rồi bấm công trình.
- Thứ tự: Bán (bấm hết các loại, đủ hay không) -> Đổi -> Mua -> ESC ra.
- Chỉ đổi/mua món được tích trong cấu hình (xem Quyết định).

## Thấy trong bản ghi (tọa độ chuẩn hóa 400x822)
1. Nhiệm vụ -> tab hàng ngày -> vuốt danh sách lên -> thẻ "Giao dịch Chợ đen" -> "Tiếp tục". Thẻ: 1 lần giao dịch, 10 điểm.
2. Game đưa tới "Cảng mậu dịch" (khoảng 202,385) -> "Giao dịch chợ đen" (244,444). Nút bên cạnh là "Phần thưởng đăng nhập", không bấm.
   Cảng nhìn thấy được ở ZONE_00_MAIN và ZONE_02_CORE_SERVICES (nhà kho).
3. Góc trên phải có "Tự động làm mới: 07:55:30": đọc để biết giờ quay lại.
4. Bán: 4 ô, mỗi ô 1 lần/lượt. 60K lương thực +50, 60K dầu +50, 12K sắt +70, 3K đất hiếm +20 phiếu. Bán được thì nút xám; thiếu tài nguyên thì nút vẫn xanh, không có popup.
5. Đổi: 3 hàng "yêu cầu -> cung cấp". Nút xanh "Có thể quy đổi", chữ đỏ "Không đủ Đạo cụ!", xong là "Đã đổi". Popup "Đổi thành công!" đóng bằng ESC.
6. Mua: 8 ô. Bấm Mua -> popup "Xác nhận Mua không?" với nút xanh lá ghi giá -> mua xong nút xám. Thiếu phiếu thì không có popup.
   Giá: Tăng tốc 5 phút x1 = 50; Tăng tốc 2 giờ x1 = 750; Tăng tốc xây dựng 5 phút x5 = 225.

## An toàn vàng
- Ô bán bằng VÀNG (vd Khởi lập kỹ năng 800) có nút "Mua" giống hệt ô bán bằng phiếu. Phải nhận ra biểu tượng PHIẾU ở ô VÀ ở popup xác nhận; không chắc thì không bấm, ESC.
- Không bao giờ bấm "Làm mới" (10 vàng).

## Quyết định
1. Ô chọn trong cấu hình Nhiệm vụ hàng ngày: bật Giao dịch chợ đen; Kinh nghiệm nhân vật (chỉ tab Mua); Tăng tốc dùng chung; Tăng tốc xây dựng; Tăng tốc chữa trị.
2. Tab Đổi: chỉ NHẬN 3 loại tăng tốc trên (loại được tích). Ưu tiên dùng chung > xây dựng > chữa trị: được ĐƯA ĐI một trong 3 loại này chỉ khi NHẬN loại ưu tiên cao hơn (người dùng xác nhận: chữa trị -> xây dựng là có đổi) và tổng số phút nhận >= tổng số phút đưa (điều kiện số phút do Claude đề xuất). Không đổi ngược hoặc cùng loại. Mọi thứ khác được đưa đi, kể cả nhiên liệu và tăng tốc nghiên cứu/chiêu mộ. Không đổi lấy rương kỹ năng (trong bản ghi chỉ là làm mẫu).
3. Tab Mua, thứ tự ưu tiên: Kinh nghiệm nhân vật -> Tăng tốc dùng chung -> Tăng tốc xây dựng -> Tăng tốc chữa trị. Cùng loại thì giá cao trước, giá thấp sau. Thiếu phiếu vẫn bấm (không có popup) rồi sang món kế tiếp, không để dành phiếu.
4. Không tự đánh thức phone vì chợ. Lưu giờ làm mới (giờ hiện tại + đồng hồ đọc được) theo tài khoản; lần thức dậy theo lịch nào sau giờ đó thì chạy.
5. Xếp ngay sau Thăm dò phế tích, trước bước nhận thưởng. Lượt đầu của ngày: lần thức dậy đầu tiên sau 07:00 VN, vào qua Nhiệm vụ. Các lượt sau vào từ khu nhà kho.

## Thấy thêm từ ảnh phone 5 lúc 19:15
- Phiếu còn nguyên (50) sau khi làm mới bằng vàng.
- Làm mới bằng vàng không đổi đồng hồ 8 giờ (vẫn khoảng 02:43); giá làm mới tăng 10 -> 20 vàng.
- "Kinh nghiệm nhân vật (500)" x5 = 150 phiếu; "Tăng tốc chữa trị (2 Giờ)" x1 = 750 phiếu.
- DỄ NHẦM: "Kinh nghiệm sĩ quan (1000)" bán bằng 250 VÀNG, "Nhiên liệu đội xe" 160 VÀNG. Phải khớp đủ tên và biểu tượng phiếu. Tên dài xuống 2 dòng.

## Tab Đổi, ảnh `doi_1.png` (phone 5, 19:18)
- Tăng tốc chữa trị 1 giờ x1 -> Tăng tốc xây dựng 1 giờ x1; Dời thành ngẫu nhiên x1 -> Tăng tốc chiêu mộ 2 giờ x1; Dời thành ngẫu nhiên x1 -> Hoa tươi x5. Cả ba "Không đủ Đạo cụ!".
- Icon tab Đổi có thêm dải thời gian ("1 hour") ở trên, khác icon tab Mua: nhận theo tên chữ là chính, icon để xác nhận.
- Theo Quyết định 2, hàng đầu CÓ đổi khi đủ đạo cụ; hai hàng sau không đổi.

## Còn thiếu
Ảnh Tăng tốc dùng chung 1 giờ (xanh lá).
