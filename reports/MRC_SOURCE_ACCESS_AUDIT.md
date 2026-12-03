# MRC: kiểm tra nguồn, quyền và trạng thái tải

**Trạng thái:** một trang bulletin công khai đã được lấy một lần trên Windows và giữ riêng trong artifacts/mrc/. Không có tập lịch sử đủ điều kiện để train. Không dùng Bearer cũ hoặc dữ liệu KHDLv2.

## Phạm vi station có thể kiểm tra công khai

Phạm vi UI hiện tại là 23 điểm RFDMC trên trang forecast công khai: 22 forecast points trên Mekong mainstream và Jinghong (mã JIN) làm điểm quan trắc thượng nguồn. Mã station theo [MRC RFDMC overview](https://ffw.mrcmekong.org/overview.php). Đây không phải danh sách 45 trạm HYCOS. MRC mô tả 45 trạm HYCOS đang hoạt động và telemetry 15 phút, nhưng danh sách/metadata đầy đủ và quyền API chưa được xác nhận trong lượt này.

Danh sách station và trạng thái riêng cho quan trắc bulletin, telemetry, +1 bước, +1 giờ, +6 giờ, dự báo ngày và dải 80%/95% nằm trong [station-coverage.json](../artifacts/mrc/station-coverage.json). Snapshot nhận 21/23 hàng có mực nước và 21/23 hàng có ít nhất một giá trị dự báo bulletin. Hai hàng còn lại giữ trạng thái thiếu riêng, không nội suy.

## Nguồn và quyền

| Dữ liệu | Nguồn / catalog | Quyền và xác thực | Cadence, đơn vị, thời gian | Kết quả |
|---|---|---|---|---|
| Quan trắc bulletin và dự báo được MRC công bố | [RFDMC weekly bulletin](https://ffw.mrcmekong.org/bulletin.php), catalog ID: không áp dụng cho trang bulletin | Trang công khai trả HTTP 200; không cần thông tin đăng nhập cho một GET. [MRC Disclosure Guidelines 2015](https://www.mrcmekong.org/wp-content/uploads/2024/08/MRC-Disclosure-Guidelines-RevisedVer-May2015-final.pdf) cho phép sử dụng thông tin công khai của MRC cho hoạt động phi lợi nhuận như nghiên cứu với ghi công. Hướng dẫn này không phải giấy phép dataset hiện hành cho mục đích thương mại hoặc phân phối lại; snapshot chỉ lưu cục bộ. | Trang About ghi cập nhật hằng ngày trong mùa lũ tháng 6–10 và mỗi thứ Hai trong mùa khô tháng 11–5. Mực nước theo header là m. Bulletin có ngày báo cáo, nhưng không cho giờ đo hoặc múi giờ theo station; semantics được giữ date-only. | Một GET từ Windows, HTTP 200, 40,700 byte. report_date=2026-11-15, nhận 2026-11-20T16:08:32.5461928Z; chênh 5 ngày theo lịch. Thời gian phản hồi của GET ban đầu không được đo; manifest ghi NOT_MEASURED. Worker sẽ đo ở lần GET kế tiếp theo cadence công bố. Đây là replay bulletin, không phải telemetry 15 phút và không vào train. |
| Telemetry HYCOS gần thời gian thực | [MRC monitoring](https://monitoring.mrcmekong.org/); endpoint frontend https://api.mrcmekong.org/api/v1/time-series/telemetry/recent | Route lấy từ bundle JS của trang monitoring chính thức. Một GET trực tiếp từ Windows không có Authorization nhận HTTP 401 (application/problem+json). Không dùng credential nào; loại token/cơ chế cấp quyền chưa rõ. Giới hạn gọi và quyền reuse API: UNKNOWN. | Trang MRC mô tả 15 phút. Đơn vị/UTC offset/response schema chưa xác minh qua API. | BLOCKED_AUTH; không có quan trắc telemetry được tải. |
| Hydromet lịch sử và forecast API | [MRC Data API Swagger](https://data-services.mrcmekong.org/) | Swagger liệt kê GET /api/v1/hydromet/station, các route theo station và ngày, cùng GET /api/v1/forecast/{station_id}/{year}. Schema response, quyền và rate limit không hiện trong trang đã đọc. Windows connection tới OpenAPI JSON timeout; không có request dữ liệu thành công. | Cadence, đơn vị, múi giờ, khoảng ngày theo station: UNKNOWN. | BLOCKED_ENDPOINT_AND_RIGHTS. |
| Dataset lịch sử tải về | [MRC Data Portal Terms](https://portal.mrcmekong.org/about/terms-of-service) | Khách xem metadata; registered users mới tải hoặc mua dataset. Đăng ký miễn phí; phí phụ thuộc nhóm giá và loại tài khoản. Chưa tìm được dataset/catalog ID cụ thể kèm giấy phép reuse cho bộ hydromet lịch sử. CKAN Hydromet đang hiển thị “No License Provided”. | Chưa có export lịch sử; khoảng ngày, đơn vị, timezone và cadence của dataset dự kiến: UNKNOWN. | BLOCKED_NO_DATASET_SPECIFIC_LICENSE_OR_EXPORT. Không train. |

Nguồn công khai MRC nêu 58 telemetry hydromet stations và 139 station truyền thống ở trang tổng quan, còn trang HYCOS mô tả 45 trạm đang hoạt động và cadence 15 phút. Các con số này là mô tả mạng, không phải denominator coverage của lần tải. UI chỉ dùng denominator 23 điểm RFDMC đã khóa trong manifest.

## Bản tải và xử lý

- Raw HTML chỉ nằm trên Windows: artifacts/mrc/source-snapshots/rfdmc-bulletin-2026-11-20.html.
- Dữ liệu chuẩn hóa bulletin và provenance: artifacts/mrc/data-manifest.json.
- SQLite local, gồm report date, measured date và received timestamp riêng: artifacts/mrc/mrc.sqlite3.
- Không biến ngày bulletin thành timestamp UTC. Không tạo chuỗi 15 phút hoặc ngày giả. Không ghi đè report mới hơn bằng bản tin đến muộn.
- Worker dùng chung chỉ đọc trang bulletin ở cadence công bố: 08:00 Asia/Bangkok hằng ngày từ tháng 6–10, và thứ Hai mùa khô. Đây là lịch client giảm tải; MRC không công bố request limit trong nguồn đã kiểm tra. HYCOS API không được worker gọi.
- Khi tuổi dữ liệu vượt ngưỡng source cadence, API giữ số đo cuối, đặt freshness STALE và tắt dự báo mới. Model local MRC hiện không được promote.

## Điều kiện mở lại train MRC

Cần có route/lịch sử mà MRC cho phép dùng, giấy phép hoặc xác nhận quyền reuse theo dataset cụ thể, metadata station–unit–timezone–cadence và quyền xác thực API mới nếu cần. Tạo rights manifest với status=AUTHORIZED và timezone từng station; rồi chạy protocol đã khóa trong MRC_MODEL_PROTOCOL_V1.md. Script kiểm tra quyền và hash protocol trước khi đọc CSV.
