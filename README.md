# TransV

TransV dịch và lồng tiếng AI cho video YouTube. App chạy trên máy bạn và dùng **Claude CLI** để dịch.
Bạn dán link video, app xử lý ở nền rồi báo khi xong. Sau đó mở video ngay trong Brave (hoặc trình duyệt bất kỳ) để xem với phụ đề dịch và giọng đọc AI.

## Tính năng

- **Dịch theo ngữ cảnh bằng Claude.** Trước khi dịch, Claude đọc toàn bộ transcript để nắm chủ đề, giọng văn
  và tự lập bảng thuật ngữ. Nhờ vậy thuật ngữ chuyên ngành được dịch nhất quán suốt video. Bạn cũng có thể thêm thuật ngữ riêng.
- **Gộp phụ đề vụn thành câu.** Phụ đề tự động của YouTube bị cắt nhỏ theo thời gian; app gộp lại thành câu hoàn chỉnh rồi mới dịch.
- **Giọng đọc AI** dùng giọng neural của Microsoft qua `edge-tts`, có giọng nam và giọng nữ tiếng Việt.
  Câu nào đọc không vừa thời gian thì được đọc nhanh hơn cho khớp.
- **Giọng offline dự phòng (tiếng Việt).** Khi dịch vụ của Microsoft từ chối yêu cầu, app đọc bằng giọng Piper chạy ngay trên máy.
  Thiếu tối đa 10% số câu thì chỉ các câu đó dùng giọng offline; thiếu nhiều hơn thì cả video dùng giọng offline để không lẫn hai giọng.
- **Chỉ thay giọng người, giữ âm thanh khác.** Demucs tách giọng người khỏi âm thanh nền.
  Giọng gốc chỉ bị bỏ **trong lúc có câu thoại được lồng tiếng**. Nhạc nền và hiệu ứng giữ nguyên;
  tiếng hát hay tiếng cười nằm giữa các câu thoại cũng được giữ.
- **Bật/tắt phụ đề** với 4 chế độ: bản dịch, song ngữ, gốc, tắt. **Bật/tắt lồng tiếng** và chỉnh âm lượng giọng AI riêng.
- **Báo khi dịch xong** bằng thông báo của trình duyệt. Trong lúc đang dịch vẫn có thể xem phần đã dịch.
- **Lưu lại bản dịch.** Mở lại cùng video thì dùng bản đã lưu, không tốn token. Có nút "Xử lý lại" để dịch lại,
  tạo lại giọng đọc hoặc ghép lại lồng tiếng.

## Cài đặt (Windows)

1. Clone repo vào **một thư mục có đường dẫn ngắn** (pip trên Windows hay lỗi khi đường dẫn quá dài):

   ```powershell
   git clone https://github.com/w-vi-khang/transv.git C:\tools\transv
   ```

2. Chạy **`setup.bat`** (bấm đúp). Script sẽ:
   - cài Python 3.12 và ffmpeg bằng `winget` nếu máy chưa có,
   - tạo `.venv` và cài các thư viện Python,
   - tải giọng đọc offline tiếng Việt (63 MB),
   - cài Demucs (PyTorch bản CPU, tải khoảng 1 GB) để tách giọng người,
   - cài Claude CLI nếu chưa có, rồi mở trình duyệt để bạn **đăng nhập tài khoản Claude** (`claude auth login`),
   - tạo shortcut **TransV** trên Desktop.

   Cài lần đầu mất khoảng 15 phút, phần lớn là Demucs.

   Tùy chọn khi chạy `setup.ps1`:
   - `-WithSeparation`: cài Demucs. `setup.bat` đã bật sẵn tùy chọn này.
   - `-WithWhisper`: cài faster-whisper để tự nhận dạng giọng nói cho video không có phụ đề.
   - `-NoShortcut`: không tạo shortcut.

3. Chạy **`start.bat`** hoặc shortcut TransV. App mở tại `http://127.0.0.1:8765` trong **Brave** nếu máy có Brave,
   nếu không thì mở bằng trình duyệt mặc định. Giữ cửa sổ console mở trong lúc dùng app.

> Nếu Claude CLI chưa đăng nhập, trang chủ sẽ hiện nhắc. Mở terminal, chạy `claude auth login` rồi tải lại trang.

## Cách dùng

1. Dán link YouTube, bấm **Dịch video**. Lần đầu, trình duyệt sẽ hỏi quyền gửi thông báo; hãy cho phép để được báo khi dịch xong.
2. Theo dõi tiến độ trên thẻ video: lấy phụ đề → phân tích thuật ngữ → dịch → tạo giọng đọc → tách giọng và ghép lồng tiếng.
3. Bấm **▶ Xem**. Phím tắt: <kbd>C</kbd> đổi chế độ phụ đề, <kbd>D</kbd> bật/tắt lồng tiếng,
   <kbd>F</kbd> toàn màn hình, <kbd>Space</kbd> phát/dừng. Bấm một câu ở cột bên phải để nhảy tới đoạn đó.

> Hãy dùng nút **Toàn màn hình** của TransV, không dùng nút của YouTube. Nút của YouTube sẽ che mất phụ đề.

## Cài đặt trong app (⚙)

| Mục | Ý nghĩa |
|---|---|
| Công cụ dịch | `Claude CLI` (chính xác, dùng tài khoản Claude của bạn) hoặc `Google Translate` (miễn phí, kém chính xác hơn) |
| Model Claude | `sonnet` (mặc định), `haiku` (nhanh, ít token), `opus` |
| Giọng đọc AI | Danh sách giọng của edge-tts theo ngôn ngữ đích, cộng giọng offline nếu là tiếng Việt |
| Khi dịch vụ giọng đọc từ chối | `Dùng giọng offline trên máy` (mặc định) hoặc `Để trống câu đó, tạo tiếp sau` |
| Giữ âm thanh nền | `Tách giọng người` (cần Demucs) hoặc `Chỉ hạ âm lượng` (nhẹ hơn: video được hạ âm lượng khi giọng AI đọc) |
| Thuật ngữ | Mỗi dòng `thuật ngữ = cách dịch`, áp dụng cho mọi video |

## Cách hoạt động

```
Link YouTube
  → youtube-transcript-api: lấy phụ đề gốc (ưu tiên phụ đề do người làm, đúng ngôn ngữ nói)
  → ngắt lại phụ đề theo dấu câu và mệnh đề (không theo mảnh của YouTube), giữ timestamp, rồi đánh dấu những đoạn thuộc cùng một câu
  → Claude CLI (claude -p): đọc toàn bài → tóm tắt + bảng thuật ngữ
  → Claude CLI: dịch theo lô ~60 đoạn (không cắt đôi câu), chạy song song. Mỗi câu được dịch trọn vẹn
    theo ngữ cảnh, sau đó mới chia bản dịch về từng đoạn thời gian. Kết quả trả JSON theo id để giữ đồng bộ.
    Engine Google cũng dịch cả câu rồi chia theo độ dài, ưu tiên cắt ở dấu câu.
  → edge-tts (hoặc Piper trên máy): tạo giọng đọc từng câu, đọc nhanh hơn nếu câu dài quá
  → yt-dlp + Demucs: tách giọng người; bỏ giọng gốc chỉ trong các đoạn thoại, cộng giọng AI vào → dub.m4a
  → Trang xem: YouTube player + phụ đề phủ lên video + audio lồng tiếng đồng bộ theo currentTime
```

Dữ liệu được lưu trong `data/videos/<videoId>/`, gồm `video.json` (phụ đề gốc, bản dịch, thuật ngữ),
`tts/*.mp3`, `dub.m4a` và `vocals.flac`.

## Chi phí và chính sách

- Mỗi video mới tốn khoảng **(số câu / 60) + 1 lần gọi Claude**. Một video 20 phút thường cần chừng 5–8 lần gọi.
  Lượng dùng tính vào **tài khoản Claude mà CLI đang đăng nhập**. Xem lại video đã dịch không tốn thêm.
- Nếu bạn dùng tài khoản do công ty cấp, hãy kiểm tra chính sách của công ty về việc dùng cho mục đích cá nhân.
- Ở chế độ tách giọng, app tải audio của video bằng `yt-dlp` về máy để xử lý. Chỉ dùng cho mục đích xem cá nhân
  và tôn trọng điều khoản của YouTube cũng như quyền của chủ kênh. Không phát tán lại video đã lồng tiếng.
- `edge-tts` dùng dịch vụ đọc văn bản của Microsoft Edge. Đây không phải API chính thức nên có thể thay đổi. Dịch vụ này có lúc từ chối yêu cầu từng đợt. App tự nghỉ rồi thử lại, sau đó dùng giọng offline cho phần còn thiếu.
  Muốn dùng lại giọng Microsoft, chọn `Xử lý lại → Thử lại giọng Microsoft`.
- Giọng offline là giọng [VAIS1000 của Piper](https://huggingface.co/rhasspy/piper-voices/tree/main/vi/vi_VN/vais1000/medium),
  huấn luyện từ bộ dữ liệu VAIS-1000 (giấy phép CC BY 4.0). Thư viện `piper-tts` dùng giấy phép GPL-3.0; hãy lưu ý nếu bạn định phân phối lại app.

## Xử lý sự cố

| Vấn đề | Cách xử lý |
|---|---|
| `Not logged in` | Chạy `claude auth login` |
| pip lỗi `No module named 'pip._internal...'` | Đường dẫn thư mục quá dài: clone lại vào `C:\tools\transv` |
| "Chủ kênh không cho phép phát video này ngoài YouTube" | Video tắt chế độ nhúng; TransV không phát được video này |
| Video không có phụ đề | Cài faster-whisper: `setup.ps1 -WithWhisper` |
| Video dài xử lý lâu | Giọng AI và tách giọng chạy song song. Đo thử với video 18 phút (227 câu): dịch khoảng 70 giây, tách giọng trên CPU khoảng 13 phút. Nếu Microsoft từ chối nhiều yêu cầu, giọng offline cần thêm vài phút sau khi tách giọng xong. Trong lúc chờ vẫn xem được phần đã dịch. Chọn `Chỉ hạ âm lượng` nếu không cần tách giọng |
| "câu chưa có giọng AI" | Dịch vụ của Microsoft từ chối yêu cầu và không dùng được giọng offline (đã tắt, chưa cài, hoặc ngôn ngữ đích không phải tiếng Việt). Phụ đề vẫn xem được; chờ một lúc rồi chọn `Tạo tiếp giọng còn thiếu`. Câu nào chưa có giọng AI thì giữ giọng gốc |
| Brave chặn thông báo | Bấm biểu tượng khóa trên thanh địa chỉ → Notifications → Allow |
| Chạy CLI ở chỗ khác | Đặt biến môi trường `TRANSV_CLAUDE_BIN` trỏ tới file `claude.exe` |

## Chạy thủ công

```powershell
.venv\Scripts\python -m transv --port 8765
```
