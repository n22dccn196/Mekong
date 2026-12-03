# Mekong MLOps — nghiệm thu lại private preview ngày 2026-11-23

Máy: [Windows host], Windows 11. Checkout: D:\CodexProjects\MekongMLOps. Phiên điều khiển dùng SSH identity đã xác minh, StrictHostKeyChecking và known_hosts; không chuyển dữ liệu project về máy điều khiển.

## Kết luận

- PASS — preview native trên Windows 11, listener loopback 8101 và Tailscale Serve HTTPS 8444 tailnet-only hoạt động. API trả 35 trạm theo phạm vi người dùng xác nhận.
- PASS — dữ liệu recent MRC thật tiến từ chu kỳ 18:30Z sang 18:45Z ngày 2026-11-22; hai trạm có forecast đã kiểm chứng cũng có forecast_generated_at tiến theo.
- PASS — pytest Windows 11: 69 passed, 2 cảnh báo deprecation. Python compile và git diff --check đạt.
- BLOCKED — kiểm tra trực quan desktop/mobile. Browser không điều hướng khỏi about:blank nên không có ảnh hoặc xác nhận tương tác UI.
- NOT_RUN — phép thử từ một máy ngoài tailnet để chứng minh 8444 bị chặn. Cấu hình Serve báo 8444 tailnet-only; chưa có phản hồi từ client ngoài tailnet.
- BLOCKED — archive lịch sử MRC. DNS phân giải nhưng TCP 443 từ Windows 11 thất bại; trang Swagger và catalog CKAN timeout. Không tải archive hoặc chạy benchmark archive.
- HELD — chưa thay đổi GitHub Pages, nhánh gh-pages, Funnel 8443 hoặc API public 8100. Giữ public hiện tại đến khi người dùng hoàn tất kiểm tra preview bằng trình duyệt.
- NOT_RUN — huấn luyện lại, promote model, kiểm định ngưỡng lũ, xác suất vượt ngưỡng và hiệu chuẩn khoảng 80%/95%.

## Checkout, cấu hình và rollback

HEAD trước khi sửa: e1fdd690dcf71b8f2132754413c8f1003689d12a, nhánh milestone-2-mlops-local. Mã preview được commit nội bộ tại fe2e0e04ff7b7ef7b1f0a681118a17942b86af1e. main không đổi: d77a8a025793e583aff73d61ac463f1a2dc97568.

Phạm vi hiển thị được ghi trong artifacts\mrc\portfolio_demo\display_scope_manifest.json, SHA-256 795CBD2130FB764FD9FFCCBD98C1E2ECF3C148D847F03496728655A9859904AF. Manifest khớp bảng 35 trạm: 17 Vietnam targets và 18 verified upstream; người dùng xác nhận quyền hiển thị trong phiên này. Đây là operator attestation; không có giấy phép MRC riêng đính kèm.

Manifest benchmark và rights_manifest hiện hành vẫn giữ phạm vi hai ID 019803, 039801, cùng SHA-256 527D3672DC33E798EAEA3846793B7D20A116193130160FB35CFA5EF891267924. Vì vậy forecast không mở rộng sang 33 trạm còn lại. Nhánh gh-pages trên GitHub vẫn ở 555e26dfd91e72d962f3445d9d8461f361f3e60a; API public vẫn trả 019803 và 039801. Không push, force-push hoặc sửa main.

Task hiện có:
- MekongMRCRecentCollector: Ready; run 20261122T185542Z hoàn tất 2026-11-22T18:56:52.915558Z, exit 0.
- MekongPortfolioDemoReadOnlyApi: Running trên 127.0.0.1:8100.
- MekongPortfolioPrivatePreview: Running trên 127.0.0.1:8101 sau khi khởi động lại bằng helper hiện có.
- Tailscale Serve 8444 -> 127.0.0.1:8101, tailnet-only.
- Tailscale Funnel 8443 -> 127.0.0.1:8100, public; giữ nguyên.
Không reboot, cài Docker, bật WSL hoặc thay đổi Windows 10.

## Bằng chứng Windows 11

- GET http://127.0.0.1:8101/healthz: 200; GET /: 200; /v1/preview/overview: 35 trạm; /v1/preview/references: 200.
- HTTPS 8444 /healthz: 200 khi gọi từ Windows host.
- HTTPS Funnel 8443 /v1/public/overview: 200 khi gọi từ Windows host, đúng hai ID 019803,039801.
- GitHub Pages URL https://n22dccn196.github.io/Mekong/: HTTP 200 từ Windows host. Đây là HTTP probe, không phải kiểm tra trong trình duyệt desktop/mobile hay client ngoài tailnet.
- CORS preflight đến API 8100 với Origin https://n22dccn196.github.io: 204 và chỉ trả Allow-Origin cho origin này. Origin thử https://not-approved.example: 403, không có Allow-Origin.
- Pages settings API không được xác nhận lại trong lần này. Trang public và remote gh-pages hiện có vẫn phản hồi; chưa có thay đổi nào được phát hành.
- Browser đã được chọn theo URL preview nhưng điều hướng, DOM và screenshot đều lỗi trước khi tải trang; tab vẫn about:blank. BLOCKED, không dùng phương tiện khác để vượt hạn chế này.

## Quan trắc MRC và forecast

Overview private-preview tại 2026-11-22T18:59:21Z trả 35 trạm:
- LIVE_VERIFIED: 18.
- LIVE_BLOCKED: 15, gồm 10 trạm không có measurement và 5 trạm mới có một lần tăng timestamp, chưa đủ hai lần tăng liên tiếp.
- STALE: 2.
Forecast: READY 2; NOT_ELIGIBLE_NO_VERIFIED_BENCHMARK 21; BLOCKED_NO_MEASUREMENT 10; STALE 2.

Chu kỳ API thứ nhất có observation 18:30Z. Chu kỳ thứ hai có observation 18:45Z:
- Đại Ngãi 039812: 1.728 m lúc 18:30Z, nhận 18:41:32Z; sau đó 1.733 m lúc 18:45Z, nhận 18:56:28Z. Trạng thái LIVE_VERIFIED. Không forecast vì thiếu benchmark theo trạm.
- Châu Đốc 039801: số đo 18:30Z -> 18:45Z; forecast_generated_at_utc 18:42:09Z -> 18:57:04Z.
- Tân Châu 019803: số đo 18:30Z -> 18:45Z; forecast_generated_at_utc 18:42:09Z -> 18:57:04Z.
Hai trạm có forecast đều trả các kỳ 15 phút, 1 giờ và 6 giờ, model_version mekong-ridge-15m-step1-144988bd250f. Đây là bằng chứng API/collector trên server. Không phải bằng chứng rằng trình duyệt đã tự cập nhật.

Ở snapshot 18:59:21Z, hai trạm stale là 985203 Vam Kenh (measurement mới nhất 2026-10-27T16:30:00Z; tuổi 37589.4 phút) và 013102 Thakhek (2026-11-22T18:00:00Z; tuổi 59.4 phút; ngưỡng freshness 30 phút).

Mười trạm chưa có measurement: 451305 Ban Don, 908001 Cho Lach, 450701 Duc Xuyen, 450502 Giang Son, 440201 Kontum, 901503 Long Dinh, 908002 My Hoa, 981702 Tra Vinh, 980601 Vam Nao, 902602 Vi Thanh. Năm trạm có measurement nhưng chưa đủ hai lần tăng liên tiếp: 013101 Nakhon Phanom, 012703 Paksane, 013901 Pakse, 013401 Savannakhet, 011901 Vientiane KM4. CSV nghiệm thu ghi timestamp, receive time, tuổi, forecast gate và metadata gap riêng cho từng trạm.

Metadata: cả 35 payload không có trường unit tường minh (giá trị water_level_m và tham chiếu biểu đồ MRC là m); không có timezone địa phương; không có quality flags. 33 trạm thiếu datum được xác minh; 019803 và 039801 có tham chiếu datum PMFM. Không suy luận datum hoặc metadata còn thiếu.

Collector manifest run 20261122T185542Z: catalog 79; chọn 35; 25 request thành công và 10 thất bại/không có measurement; 27 điểm mới, 71988 điểm không đổi, 0 sửa, 0 duplicate, 0 timestamp thiếu; 18 trạm có proof tăng measurement. Manifest vẫn ghi usage_rights NOT_ASSESSED, training_eligible=false, forecast_display_allowed=false và model_promotion_allowed=false. Quyền hiển thị theo phạm vi mới là xác nhận của người dùng; chưa có tài liệu MRC riêng để thay cho các cờ source-use trong run. Không train hoặc promote trong lần này.

Các forecast hiện có tiếp tục dùng report đã khóa mrc-water-level-v1; chỉ hai ID benchmark 019803 và 039801 được trả forecast point. Không bật xác suất, cảnh báo vượt ngưỡng hoặc dải 80%/95%. Ngưỡng trạm, datum hiệu lực và event holdout còn thiếu.

## Bản tin chính thức

- MRC RFDMC Weekly Bulletin: trang chính thức hiện ghi issue date 15/11/2026 và dải ngày 16/11–23/11/2026; chỉ có độ chính xác theo ngày, không thấy issue time. Tại ngày UTC 2026-11-22 trạng thái trong dải ngày công bố. Preview giữ link nguồn, không sao chép nội dung bulletin: https://ffw.mrcmekong.org/bulletin.php
- MRC FFG: trang chính thức vẫn hiển thị sản phẩm ngày 2026-01-12 00:00 UTC, đã cũ; chỉ giữ liên kết, không tích hợp FFG: https://ffw.mrcmekong.org/ffg.php
- Hai lớp vẫn tách biệt: bulletin MRC chính thức và forecast nghiên cứu Mekong MLOps. Không phát cảnh báo ra ngoài.

## Archive và benchmark

Trong lần kiểm tra này, data-services.mrcmekong.org phân giải về 202.62.105.243 nhưng Test-NetConnection TCP 443 trả False tại 2026-11-23 01:52:50 +07. Truy cập Swagger https://data-services.mrcmekong.org/ và catalog https://ckan.mrcmekong.org/dataset/hydromet từ công cụ web đều timeout. Không gửi truy vấn lịch sử mới hoặc tải archive khi transport và quyền lưu trữ/huấn luyện chưa được xác minh. Biên bản trước đã ghi một truy vấn một ngày cho 039812 timeout; điều đó không xác lập giới hạn ngày, cadence archive hay mốc bắt đầu dataset.

Các MAE persistence/Ridge từ holdout cũ không được tính lại trong lần nghiệm thu này. Không có benchmark archive mới, không có threshold-event metrics, false-alarm/miss/lead-time, xác suất hoặc calibration bands mới.

## Kiểm thử và log

- Windows 11 native compile: PASS.
- Windows 11 pytest: 69 passed, 2 dependency deprecation warnings, exit 0.
- git diff --check: PASS.
- Node JS syntax check: NOT_RUN vì node.exe không có trong PATH.
- Browser desktop/mobile, ảnh chụp, map/table/chart interaction và hai chu kỳ auto-refresh nhìn thấy trong UI: BLOCKED/NOT_RUN.
- Log test: artifacts\mrc\portfolio_demo\acceptance\2026-11-23\pytest-windows11.log
- Compile log: artifacts\mrc\portfolio_demo\acceptance\2026-11-23\compile-windows11.log
- Collector manifest: artifacts\mrc\telemetry\recent\runs\20261122T185542Z\manifest.json
- Collector logs: artifacts\mrc\telemetry\recent\logs\collector.log và artifacts\mrc\portfolio_demo\logs\collector-cycle.log
- Preview log: artifacts\mrc\portfolio_demo\logs\private-preview.log
- Snapshot/CSV và SHA-256 từng file: artifacts\mrc\portfolio_demo\acceptance\2026-11-23\acceptance-manifest.json

## Cần người dùng kiểm tra preview

Từ thiết bị đã kết nối tailnet, mở:
https://[private host][preview port redacted]/

1. Trên desktop, chọn Đại Ngãi 039812 từ bảng rồi từ bản đồ; xác nhận cùng trạm được chọn trên biểu đồ. Xác nhận measurement 18:45Z / receipt 18:56:28Z, trạng thái fresh, forecast bị chặn do thiếu benchmark.
2. Chọn Châu Đốc 039801 và Tân Châu 019803; xác nhận ba kỳ forecast 15m/1h/6h và model version. Kiểm tra cảnh báo stale ở Vam Kenh/Thakhek và trạng thái no-measurement ở các trạm liệt kê phía trên.
3. Kiểm tra MRC bulletin date/source link và FFG source link; không xem chúng là forecast nghiên cứu của project.
4. Trên mobile, kiểm tra bảng, bản đồ, biểu đồ và forecast cards không tràn màn hình; thử chọn trạm từ bảng và bản đồ.
5. Để trang mở qua ít nhất hai chu kỳ collector tiếp theo, không tự tải lại; gửi lại measured_at_utc và forecast_generated_at_utc hiển thị cùng ảnh desktop/mobile.

Sau xác nhận này mới xem xét cập nhật frontend gh-pages/API public. Hiện public vẫn ở gh-pages 555e26dfd91e72d962f3445d9d8461f361f3e60a và Funnel 8443 -> API 8100; rollback state đã được giữ nguyên. Có thể dừng riêng preview bằng:
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\windows\PortfolioPreview.ps1 -Action Stop
