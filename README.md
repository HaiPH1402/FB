# FB Group Poster

Web tool đăng bài hàng loạt vào group Facebook bằng Selenium + Chrome profile.

## ⚠️ Cảnh báo

- Tool này dùng **Selenium giả lập trình duyệt** để đăng bài — **vi phạm ToS Facebook**.
- Account Facebook có thể bị **checkpoint, hạn chế tính năng, hoặc khóa**.
- Chỉ dùng cho **mục đích hợp pháp** (group bạn tự sở hữu, marketing cho doanh nghiệp của chính bạn). Người dùng tự chịu trách nhiệm.

## Tính năng

- Đăng text + nhiều ảnh vào nhiều group cùng lúc.
- Lên lịch đăng (chạy đúng giờ, đặt trước).
- Xoay nội dung (spin syntax `{A|B|C}`) tránh trùng lặp.
- Quản lý nhiều profile (nhiều account Facebook).
- Delay ngẫu nhiên giữa các group (tránh bị flag spam).
- Web UI tiếng Việt với log realtime.

## Cài đặt

### 1. Yêu cầu

- Python 3.10+
- Google Chrome (đã cài sẵn)
- Linux/macOS/Windows

### 2. Cài dependency

```bash
cd /home/hai/Videos/tool_FB
python3 -m venv venv
source venv/bin/activate         # macOS/Linux
# venv\Scripts\activate          # Windows

pip install -r requirements.txt
```

### 3. Chạy

```bash
python app.py
```

Mở trình duyệt: <http://127.0.0.1:5005>

## Hướng dẫn sử dụng

### Bước 1: Tạo profile và đăng nhập

1. Vào tab **Profile** → thêm profile mới (VD: `acc1`).
2. Bấm **Mở Chrome để login** → cửa sổ Chrome mới sẽ mở.
3. Đăng nhập Facebook trong cửa sổ đó.
4. Đóng cửa sổ Chrome — cookie đã được lưu vào profile.

### Bước 2: Thêm group

1. Vào tab **Group** → paste danh sách URL group, mỗi dòng 1 group.
2. Định dạng: `https://www.facebook.com/groups/abc | Tên group` (phần "| Tên" là tùy chọn).
3. **Lưu ý**: account phải đã join group trước khi đăng được.

### Bước 3: Soạn bài

1. Vào tab **Soạn bài**.
2. Nhập nội dung. Có thể dùng spin: `{Chào cả nhà|Xin chào mọi người}, hôm nay {mình|em} có {khuyến mãi|deal hot}...`
3. Đính kèm ảnh (tùy chọn).
4. Chọn profile và các group muốn đăng.
5. Đặt delay giữa các group (khuyến nghị tối thiểu 60s, an toàn 120-300s).
6. Để trống ô **Lên lịch** = chạy ngay. Hoặc chọn ngày/giờ cụ thể.
7. Bấm **Tạo job**.

### Bước 4: Theo dõi

- Tab **Job**: xem trạng thái các job (pending/running/done/error).
- Tab **Log**: xem log realtime kết quả đăng từng group.

## Giảm rủi ro bị Facebook flag

1. **Đừng spam nhiều quá**: 5-10 group/ngày cho account mới, 20-30 cho account cũ uy tín.
2. **Delay đủ lâu**: tối thiểu 60s, tốt nhất 120-300s ngẫu nhiên giữa các group.
3. **Bật spin**: mỗi group đăng nội dung khác nhau một chút.
4. **Không headless** với account quan trọng — Chrome thật ít bị detect hơn.
5. **Xoay account**: dùng nhiều profile, mỗi account đăng ít group.
6. **Account warm**: account mới nên dùng tay 2-3 tuần trước khi automate.

## Cấu trúc

```
tool_FB/
├── app.py              # Flask web app
├── poster.py           # Selenium logic
├── storage.py          # JSON persistence
├── requirements.txt
├── data/               # JSON data (groups, jobs, logs, profiles)
├── uploads/            # Ảnh đã upload
├── chrome_profiles/    # Chrome user-data-dir cho mỗi profile
├── templates/          # Jinja2 templates
└── static/             # CSS
```

## Troubleshooting

**Lỗi "Không tìm thấy ô Viết bài"**: Account chưa join group, hoặc Facebook đổi UI/đang dùng ngôn ngữ khác. Mở `poster.py` chỉnh selector.

**Chrome crash khi chạy nhiều profile cùng lúc**: Mỗi profile Chrome cần tài nguyên riêng. Đừng chạy quá 2-3 profile song song trên máy yếu.

**ChromeDriver version mismatch**: `undetected-chromedriver` tự download. Nếu lỗi, xóa `~/.local/share/undetected_chromedriver/` và chạy lại.

**Bị checkpoint sau khi đăng**: Đăng nhập lại bằng nút **Mở Chrome để login** trong tab Profile, làm captcha/xác thực. Cookie sẽ tự được lưu lại.
