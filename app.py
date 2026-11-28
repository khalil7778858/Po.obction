import json
import os
import re
import traceback
import numpy as np
from PIL import Image
import streamlit as st

st.set_page_config(
    page_title="محلل الشارت التلقائي (10 دقائق)",
    page_icon="📊",
    layout="centered",
)

st.title("📊 محلل الشارت التلقائي (10 دقائق)")
st.caption("ارفع لقطة الشارت لقراءة الفريم والمؤشرات وحساب احتمالات الـ 10 دقائق تلقائياً.")

try:
    from google import genai
    from google.genai import types
    GENAI_AVAILABLE = True
except Exception:
    GENAI_AVAILABLE = False

EMA_OPTS = ["UP", "DOWN", "CHOP"]
CND_OPTS = ["BULL", "BEAR", "WEAK"]
RSI_OPTS = ["BULL", "BEAR", "NEUTRAL"]
MCD_OPTS = ["BULL", "BEAR", "WEAK"]


def get_api_key() -> str:
    try:
        if "GEMINI_API_KEY" in st.secrets and st.secrets["GEMINI_API_KEY"]:
            return str(st.secrets["GEMINI_API_KEY"]).strip()
    except Exception:
        pass
    return os.environ.get("GEMINI_API_KEY", "").strip()


def visual_fallback(img: Image.Image) -> dict:
    arr = np.array(img.resize((200, 200)).convert("RGB"), dtype=np.int16)[:90]
    r, g, b = arr[:, :, 0], arr[:, :, 1], arr[:, :, 2]
    gn = int(np.sum((g > r + 25) & (g > b + 20) & (g > 80)))
    rd = int(np.sum((r > g + 25) & (r > b + 20) & (r > 80)))

    if gn > rd * 1.35:
        return {
            "detected_tf": "UNKNOWN",
            "ema": "UP",
            "candle": "BULL",
            "rsi": "BULL",
            "macd": "BULL",
            "note": "تقدير أولي صاعد (أضف GEMINI_API_KEY لدقة أعلى).",
        }
    if rd > gn * 1.35:
        return {
            "detected_tf": "UNKNOWN",
            "ema": "DOWN",
            "candle": "BEAR",
            "rsi": "BEAR",
            "macd": "BEAR",
            "note": "تقدير أولي هابط (أضف GEMINI_API_KEY لدقة أعلى).",
        }
    return {
        "detected_tf": "UNKNOWN",
        "ema": "CHOP",
        "candle": "WEAK",
        "rsi": "NEUTRAL",
        "macd": "WEAK",
        "note": "تقدير أولي متذبذب أو غير حاسم (أضف GEMINI_API_KEY لدقة أعلى).",
    }


def ai_analyze(img: Image.Image, tf: str, key: str) -> dict:
    client = genai.Client(api_key=key)
    prompt = (
        f"Selected timeframe in app: {tf}. "
        "Look at the chart screenshot and identify the timeframe text shown on the chart if visible "
        "(such as M1, M5, M15, M30, or UNKNOWN). "
        "Return JSON only with keys: "
        "detected_tf (string), ema (UP|DOWN|CHOP), candle (BULL|BEAR|WEAK), "
        "rsi (BULL|BEAR|NEUTRAL), macd (BULL|BEAR|WEAK), note (short Arabic)."
    )
    resp = client.models.generate_content(
        model="gemini-2.5-flash",
        contents=[img, prompt],
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            temperature=0.1,
        ),
    )
    txt = (resp.text or "").strip()
    match = re.search(r"\{.*\}", txt, re.DOTALL)
    return json.loads(match.group(0) if match else txt)


try:
    up = st.file_uploader("📸 ارفع لقطة شاشة الشارت هنا", type=["png", "jpg", "jpeg"])

    c1, c2, c3 = st.columns(3)
    tf = c1.selectbox("الفريم", ["M5", "M15", "M1", "M30"], index=0)
    bal = c2.number_input("الرصيد ($)", min_value=1.0, value=1000.0, step=10.0)
    stk = c3.number_input("مبلغ الصفقة ($)", min_value=1.0, value=25.0, step=5.0)

    risk = (stk / bal) * 100 if bal > 0 else 100
    if risk > 5:
        st.warning(f"⚠️ نسبة المخاطرة {risk:.1f}% مرتفعة؛ يُفضّل الالتزام بـ 1% إلى 3%.")

    if up is not None:
        img = Image.open(up)
        st.image(img, caption="لقطة الشارت المرفوعة", use_container_width=True)

        cache_key = f"{up.name}_{up.size}_{tf}"
        if st.session_state.get("cache_key") != cache_key:
            with st.spinner("جاري تحليل الشارت وحساب الاحتمالات..."):
                api_key = get_api_key()
                if api_key and GENAI_AVAILABLE:
                    try:
                        st.session_state["analysis_data"] = ai_analyze(img, tf, api_key)
                    except Exception as ai_err:
                        st.info(f"تم التحويل للوضع الاحتياطي: {ai_err}")
                        st.session_state["analysis_data"] = visual_fallback(img)
                else:
                    st.session_state["analysis_data"] = visual_fallback(img)
            st.session_state["cache_key"] = cache_key

        res = st.session_state.get("analysis_data", visual_fallback(img))

        det_tf = str(res.get("detected_tf", "UNKNOWN")).strip()
        if det_tf not in ("", "UNKNOWN") and tf.upper() not in det_tf.upper():
            st.warning(f"⚠️ تنبيه الفريم: اخترت في التطبيق ({tf}) لكن الفريم الظاهر على الشارت ({det_tf}).")

        ema = res.get("ema") if res.get("ema") in EMA_OPTS else "CHOP"
        cnd = res.get("candle") if res.get("candle") in CND_OPTS else "WEAK"
        rsi = res.get("rsi") if res.get("rsi") in RSI_OPTS else "NEUTRAL"
        mcd = res.get("macd") if res.get("macd") in MCD_OPTS else "WEAK"

        bull = int(ema == "UP") + int(cnd == "BULL") + int(rsi == "BULL") + int(mcd == "BULL")
        bear = int(ema == "DOWN") + int(cnd == "BEAR") + int(rsi == "BEAR") + int(mcd == "BEAR")

        st.divider()
        if risk > 15:
            st.error("🛑 تم إيقاف التوصية: مبلغ الصفقة مرتفع جداً بالنسبة للرصيد.")
        elif bull >= 3 and bear == 0:
            st.success(f"🟢 شراء (CALL) — التطابق {bull}/4 | المدة المقترحة: 00:02:30 - 00:03:00")
        elif bear >= 3 and bull == 0:
            st.error(f"🔴 بيع (PUT) — التطابق {bear}/4 | المدة المقترحة: 00:02:30 - 00:03:00")
        else:
            st.warning(f"⏸️ تجاوز (WAIT) — صعود {bull}/4 | هبوط {bear}/4")

        if res.get("note"):
            st.write(res["note"])

        st.caption(f"Detected TF: {det_tf} | EMA: {ema} | Candle: {cnd} | RSI: {rsi} | MACD: {mcd}")
    else:
        st.info("ارفع لقطة كاملة للشارت ليقوم النظام بكشف الفريم وتحليل الشموع والمؤشرات تلقائياً.")

except Exception as app_err:
    st.error("حدث خطأ أثناء تشغيل الواجهة وتم التقاطه:")
    st.code(traceback.format_exc())
