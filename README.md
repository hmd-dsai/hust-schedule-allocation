# Xếp lịch học HUST

**https://xep-lich-hust.streamlit.app**

Tool xếp lịch học từ thời khóa biểu của Đại học Bách khoa Hà Nội. Chọn các môn muốn học, tool sẽ tìm lịch tốt nhất:

- Đủ môn bắt buộc, không trùng giờ, đúng giới hạn tín chỉ
- Thêm được nhiều môn không bắt buộc nhất có thể
- Theo cách bạn muốn (Tùy chọn xếp lịch): ít ngày lên trường hay dàn đều, học buổi sáng hay chiều, tránh học sớm hoặc muộn, nghỉ trưa, ít giờ trống, gom các lớp GDTC, ngày muốn nghỉ

Sau đó bạn có thể đổi lớp, bỏ hoặc thêm lại môn ngay trên lịch, rồi copy mã lớp để đăng ký.

Lịch được lưu tự động trên trình duyệt: lần sau mở trang là thấy ngay. Bấm Chia sẻ để lấy đường link gửi bạn bè (họ xem trước, rồi chọn Dùng lịch này), hoặc Lưu file lịch để mở ở máy khác.

Góp ý, báo lỗi: hoangminhduc.als@gmail.com

---

A Streamlit app that builds timetables for HUST students with Google OR-Tools (CP-SAT).

## Run locally

Requires Python 3.11+.

```bash
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
streamlit run app.py
```

Tests: `pip install -r requirements-dev.txt`, then `pytest`. If a change is meant to alter the results, run `UPDATE_GOLDEN=1 pytest tests/test_golden.py` and review the diff.

## Publish a timetable

1. Put HUST's file, unmodified (`.xlsx` or `.csv`), in `data/<semester>/` with a `meta.json`:

   ```json
   {
       "semester": "20261",
       "updated": "2026-07-29",
       "timetable": "timetable.xlsx",
       "week_1_start": "2026-08-31"
   }
   ```

   `updated` is the date of HUST's file. `week_1_start` is the Monday of week 1 of the **academic year**, so it is the same for every semester of that year.

2. Check it: `python -m schedule_alloc.check 20261`. This shows whether the file is usable, which classes were left out, and what changed since the last commit.
3. Commit and push to `main`. The app redeploys by itself.

To update a semester, replace the file, change `updated`, and repeat steps 2 and 3. Unofficial timetables go in `data/<semester>-draft/`, which is git-ignored and only works locally.

## Command line

Copy `input/course/.json.example` to `input/course/20261.json`, list your courses, then:

```bash
python -m schedule_alloc --semester 20261 --course input/course/20261.json
```

This writes `schedule.md` and `schedule.html` to `output/`. Defaults are in `config.json`; see `--help` for all options.

## License

Copyright © 2026 Hoàng Minh Đức. Licensed under [AGPL-3.0](LICENSE): if you share this code or host a modified version, keep this notice and make your source code available under the same license.

Timetable data in `data/` and `tests/fixtures/` belongs to HUST and is not covered by this license.
