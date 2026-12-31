# Bản chốt để code một lần (31/12/2026)

Trạng thái: ĐÃ CODE XONG 31/12 (A, B, C, D, E2), chưa commit, chưa chạy trên điện thoại. Không commit, không push khi người dùng chưa bảo.
Đánh dấu: [CHỐT] người dùng đã nói rõ; [ĐỀ XUẤT] mình đề xuất, người dùng không phản đối.

## A. Hai mẫu kịch bản
- [CHỐT] Chỉ hai mẫu. "Mẫu đầu": cấp 1–12, tới khi thành phố hiện cấp 13. "Mẫu sau": từ cấp 13, là kịch bản MỚI có cài đặt riêng; "Các công việc thường trực" giữ nguyên.
- [CHỐT] Gắn cả hai mẫu cho tài khoản nào cũng được, bot tự biết chạy mẫu nào.
- [CHỐT] Mỗi task có điều kiện chạy hoặc bỏ qua, và cài được trong giao diện chứ không cố định trong code.
- [ĐỀ XUẤT] Điều kiện mỗi task: từ cấp / đến cấp / số lượt mỗi ngày / cách nhau tối thiểu mấy giờ / nghỉ mấy giờ sau nhiều lần hỏng liền. Để trống = không điều kiện; kịch bản cũ không đổi. Mỗi kịch bản có khoảng cấp. Thứ tự ghi đè: tài khoản > máy > kịch bản.
- [ĐỀ XUẤT] Cố định trong code: thép cấp 15, khoáng cấp 20, nhận biết "đã xong hẳn", không dùng vàng, chưa biết cấp thì task có điều kiện cấp không chạy, mẫu đầu luôn xây trước.
- [ĐỀ XUẤT] Chọn mẫu: chưa biết cấp thì đọc cấp ở đầu lượt trên bản đồ; vẫn không đọc được → mẫu đầu. Chỉ chuyển một chiều. Phải đọc cấp 13 ở HAI lượt khác nhau. Chỉ đổi ở cuối lượt. Lưu giai đoạn. Người dùng tự bật/tắt thì theo người dùng. Chỉ có mẫu sau mà dưới 13 → chờ, ghi lý do. Chỉ có mẫu đầu mà đã 13 → báo người dùng. Tài khoản đang tạo/mở → chỉ mẫu đầu. Giờ đội về chuyển theo mẫu. Đổi tài khoản đăng nhập → xoá giai đoạn đã nhớ.
- [ĐỀ XUẤT] Bước bị bỏ qua ghi lý do: "Chờ cấp 8, hiện cấp 7", "Đã đủ 2/2 lượt hôm nay".

## B. Mẫu đầu
- [CHỐT] Thu bong bóng tài nguyên trong thành ngay trong "Xây dựng khu khai phá", lúc kéo qua khu tài nguyên. [ĐỀ XUẤT] thu riêng 1–2 phút khi khu khai phá bị bỏ qua quá 4 giờ.
- [CHỐT] Tuyển lính từ cấp 8, cấp lính cao nhất đang mở trước (tối đa cấp 4). [ĐỀ XUẤT] hoãn khi công trình chính thiếu tài nguyên.
- [CHỐT] Kế hoạch 7 ngày chỉ có ở mẫu đầu; không sửa cách làm của nó. [ĐỀ XUẤT] chưa xong thì mang theo sau khi chuyển mẫu.
- [CHỐT] Đánh quái từ cấp 8, mỗi tài khoản 2 lượt/ngày. [ĐỀ XUẤT] ngày tính từ 07:00, hai lượt cách ≥ 6 giờ, lượt hỏng không tính.
- [CHỐT] Dưới cấp 13 chỉ thu thập lương thực và dầu; từ 13 theo cài đặt mẫu sau.
- [CHỐT] Thu thập phải khớp lịch, nhưng xây dựng luôn ưu tiên để thành lên cấp nhanh nhất. [ĐỀ XUẤT] xây dựng quyết định giờ dậy, thu thập làm cuối; đội về mà lượt xây kế tiếp còn < 60 phút thì chờ gộp, không thì chạy lượt ngắn chỉ thu thập; quá tải thì lùi thu thập.
- [ĐỀ XUẤT] Thứ tự: khu khai phá/phát triển → quái → thu thập (code hiện ghim quái lên đầu, đổi cho mẫu đầu).

## C. Lỗi sửa cùng đợt
- Tuyển lính cấp 8–9 hỏng 210/210 lượt: ô thứ 2 không nhận ra làm dừng cả lượt dù ô 1 và 3 rảnh → bỏ qua ô lạ, làm tiếp ô khác. Còn cần ảnh ngăn tuyển lính 4 ô của tài khoản cấp 9.
- 4 tài khoản (Lychee, Strawberry, Coconut, Papaya) chưa từng đọc được cấp → đọc ở đầu lượt.

## D. Bảo trì máy chủ (ĐÃ CODE, chưa commit)
- [CHỐT] Gặp thông báo thì bấm "Thoát game", chờ hết giờ, mở lại, còn thì lặp lại. Còn nợ: chạy nốt loạt kiểm tra liên quan.

## E. Đánh quái: tự nâng cấp
- [CHỐT] Không phụ thuộc cấp đã cài; bot tự lên cấp, tự nhận ra khi không đi tiếp được; người dùng không phải xem báo cáo để chọn cấp cho từng tài khoản.
- Đã biết: game chỉ cho đánh tới cấp cao nhất đã diệt + 1. Quá cấp thì nút đỏ là "Tìm nhanh" (cùng chỗ với "Công"), bảng tìm ghi "Chỉ có thể tấn công quái vật cấp N trở xuống".
- Thử phone 4, Kiwi cấp 13 (31/12): thẻ quái ghi chiến lực quái (Lv.3 = 1.500; Lv.16 = 118.800, thấy được cả khi chưa được đánh). Màn hình đội hình ghi chiến lực đội (toàn quân Kiwi 40.232). Có thể so hai số trước khi đánh; tỉ lệ thắng thua thật CHƯA thử.
- Đội hình Kiwi có 100% quân mà không có dòng titan nào.
- Đã thử trên Lime (thành phố cấp 17, phone 4, 31/12 14:45–15:18), 8 trận:

| Trận | Đội | Chiến lực đội | Quái | Chiến lực quái | Tỉ lệ | Kết quả | Mất CL | Bị thương |
|---|---|---|---|---|---|---|---|---|
| 1 | titan Lv.9, 100% | 178.248 | 16 | 118.800 | 1,50 | thắng | 76 | 29 |
| 2 | titan Lv.9, 100% | 178.215 | 17 | 133.600 | 1,33 | thắng | 74 | 28 |
| 3 | titan Lv.9, 100% | 178.182 | 18 | 176.900 | 1,01 | thắng | 123 | 48 |
| 4 | titan Lv.9, 100% | 178.131 | 19 | 214.400 | 0,83 | thắng | 226 | 99 |
| 5 | titan Lv.9, 100% | 178.046 | 20 | 266.700 | 0,67 | THUA | 323 | 134 |
| 6 | không titan, 100% | 130.816 | 18 | 176.900 | 0,74 | thắng | 200 | 87 |
| 7 | không titan, 100% | 130.738 | 19 | 214.400 | 0,61 | THUA | 316 | 132 |
| 8 | không titan, 33% | 96.202 | 17 | 133.600 | 0,72 | THUA | 289 | 144 |

- Kết luận: số chiến lực trên màn đội hình đã gồm titan (titan Lv.9 +47.100, Lv.2 +25.500). Ranh giới thắng/thua của Lime 0,72–0,74, chung cho cả hai loại đội. MỚI ĐO MỘT THÀNH PHỐ, quái cấp 16–20.
- Thua không chết lính (Lính tổn thất = 0), tốn 10 điểm cơ động, không có thưởng.
- Bảng chiến lực quái đã đọc: 2=900; 3=1.500; 8=12.420; 12=44.100; 13=55.100; 16=118.800; 17=133.600; 18=176.900; 19=214.400; 20=266.700. Cấp còn thiếu: bot tự đọc trên thẻ và lưu chung.
- Diệt lần đầu có thêm "Thưởng lần đầu tiêu diệt" (Lv.16: 7 lễ bao vàng 20; Lv.17: 8; Lv.18: 9; Lv.19: 10).
- Không có cảnh báo chiến lực nào hiện ra, kể cả ở tỉ lệ 0,61.
- Kết quả: Thư > "Thám hiểm diệt quái", dòng đầu "Tấn công Zombie Lv.X thắng lợi / thất bại", huy hiệu WIN / LOSE. Có ngay lúc giao chiến, trước khi xe về. Trang chi tiết có chiến lực đội, CL tổn thất, lính bị thương, và "Chỉ có thể tấn công quái vật cấp N trở xuống".
- Đổi phần trăm thì game TỰ CHỌN LẠI titan. Mỗi đội một titan cho tới thành phố cấp 24. 33% của Lime vẫn đầy 51.237/55.512 chỗ.
- OCR hay sai: số N đọc "7" thay vì "17" một lần; thiếu số chiến lực một lần → đọc bằng mẫu chữ số, đọc hai lần, không khớp thì coi là không biết.
- Popup mới chưa có trong code: "Đã có người đang hành quân đến địa điểm này, tiếp tục không?" → Hủy, tìm con khác (ảnh aoz_scratch/quai/canh_bao_co_nguoi.png).
- `_detect_state` trả UNKNOWN trên phone 4 khi bảng tìm đang mở; xác nhận màn hình trước mỗi lần bấm. Quái đang ở giữa màn hình thì có lúc không thấy mũi tên, tìm lại là được.

### Cách làm [ĐỀ XUẤT, chờ duyệt]
1. Không cần nhận diện titan: đọc chiến lực đội ở màn đội hình SAU KHI chỉnh phần trăm/đội hình mẫu, so với chiến lực quái trên thẻ.
2. Chọn cấp = cấp cao nhất ≤ N mà tỉ lệ ≥ ngưỡng an toàn 0,80. Lần đầu chưa biết chiến lực đội thì mở đội hình với quái cấp N để đọc rồi mới chọn. Ở đội hình mà tỉ lệ thấp hơn ngưỡng thì quay ra, chọn cấp thấp hơn, không xuất phát.
3. Leo cấp: đội mạnh nhất đánh cấp N khi đủ ngưỡng, đọc thư, thắng thì N tăng, đánh tiếp trong cùng lượt khi còn cơ động. Các đội khác đánh cấp cao nhất an toàn của chúng.
4. Dừng leo: cấp N cần chiến lực hơn mức đội mạnh nhất đang có. Bot nhớ "cần chiến lực X", khi quân đủ X thì tự leo tiếp; không đánh lại mức đã thua.
5. Thua dù trên ngưỡng: nâng ngưỡng của tài khoản đó lên trên tỉ lệ vừa thua một bậc 0,05. Thua hai lần trong một lượt thì về cấp chắc thắng gần nhất.
6. Lưu theo tài khoản: N, ngưỡng, chiến lực đội gần nhất. Bảng chiến lực quái lưu chung.
7. Cài đặt: thêm lựa chọn cấp quái "Tự động" bên cạnh số cố định; số cố định vẫn dùng được.

### Hỏi đáp 31/12 (sau khi thử Lime) [ĐỀ XUẤT, chờ duyệt]
- Giao diện: thêm công tắc "Tự nâng cấp quái". Bật: ẩn ô "Cấp độ quái mục tiêu". Tắt: hiện ô như cũ, đánh đúng cấp đã đặt nhưng không vượt N. Hai mẫu mới bật sẵn; kịch bản cũ giữ nguyên số đang đặt (tắt). Giữ ô "Số xe tối đa". Hiện thêm dòng chỉ đọc: cấp đang đánh, cấp tiếp theo cần bao nhiêu chiến lực.
- Nhiều xe: CHƯA thử hai xe ra cùng lúc. Mỗi xe đọc chiến lực và chọn cấp riêng, không dùng chung một cấp. Đội hình mẫu 1 lưu từ trước có thể đã cũ nên phải đọc lại sau khi chọn. Còn phải kiểm: xe 2 được game tự gán titan nào khi titan mạnh đã đi, chiến lực còn lại, chia 50/50 làm xe mạnh yếu đi bao nhiêu.
- Leo cấp nên để xe mạnh nhất đánh với 100% quân trước (100% = 177.713, 33% = 143.302 cùng có titan).
- Thắng không chắc 100%: trước khi đi là dự đoán theo tỉ lệ, sau trận xác nhận bằng thư.

### Thử HAI XE trên Lime 31/12 15:32–15:47 (thay cho luật ngưỡng 0,80 ở trên)

| Vòng | Xe | Quân | Titan | Chiến lực | Quái | Tỉ lệ | Kết quả | Bị thương |
|---|---|---|---|---|---|---|---|---|
| 1 | 1 | 50% | Lv.9 | 156.806 | 18 | 0,89 | thắng | 65 |
| 1 | 2 | phần còn lại | Lv.2 (game tự gán) | 129.594 | 17 | 0,97 | thắng | 68 |
| 2 | 1 | 100% | Lv.9 | 177.547 | 19 | 0,83 | thắng | 98 |
| 2 | 2 | phần còn lại, toàn lính cấp II | Lv.2 | 108.774 | 13 | 1,97 | thắng | 20 |
| 3 | 1 | 100% | Lv.9 | 177.463 | 19 | 0,83 | thắng | 98 |
| 3 | 2 | toàn lính cấp II | Lv.2 | 108.777 | 17 | 0,81 | THUA | 120 |
| 4 | 1 | 100% | Lv.9 | 177.378 | 19 | 0,83 | thắng | 98 |
| 4 | 2 | toàn lính cấp II | Lv.2 | 108.772 | 16 | 0,92 | thắng | 60 |

- LUẬT 0,80 CHUNG LÀ SAI: xe toàn lính cấp II thua ở 0,81 trong khi xe lính tốt thắng ở 0,83 và 0,74. Ranh giới khác theo loại lính. Không trận nào từ 0,83 trở lên bị thua (11 trận: 0,83 đến 1,97).
- Game tự gán titan mạnh nhất còn ở nhà; titan đã đi hiện "Đã xuất chiến". Bot không cần tự chọn titan.
- Trận nào cũng 0 lính chết.

### Luật mới [ĐỀ XUẤT, chờ duyệt]
1. Nhớ riêng theo (tài khoản, thứ tự xe): cấp cao nhất đã thắng, tỉ lệ thấp nhất đã thắng, tỉ lệ cao nhất đã thua, chiến lực lúc đó.
2. Chưa có dữ liệu: đánh cấp cao nhất ≤ N có tỉ lệ ≥ 1,0.
3. Thắng thì lần sau thử thêm MỘT cấp (≤ N), miễn tỉ lệ ≥ 0,70 và cao hơn tỉ lệ đã thua của xe đó. Mỗi lượt mỗi xe tối đa MỘT lần thử có rủi ro (tỉ lệ dưới mức đã thắng).
4. Thua thì về cấp đã thắng; chỉ thử lại khi tỉ lệ cao hơn lần thua ít nhất 0,05 (quân mạnh lên).
5. Xe 1 lấy 100% quân để leo cấp, xe sau lấy phần còn lại. Tài khoản ít quân (Kiwi 23.155/34.600 chỗ) thì xe 1 mang hết quân, không còn xe 2: khi thiếu quân thì chỉ chạy một xe.
6. Không đọc được chiến lực đội hoặc quái: đánh cấp đã thắng gần nhất, chưa có thì bỏ qua lượt.
7. Đọc thư: hai xe đánh cách nhau vài giây, ghép dòng thư với xe theo cấp quái và tọa độ. Banner "Truyền thanh hệ thống" có thể che dòng thứ hai → chờ rồi đọc lại.

### Chia quân đều ba hàng [CHỐT, người dùng nói 31/12] - thay điểm 5 của "Luật mới"
- Cùng chiến lực vẫn thắng thua khác nhau; mấu chốt là quân trải đều ba hàng cận, trung, xa. Phải chia theo phần trăm. Bấm 100% khi quân nhiều hơn sức chứa thì lính mạnh nhất đi hết và có thể thiếu hàng.
- Đối chiếu: xe thua ở 0,81 có 37.357 bắn tỉa, 1.815 kẻ quyết đấu, bỏ lại 7.329 xe máy.
- Cách tính [ĐỀ XUẤT]: phần trăm = sức chứa xe / quân ở nhà, làm tròn xuống, sao cho số quân trên màn đội hình còn THẤP HƠN sức chứa (Lime 33% = 51.237/55.512, đủ mọi loại lính; 50% = 55.508/55.512, đã chạm trần nên bị cắt). Đủ chỗ cho hết quân (Kiwi) thì 100%.
- Đọc quân ở nhà: nhập một phần trăm nhỏ (ví dụ 10%), đọc số quân, suy ra tổng. Xe sau tính lại từ quân còn lại.
- Code hiện tại chia đều theo số xe (2 xe = 50%), nên thành phố nhiều quân bị cắt loại lính → phải đổi.
- Tỉ lệ thắng thua chỉ ghi nhớ cho xe chia đều ba hàng. Các tỉ lệ đo trên Lime hầu hết từ xe 100% / 50% nên chỉ để tham khảo; xe 33% mới có một trận (không titan, 0,72, thua).
- Cần xác định loại lính nào thuộc hàng nào nếu muốn kiểm đủ ba hàng trước khi xuất phát.

### Thử chia đều ba hàng trên Lime, 31/12 15:57–16:05

| Xe | Phần trăm | Quân lên xe | Titan | Chiến lực | Quái | Tỉ lệ | Kết quả | Bị thương |
|---|---|---|---|---|---|---|---|---|
| 1 (đi một mình) | 35% | 54.090/55.512 | Lv.9 | 148.220 | 18 | 0,84 | thắng | 90 |
| 1 | 35% | 54.068/55.512 | Lv.9 | 148.158 | 18 | 0,84 | thắng | 90 |
| 2 (cùng lúc xe 1) | 56% phần còn lại | 55.508/55.512 | Lv.2 | 123.803 | 17 | 0,93 | thắng | 93 |

- Xe 2 mạnh lên (123.803 so với 108.777 khi xe 1 lấy 100%) và thắng Lv.17, cấp mà xe lệch hàng đã thua. Tỉ lệ hai trận khác nhau nên chưa tách riêng được phần nào do trải hàng.
- "Xem lại trận chiến" trong báo cáo hiện từng nhóm lính (ảnh aoz_scratch/quai/G3.png, H4.png). Xe thua: gần 1.815 kẻ quyết đấu, giữa CHỈ 1 xe máy, xa 37.357 bắn tỉa. Xe chia đều: cả ba hàng đều đông, 10 nhóm lính cộng zombie.
- Hàng theo ảnh trận [CẦN NGƯỜI DÙNG XÁC NHẬN]: cận = Dũng sĩ, Kẻ quyết đấu, Xe phun lửa; trung = Lính súng máy, Lính Rocket, Xe máy chiến trường, Lính từ bạo, Zombie sinh hóa; xa = Lính bắn tỉa, Pháo tự hành, Xe hộ thuẫn.
- Phần trăm tính bằng công thức có thể vẫn chạm trần (56% → 55.508). Sau khi nhập phải đọc lại số quân; cách trần dưới khoảng 1% thì hạ 2–3 điểm phần trăm rồi đọc lại.
- Zombie sinh hóa không theo phần trăm, luôn đi hết với xe 1.
- Điểm cơ động tự hồi chậm (7 → 8 từ 16:05 đến 16:08). Hai lần tăng vọt 17 → 69 (15:19–15:29) và 12 → 34 (15:47–15:54) không phải do công cụ thử bấm, chưa rõ nguồn.
- TouchFleet chiếu 5 máy làm mỗi ảnh chụp qua wifi mất 4–5 giây.

### Cơ chế theo TỪNG XE (thay "Luật mới" và bỏ việc kiểm từng loại lính) [ĐỀ XUẤT, chờ duyệt]
Người dùng 31/12: không cần đọc trong xe có gì; cần biết đi bao nhiêu xe, xe đó có thắng con quái đó không, và khi xe về thì chọn lại quái phù hợp cho đúng xe đó.

Code hiện tại CHƯA có: `run_loop` chỉ đếm số xe trên bản đồ; mọi xe đánh `configured_level`; "SUCCESS" chỉ có nghĩa đã xuất phát; không đọc thắng thua; không biết xe nào vừa về (đội hình chọn theo lần gửi chẵn/lẻ, `formation_plan`).

1. Sổ theo xe, lưu theo tài khoản: xe 1 (titan mạnh + zombie), xe 2, ... Mỗi xe: cấp đang đánh, cấp cao nhất đã thắng, cấp vừa thua, chiến lực lúc đó, % quân.
2. Lúc gửi: ghi xe số mấy, cấp quái, tọa độ, giờ xuất phát, thời gian đi (đồng hồ trên màn đội hình) → giờ về dự kiến.
3. Có kết quả ngay khi đánh xong (xe chưa về): đọc Thư > Thám hiểm diệt quái, ghép với xe theo cấp quái + tọa độ.
4. Thắng → cấp của RIÊNG xe đó +1 (không vượt N của game). Thua → về cấp đã thắng, không thử lại cấp đó tới khi chiến lực xe tăng ≥ 5% so với lúc thua. Không đọc được kết quả → giữ nguyên cấp.
5. Một xe về: nhận ra là xe nào bằng giờ về dự kiến, xác nhận ở màn đội hình (titan mạnh "Đã xuất chiến" = đây không phải xe 1; chiến lực gần với lần trước của xe). Sai xe → quay ra, chọn lại đúng cấp của xe đó, chưa gửi.
6. Gửi lại đúng đội hình của xe đó (phần trăm trải ba hàng) đánh cấp của nó.
7. Lần đầu chưa có sổ: lấy tỉ lệ chiến lực ≥ 1,0 để chọn cấp khởi điểm; sau đó chỉ dựa vào thắng/thua thật.
8. Số xe: theo ô "Số xe tối đa", trừ xe đang thu thập; quân ở nhà không đủ cho xe nữa thì bớt xe. Xe không tìm được cấp thắng (thua 2 lần liền) thì nghỉ trong lượt đó, điểm cơ động dành cho xe thắng được.
Chưa thử: 3 xe trở lên; xe 1 không về trước mà xe 2 về trước.

## E2. ĐÁNH QUÁI TỰ ĐỘNG - BẢN DÙNG ĐỂ CODE (thay mọi luật ở mục E phía trên, bỏ sổ từng xe)
[CHỐT, người dùng 31/12]
- Mọi xe đánh CÙNG một cấp quái. Bot tự tính cấp sao cho tất cả xe đều thắng, dù người dùng cài mấy xe (thường tối đa 4).
- Xe cuối thường yếu nhất: xem xe cuối thắng hay thua, lưu chiến lực đã thắng.
- Có bảng chiến lực từng cấp quái; quân/chiến lực mạnh lên thì mới thử cấp cao hơn cấp thua gần nhất.
- Quân trải đều ba hàng bằng phần trăm.

[ĐỀ XUẤT chi tiết, chờ duyệt]
1. Chia quân: phần trăm mỗi xe = số nhỏ hơn giữa (100 / số xe còn phải gửi) và (phần trăm vừa sức chứa). Nhập xong đọc lại số quân, chạm trần thì hạ.
2. Mỗi xe: đọc chiến lực ở màn đội hình trước khi xuất phát. Xe yếu nhất = số nhỏ nhất (thường là xe cuối), không cần giả định.
3. Biết thắng thua: sau trận của xe cuối, mở Thư > Thám hiểm diệt quái MỘT lần, đọc đủ N dòng mới nhất (đúng cấp quái) → biết kết quả mọi xe. Nhìn quái biến mất chỉ dùng để biết trận đã xong; người khác cũng có thể diệt con đó.
4. Lưu theo tài khoản + số xe: cấp đang đánh L, chiến lực xe yếu nhất khi thắng ở L, cấp thua gần nhất và chiến lực xe yếu nhất lúc thua. Bảng chiến lực quái lưu chung mọi tài khoản (Lv.16 giống nhau trên Kiwi và Lime).
5. Lần đầu: ở đội hình xe 1 bỏ chọn titan để đọc chiến lực không titan (đã thử được) = ước lượng xe cuối; chọn cấp cao nhất ≤ N có chiến lực quái ≤ số đó. Chọn lại titan rồi mới đi.
6. Thử L+1 khi đủ: (a) lượt gần nhất mọi xe thắng ở L; (b) L+1 đã mở; (c) chưa từng thua ở L+1 và chiến lực xe yếu nhất ≥ 0,85 lần quái L+1, HOẶC từng thua ở L+1 và tỉ lệ nay cao hơn lúc thua ≥ 0,05; (d) hôm nay chưa thử thua.
7. Cách thử: chỉ XE CUỐI đánh L+1, các xe khác vẫn đánh L. Thắng → lần sau tất cả lên L+1. Thua → giữ L, ghi chiến lực lúc thua. Nếu L+1 chưa mở thì xe 1 (mạnh nhất) đánh L+1 trước để mở.
8. Thua ngoài lúc thử (ở chính cấp L): hạ L xuống một cấp ngay.
9. Đổi số xe → tính lại như lần đầu (chia quân khác thì chiến lực mỗi xe khác).
10. Không đọc được kết quả → giữ L, không thử lên.
Chưa thử: 3–4 xe cùng lúc; mốc 0,85 dựa trên các trận chia đều (thắng 0,84; 0,84; 0,93; thua 0,72).

## F. Khác bản chốt khi code
- Quái: xe quá yếu so với cấp chung (dưới 0,70 lần quái ở cấp đã thắng, dưới 0,95 ở cấp chưa thắng) thì riêng xe đó đánh cấp thấp hơn. Xe yếu nhất đã mạnh hơn quái L+1 thì cả đội lên cấp luôn.
- Lượt ngắn của mẫu đầu: chỉ thu thập và việc có đặt lượt mỗi ngày hoặc cách nhau.
- Điều kiện chạy chưa sửa được theo từng máy trong giao diện (chỉ kịch bản và tài khoản).
- Đổi tài khoản đăng nhập: xoá cả tiến độ xây, sổ quái và sổ lượt chạy.
- Lỗi cũ chưa sửa: hộp tài khoản > "Hoàn tất cấu hình" lưu mọi ô thành cấu hình riêng dù không đổi gì.

## G. Chạy thật đánh quái tự động trên Phone 4, 31/12 21:33–22:04
Thành phố mới (nhân vật cấp 10, lực chiến 65.730, chưa diệt quái nào, chỉ 1 suất xuất quân), không phải Lime.
- 10 chuyến, thắng cả 10: Lv.1 → Lv.9, đọc đúng cả 10 kết quả trong Thư, dừng khi còn 5 điểm cơ động.
- Chạy đúng trên máy thật: đọc cấp đang mở, chia 50% quân và đọc lại, bỏ rồi chọn lại titan, đọc bù kết quả lượt trước, tự lên cấp khi cấp mới mở.
- Lỗi gặp và đã sửa: số 1, 10 đọc thành "t", "l", "to"; mũi tên vàng trên nền cát không nhận ra; báo cáo "Mục tiêu của Tifa" bị coi là dòng bị che; cài 2 xe mà thành phố chỉ gửi được 1 (nay nhớ trong ngày, chia lại quân); số chuyến tối đa cũ vẫn giới hạn lượt khi bật tự chọn cấp.
- Chiến lực quái đo được: Lv.1 600, Lv.4 2.100, Lv.5 3.600, Lv.6 4.800, Lv.7 6.400, Lv.9 20.520.
- Sửa sau lượt cuối, chưa chạy lại trên máy: đọc số 10, suy ra cấp kế tiếp khi không đọc được, kiểm bề rộng dòng chữ.
- Chưa gặp: thua trận, thử cấp cao hơn khi quân yếu hơn quái, 2 xe trở lên cùng lúc, popup "Đã có người đang hành quân", bấm tự chọn cấp từ app thật.

## H. Chạy thật nhiều xe trên Pear (Lv.16, Phone 4), 31/12 22:26–23:06
- 15 chuyến, thắng cả 15: 2 xe → Lv.14 rồi 15; cài 4 xe nhưng Pear chỉ gửi được 3 → Lv.13 rồi 14. Chia quân đều (33.734 / 33.395 / 33.899).
- Pear 135.000 quân, sức chứa 50.500: 1 xe đủ quân = 37%; 2 xe cùng đi thì xe hai = 59% số còn lại.
- Sửa thêm: cả vòng đánh cùng một cấp; nhớ phần trăm vừa xe (bớt 2 lần nhập); đổi sang số xe thật thì mang theo cấp và các chuyến chờ kết quả; đọc kết quả giữa lượt khi có thể lên cấp; mỗi vòng xe cuối được thử một lần; không thấy quái thì tìm lại cùng cấp một lần rồi mới hạ; ô phần trăm "54" và số bị rìu quái che (65.500 → 5.500).
- Chiến lực quái: Lv.14 65.500, Lv.15 84.100.
- Chưa gặp trên máy thật: xe cuối thử cấp cao hơn, thua trận, popup "Đã có người đang hành quân".

## I. Pear, 3 xe tới khi hết điểm cơ động, 31/12 23:08–23:26
- 11 chuyến, thắng 9, thua 2. Lần đầu thấy trên máy thật: xe cuối thử cấp cao hơn (thắng), cả đội lên cấp giữa lượt, thua trận, bot tự hạ cấp (15 → 14).
- Lv.15 (quái 84.100): thắng với 76.613 (0,91), 115.139 và 128.345; thua với 66.866 (0,80) và 61.212 (0,73).
- Nguyên nhân thua 1: một xe về nhà lúc đang chuẩn bị thì xe sắp đi lấy 48–50 nghìn quân thay vì 45 nghìn, xe sau chỉ còn 36–39 nghìn. SỬA: nhớ số quân một phần đều, không xe nào lấy hơn (dư 3%).
- Nguyên nhân thua 2: cấp đã thắng một lần thì xe nào từ 0,70 cũng được đi. SỬA: phải gần bằng trận thắng yếu nhất ở cấp đó (kém không quá 0,02; từ 0,95 trở lên thì luôn được đi); yếu hơn thì cả đội hạ cấp trước khi thua.
- SỬA thêm: xe có titan thắng cấp trên thì chỉ nâng cả đội khi xe yếu nhất cũng đủ sức; thua thì tính cho các xe yếu nhất, mốc thử lại = xe mạnh nhất trong số đó + 0,05.
- Ba chỗ sửa này mới qua kiểm tra tự động, chưa chạy lại trên máy (Pear còn 2 điểm). Chưa gặp: popup "Đã có người đang hành quân".

## J. Pear, 3 xe, chạy lại sau khi sửa, 31/12 23:44 – 01/01 00:10
- 13 chuyến, thắng cả 13. Quân mỗi xe đều nhau (44.161–44.909). Lv.14 → xe cuối thử Lv.15 với 76.148 (0,905) và thắng → cả đội lên Lv.15, 2 chuyến sau đều thắng; xe yếu nhất 75.450 (0,90).
- Lên cấp chậm (sau 8 chuyến ở Lv.14) vì lần đọc đầu mới có 2 xe đánh xong nên giữ số cũ 61.212. SỬA: tính chiến lực cả xe còn trên đường. Chưa chạy lại trên máy.
- SỬA: có thêm xe ở nhà thì gõ thẳng 50 → 33 thay vì 50 → 25 → 33. Chưa chạy lại trên máy.
- Chưa gặp: popup "Đã có người đang hành quân".

## K. Khu đất cuối sau Chủ thành Lv.13 (người dùng nhắc và duyệt 01/01) [ĐÃ CODE, chưa chạy máy, chưa commit]
- Trước đây bấm nâng 12 → 13 là báo "khai phá xong", nên không ai chiếm ô đất mà Lv.13 mở ra.
- Nay chỉ xong khi Chủ thành đã Lv.13 VÀ không còn ô nào mở. Còn đang xây thì dùng tiếp tăng tốc, tới giờ quay lại. Ô đòi trên 13 vẫn để người dùng.
- Tài khoản đã báo xong theo luật cũ (thiếu dấu last_plot) được chạy khai phá thêm một lần, nếu kịch bản có tác vụ khai phá.
- Mẫu đầu được giữ ở cấp 13 tới khi chiếm xong khu cuối, tối đa 3 ngày; thành phố đã từ cấp 14 hoặc bot chưa từng khai phá thì sang Mẫu sau ngay.
- Kiwi, Phone 4, 01/01 00:45 (109 giây): đọc đúng Chủ thành Lv.13, không thấy ô khai phá nào còn mở, báo xong; không nâng nhầm, không đánh nhầm. Ô cuối của Kiwi có lẽ đã được chiếm trước đó, nên đoạn "Lv.13 → chiếm ô cuối" CHƯA thấy trên máy thật.
- Kiwi còn 2 khu "Giải phóng quảng trường" (việc của Phát triển thành phố, đánh bằng quân): khu +4 cứ địa tài nguyên và khu Xưởng công nghệ; mỗi khu địch 86.400, quân Kiwi 81.508,5. Chỉ mở bảng xem, không đánh.
- Lychee, Phone 5, 01/01 01:00–01:04 [ĐÃ CHẠY THẬT, ĐÚNG]: khu đất cuối (viền cam, góc dưới bên phải) còn nguyên dù Chủ thành đã Lv.13; bản cũ ghi "đã làm xong hẳn" nên bỏ qua. Bản sửa tìm ra ở giây 36, đánh 3 lượt (2 lần Chơi lại, rồi Bỏ qua), nhận quà, đọc Lv.13, báo xong sau 210 giây. Không nâng gì, không dùng tăng tốc. Chưa thử qua app (cờ last_plot, chạy thêm một lần cho tài khoản cũ).

## L. Xưởng công nghệ (thấy trên Lychee, Phone 5, 01/01) [NGƯỜI DÙNG CHỌN BỎ QUA, đã code]
- Phát triển thành phố bấm biểu tượng "tu sửa" 4 lần rồi ghi "bấm không phản hồi", mất 2 phút mỗi lượt: bảng mở ra có điều kiện chưa đủ, nút "Tu sửa" xám, bot không nhận ra màn này. Rambutan (Phone 1, 00:09) cũng vậy.
- Điều kiện: Chủ thành Lv.13 (đủ) + công nghệ "Vụ nổ công nghệ" Lv.1, nhánh Quân sự. "Chuyển tiếp" chỉ đưa camera tới Trung tâm khoa học.
- Chuỗi: Trưng binh I Lv.1 (1.050 lương + dầu, 3 phút 57) → Lực lãnh đạo I Lv.1 (cần TTKH Lv.9; 12.578 lương + dầu, 35 phút 41) → Vụ nổ công nghệ (cần TTKH Lv.13; 300.000 lương + dầu, 1 giờ 51). TTKH của Lychee đang Lv.9; lên Lv.10 cần 22.840 dầu, 2 giờ 52, đủ điều kiện.
- Ảnh: aoz_scratch/lp/live (p5_c, q0–q4, v1, sv5).
- Người dùng (01/01): farm không cần Xưởng công nghệ, gặp thì bỏ qua. Phát triển thành phố đọc tên trên bảng: không tu sửa, cũng không đánh chiếm khu này; không tính là "còn việc" nên tác vụ vẫn tự kết thúc được. Công trình khác chưa đủ điều kiện tu sửa thì đóng bảng ngay, vẫn tính còn việc.
- Chạy thật Lychee, Phone 5: bỏ qua sau một lần bấm (khoảng 7 giây, trước là 2 phút), icons = 0, kết thúc đúng. Bản đồ đo lệch nên bấm lại nó một lần nữa, cũng bỏ qua. Khu chưa chiếm (Kiwi) mới thử bằng ảnh thật, chưa chạy máy.
