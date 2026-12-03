# Protocol MRC water-level forecast v1

**Evidence status:** LOCKED_BEFORE_HOLDOUT; **holdout status:** NOT_OPENED_NO_ELIGIBLE_MRC_HISTORY.

## Mục đích

Đánh giá Ridge và persistence theo cùng station, forecast origin, cadence và horizon trên dữ liệu MRC được cấp quyền; chọn model trên validation, hiệu chuẩn dải trên calibration riêng, rồi chỉ một lần chấm holdout đã khóa. Chưa có kết quả MRC.

## Scope và điều kiện đầu vào

- Nguồn phải là MRC và rights manifest dataset-specific có status=AUTHORIZED, URL nguồn, giấy phép/xác nhận reuse, cadence, đơn vị, timezone từng station. Model không được train nếu thiếu một trường hoặc timezone station.
- Quan trắc cần timestamp có timezone, station ID và unit. Chuẩn hóa về UTC sau khi đã xác minh timezone nguồn. Không dùng Bearer cũ, KHDLv2, dữ liệu từ forecast bulletin để làm nhãn, hoặc dữ liệu fixture.
- Short term: cadence thực đo 15 phút hoặc cadence khác đã xác minh. Hỗ trợ +1 bước, +1 giờ và +6 giờ chỉ khi các target timestamp chính xác tồn tại.
- Daily: đầu vào phải là chuỗi MRC native-daily, dùng frequency_minutes=1440 và horizon 1. Không resample hoặc nội suy daily thành 15 phút.
- Tối thiểu 90% khoảng liên tiếp của từng station phải đúng cadence yêu cầu. Không backfill, forward-fill hoặc nội suy gap. Mỗi horizon báo số sample tạo được, station bị loại và lý do.
- Station-period được chia mùa theo giờ địa phương của station: wet tháng 6–10, dry tháng 11–5. Thiếu timezone thì không hiệu chuẩn hoặc hiển thị interval.

## Chia thời gian và lựa chọn model

Origins duy nhất được sắp theo thời gian chung, rồi chia train 60%, selection 15%, calibration 10%, test 15%. Target nằm trên hoặc chạm ranh giới partition bị purge. Test origins không xuất hiện trong train, selection hoặc calibration.

Ridge dùng StandardScaler fit chỉ trên train khi so sánh validation. Persistence dự đoán đúng mức tại origin. Ridge và persistence được chấm trên cùng hàng station/origin/horizon. Chọn MAE validation thấp hơn; nếu hòa thì chọn persistence. Ridge cuối được fit lại trên train + selection. Calibration chỉ dùng residual của tập calibration. Test chỉ được chấm sau khi protocol hash đã kiểm tra.

## Điều kiện đủ dữ liệu

- Train: tối thiểu 200 sample/station/horizon.
- Selection: tối thiểu 40 sample/station/horizon.
- Test: tối thiểu 40 sample/station/horizon.
- Báo MAE, RMSE, số hàng, station coverage và lý do bỏ qua cho từng partition và horizon.
- Chỉ xem xét Ridge promotion nếu test MAE ít nhất 5% thấp hơn persistence và test RMSE không cao hơn persistence. Nếu persistence được chọn, candidate giữ đúng nhãn persistence và vẫn phải qua kiểm tra provenance, freshness, smoke test và rollback. Promotion là per station/horizon; thiếu coverage thì không bật station đó.

## Hiệu chuẩn prediction intervals

Residual là actual - prediction, lấy từ tập calibration riêng. Dải được tính theo empirical quantile với method=higher; test không tham gia hiệu chuẩn.

- **80% ưu tiên:** tối thiểu 40 calibration residual, ít nhất 4 expected sample mỗi đuôi, và tối thiểu 40 test sample cho từng station-period-horizon. Chỉ xác nhận nếu empirical test coverage trong 75–85%, cả 3 khối test thời gian có ít nhất 10 mẫu, và khoảng coverage giữa khối lớn nhất/nhỏ nhất không quá 20 điểm phần trăm.
- **95% tùy chọn:** tối thiểu 400 calibration residual và ít nhất 10 expected sample mỗi đuôi; tối thiểu 80 test sample. Chỉ xác nhận nếu test coverage trong 90–98%, cả 3 khối có ít nhất 20 mẫu, và khoảng coverage giữa khối không quá 20 điểm phần trăm.
- Nếu không đạt bất kỳ điều kiện nào, trạng thái là NOT_CALIBRATED hoặc NOT_VERIFIED; API/UI không trả hoặc vẽ dải đó. Report giữ số mẫu, coverage, width trung bình và kết quả từng khối.

## Promotion, phục vụ và rollback

Artifact phải chứa data version, hash protocol/rights manifest, loại model, cadence/horizon, calibration theo station-period và bằng chứng test. CLI promote từ chối artifact real thiếu bằng chứng hoặc có promotion_candidate=false. 80% được ưu tiên; 95% chỉ bật riêng khi đã đạt ngưỡng hai đuôi.

Forecast online cần đo đích về để ghi score cùng origin/horizon/model version; không trộn score MRC với fixture. Khi source lỗi hoặc vượt ngưỡng age, UI vẫn hiển thị quan trắc cuối với freshness STALE và API ngừng sinh dự báo mới. Rollback dùng CLI mốc 2; giữ nguyên volume MLflow, Prometheus và Grafana.

## Trạng thái của lượt này

Protocol và hash lock được tạo trước khi có MRC holdout. Hiện feed telemetry trả 401 và lịch sử chưa có giấy phép/export cụ thể. Bulletin public là date-only, 5 ngày trễ ở lần tải này; nó chỉ dùng làm replay quan trắc/bản tin và không đủ điều kiện train hoặc hiệu chuẩn. Vì vậy không có holdout nào được mở, không có model MRC nào được train hoặc promote.
