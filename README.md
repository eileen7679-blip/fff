# 生詞示意圖／影片生成器

Streamlit 應用，用來為華語生詞產生示意圖、影片提示詞，以及自動合成「看圖猜詞」教學影片。

## 檔案
- `app.py`：主程式
- `requirements.txt`：Python 套件
- `packages.txt`：系統套件（中文字型，影片需要）

## 部署到 Streamlit Community Cloud
1. 把這 4 個檔案放進一個 GitHub repo 的根目錄。
2. 到 https://share.streamlit.io 登入，選 New app。
3. 選你的 repo 與分支，Main file path 填 `app.py`，按 Deploy。
4. 部署完成後，把網址填進備課系統首頁的對應工具。

## 使用 OpenAI 圖像（選填）
在 Streamlit Cloud 的 App settings → Secrets 加入：

    OPENAI_API_KEY = "你的金鑰"

不設定也可以用，側邊欄會改為手動輸入，或直接使用免費來源。

## 注意
- 免費圖像來源是第三方公開服務，速度與穩定度不保證。失敗時可到「輸入生詞」分頁複製提示詞，貼到其他圖像工具。
- 圖片一律要求不含文字，詞語與拼音由影片另外加上。
- 影片使用 imageio-ffmpeg 合成，不需另外安裝 ffmpeg。
