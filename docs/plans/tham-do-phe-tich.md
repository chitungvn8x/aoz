# Thăm dò phế tích (trong Nhiệm vụ hàng ngày)

Chốt với người dùng ngày 2026-12-26. **Chưa code.**

## Nguồn
- `recordings/20261226_171317_chuc_nang_moi_p2`: tài khoản mới, bắt đầu từ tầng 1.
- `recordings/20261226_172929_chuc_nang_moi_p3`: đã qua nhiều tầng, phế tích bị che một phần.
- `recordings/20261226_ref_ruins_s10`: S10+ đủ 5 khu, danh sách tầng 7-10; và ảnh phone 3 hết lượt.

## Quyết định
1. Một ô bật/tắt trong task `quest_task`, xếp ĐẦU TIÊN, chạy trước các nhiệm vụ khác và trước bước nhận thưởng. Các nhiệm vụ con sau này cũng mỗi cái một ô.
2. Chạy đúng 1 lần mỗi ngày cho mỗi tài khoản, ngày mới từ 07:00 VN. Không quay lại làm nốt trong ngày.
3. Được ưu tiên xăng trước đánh quái, chạy trước thu thập, gửi 100% quân, chờ quân về rồi mới đi tiếp.
4. Thứ tự: Khu cư dân, khoa học, thị chính, công nghiệp, quân sự. Khu khóa hoặc 0/2 thì bỏ qua.
5. Chỉ thử tầng lam khi lực chiến quái <= N lần lực chiến quân gửi. N KHÔNG hardcode: là một ô nhập trong cấu hình task Nhiệm vụ hàng ngày, cạnh ô bật Thăm dò phế tích, mặc định 1,5.
6. Tầng đã thua chỉ thử lại khi lực chiến quân gửi tăng từ 10% so với lúc thua.

## Luồng
1. Nhiệm vụ -> tab hàng ngày (tài khoản mới có thể mở ở tab trưởng thành) -> thẻ "Thăm dò phế tích" -> "Tiếp tục". Game tự đưa tới phế tích và mở vòng menu -> "Thăm dò".
2. Mở khu, đọc "Hôm nay còn : n/2" và các hàng tầng.
   - Xanh lá = đã thắng; lam = tầng kế tiếp; xám = khóa hoặc hết lượt.
   - Tầng đã thắng luôn có HAI nút (kể cả khi xám); tầng chưa thắng chỉ một nút. Dùng để biết kết quả lượt cuối.
   - Tầng cao nhất là 10. Danh sách tự cuộn nhưng vị trí nút lam không cố định (gần tầng 10 thì khác): tìm theo hàng, không theo ô cố định.
3. Chọn:
   - Tầng lam đủ điều kiện (mục 5, 6): bấm lam, đọc lực chiến quân mình ở màn hình đội hình, đạt thì "Xuất phát", không đạt thì quay lại.
   - Không thử lam, còn 2 lượt: "Thăm dò 2 lần" ở tầng xanh lá cao nhất (một chuyến, 10 xăng).
   - Không thử lam, còn 1 lượt: "Thăm dò" ở tầng xanh lá cao nhất.
   - Chưa có tầng xanh lá và không được thử lam: bỏ qua khu.
4. Chờ quân về. Thông báo "Cấp phồn vinh gia tăng" có thể xếp chồng (phone 3 có 2 cái): ESC từng cái, CHỈ khi còn nhận ra nó. ESC thừa trên bản đồ mở hộp thoại thoát game.
5. Bấm lại phế tích ở góc dưới trái (chuẩn hóa khoảng 205,380; bên phải có thể bị ảnh người chơi khác che), kiểm tra chữ "Thành phố hoang tàn". Không thấy thì vào lại qua Nhiệm vụ.
6. Mở lại khu, so sánh để biết thắng/thua, lưu, rồi lặp lại từ bước 2.

## Dữ liệu lưu theo tài khoản + khu
Tầng thắng cao nhất, tầng thua, lực chiến quân gửi lúc thua, ngày đã chạy. Lưu lực chiến THỰC GỬI để thua do thiếu quân không bị coi là trần.

## Lực chiến quái (tầng: cư dân / khoa học / thị chính / công nghiệp / quân sự)
- 1: 2000 / 2800 / 3800 / ? / ?
- 2: 7500 / 9625 / 12000 / ? / ?
- 3: 22750 / 30100 / 38850 / ? / ?
- 4: 61805 / 74495 / 89535 / ? / ?
- 5: 136800 / 154200 / 180000 / ? / ?
- 6: 253820 / ? / 333000 / ? / ?
- 7: ? / 525990 / 605200 / 879270 / 966720
- 8: 822560 / 930150 / 1058410 / 1186670 / 1304860
- 9: 1409310 / 1571220 / 1765890 / 1904490 / 2094750
- 10: 2300560 / 2533745 / 2813120 / 3046305 / 3350265

Kết quả đã biết: phone 3 thị chính tầng 5 THẮNG với 180000 so với 147182 (1,22 lần).

## Còn mở
- Hết xăng giữa chừng: chưa thử, người dùng sẽ bổ sung sau. Tạm thời: gặp màn hình lạ thì chụp ảnh lưu lại, thoát an toàn, không bấm mua/dùng vật phẩm xăng.
- Chưa thấy: màn hình khi thua, thẻ nhiệm vụ sau khi đủ 2/2.

## Thu quân trước khi đánh (thêm 2026-12-26)

- Mỗi ngày tối đa một lần, khi đã thấy còn tầng để đánh, còn xe ở ngoài và script còn bước thu thập phía sau: dùng kỹ năng "Triệu hồi toàn quân" (`troop_recall.py`).
- Kỹ năng chưa có / đang hồi quá 3 phút / không đếm được xe: đánh bằng quân ở nhà, không chờ.
- Chỉ khi xe về thật mới bỏ giờ thu thập cũ; bước thu thập sau đó ghi giờ mới. Giờ xây dựng giữ nguyên.
