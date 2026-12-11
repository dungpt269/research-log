# Log Lens: xem và phân tích log Spring Boot trong trình duyệt

Một file HTML duy nhất (`dist/log-lens.html`), chạy offline trên Edge/Chrome, không cần cài đặt. Dữ liệu log chỉ được đọc trên
máy, không gửi đi đâu.

## Dùng nhanh

1. Tạo file: `python web/build.py` (tạo `web/dist/log-lens.html`)
2. Mở `log-lens.html` bằng Edge hoặc Chrome
3. Bấm **Mở thư mục** và chọn thư mục log (ví dụ `D:\project\ensemble\logs`), hoặc kéo thả file/thư mục vào trang. Đọc được
   `.log` và `.gz` (file xoay vòng `spring.log.YYYY-MM-DD.0.gz`). Các file được sắp xếp theo thời gian của dòng log đầu tiên.
4. Tick **Theo dõi** để tự đọc thêm khi `spring.log` được ghi tiếp (kiểm tra mỗi 2 giây). Tính năng này chỉ có khi mở bằng
   thư mục. Chỉ phần mới ghi thêm được đọc và phân tích, nên vẫn nhanh với log lớn. Nếu file bị xoay vòng, có file mới hoặc
   file cũ thay đổi, trang sẽ nạp lại toàn bộ.
5. **▾** cạnh "Mở thư mục" (và màn hình trống) có danh sách 5 thư mục mở gần đây. Bấm để mở lại; trình duyệt sẽ hỏi lại quyền đọc.
6. **＋ Thư mục** thêm một thư mục log khác vào bộ đang xem, ví dụ `service-batch\logs` cạnh `service-api\logs`. Các dòng được xếp
   chung theo thời gian. Tab Logs có chip để ẩn/hiện từng nguồn và chấm màu nguồn ở mỗi dòng; restart được tính riêng cho từng nguồn. Khi process cũ và mới cùng ghi xen kẽ lúc chuyển giao, việc quay lại PID vừa ghi trong 10 phút không tính là restart.
   Khi theo dõi nhiều nguồn, chỉ file mới nhất của nguồn cuối cùng được đọc thêm; file của nguồn khác thay đổi thì trang nạp lại toàn bộ.

### Mở từ chuột phải trong Explorer

Đăng ký một lần cho tài khoản Windows (HKCU, không cần admin; cần có `dist/log-lens.html`):

```powershell
powershell -ExecutionPolicy Bypass -File tools\register-log-lens-menu.ps1
```

Sau đó chuột phải file `.log` / `.gz` / `.out` hoặc một thư mục → **Mở bằng Log Lens** (Windows 11: trong "Show more options"
hoặc Shift+F10). `tools\log-lens-open.ps1` chạy một server nhỏ chỉ trên `localhost`, với một mã ngẫu nhiên trong đường dẫn, chỉ
phục vụ trang và đúng file/thư mục đã chọn, rồi mở trình duyệt mặc định. **Theo dõi** dùng được ngay, chỉ tải phần mới ghi thêm.
Mở thư mục thì file xoay vòng mới xuất hiện cũng được nạp. Server tự tắt sau 15 phút không có yêu cầu nào (đóng tab rồi chờ). Gỡ
bằng `-Uninstall`; đổi chỗ thư mục `tools` thì chạy lại script đăng ký.

File lớn được đọc theo stream (kể cả `.gz`), nên trang không giữ hai bản của cùng một file trong RAM. Giới hạn: một file sau khi
giải nén tối đa 4 GB.

## Các tab

| Tab | Nội dung |
| --- | --- |
| **Tổng quan** | Số dòng, ERROR/WARN, request 4xx/5xx/chậm, restart. Biểu đồ số dòng theo thời gian, xếp chồng theo level, có dải W/E riêng để lỗi không bị chìm và vạch đánh dấu restart/khởi động lỗi. Kéo trên biểu đồ để chọn khoảng thời gian cho mọi tab. Danh sách vòng đời ứng dụng (khởi động lỗi kèm nguyên nhân gốc), lỗi nổi bật, API chậm nhất, các class ghi nhiều log nhất (có nút "+ nhiễu"). |
| **Logs** | Toàn bộ dòng log (virtual scroll, hàng triệu dòng vẫn mượt). Lọc theo level, class, thread, REQUEST-ID; tìm toàn văn, kể cả stack trace và body (chuỗi thường hoặc regex). **Ẩn nhiễu** theo quy tắc sửa được. Bấm một dòng để xem đầy đủ: stack trace tô màu (code `jp.ensemble` được làm nổi), xem ngữ cảnh ±50 dòng, mở request. |
| **Requests** | Mỗi REQUEST-ID một hàng, ghép từ `LOGGING REQUEST/PAYLOAD/RESPONSE`: method, path, status, thời gian xử lý, user, số dòng ERROR. Chi tiết gồm query, body request/response dạng JSON đẹp, headers, và các dòng log cùng thread giữa REQUEST và RESPONSE. Nút **⧉ Copy cURL** dựng lại request thành lệnh cURL để import vào Postman (xem bên dưới). |
| **Lỗi & cảnh báo** | ERROR/WARN gộp theo "dấu vân tay" (class + message đã thay số/UUID, kèm nguyên nhân gốc `Caused by`). Các dòng cùng level (ERROR hoặc WARN) ghi liền nhau trên cùng thread của cùng process, cách nhau ≤ 50 ms, tính là một lần và thuộc nhóm của dòng đầu, kể cả khi khác class (ví dụ 3 dòng của `ExceptionInterceptor`, hoặc `TsoClient` rồi `StrategyTSO03`). Có biểu đồ theo ngày, số request bị ảnh hưởng, mẫu stack trace. |
| **API** | Thống kê theo endpoint (gộp segment id thành `{id}`): lượt gọi, 4xx, 5xx, p50/p95/max, số user. Bấm để xem các request của endpoint đó. |
| **Batch** | Chỉ hiện khi log có cặp START/END. Mỗi lần chạy job (vd. `TSO · executeTSO03`, `RIKEN · executeRiken01`) một hàng: thời gian, trạng thái OK / LỖI (có dòng ERROR cùng thread) / CHƯA XONG (không có END). Bảng theo job: số lần, số lần lỗi, p50/p95/max, lần chạy cuối. Bấm một lần chạy để xem các dòng log của nó. |

**Các bước xử lý** (chi tiết request): các cặp `DREAM - <request id> ==>START-fn<==` / `END-fn` của `LogUtil` trong request, kèm
thời gian và thanh tỷ lệ so với cả request. "KHÔNG END" nghĩa là hàm thoát bằng exception.

**Mở code từ stack trace**: frame của `jp.ensemble…` là link mở đúng file và dòng trong IntelliJ (`idea://`) hoặc VS Code
(`vscode://`), chọn trong **⚙ Cài đặt → Code**. Cùng chỗ đó khai báo thư mục nguồn cho từng package
(mặc định `jp.ensemble.apiserver` và `jp.ensemble.servicebatch`). Trên Windows, IntelliJ không tự nhận link `idea://`; đăng ký một lần cho tài khoản Windows (HKCU, không cần admin):

```powershell
powershell -ExecutionPolicy Bypass -File tools\register-idea-protocol.ps1
```

Script tự tìm `idea64.exe` từ shortcut trong Start menu (hoặc truyền `-IdeaExe <đường dẫn>`), rồi cho link chạy
`tools\open-in-idea.ps1`, script này chỉ mở file có thật bằng `idea64.exe --line <n> <file>`. Gỡ bằng `-Uninstall`.
Lần đầu bấm link, trình duyệt hỏi có cho mở ứng dụng ngoài không. Đổi chỗ để thư mục `tools` thì chạy lại script đăng ký.

**Lỗi mới sau deploy** (tab Lỗi): "So với lần khởi động" chọn một mốc khởi động (mặc định lần gần nhất). Nhóm lỗi có lần xuất
hiện đầu tiên sau mốc đó được gắn nhãn **MỚI**; "Chỉ lỗi mới" để lọc. Ở Tổng quan, mỗi lần khởi động ghi "+N lỗi mới".

**Thiếu message i18n**: gom các dòng `Can not found message with code …` theo key, kèm mã lỗi, message mẫu và API. Có thẻ ở
Tổng quan và nút **Báo cáo i18n** ở tab Lỗi (xuất CSV/MD).

**Theo dấu user** (tab Requests): nhập User ID (có gợi ý các user nhiều request nhất), hoặc bấm vào user trong chi tiết request, để
xem thẻ tóm tắt: số request, lỗi, các API đã gọi và biểu đồ theo thời gian.

**Báo cáo**: nút **Báo cáo** tạo bản tóm tắt Markdown cho một ngày hoặc khoảng thời gian đang chọn: level, request, vòng đời,
lỗi nổi bật (đánh dấu MỚI), API lỗi/chậm, thiếu i18n, job lỗi. Copy hoặc tải `.md`.

**Bộ lọc trên URL và bộ lọc đã lưu**: trạng thái lọc của tab đang xem nằm trên URL (`#logs?lv=01111&q=…&from=…&to=…`). Copy link
để mở lại đúng bộ lọc. Người nhận cần mở cùng bộ log thì link mới có ý nghĩa. Nút ★ lưu bộ lọc có tên trong trình duyệt.

**Regex** (nút `.*`): `^` và `$` khớp theo từng dòng, không chỉ đầu/cuối cả entry. Không phân biệt hoa thường.

**Beautify** (nút `{ } Beautify` trong panel chi tiết, phím `b`): tìm các đoạn JSON trong log (body request/response, message)
và định dạng lại có thụt lề, tô màu. Mỗi khối JSON cao tối đa 420px, dài hơn thì có thanh cuộn riêng. JSON bị logger cắt giữa
chừng vẫn được thụt lề và có ghi chú "bị cắt bớt". Nút **⧉ Copy** ở góc mỗi khối copy JSON đã định dạng. Trạng thái bật/tắt được nhớ trong trình duyệt.

**Copy cURL** (chi tiết request): URL lấy từ `X-Forwarded-Proto` + `X-Forwarded-Host` (+ cổng nếu khác 80/443) + path + query.
Header giữ lại những gì ảnh hưởng tới API (`Accept`, `Content-Type`, `timezone`, `Accept-Language`, `X-API-Key`…); bỏ các header
của trình duyệt/proxy (`Host`, `X-Forwarded-*`, `sec-*`, `Origin`, `Referer`…). Body JSON lấy từ `LOGGING PAYLOAD`. Trong Postman:
**Import → Raw text**, dán vào là xong. Hai việc cần làm tay:
- Log không ghi header `Authorization` (`LoggingService` cố tình bỏ qua), nên lệnh có sẵn `Authorization: Bearer {{token}}`. Hãy đặt
  biến `token` trong environment của Postman, hoặc sửa trực tiếp.
- Request upload (`multipart/form-data`) không có body trong log, nên lệnh có trường `file=@"/path/to/file"`. Hãy chọn lại file trong
  tab Body của Postman.

Xuất kết quả: Logs ra `.log`; Requests, Lỗi và API ra CSV (UTF-8 có BOM, mở bằng Excel được) hoặc Markdown.

## Phím tắt

`1`…`6` chuyển tab · `/` tìm kiếm · `j`/`k` hoặc `↓`/`↑` dòng sau/trước · `n`/`N` ERROR kế tiếp/trước · `w`/`W` WARN hoặc ERROR
kế tiếp/trước · `c` ngữ cảnh ±50 dòng · `b` bật/tắt Beautify · `g`/`G` đầu/cuối · `Esc` đóng chi tiết. Ctrl+click một chip level để chỉ giữ level đó.

## Quy tắc nhiễu

Mỗi dòng: `class :: regex message`. Phần class là chuỗi con (hoặc `/regex/`); bỏ `:: …` để ẩn mọi dòng của class. Mặc định ẩn
Batch B008 (2 dòng mỗi phút), `CommonsRequestLoggingFilter` và log kết nối Socket.IO. Quy tắc được lưu trong trình duyệt
(localStorage).

## Hiệu năng (đo trên file 67 MB, 230 nghìn dòng log)

| | Log Lens | research-log (PyQt) |
| --- | --- | --- |
| Nạp + phân tích | ~0,3 giây (trình duyệt), ~0,6 giây (Node) | chưa đo |
| RAM cho dữ liệu | ~80 MB (~1,2 lần dung lượng file) | ~4–5 lần dung lượng file |
| Tìm toàn văn | ~0,35 giây | chưa đo |

Với file giả 199 MB, 1,6 triệu dòng: đọc ~1,3 giây + phân tích ~0,4 giây (bản `.gz` 22 MB: ~1,4 + 0,4 giây). Cuộn tới dòng
cuối vẫn chính xác. Regex trên toàn bộ 1,6 triệu dòng mất khoảng 0,5 giây, nhanh gấp 2,5–3 lần so với test từng dòng. Gõ liên tục
trong ô tìm kiếm thì truy vấn cũ bị hủy, chỉ kết quả cuối được hiển thị.

Lý do: text của mỗi file được giữ một lần dưới dạng byte UTF-8. Mỗi dòng log chỉ là một hàng trong các mảng kiểu
(`Uint32Array`, `Float64Array`…) chứa offset, thời gian, level, id thread/class. Message chỉ được giải mã khi cần hiển thị.
Mọi việc đọc, lọc và tìm kiếm chạy trong Web Worker nên giao diện không bị đứng.

## Cài đặt (⚙)

- **Code**: editor (IntelliJ / VS Code) và ánh xạ `package = thư mục nguồn`, mỗi dòng một cặp.
- **Nhiễu**: quy tắc nhiễu (xem trên).
- **Mẫu job**: mỗi dòng `regex START => regex END`. Nhóm bắt được dùng làm nhóm / key / function; dòng END phải cùng thread và
  cùng giá trị nhóm. Mặc định nhận cặp `LogUtil` và `*** Start x` / `*** End x`.

## Cấu trúc

```
web/
├── src/
│   ├── parser.js    # đọc byte → bảng cột (header, dòng nối tiếp, stack trace), đọc tiếp được theo từng phần
│   ├── analyze.js   # request, nhóm lỗi, API, restart/khởi động, span START/END, i18n, regex theo cửa sổ
│   ├── worker.js    # stream file/gz, nạp, đọc thêm khi theo dõi, truy vấn/lọc/tìm kiếm (Web Worker)
│   ├── shared.js    # hàm thuần dùng chung: định dạng, cURL, JSON, cuộn, link editor, trạng thái URL, báo cáo
│   ├── app.js       # giao diện: tab, bảng ảo, biểu đồ, phím tắt
│   ├── styles.css
│   └── index.html   # khung trang, build.py nhúng các file trên vào
├── tools/           # Windows: menu "Mở bằng Log Lens" (log-lens-open.ps1), link idea:// mở IntelliJ (open-in-idea.ps1)
├── build.py         # tạo dist/log-lens.html
└── test/            # run-all.js chạy mọi *.test.js
```

## Test

```bash
node web/test/run-all.js                     # mọi test; dùng thêm log thật ở D:/project/ensemble nếu có
node web/test/parser.test.js <thư mục log>   # parser trên thư mục khác
node web/test/batch.test.js <thư mục log>    # span START/END trên log service-batch khác
```

Để thử giao diện với một thư mục log mà không cần chọn tay: phục vụ trang và thư mục log trên cùng một server local, rồi mở
`log-lens.html?src=<url thư mục log>`. Trang sẽ đọc mọi file log có trong danh sách thư mục. Lặp `src=` để nạp nhiều nguồn.
