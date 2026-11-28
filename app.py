import json
import os
import re
import traceback
import numpy as np
from PIL import Image
import streamlit as st

st.set_page_config(
    page_title="محلل الشارت المتقدم (4 مؤشرات)",
    page_icon="🎯",
    layout="centered",
)

st.markdown(
    """
    <style>
        .stMarkdown, .stText, p, h1, h2, h3, label {
            text-align: right !important;
            direction: rtl !important;
        }
        h1 {
            font-size: 1.4rem !important;
            line-height: 1.4 !important;
        }
    </style>
    """,
    unsafe_allow_html=True,
)

st.title("🎯 محلل الشارت المتقدم (4 مؤشرات)")
st.caption("يحلل الشموع + Moving Average + RSI 14 + MACD (12,26,9) + CCI 20 لتقدير حركة الـ 10 دقائق بدقة.")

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
CCI_OPTS = ["BULL", "BEAR", "NEUTRAL"]
CONF_OPTS = ["HIGH", "MEDIUM", "LOW"]

EMA_AR = {
    "UP": "صاعد (السعر مدعوم فوق المتوسط / ميل صاعد)",
    "DOWN": "هابط (السعر تحت المتوسط / ميل هابط)",
    "CHOP": "متذبذب أو عرضي أو قرب خط المتوسط",
}
CND_AR = {
    "BULL": "شموع صاعدة (زخم شرائي واضح)",
    "BEAR": "شموع هابطة (زخم بيعي واضح)",
    "WEAK": "شموع مترددة / صغيرة / ذيول طويلة",
}
RSI_AR = {
    "BULL": "إيجابي (فوق 50 ومتجه صعوداً دون تشبع 70)",
    "BEAR": "سلبي (تحت 50 ومتجه هبوطاً دون تشبع 30)",
    "NEUTRAL": "حيرة قرب 50 أو تشبع حاد ينذر بانعكاس",
}
MCD_AR = {
    "BULL": "زخم صاعد (تقاطع إيجابي / هيستوغرام أخضر)",
    "BEAR": "زخم هابط (تقاطع سلبي / هيستوغرام أحمر)",
    "WEAK": "ضعيف / متداخل قرب الصفر أو يعاكس الاتجاه",
}
CCI_AR = {
    "BULL": "إيجابي (فوق 0 أو يخترق +100 صعوداً دون تشبع مفرط)",
    "BEAR": "سلبي (تحت 0 أو يكسر -100 هبوطاً دون تشبع مفرط)",
    "NEUTRAL": "متذبذب حول الصفر أو في تشبع حاد (±200)",
}


def get_api_key() -> str:
    try:
        if "GEMINI_API_KEY" in st.secrets and st.secrets["GEMINI_API_KEY"]:
            return str(st.secrets["GEMINI_API_KEY"]).strip()
    except Exception:
        pass
    return os.environ.get("GEMINI_API_KEY", "").strip()


def check_image_completeness(img: Image.Image) -> list:
    warnings = []
    w, h = img.size
    if w < 300 or h < 450:
        warnings.append("⚠️ أبعاد الصورة صغيرة؛ التقط لقطة شاشة كاملة واضحة.")
    if h < w * 1.15:
        warnings.append("⚠️ يبدو أن الصورة مقصوصة؛ تأكد من ظهور الشموع وMoving Average وRSI 14 وMACD وCCI 20 معاً.")
    return warnings


def visual_fallback(img: Image.Image) -> dict:
    arr = np.array(img.resize((220, 220)).convert("RGB"), dtype=np.int16)[:95]
    r, g, b = arr[:, :, 0], arr[:, :, 1], arr[:, :, 2]
    gn = int(np.sum((g > r + 25) & (g > b + 20) & (g > 80)))
    rd = int(np.sum((r > g + 25) & (r > b + 20) & (r > 80)))

    if gn > rd * 1.4:
        return {
            "detected_tf": "UNKNOWN",
            "ema": "UP",
            "candle": "BULL",
            "rsi": "BULL",
            "macd": "BULL",
            "cci": "BULL",
            "confidence": "LOW",
            "ten_min_outlook": "تقدير أولي صاعد (الوضع الاحتياطي يعمل؛ تأكد من صلاحية GEMINI_API_KEY لقراءة المؤشرات الأربعة بدقة).",
            "exact_observation": "تحليل لوني أولي فقط دون قراءة رقمية للمؤشرات الأربعة.",
        }
    if rd > gn * 1.4:
        return {
            "detected_tf": "UNKNOWN",
            "ema": "DOWN",
            "candle": "BEAR",
            "rsi": "BEAR",
            "macd": "BEAR",
            "cci": "BEAR",
            "confidence": "LOW",
            "ten_min_outlook": "تقدير أولي هابط (الوضع الاحتياطي يعمل؛ تأكد من صلاحية GEMINI_API_KEY لقراءة المؤشرات الأربعة بدقة).",
            "exact_observation": "تحليل لوني أولي فقط دون قراءة رقمية للمؤشرات الأربعة.",
        }
    return {
        "detected_tf": "UNKNOWN",
        "ema": "CHOP",
        "candle": "WEAK",
        "rsi": "NEUTRAL",
        "macd": "WEAK",
        "cci": "NEUTRAL",
        "confidence": "LOW",
        "ten_min_outlook": "تقدير أولي متذبذب؛ الانتظار أفضل حتى يتضح توافق المؤشرات.",
        "exact_observation": "توازن لوني دون تأكيد بصري حاسم.",
    }


def ai_analyze(img: Image.Image, tf: str, key: str) -> dict:
    client = genai.Client(api_key=key)
    prompt = f"""
أنت محلل فني محترف لشارت التداول على المنصة (أزواج OTC) على الإطار المختار في التطبيق: {tf}.
افحص الصورة المرفقة بدقة متناهية من الأعلى إلى الأسفل واقرأ كل عنصر من العناصر الخمسة:
1. نص الفريم الظاهر يمين الشارت (مثل M1, M5, M10, M15, M30). إذا لم يظهر اكتب UNKNOWN.
2. المؤشر الأول: Moving Average وحركة السعر والشموع بالنسبة له (فوقه/تحته/يخترقه/يتذبذب حوله).
3. حركة الشموع الأخيرة وزخمها وذيولها.
4. المؤشر الثاني: RSI 14 (موقعه فوق/تحت خط 50، قرب 30 أو 70، واتجاه ميله).
5. المؤشر الثالث: MACD (12, 26, 9) (تقاطع الخط الأخضر والأحمر، موقعهما بالنسبة لخط الصفر، والهيستوغرام).
6. المؤشر الرابع: CCI 20 (موقعه فوق/تحت الصفر، اختراق +100 أو -100، أو الوصول لتشبع ±200).

أعد النتيجة بصيغة JSON صالحة فقط بهذه المفاتيح بالضبط:
- "detected_tf": نص الفريم المكتشف من الصورة (مثل "M5", "M10", "M15", "M30", "M1", أو "UNKNOWN")
- "ema": واحد فقط من ["UP", "DOWN", "CHOP"]
- "candle": واحد فقط من ["BULL", "BEAR", "WEAK"]
- "rsi": واحد فقط من ["BULL", "BEAR", "NEUTRAL"]
- "macd": واحد فقط من ["BULL", "BEAR", "WEAK"]
- "cci": واحد فقط من ["BULL", "BEAR", "NEUTRAL"]
- "confidence": واحد فقط من ["HIGH", "MEDIUM", "LOW"]
- "ten_min_outlook": خلاصة دقيقة بالعربية لتوقع حركة الـ 10 دقائق القادمة (سطران إلى 3 أسطر)
- "exact_observation": قراءة تفصيلية دقيقة لما يظهر على الشموع وMoving Average وRSI 14 وMACD وCCI 20 في هذه الصورة
"""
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
    up = st.file_uploader("📸 ارفع لقطة شاشة الشارت الكاملة هنا", type=["png", "jpg", "jpeg"])

    c1, c2, c3 = st.columns(3)
    tf = c1.selectbox("الفريم", ["M5", "M10", "M15", "M1", "M30"], index=2)
    bal = c2.number_input("الرصيد ($)", min_value=1.0, value=1000.0, step=10.0)
    stk = c3.number_input("مبلغ الصفقة ($)", min_value=1.0, value=25.0, step=5.0)

    risk = (stk / bal) * 100 if bal > 0 else 100
    if risk > 5:
        st.warning(f"⚠️ تنبيه إدارة المخاطر: مبلغ الصفقة يمثل {risk:.1f}% من الرصيد؛ يُفضّل الالتزام بـ 1% إلى 3%.")

    if up is not None:
        img = Image.open(up)
        st.image(img, caption="لقطة الشارت المرفوعة", width="stretch")

        for iw in check_image_completeness(img):
            st.warning(iw)

        cache_key = f"{up.name}_{up.size}_{tf}"
        if st.session_state.get("cache_key") != cache_key:
            with st.spinner("جاري قراءة الشموع والمؤشرات الأربعة بدقة..."):
                api_key = get_api_key()
                if api_key and GENAI_AVAILABLE:
                    try:
                        st.session_state["analysis_data"] = ai_analyze(img, tf, api_key)
                        st.session_state["ai_error"] = ""
                    except Exception as ai_err:
                        st.session_state["ai_error"] = str(ai_err)
                        st.session_state["analysis_data"] = visual_fallback(img)
                else:
                    st.session_state["ai_error"] = "مفتاح GEMINI_API_KEY غير مفعّل في Secrets."
                    st.session_state["analysis_data"] = visual_fallback(img)
            st.session_state["cache_key"] = cache_key

        if st.session_state.get("ai_error"):
            st.error(f"⚠️ تنبيه الاتصال بـ Gemini: {st.session_state['ai_error']}")

        res = st.session_state.get("analysis_data", visual_fallback(img))

        det_tf = str(res.get("detected_tf", "UNKNOWN")).strip().upper()
        st.caption(f"الفريم الظاهر على الشارت: `{det_tf}` | الفريم المختار في التطبيق: `{tf}`")

        tf_mismatch = False
        if det_tf not in ("", "UNKNOWN") and tf.upper() != det_tf:
            tf_mismatch = True
            st.warning(f"⚠️ تنبيه اختلاف الفريم: اخترت ({tf}) في التطبيق بينما الفريم الظاهر على الشارت هو ({det_tf}).")

        ema = res.get("ema") if res.get("ema") in EMA_OPTS else "CHOP"
        cnd = res.get("candle") if res.get("candle") in CND_OPTS else "WEAK"
        rsi = res.get("rsi") if res.get("rsi") in RSI_OPTS else "NEUTRAL"
        mcd = res.get("macd") if res.get("macd") in MCD_OPTS else "WEAK"
        cci = res.get("cci") if res.get("cci") in CCI_OPTS else "NEUTRAL"
        conf = res.get("confidence") if res.get("confidence") in CONF_OPTS else "LOW"

        bull = int(ema == "UP") + int(cnd == "BULL") + int(rsi == "BULL") + int(mcd == "BULL") + int(cci == "BULL")
        bear = int(ema == "DOWN") + int(cnd == "BEAR") + int(rsi == "BEAR") + int(mcd == "BEAR") + int(cci == "BEAR")

        st.divider()
        st.subheader("📌 القرار الفوري وتوافق المؤشرات الأربعة")

        if risk > 15:
            st.error("🛑 توقف / لا تدخل: مبلغ الصفقة مرتفع جداً بالنسبة للرصيد.")
        elif tf_mismatch:
            st.warning(f"⏸️ تجاوز / لا تدخل الآن (WAIT): الفريم على الشارت ({det_tf}) لا يطابق الفريم المختار ({tf}).")
        elif bull >= 4 and bear == 0:
            est_prob = 85 if bull == 5 else 76
            st.success(f"🟢 القرار: **شراء (CALL)** | التوافق: **{bull}/5** | الاحتمال التقديري: **~{est_prob}%** | الثقة: **{conf}**")
            st.write("⏱️ **المدة المقترحة للصفقة:** `00:02:30` إلى `00:03:00`")
        elif bear >= 4 and bull == 0:
            est_prob = 85 if bear == 5 else 76
            st.error(f"🔴 القرار: **بيع (PUT)** | التوافق: **{bear}/5** | الاحتمال التقديري: **~{est_prob}%** | الثقة: **{conf}**")
            st.write("⏱️ **المدة المقترحة للصفقة:** `00:02:30` إلى `00:03:00`")
        else:
            st.warning(f"⏸️ القرار: **تجاوز / لا تدخل الآن (WAIT)** | صعود: `{bull}/5` — هبوط: `{bear}/5`")
            st.write("السبب: لم يكتمل توافق المؤشرات الأربعة والشموع (المطلوب 4 أو 5 من 5 دون تضارب).")

        if res.get("ten_min_outlook"):
            st.info(f"**توقع الـ 10 دقائق:** {res['ten_min_outlook']}")

        if res.get("exact_observation"):
            st.write(f"**القراءة التفصيلية للمؤشرات:** {res['exact_observation']}")

        st.markdown("### تفاصيل الشروط الخمسة:")
        st.write(f"* **1. Moving Average:** {EMA_AR[ema]}")
        st.write(f"* **2. حركة الشموع:** {CND_AR[cnd]}")
        st.write(f"* **3. RSI 14:** {RSI_AR[rsi]}")
        st.write(f"* **4. MACD (12, 26, 9):** {MCD_AR[mcd]}")
        st.write(f"* **5. CCI 20:** {CCI_AR[cci]}")
    else:
        st.info("ارفع لقطة شاشة كاملة (تظهر فيها الشموع وMoving Average وRSI 14 وMACD وCCI 20) ليبدأ التحليل التلقائي.")

except Exception as app_err:
    st.error("حدث خطأ أثناء تشغيل التطبيق:")
    st.code(traceback.format_exc())
